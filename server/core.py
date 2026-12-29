import json
import logging
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from fido2.server import Fido2Server, reject_cross_origin
from fido2.webauthn import PublicKeyCredentialRpEntity

from .postgres import Postgres
from .turso import Turso
from .security import Keys, audit_tag, decode, password_hash, random_id, verify_audit

ROOT = Path(__file__).resolve().parent
LOG = logging.getLogger("aethra.security")
ACCESS = "__Host-aethra"
REFRESH = "__Host-aethra-refresh"
ID = r"[A-Za-z0-9_-]{43}"
USERNAME = r"[A-Za-z0-9_.-]{1,64}"
PASSWORD = r"[^\x00-\x1f]{1,256}"


class Denied(Exception):
    def __init__(self, status=403, message="Request rejected"):
        self.status, self.message = status, message


def require(condition, status=403, message="Request rejected"):
    if not condition:
        raise Denied(status, message)


def field(data, name, pattern=ID):
    value = data.get(name)
    require(isinstance(value, str) and re.fullmatch(pattern, value), 400, "Invalid " + name)
    return value


@dataclass(frozen=True)
class Settings:
    database: Path | Postgres | Turso
    origin: str
    keys: Keys
    minimum: int
    username: str
    admin: str = ""
    max_sessions: int = 1
    cooldown: int = 86400
    releases: Path | None = None

    def __post_init__(self):
        if self.admin:
            decode(self.admin, 32)
        if not re.fullmatch(USERNAME, self.username):
            raise ValueError("Invalid owner username")
        url = urlsplit(self.origin)
        if (url.scheme != "https" or not url.hostname or url.username or url.password
                or self.origin != "https://" + url.netloc or self.minimum < 1
                or not 1 <= self.max_sessions <= 10 or self.cooldown < 1):
            raise ValueError("Invalid security settings")


