# Aethra licensing

## Deploy to Vercel

Follow the **[Vercel setup guide](deploy/VERCEL.md)** to connect PostgreSQL or Turso and optional private R2 downloads. The Vercel build deploys the original website, adds an Account link in the footer, and routes the existing API to a Python function. The account API stays closed until configured.

The standalone HTTPS server and local tests still support SQLite. Purchase inquiries now go through a Discord ticket; this site does not process payments. An administrator issues license keys manually. The Java 21 code is an integration library. This repository does not contain the Fabric mod, a real client release, payment processing, or production secrets.

## Verify locally

Use Python 3.12, a JDK 21 with the JAR signing tools, and OpenSSL. Run from the repository root.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-test.txt
python -m unittest discover -s tests -v
python -m tests.integration
```

On Linux with PostgreSQL 15+ server tools installed, run `sh tests/postgres.sh` as a non-root user to run the hosted database tests in a temporary loopback cluster. Run `python deploy/build_static.py` to generate the public assets.

The integration test generates temporary TLS, signing and device keys, signs a test JAR, runs a loopback HTTPS service and invokes Java against it. It never uses the production database, mail service or release credentials.

For the Chromium owner sign-in, virtual passkey and mobile layout test, install Node.js 24 and run the following in the same environment.

```sh
npm install --ignore-scripts --no-save playwright@1.62.1
node_modules/.bin/playwright install chromium
python -m tests.integration --browser
```

## Operating model

1. Set `OWNER_USERNAME` and `OWNER_PASSWORD` privately on the server. Sign in at `/account` to initialize the single owner. Public registration and email recovery are disabled. The owner can add TOTP or a WebAuthn passkey. Issuing and revoking licenses requires MFA.
2. The owner issues individual keys or batches of up to 50 with a fixed or custom duration or lifetime access. Save each key or batch CSV from the generation dialog. The server stores only an HMAC-SHA256 lookup value for each key. A term begins on redemption.
3. The customer activates the key through the Java licensing library. The server binds it to the first device. The owner can reset that binding and issue a single-use pairing code for the replacement device. The owner console also supports labels, notes, event history, extensions and pausing. A paused license blocks activation, pairing and online access while its expiration date stays fixed.
4. The client proves possession of an Ed25519 device key with a fresh challenge. The server validates binding, build, capacity, expiration and revocation. It signs a lease valid for at most 300 seconds. A new process uses a new session slot. The default limit is one, so a restart may need to wait up to five minutes for an old slot to expire.
5. The Java library renews after 240 seconds to leave a minute for clock and network delays. A failed renewal clears its local lease. Premium downloads require a fresh signature and a current server-side lease. Revocation blocks new server requests immediately. Local checks can lag until renewal or expiry.

See [standalone deployment and security operations](deploy/README.md) and [Java integration and release signing](client/README.md). Security decisions must remain on the server. A modified client can misreport its build or hardware ID, and content already downloaded cannot be recalled.

## Security references

- [Argon2id parameters and test vectors, RFC 9106](https://www.rfc-editor.org/rfc/rfc9106.html)
- [Refresh token rotation and reuse detection, RFC 9700 §4.14](https://www.rfc-editor.org/rfc/rfc9700.html#section-4.14)
- [Yubico FIDO2 server verification](https://developers.yubico.com/python-fido2/API_Documentation/autoapi/fido2/server/index.html)
