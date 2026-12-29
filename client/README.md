# Java 21 integration

Compile the three Java files into the launcher or Fabric project under package `aethra.licensing`. The library has no third-party Java dependencies. Its integration test is [Integration.java](../tests/Integration.java).

## Device lifecycle

1. Obtain the service origin, lease-verification public key, offline release public key, and SHA-256 digest of the expected JAR signing certificate from a trusted launcher distribution. The Ed25519 public keys use X.509 SubjectPublicKeyInfo DER. Keep the lease, manifest and JAR signing private keys in separate protected environments. Never accept initial trust pins from an unverified download.
2. Generate an Ed25519 key pair once per device using `KeyPairGenerator`. Prefer a platform-protected nonexportable key. For exportable keys, secure the key using `DeviceVault.seal` and `DeviceVault.open` with a random AES-256 key held by the OS credential store. The launcher supplies the OS key storage adapter and a stable platform machine identifier.
3. On a worker thread, pass the customer's license key to `LicenseClient.activate(origin, issuer, build, key, device, machineId)`. The HTTPS service claims the key and binds the device. Save the returned `licenseId()` with the protected device key and discard the activation key. The same device can retry activation if the response is lost. Customer accounts and database credentials are unnecessary.
4. Call `start("")` after activation and on later launches. On later launches construct the client with the saved license ID and device key. For owner-assisted pairing after an HWID reset or for older redeemed licenses, take the license ID from the first part of the pairing code and call `start(fullPairingCode)` before discarding the code. The run ID and signed lease stay in memory. Keep the instance alive while the game runs, guard features with `active()` and close on shutdown.
5. Call `premium()` to retrieve the authorized content bundle. Provision a private `premium.zip` in the release directory. Never expose that directory through a second static server. Treat downloaded content as data and do not execute it. The launcher must still wire real game features to protected server operations.

## Hosted downloads

On Vercel, set the origin to the exact HTTPS site named in `SITE_ORIGIN`. This deployment exposes the account API and the authenticated premium bundle, but not `/manifest` or `/client.jar`; configure the launcher with a separate pinned release origin for those files. The server validates premium access before returning a 303 to a short-lived Cloudflare R2 URL. Rebuild the library with this revision to support that flow. Keep cookies and credentials on the original origin. Never log signed URLs. The same signature, certificate and rollback checks apply regardless of the download source.

## Release pipeline

Use [proguard.pro](proguard.pro) as a starting configuration after Fabric remapping. Supply the actual classpath, entry points, reflection and mixin keep rules, then smoke-test the obfuscated mod in Minecraft. Keep the mapping private. No production mod was included to obfuscate or test.

Sign the final artifact on an isolated worker with a JDK 21 signing keystore. Inject `KEYSTORE`, `STOREPASS`, `SIGN_ALIAS` and a separate 32-byte base64url `RELEASE_SEED`. Use a keystore supported by jarsigner with the same store and key password. From the repository root run, for example,

```sh
sh client/sign-release.sh /private/obfuscated.jar /private/release-42 42 39
```

This creates a new directory containing the signed `client.jar` and its signed seven-day `manifest`. Refresh the manifest before expiration with `python -m server.release /private/release-42/client.jar 42 39`. Set server `MIN_BUILD` consistently with the release policy. Publish staged files together with a private premium bundle via an atomic directory switch.

Fetch `/manifest` and `/client.jar` over TLS 1.3 from the pinned origin into a private staging directory. Call `UpdateVerifier.verify` with the file, exact ASCII manifest, trusted release key, certificate digest, installed build and highest accepted build. It checks the signature, expiration, version floor, file hash and pinned signer on each payload entry. Persist the returned build in protected monotonic state and install the very same verified file atomically. The host launcher owns downloading, persistence, installation and startup enforcement. Do not allow another process to replace the staged file between verification and installation. Test pin rotation and certificate expiry before release.
