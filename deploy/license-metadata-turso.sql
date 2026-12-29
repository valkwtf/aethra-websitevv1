CREATE TABLE IF NOT EXISTS license_metadata (
    lid TEXT PRIMARY KEY REFERENCES licenses(lid),
    label TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    suspended INTEGER NOT NULL DEFAULT 0 CHECK (suspended IN (0,1))
) STRICT;

CREATE INDEX IF NOT EXISTS audit_license_target ON audit(target,event,ordinal);
