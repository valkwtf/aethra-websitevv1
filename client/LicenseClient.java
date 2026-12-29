package aethra.licensing;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.time.Duration;
import java.time.Instant;
import java.util.Arrays;
import java.util.Base64;
import java.util.concurrent.*;
import javax.net.ssl.SSLParameters;

/** One instance per client process. Invoke network operations off the render thread. */
public final class LicenseClient implements AutoCloseable {
    private static final String ID = "[a-zA-Z0-9_-]{43}";
    private static final SecureRandom RANDOM = new SecureRandom();
    private final ScheduledExecutorService scheduler = Executors.newSingleThreadScheduledExecutor(
        Thread.ofPlatform().daemon().name("aethra-lease").factory());
    private final URI origin;
    private final KeyPair device;
    private final PublicKey issuer;
    private final String lid, hardware, pub, run;
    private final int build;
    private final HttpClient http;
    private volatile Lease lease;
    private boolean started;

    private record Lease(String token, long expires, long deadline) {}

    /** Supply a stable, platform-specific machine identifier. Only a scoped digest leaves this process. */
    public LicenseClient(URI origin, PublicKey issuer, int build, String lid,
                         KeyPair device, String machineId) throws GeneralSecurityException {
        this(origin, issuer, build, lid, device, machineId, null);
    }

    private LicenseClient(URI origin, PublicKey issuer, int build, String lid,
                          KeyPair device, String machineId, HttpClient transport) throws GeneralSecurityException {
        validateOrigin(origin);
        if (build < 1 || !lid.matches(ID) || machineId.isBlank()) {
            throw new IllegalArgumentException("Invalid client configuration");
        }
        this.origin = origin;
        this.issuer = issuer;
        this.device = device;
        this.lid = lid;
        this.build = build;
        hardware = digest("aethra-hwid-v1:" + lid + ":" + machineId);
        byte[] spki = device.getPublic().getEncoded();
        if (spki.length != 44) throw new InvalidKeyException("Ed25519 device key required");
        pub = b64(Arrays.copyOfRange(spki, 12, 44));
        byte[] random = new byte[32];
        RANDOM.nextBytes(random);
        run = b64(random);
        http = transport == null ? transport() : transport;
    }

    private static void validateOrigin(URI origin) {
        if (!"https".equals(origin.getScheme()) || origin.getHost() == null || origin.getUserInfo() != null
                || origin.getQuery() != null || origin.getFragment() != null || !origin.getRawPath().isEmpty()) {
            throw new IllegalArgumentException("Invalid client configuration");
        }
    }

    private static HttpClient transport() {
        SSLParameters tls = new SSLParameters();
        tls.setProtocols(new String[]{"TLSv1.3"});
        return HttpClient.newBuilder().sslParameters(tls).connectTimeout(Duration.ofSeconds(8))
            .followRedirects(HttpClient.Redirect.NEVER).build();
    }

    static String b64(byte[] input) {
        return Base64.getUrlEncoder().withoutPadding().encodeToString(input);
    }