class Service:
    def __init__(self, settings, owner_password, clock=time.time, storage=None):
        if not re.fullmatch(PASSWORD, owner_password) or not owner_password.strip():
            raise ValueError("Invalid owner password")
        self.storage = storage
        self.config, self.keys, self.clock = settings, settings.keys, clock
        # Keep an existing administrator's factors and licenses across upgrades.
        self.owner_uid = settings.admin or self.keys.digest("owner", "uid")
        self.password_hash = password_hash(owner_password)
        # Scope cookies and tickets to the same credentials across cold starts.
        self.token_scope = self.keys.digest("owner", json.dumps(
            [self.owner_uid, settings.username, owner_password]))
        self.fido = Fido2Server(
            PublicKeyCredentialRpEntity(id=urlsplit(settings.origin).hostname, name="Aethra"),
            verify_origin=lambda origin: origin == settings.origin,
            verify_top_origin=reject_cross_origin, timeout=120000,
        )
        self.postgres = isinstance(settings.database, Postgres)
        self.remote = isinstance(settings.database, (Postgres, Turso))
        if self.remote:
            # Provision separately. The runtime role has no DDL privileges.
            return
        with closing(self.connect()) as db:
            db.executescript((ROOT / "schema.sql").read_text())
            verify_audit(db, self.keys)

    def connect(self):
        if self.remote:
            return self.config.database.connect()
        db = sqlite3.connect(self.config.database, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    @contextmanager
    def transaction(self, cookies):
        # PostgreSQL uses SERIALIZABLE with bounded retries in dispatch.
        with closing(self.connect()) as db, db:
            if not self.remote:
                db.execute("BEGIN IMMEDIATE")
            ctx = Context(self, db, int(self.clock()), cookies)
            try:
                yield ctx
            except Denied:
                # A rejected proof must still burn its nonce. Reuse detection
                # must commit the revocation before returning a denial.
                db.commit()
                for level, event in ctx.events:
                    LOG.log(level, event)
                raise
        for level, event in ctx.events:
            LOG.log(level, event)


class Context:
    def __init__(self, service, db, now, cookies):
        self.service, self.db, self.now, self.cookies = service, db, now, cookies
        self.config, self.keys = service.config, service.keys
        self.events = []

    def one(self, sql, *args):
        return self.db.execute(sql, args).fetchone()

    def audit(self, event, subject="", target="", alert=False):
        self.audit_batch([(event, subject, target, alert)])

    def audit_batch(self, events):
        last = self.one("SELECT ordinal,tag FROM audit ORDER BY ordinal DESC LIMIT 1")
        ordinal, previous = (last[0]+1, last[1]) if last else (1, "")
        rows, logs = [], []
        for event, subject, target, alert in events:
            values = (ordinal, self.now, event, subject, target)
            tag = audit_tag(self.keys, previous, *values)
            rows.extend((*values, tag))
            logs.append((logging.WARNING if alert else logging.INFO, json.dumps({
                "event": event, "subject": subject, "target": target, "at": self.now,
                "ordinal": ordinal, "tag": tag, "alert": alert,
            })))
            ordinal += 1
            previous = tag
        self.db.execute("INSERT INTO audit VALUES " + ",".join(["(?,?,?,?,?,?)"] * len(logs)), rows)
        self.events.extend(logs)

    def limit(self, name, value, maximum, seconds):
        bucket = self.keys.digest("limit", name + "/" + value)
        row = self.one("""INSERT INTO limits(bucket,count,until) VALUES(?,1,?)
                          ON CONFLICT(bucket) DO UPDATE SET
                          count=CASE WHEN limits.until<=? THEN 1 ELSE limits.count+1 END,
                          until=CASE WHEN limits.until<=? THEN excluded.until ELSE limits.until END
                          RETURNING count""", bucket, self.now+seconds, self.now, self.now)
        if row[0] > maximum:
            if row[0] == maximum+1:
                self.audit("rate_limited", bucket, name, alert=True)
            raise Denied(429, "Too many attempts. Try again later.")

    def token_hash(self, raw):
        return self.keys.digest("token", self.service.token_scope + raw)

    def ticket(self, purpose, subject, payload, ttl=300):
        raw = random_id()
        digest = self.token_hash(raw)
        sealed = self.keys.seal(purpose + subject + digest, json.dumps(payload).encode())
        self.db.execute("INSERT INTO tickets VALUES(?,?,?,?,?)",
                        (digest, purpose, subject, sealed, self.now+ttl))
        return raw

    def consume(self, purpose, raw, subject=None):
        digest = self.token_hash(raw)
        row = self.one("DELETE FROM tickets WHERE digest=? AND purpose=? RETURNING *", digest, purpose)
        require(row and row["expires"] > self.now and (subject is None or subject == row["subject"]),
                403, "Invalid or expired code")
        key = purpose + row["subject"] + digest
        return row["subject"], json.loads(self.keys.open(key, row["payload"]))

    def cleanup(self):
        self.db.execute("DELETE FROM tickets WHERE expires<=?", (self.now,))
        self.db.execute("DELETE FROM sessions WHERE expires<=?", (self.now,))
        self.db.execute("DELETE FROM leases WHERE expires<=?", (self.now,))
        self.db.execute("DELETE FROM limits WHERE until<=?", (self.now,))

    def session(self, refresh=False):
        if refresh:
            row = self.one("""SELECT s.*,r.used FROM sessions s JOIN refresh r USING(sid)
                              WHERE r.digest=?""", self.token_hash(self.cookies.get(REFRESH, "")))
            if row and row["used"]:
                self.db.execute("DELETE FROM sessions WHERE sid=?", (row["sid"],))
                self.audit("refresh_reuse", row["uid"], alert=True)
                raise Denied(401, "Session revoked")
        else:
            row = self.one("SELECT * FROM sessions WHERE access=? AND access_until>?",
                           self.token_hash(self.cookies.get(ACCESS, "")), self.now)
        require(row and row["uid"] == self.service.owner_uid and row["expires"] > self.now
                and row["active_at"] + 900 > self.now, 401, "Sign in again")
        self.db.execute("UPDATE sessions SET active_at=? WHERE sid=?", (self.now, row["sid"]))
        return row

    def revoke_user(self, uid):
        self.db.execute("DELETE FROM sessions WHERE uid=?", (uid,))
        self.db.execute("DELETE FROM tickets WHERE subject=?", (uid,))
        self.db.execute("DELETE FROM leases WHERE lid IN (SELECT lid FROM licenses WHERE uid=?)", (uid,))
        self.db.execute("DELETE FROM tickets WHERE subject IN (SELECT lid FROM licenses WHERE uid=?)", (uid,))
