-- Run once as the schema owner in a dedicated database, never on a request.
BEGIN;
CREATE SCHEMA IF NOT EXISTS aethra;
REVOKE ALL ON SCHEMA aethra FROM PUBLIC;
SET LOCAL search_path TO aethra;
CREATE TABLE IF NOT EXISTS users (
    uid TEXT PRIMARY KEY, email_hash TEXT UNIQUE NOT NULL, email BYTEA NOT NULL,
    password TEXT NOT NULL, totp BYTEA, last_step BIGINT NOT NULL DEFAULT -1
);
CREATE TABLE IF NOT EXISTS passkeys (
    id BYTEA PRIMARY KEY, uid TEXT NOT NULL REFERENCES users, credential BYTEA NOT NULL,
    counter BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    sid TEXT PRIMARY KEY, uid TEXT NOT NULL REFERENCES users,
    access TEXT UNIQUE NOT NULL, access_until BIGINT NOT NULL,
    expires BIGINT NOT NULL, active_at BIGINT NOT NULL, mfa BIGINT NOT NULL, admin BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS refresh (
    digest TEXT PRIMARY KEY, sid TEXT NOT NULL REFERENCES sessions ON DELETE CASCADE,
    used BIGINT NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS tickets (
    digest TEXT PRIMARY KEY, purpose TEXT NOT NULL, subject TEXT NOT NULL,
    payload BYTEA NOT NULL, expires BIGINT NOT NULL
);
CREATE INDEX IF NOT EXISTS ticket_expiry ON tickets(expires);
CREATE TABLE IF NOT EXISTS licenses (
    lid TEXT PRIMARY KEY, key_hash TEXT UNIQUE NOT NULL, days BIGINT NOT NULL,
    uid TEXT REFERENCES users, expires BIGINT, revoked BIGINT NOT NULL DEFAULT 0,
    device TEXT, hwid TEXT, paused BIGINT NOT NULL DEFAULT 0, reset_after BIGINT NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS leases (
    lid TEXT NOT NULL REFERENCES licenses, run TEXT NOT NULL, expires BIGINT NOT NULL,
    build BIGINT NOT NULL, token_hash TEXT NOT NULL, PRIMARY KEY(lid,run)
);
CREATE TABLE IF NOT EXISTS license_metadata (
    lid TEXT PRIMARY KEY REFERENCES licenses(lid),
    label TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    suspended INTEGER NOT NULL DEFAULT 0 CHECK (suspended IN (0,1))
);
CREATE TABLE IF NOT EXISTS limits (
    bucket TEXT PRIMARY KEY, count BIGINT NOT NULL, until BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    ordinal BIGINT PRIMARY KEY, at BIGINT NOT NULL, event TEXT NOT NULL,
    subject TEXT NOT NULL, target TEXT NOT NULL, tag TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS session_expiry ON sessions(expires);
CREATE INDEX IF NOT EXISTS lease_expiry ON leases(expires);
CREATE INDEX IF NOT EXISTS limit_expiry ON limits(until);
CREATE INDEX IF NOT EXISTS session_owner ON sessions(uid);
CREATE INDEX IF NOT EXISTS refresh_session ON refresh(sid);
CREATE INDEX IF NOT EXISTS license_owner ON licenses(uid);
CREATE INDEX IF NOT EXISTS passkey_owner ON passkeys(uid);
CREATE INDEX IF NOT EXISTS ticket_subject ON tickets(subject);
CREATE INDEX IF NOT EXISTS audit_license_target ON audit(target,event,ordinal);

CREATE OR REPLACE FUNCTION aethra.reject_audit_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'append only';
END;
$$;
CREATE OR REPLACE TRIGGER immutable_audit BEFORE UPDATE OR DELETE OR TRUNCATE ON audit
FOR EACH STATEMENT EXECUTE FUNCTION aethra.reject_audit_change();

-- Create the non-owner login aethra_runtime in your provider first.
GRANT USAGE ON SCHEMA aethra TO aethra_runtime;
GRANT SELECT, INSERT, UPDATE, DELETE ON users, passkeys, sessions, refresh,
    tickets, licenses, license_metadata, leases, limits TO aethra_runtime;
GRANT SELECT, INSERT ON audit TO aethra_runtime;
COMMIT;
