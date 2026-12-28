"""Offline and scheduled tasks. No online signing key needed."""
import argparse
import os
import secrets
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .security import Keys, decode, verify_audit

FORMAT = b"aethra-snapshot-v1\0"


def backup(db, destination, key):
    # A consistent online SQLite backup, including committed WAL data.
    with closing(sqlite3.connect(":memory:")) as copy:
        db.backup(copy)
        nonce = secrets.token_bytes(12)
        blob = AESGCM(key).encrypt(nonce, copy.serialize(), FORMAT)
    with destination.open("xb") as out:
        out.write(FORMAT + nonce + blob)
        out.flush()
        os.fsync(out.fileno())


def restore(source, destination, key):
    data = source.read_bytes()
    if not data.startswith(FORMAT):
        raise ValueError("Not an Aethra backup")
    offset = len(FORMAT)
    raw = AESGCM(key).decrypt(data[offset:offset+12], data[offset+12:], FORMAT)
    with destination.open("xb") as out:
        out.write(raw)
        out.flush()
        os.fsync(out.fileno())


def rotate(db, keys, new_keys):
    with db:
        db.execute("BEGIN IMMEDIATE")
        verify_audit(db, keys)
        for uid, email, totp in db.execute("SELECT uid,email,totp FROM users").fetchall():
            def reseal(label, value):
                return new_keys.seal(label+uid, keys.open(label+uid, value))
            db.execute("UPDATE users SET email=?,totp=? WHERE uid=?",
                       (reseal("email:", email), reseal("totp:", totp) if totp else None, uid))
        # Outstanding one-time codes carry ciphertext under the old key.
        db.execute("DELETE FROM tickets")
        db.execute("DELETE FROM sessions")
        db.execute("DELETE FROM leases")


@contextmanager
def maintenance_db(path, remote):
    if remote:
        from .turso import database
        with closing(database(os.environ).connect()) as db, db:
            yield db
    else:
        with closing(sqlite3.connect(path.as_uri()+"?mode=rw", uri=True)) as db:
            yield db


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("task", choices=("backup", "restore", "rotate-fields", "audit"))
    parser.add_argument("snapshot", nargs="?", type=Path)
    args = parser.parse_args()
    remote = any(os.environ.get(k) for k in ("DATABASE_URL", "TURSO_DATABASE_URL", "TURSO_AUTH_TOKEN"))
    if remote and args.task != "audit":
        parser.error("Use your provider's remote backup and maintenance procedures")
    path = None if remote else Path(os.environ["DB_PATH"]).resolve()
    if args.task in ("backup", "restore") and not args.snapshot:
        parser.error("Provide a snapshot path")
    if args.task == "restore":
        restore(args.snapshot, path, decode(os.environ["BACKUP_KEY"], 32))
        return
    with maintenance_db(path, remote) as db:
        if args.task == "backup":
            backup(db, args.snapshot, decode(os.environ["BACKUP_KEY"], 32))
            return
        master = decode(os.environ["MASTER_KEY"], 32)
        keys = Keys(master)
        if args.task == "audit":
            print(*verify_audit(db, keys))
        elif args.task == "rotate-fields":
            old, new = (decode(os.environ[name], 32) for name in ("FIELD_KEY", "NEW_FIELD_KEY"))
            if old == new:
                raise ValueError("Choose a fresh field key")
            rotate(db, Keys(master, field_key=old), Keys(master, field_key=new))


if __name__ == "__main__":
    main()
