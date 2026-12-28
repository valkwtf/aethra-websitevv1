# Standalone service deployment and security operations

For Vercel, use the [hosted deployment guide](VERCEL.md). This page describes the separate SQLite and Uvicorn configuration.

## First start

Use a dedicated unprivileged user, a read-only application tree and a private, encrypted data volume. The SQLite database includes plaintext operational metadata. AES-256-GCM protects stored identities, TOTP seeds and temporary ticket payloads separately. SQLite has no network listener. Keep the database, WAL, credentials, backups and private release files outside the website root. Do not serve the repository directory as a file server.

Install `requirements.txt` into a virtual environment and run `python -m server.app` from the repository root. Static hosts cannot run this backend. The entry point requires a TLS certificate and key and enforces TLS 1.3. Never launch the app over plaintext using a generic ASGI command.

Start from [config.example](config.example). Set the exact public HTTPS origin with no trailing slash, an absolute database path, a numeric minimum build, and the paths for a real certificate and release directory. The server checks the Host header including any nondefault port. Set `OWNER_USERNAME` to a case-sensitive name of 1–64 ASCII letters, digits, underscores, periods or hyphens.

Inject independent CSPRNG values for `MASTER_KEY`, `FIELD_KEY` and `SIGNING_SEED`, each 32 bytes encoded as unpadded base64url. Inject the owner's password as `OWNER_PASSWORD`. Generate and store secrets in a managed vault. For example, `python -c 'import secrets; print(secrets.token_urlsafe(32))'` generates one value. Keep secret output away from shell history, CI logs and source control. The service reads four named files from `CREDENTIALS_DIRECTORY` when configured, otherwise it reads environment variables. Set `TLS_KEY` to a protected key file.

The [systemd example](aethra.service) expects project files in `/opt/aethra`, the runtime virtual environment in `/opt/aethra/.venv`, the nonsecret config in `/etc/aethra/config`, and encrypted systemd credentials bound to the corresponding names. Prepare the user, mount, paths and credential delivery on the target machine. Validate the unit on that host. Give the service no access to backup keys, JAR signing keys or the offline release seed.

## Owner setup and sessions

Leave `ADMIN_UID` unset for a new database. On upgrades, keep the existing administrator UID to retain that account's factors and licenses. Only the selected owner can sign in or use paired licenses. Historical rows remain in the database.

Sign in at `/account` with the configured credentials. The first successful login provisions the single owner. Enroll a passkey or authenticator, then sign in again with MFA to issue or revoke licenses. To change the password, update `OWNER_PASSWORD` and restart the service. This invalidates sessions and pending tickets while retaining enrolled factors.

Access cookies last five minutes. Refresh tokens rotate on use, and replay revokes the entire affected session. Sessions expire after one hour or 15 minutes idle. Signing out everywhere invalidates web sessions and leases, cancels pairing tickets and pauses existing device credentials. Resuming requires a new pairing code. A different device requires a reset, subject to the cooldown.

## Edge, monitoring and capacity

- Configure Cloudflare proxying, managed WAF rules, DDoS controls, per-visitor rate limits, strict origin certificate checks and TLS 1.3 at the edge. Restrict direct origin access with a tunnel or firewall. Preserve the public Host header. Bypass caching for the API, accounts and release manifest. Validate that native Java POSTs reach the API without browser challenges.
- The app ignores forwarded client addresses. IP limits apply to the connecting peer. A shared reverse proxy can exhaust the origin-wide 120 requests per minute or 20 password operations per five minutes. Deploy per-user edge limits and size the origin limits for the actual topology before going live. Do not blindly trust client IP headers. Account-specific limits also apply.
- Browser calls require a matching Origin, JSON content type and a custom header. Cross-origin access is disabled. Native routes ignore browser sessions and reject browser origins. Only allowlisted static assets are served. Keep the CSP strict and serve everything from one origin.
- Forward structured events from the service journal to an access-controlled append-only destination. Alert on `alert=true`, unusual failed logins, gaps in ordinal numbers and missing service heartbeats. Never log request bodies, passwords, codes, cookies or authorization data. Keep externally anchored audit heads. Run `python -m server.maintenance audit` with the database path and master key to verify the HMAC chain. Compare the ordinal and tag against an independent checkpoint. Local verification alone cannot detect complete truncation or database rollback.
- The SQLite service serializes writes, including password hashing, for single-use guarantees. Load-test with realistic traffic. Use a transactional shared datastore and distributed rate limiting before scaling to multiple hosts. Define retention for audit events, identifiers and backups, and publish an account privacy notice before collecting production data.

## Backups and rotation

The maintenance commands read their secrets directly from the environment. Supply only those needed for each job. Use a separately managed 32-byte base64url `BACKUP_KEY`. Never reuse a service key. Snapshot encryption uses AES-256-GCM and holds a consistent database image in memory, so plan for multiple copies of the database in RAM.

- With `DB_PATH` set, run `python -m server.maintenance backup /private/new.snapshot`. Ship the encrypted snapshot to immutable storage and maintain a restore schedule. Existing paths are never overwritten.
- Restore to a new path on an isolated encrypted volume with `DB_PATH=/private/recovered.sqlite python -m server.maintenance restore /private/new.snapshot`. Check SQLite integrity and the external audit checkpoint. Before serving restored data, reconcile newer revocations and reset all sessions, leases and outstanding tickets. Restoring stale data without reconciliation can restore revoked access.
- To rotate field encryption, stop the service, take a verified backup and supply `MASTER_KEY`, the current `FIELD_KEY` and a fresh `NEW_FIELD_KEY`. Run `python -m server.maintenance rotate-fields`. Install the new field key before restarting. Rotation cancels tickets and sessions. Retain the old key under controlled recovery access for snapshots that still need it.
- Publish new verification pins in the trusted launcher before rotating signing keys. The service signs with one active key. A cutover invalidates old server leases. Protect the long-lived HMAC master key separately. Changing it directly breaks existing indexes and audit verification. Master-key rotation needs a planned data migration and reissue of outstanding keys, which is not automated here.
- Enable the dependency workflow and Dependabot on the default branch. Review dependency findings and verify the browser and Java tests before deployment. This branch does not configure Cloudflare, provision infrastructure or activate remote monitoring.