    private static String digest(String value) throws GeneralSecurityException {
        return b64(MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8)));
    }

    private String sign(String value) throws GeneralSecurityException {
        Signature signer = Signature.getInstance("Ed25519");
        signer.initSign(device.getPrivate());
        signer.update(value.getBytes(StandardCharsets.US_ASCII));
        return b64(signer.sign());
    }

    static String[] verify(String text, PublicKey key, int fields) throws GeneralSecurityException {
        if (!text.matches("[a-zA-Z0-9_.-]{1,1024}")) throw new SignatureException("Invalid encoding");
        String[] parts = text.split("\\.", -1);
        if (parts.length != fields + 1) throw new SignatureException("Invalid field count");
        Signature verifier = Signature.getInstance("Ed25519");
        verifier.initVerify(key);
        verifier.update(text.substring(0, text.lastIndexOf('.')).getBytes(StandardCharsets.US_ASCII));
        if (!verifier.verify(Base64.getUrlDecoder().decode(parts[fields]))) {
            throw new SignatureException("Invalid signature");
        }
        return parts;
    }

    private byte[] post(String action, String body) throws IOException, InterruptedException {
        return post(http, origin, action, body);
    }

    private static byte[] post(HttpClient http, URI origin, String action, String body)
            throws IOException, InterruptedException {
        HttpRequest request = HttpRequest.newBuilder(origin.resolve("/api/client/" + action))
            .timeout(Duration.ofSeconds(20)).header("Content-Type", "application/json")
            .POST(HttpRequest.BodyPublishers.ofString(body)).build();
        var result = http.send(request, HttpResponse.BodyHandlers.ofByteArray());
        if (action.equals("premium") && result.statusCode() == 303) {
            // Never forward the license proof, POST body or cookies to object storage.
            URI target;
            try {
                target = URI.create(result.headers().firstValue("location").orElseThrow());
            } catch (RuntimeException invalid) {
                throw new IOException("Malformed storage redirect");
            }
            if (!"https".equals(target.getScheme()) || target.getHost() == null
                    || !target.getHost().matches("[0-9a-f]{32}[.]r2[.]cloudflarestorage[.]com")
                    || target.getUserInfo() != null || target.getPort() != -1 || target.getFragment() != null
                    || !target.getRawPath().matches("/[a-z0-9-]{3,63}/premium[.]zip")
                    || target.getRawQuery() == null) {
                throw new IOException("Unexpected storage redirect");
            }
            var get = HttpRequest.newBuilder(target).timeout(Duration.ofSeconds(60)).GET().build();
            result = http.send(get, HttpResponse.BodyHandlers.ofByteArray());
        }
        if (result.statusCode() != 200) throw new IOException("License service HTTP " + result.statusCode());
        return result.body();
    }

    /** Redeem a key on this device. Save licenseId() with the device key, then call start(""). */
    public static LicenseClient activate(URI origin, PublicKey issuer, int build, String key,
                                         KeyPair device, String machineId) throws Exception {
        validateOrigin(origin);
        if (!key.matches(ID) || build < 1 || machineId.isBlank()) {
            throw new IllegalArgumentException("Invalid license key or client configuration");
        }
        HttpClient http = transport();
        LicenseClient client = null;
        boolean activated = false;
        try {
            byte[] reply = post(http, origin, "activation-challenge", "{\"key\":\"" + key + "\"}");
            String challenge = new String(reply, StandardCharsets.US_ASCII);
            if (!challenge.matches(ID + "\\." + ID)) throw new IOException("Invalid activation challenge");
            String lid = challenge.substring(0, 43);
            client = new LicenseClient(origin, issuer, build, lid, device, machineId, http);
            client.activate(challenge.substring(44));
            activated = true;
            return client;
        } finally {
            if (!activated) {
                if (client == null) http.close();
                else client.close();
            }
        }
    }

    private void activate(String nonce) throws GeneralSecurityException, IOException, InterruptedException {
        String signature = sign(String.join(".", "activate1", lid, pub, hardware, Integer.toString(build), nonce));
        String body = """
            {"lid":"%s","public":"%s","hardware":"%s","build":%s,"nonce":"%s","signature":"%s"}
            """.formatted(lid, pub, hardware, Integer.toString(build), nonce, signature);
        if (!lid.equals(new String(post("activate", body), StandardCharsets.US_ASCII))) {
            throw new IOException("Invalid activation response");
        }
    }

    public String licenseId() { return lid; }

    private String challenge() throws IOException, InterruptedException {
        String nonce = new String(post("challenge", "{\"lid\":\"" + lid + "\"}"), StandardCharsets.US_ASCII);
        if (!nonce.matches(ID)) throw new IOException("Invalid challenge");
        return nonce;
    }

    /** Pass the full one-time pairing code for enrollment, or an empty string for a returning device. */
    public synchronized void start(String pairingCode) throws Exception {
        if (started || scheduler.isShutdown()) throw new IllegalStateException();
        String pair = "";
        if (!pairingCode.isEmpty()) {
            if (!pairingCode.startsWith(lid + ".") || !pairingCode.substring(44).matches(ID)) {
                throw new IllegalArgumentException("Invalid pairing code");
            }
            pair = pairingCode.substring(44);
        }
        renew(pair);
        started = true;
        scheduler.scheduleAtFixedRate(() -> {
            try {
                renew("");
            } catch (Exception failure) {
                lease = null;
                if (failure instanceof InterruptedException) Thread.currentThread().interrupt();
            }
        }, 240, 240, TimeUnit.SECONDS);
    }

    private synchronized void renew(String pair) throws Exception {
        if (scheduler.isShutdown()) return;
        long before = System.nanoTime();
        String nonce = challenge();
        String signature = sign(String.join(".", "proof1", lid, pub, hardware, run,
                                            Integer.toString(build), nonce, digest(pair)));
        // All interpolated values are fixed-format base64url strings or an integer.
        String body = """
            {"lid":"%s","public":"%s","hardware":"%s","run":"%s","build":%s,
             "nonce":"%s","pair":"%s","signature":"%s"}
            """.formatted(lid, pub, hardware, run, Integer.toString(build), nonce, pair, signature);
        String token = new String(post("lease", body), StandardCharsets.US_ASCII);
        String[] fields = verify(token, issuer, 8);
        long now = Instant.now().getEpochSecond();
        long issued = Long.parseLong(fields[5]), expires = Long.parseLong(fields[6]);
        if (!fields[0].equals("lease1") || !fields[1].equals(lid) || !fields[2].equals(pub)
                || !fields[3].equals(run) || !fields[4].equals(Integer.toString(build))
                || !fields[7].equals(nonce) || issued > now + 30 || issued >= expires
                || expires <= now || expires > issued + 300) {
            throw new SignatureException("Lease mismatch or expiry");
        }
        lease = new Lease(token, expires, before + TimeUnit.SECONDS.toNanos(expires - issued));
    }

    private static boolean valid(Lease value) {
        return value != null && Instant.now().getEpochSecond() < value.expires()
            && System.nanoTime() - value.deadline() < 0;
    }

    public boolean active() { return valid(lease); }

    /** Server independently verifies live entitlement and proof for each request. */
    public synchronized byte[] premium() throws Exception {
        Lease current = lease;
        if (!valid(current)) throw new SecurityException("No active lease");
        String nonce = challenge();
        String sig = sign("premium1." + current.token() + "." + nonce);
        String body = """
            {"lid":"%s","token":"%s","nonce":"%s","signature":"%s"}
            """.formatted(lid, current.token(), nonce, sig);
        try {
            return post("premium", body);
        } catch (IOException failure) {
            lease = null;
            throw failure;
        }
    }

    @Override public synchronized void close() {
        lease = null;
        scheduler.shutdownNow();
        http.close();
    }
}
