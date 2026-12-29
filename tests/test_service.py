import base64
import hashlib
import logging
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.twofactor.totp import TOTP
from starlette.testclient import TestClient

from server.app import create_app
from server.core import ACCESS, REFRESH, Settings
from server.security import Keys, encode, random_id, verify_audit

ORIGIN = "https://aethra.example"
WEB = {"Origin": ORIGIN, "X-Aethra": "1"}
USERNAME = "test-owner"
PASSWORD = "a temporary test password"


class ServiceTest(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.WARNING)
        self.addCleanup(logging.disable, logging.NOTSET)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "premium.zip").write_bytes(b"test resource")
        self.master = os.urandom(32)
        self.keys = Keys(self.master, os.urandom(32))
        self.now = 1800000000
        self.admin = ""
        self.password = PASSWORD
        self.start()
        self.private = Ed25519PrivateKey.generate()
        self.hardware, self.run_id = random_id(), random_id()

    def start(self):
        self.settings = Settings(self.root/"db", ORIGIN, self.keys, 7, USERNAME, self.admin, releases=self.root)
        app = create_app(self.settings, self.password, clock=lambda: self.now)
        self.server = app.state.service
        self.client = TestClient(app, base_url=ORIGIN)
        self.addCleanup(self.client.close)

    def web(self, name, expected_status=200, **args):
        r = self.client.post("/api/account/"+name, headers=WEB, json=args)
        self.assertEqual(expected_status, r.status_code, r.text)
        return r.json()

    def api(self, name, status=200, **args):
        r = self.client.post("/api/client/"+name, json=args)
        self.assertEqual(status, r.status_code, r.text)
        return r.text

    def sign_in(self):
        self.login()
        self.uid = self.web("me")["uid"]

    def login(self):
        return self.web("login", username=USERNAME, password=self.password)

    def enroll(self):
        result = self.web("enroll", kind="totp", password=PASSWORD)
        secret = base64.b32decode(result["secret"]+"====")
        self.otp = TOTP(secret, 6, hashes.SHA1(), 30)
        self.web("confirm", kind="totp", ticket=result["ticket"], code=self.otp.generate(self.now).decode())
        self.now += 30

    def setup_license(self):
        self.sign_in()
        self.enroll()
        self.web("mfa", ticket=self.login()["ticket"], code=self.otp.generate(self.now).decode())
        issued = self.web("issue", days=30)
        self.lid = self.web("redeem", key=issued["key"])["lid"]
        self.web("redeem", 403, key=issued["key"])
        self.pair = self.web("pair", lid=self.lid)["code"].split(".")[1]

    def lease_args(self, pair="", build=7):
        nonce = self.api("challenge", lid=self.lid)
        public = encode(self.private.public_key().public_bytes_raw())
        digest = encode(hashlib.sha256(pair.encode()).digest())
        body = f"proof1.{self.lid}.{public}.{self.hardware}.{self.run_id}.{build}.{nonce}.{digest}"
        return dict(nonce=nonce, lid=self.lid, public=public, hardware=self.hardware,
                    run=self.run_id, build=build, pair=pair, signature=encode(self.private.sign(body.encode())))

    def premium_args(self, token):
        nonce = self.api("challenge", lid=self.lid)
        sig = self.private.sign(f"premium1.{token}.{nonce}".encode())
        return dict(lid=self.lid, token=token, nonce=nonce, signature=encode(sig))

    def activation_args(self, key, private):
        lid, nonce = self.api("activation-challenge", key=key).split(".")
        public = encode(private.public_key().public_bytes_raw())
        body = f"activate1.{lid}.{public}.{self.hardware}.7.{nonce}"
        return dict(lid=lid, nonce=nonce, public=public, hardware=self.hardware, build=7,
                    signature=encode(private.sign(body.encode())))

    def test_license_lifecycle_and_history(self):
        self.sign_in()
        self.web("bulk-issue", 403, count=2, days=10)
        self.web("license-details", 403, lid=random_id())
        self.enroll()
        self.web("mfa", ticket=self.login()["ticket"], code=self.otp.generate(self.now).decode())
        self.web("bulk-issue", 400, count=51, days=10)
        self.web("bulk-issue", 400, count=2, days=36501)
        first, second = self.web("bulk-issue", count=2, days=10)["licenses"]
        self.lid = first["lid"]
        with self.server.transaction({}) as c:
            stored = c.one("SELECT key_hash,days FROM licenses WHERE lid=?", self.lid)
            self.assertEqual(stored["key_hash"], self.keys.digest("license", first["key"]))
            self.assertEqual(stored["days"], 10)
        rows = self.web("inventory")["licenses"]
        self.assertEqual([r["lid"] for r in rows], [second["lid"], self.lid])
        self.assertEqual(rows[0]["issued_at"], self.now)
        self.web("update-license", lid=self.lid, label="Order %_123", notes="Discord handle\nExtra info")
        self.assertEqual(self.web("inventory", search="%_123")["counts"]["all"], 1)
        self.assertEqual(self.web("inventory", search="Discord handle")["counts"]["all"], 1)
        self.assertEqual(self.web("inventory", search="%")["counts"]["all"], 1)
        self.assertIsNone(self.web("extend-license", lid=self.lid, days=1)["expires"])
        pending = self.activation_args(first["key"], self.private)
        self.web("suspend-license", lid=self.lid, suspended=True)
        self.api("activate", 403, **pending)
        self.api("activation-challenge", 403, key=first["key"])
        self.assertEqual(self.web("inventory", status="suspended")["counts"]["suspended"], 1)
        self.web("suspend-license", lid=self.lid, suspended=False)
        self.assertEqual(self.api("activate", **self.activation_args(first["key"], self.private)), self.lid)
        self.web("redeem", 403, key=first["key"])
        self.api("activate", 409, **self.activation_args(first["key"], Ed25519PrivateKey.generate()))
        self.web("revoke", lid=second["lid"])
        self.api("activation-challenge", 403, key=second["key"])
        self.start()
        self.assertEqual(self.api("activate", **self.activation_args(first["key"], self.private)), self.lid)
        token = self.api("lease", **self.lease_args())
        self.now += 30
        self.web("mfa", ticket=self.login()["ticket"], code=self.otp.generate(self.now).decode())
        upcoming = self.web("inventory", status="upcoming")["licenses"]
        self.assertEqual([(r["lid"], r["expires"]) for r in upcoming], [(self.lid, self.now-30+11*86400)])
        old_premium = self.premium_args(token)
        self.web("suspend-license", lid=self.lid, suspended=True)
        self.api("challenge", 403, lid=self.lid)
        self.web("suspend-license", lid=self.lid, suspended=False)
        self.api("premium", 403, **old_premium)
        self.api("premium", 403, **self.premium_args(token))
        self.api("lease", **self.lease_args())
        self.assertEqual(self.web("extend-license", lid=self.lid, days=30)["expires"], self.now-30+41*86400)
        self.assertEqual(self.web("inventory", status="upcoming")["licenses"], [])
        result = self.web("license-details", lid=self.lid)
        self.assertEqual((result["label"], result["notes"]), ("Order %_123", "Discord handle\nExtra info"))
        self.assertEqual([e["event"] for e in result["events"]], [
            "license_extended", "license_resumed", "license_suspended", "device_paired", "license_redeemed",
            "license_resumed", "license_suspended", "license_extended", "license_updated", "license_issued",
        ])
        with self.server.transaction({}) as c:
            verify_audit(c.db, self.keys)

    def test_public_assets_and_seo(self):
        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertIn(f'<link rel="canonical" href="{ORIGIN}/">', home.text)
        self.assertIn('href="/account"', home.text)
        self.assertIn('id="faq-question-0"', home.text)
        robots = self.client.get("/robots.txt")
        self.assertEqual(robots.headers["content-type"], "text/plain; charset=utf-8")
        self.assertIn(f"Sitemap: {ORIGIN}/sitemap.xml", robots.text)
        sitemap = self.client.get("/sitemap.xml")
        self.assertEqual(sitemap.headers["content-type"], "application/xml")
        self.assertIn(f"<loc>{ORIGIN}/</loc>", sitemap.text)
        self.assertIn('name="robots" content="noindex', self.client.get("/account").text)
        font = self.client.get("/inter.woff2")
        self.assertEqual(font.status_code, 200)
        self.assertEqual(font.headers["content-type"], "font/woff2")
        self.assertEqual(self.client.get("/og.png").headers["content-type"], "image/png")

    def test_batch_page_order_and_history_cursor(self):
        self.sign_in()
        self.enroll()
        self.web("mfa", ticket=self.login()["ticket"], code=self.otp.generate(self.now).decode())
        self.web("bulk-issue", 400, count=1, days=0)
        batch = self.web("bulk-issue", count=50, days=0)["licenses"]
        self.assertEqual(len({item["key"] for item in batch}), 50)
        self.assertEqual(self.web("inventory")["pages"], 10)
        self.assertEqual(self.web("inventory")["counts"]["all"], 50)
        self.assertEqual(self.web("inventory", after=batch[0]["lid"])["licenses"], [])
        self.assertEqual(self.web("inventory", focus=batch[-1]["lid"])["licenses"][0]["lid"], batch[-1]["lid"])
        lid = batch[0]["lid"]
        for number in range(21):
            self.web("update-license", lid=lid, label="Customer "+str(number), notes="")
        details = self.web("license-details", lid=lid)
        self.assertEqual(len(details["events"]), 20)
        self.assertIsNotNone(details["next"])
        older = self.web("license-details", lid=lid, before=details["next"])
        self.assertEqual(len(older["events"]), 2)
        self.assertIsNone(older["next"])
        self.assertGreater(details["events"][-1]["ordinal"], older["events"][0]["ordinal"])
        with self.server.transaction({}) as c:
            verify_audit(c.db, self.keys)

    def test_device_lease_and_online_content(self):
        self.setup_license()
        self.api("lease", 403, **self.lease_args())
        self.api("lease", 426, **self.lease_args(self.pair, 6))
        bad = self.lease_args(self.pair)
        signature = bad["signature"]
        bad["signature"] = encode(os.urandom(64))
        self.api("lease", 403, **bad)
        bad["signature"] = signature
        self.api("lease", 403, **bad)
        args = self.lease_args(self.pair)
        token = self.api("lease", **args)
        self.api("lease", 409, **self.lease_args(self.pair))
        payload = self.keys.verify(token).split(".")
        self.assertEqual(int(payload[6])-int(payload[5]), 300)
        self.api("lease", 403, **args)
        request = self.premium_args(token)
        self.assertEqual(self.api("premium", **request), "test resource")
        self.api("premium", 403, **request)
        self.api("premium", 403, **self.premium_args("wrong."+token))
        self.hardware, old = random_id(), self.hardware
        self.api("lease", 403, **self.lease_args())
        self.hardware = old
        self.run_id, old_run = random_id(), self.run_id
        self.api("lease", 409, **self.lease_args())
        self.run_id = old_run
        self.now += 240
        renewed = self.api("lease", **self.lease_args())
        self.api("premium", 403, **self.premium_args(token))
        self.now += 300
        self.api("premium", 403, **self.premium_args(renewed))
        self.web("refresh")
        token = self.api("lease", **self.lease_args())
        grant = self.premium_args(token)
        self.web("revoke", lid=self.lid)
        self.api("premium", 403, **grant)
        self.api("challenge", 403, lid=self.lid)

    def test_atomic_nonce_reset_and_expiry(self):
        self.setup_license()
        args = self.lease_args(self.pair)
        with ThreadPoolExecutor(max_workers=2) as pool:
            codes = list(pool.map(lambda _: self.client.post("/api/client/lease", json=args).status_code, range(2)))
        self.assertEqual(sorted(codes), [200,403])
        pending = self.lease_args()
        self.web("reset", lid=self.lid)
        self.api("lease", 403, **pending)
        self.api("lease", 403, **self.lease_args(self.pair))
        pair = self.web("pair", lid=self.lid)["code"].split(".")[1]
        self.private = Ed25519PrivateKey.generate()
        self.api("lease", **self.lease_args(pair))
        self.web("reset", 409, lid=self.lid)
        self.now += 30*86400-10
        token = self.api("lease", **self.lease_args())
        self.assertEqual(int(self.keys.verify(token).split(".")[6]), self.now+10)
        self.now += 10
        self.api("challenge", 403, lid=self.lid)

    def test_sessions_and_refresh_reuse(self):
        self.sign_in()
        self.web("issue", 403, days=30)
        old = self.client.cookies[REFRESH]
        self.now += 300
        self.web("me", 401)
        self.web("refresh")
        self.assertNotEqual(old, self.client.cookies[REFRESH])
        new = self.client.cookies[ACCESS]
        replay = self.client.post("/api/account/refresh", json={}, headers={**WEB, "cookie": REFRESH+"="+old})
        self.assertEqual(replay.status_code, 401)
        self.assertEqual(self.client.cookies[ACCESS], new)
        self.web("me", 401)
        self.web("refresh", 401)
        self.login()
        self.web("logout", everywhere=True)
        self.web("me", 401)

    def test_admin_requires_mfa_and_times_out(self):
        self.sign_in()
        self.assertFalse(self.web("me")["admin"])
        self.web("issue", 403, days=0)
        self.enroll()
        self.admin = self.uid
        self.start()
        token = self.login()["ticket"]
        code = self.otp.generate(self.now).decode()
        self.web("mfa", ticket=token, code=code)
        self.web("mfa", 403, ticket=token, code=code)
        self.web("mfa", 403, ticket=self.login()["ticket"], code=code)
        self.web("issue", days=0)
        self.now += 900
        self.web("refresh", 401)

    def test_owner_inventory_and_device_reset(self):
        self.sign_in()
        self.web("inventory", 403)
        self.web("reset-device", 403, lid=random_id())
        self.enroll()
        self.web("mfa", ticket=self.login()["ticket"], code=self.otp.generate(self.now).decode())
        unused = self.web("issue", days=0)
        claimed = self.web("issue", days=30)
        self.lid = self.web("redeem", key=claimed["key"])["lid"]
        self.pair = self.web("pair", lid=self.lid)["code"].split(".")[1]
        token = self.api("lease", **self.lease_args(self.pair))
        foreign = random_id()
        with self.server.transaction({}) as c:
            c.db.execute("INSERT INTO users(uid,email_hash,email,password) VALUES(?,?,?,?)",
                         (foreign, random_id(), b"", "!"))
            c.db.execute("INSERT INTO licenses(lid,key_hash,days,uid,device) VALUES(?,?,0,?,?)",
                         (random_id(), random_id(), foreign, random_id()))
        records = self.web("inventory")["licenses"]
        self.assertEqual(len(records), 3)
        self.assertNotIn("key", str(records))
        self.assertTrue(next(r for r in records if r["lid"] == self.lid)["paired"])
        self.assertIsNone(next(r for r in records if r["lid"] == unused["lid"])["uid"])
        foreign_lid = next(r["lid"] for r in records if r["uid"] == foreign)
        self.web("reset-device", 409, lid=foreign_lid)
        self.web("reset-device", 404, lid=random_id())
        self.web("reset-device", 409, lid=unused["lid"])
        self.web("reset-device", lid=self.lid)
        self.api("premium", 403, **self.premium_args(token))
        self.assertFalse(next(r for r in self.web("inventory")["licenses"] if r["lid"] == self.lid)["paired"])
        self.web("reset-device", 409, lid=self.lid)
        self.web("revoke", lid=unused["lid"])
        self.assertTrue(next(r for r in self.web("inventory")["licenses"] if r["lid"] == unused["lid"])["revoked"])

    def test_persisted_key_can_be_redeemed_after_restart(self):
        self.sign_in()
        self.enroll()
        self.web("mfa", ticket=self.login()["ticket"], code=self.otp.generate(self.now).decode())
        issued = self.web("issue", days=90)
        cookies = self.client.cookies
        self.start()
        self.client.cookies.update(cookies)
        with self.server.transaction({}) as c:
            row = c.one("SELECT key_hash,days,uid FROM licenses WHERE lid=?", issued["lid"])
            self.assertEqual(row["key_hash"], self.keys.digest("license", issued["key"]))
            self.assertEqual(row["days"], 90)
            self.assertIsNone(row["uid"])
        self.assertEqual(self.web("inventory", status="unused")["licenses"][0]["lid"], issued["lid"])
        self.assertEqual(self.web("redeem", key=issued["key"])["lid"], issued["lid"])
        self.web("redeem", 403, key=issued["key"])
        self.assertEqual(self.web("inventory", status="redeemed")["licenses"][0]["expires"],
                         self.now + 90*86400)

    def test_inventory_pagination(self):
        self.sign_in()
        self.enroll()
        self.web("mfa", ticket=self.login()["ticket"], code=self.otp.generate(self.now).decode())
        self.assertEqual(self.web("inventory")["licenses"], [])
        ids = [f"test_{i:038d}" for i in range(11)]
        with self.server.transaction({}) as c:
            for lid in ids:
                c.db.execute("INSERT INTO licenses(lid,key_hash,days,uid) VALUES(?,?,0,?)",
                             (lid, random_id(), self.uid))
        first = self.web("inventory")
        self.assertEqual(first["pages"], 3)
        self.assertEqual(first["counts"], {"all": 11, "redeemed": 11})
        self.assertEqual(len(self.web("me")["licenses"]), 5)
        self.assertNotIn("licenses", self.web("me", profileOnly=True))
        second = self.web("inventory", page=2)
        last = self.web("inventory", page=3)
        self.assertEqual([len(r["licenses"]) for r in (first, second, last)], [5, 5, 1])
        self.assertEqual([r["lid"] for r in first["licenses"]+second["licenses"]+last["licenses"]], ids)
        self.assertEqual(self.web("inventory", after=first["next"])["licenses"], second["licenses"])
        self.assertIsNone(last["next"])
        self.assertEqual(self.web("inventory", focus=ids[-1]), last)
        self.assertEqual(self.web("inventory", page=1), first)
        self.assertEqual(self.web("inventory", prefix=ids[6])["licenses"][0]["lid"], ids[6])
        self.web("revoke", lid=ids[-1])
        filtered = self.web("inventory", status="redeemed", page=3)
        self.assertEqual(filtered["page"], 2)
        self.assertEqual(filtered["counts"]["revoked"], 1)
        self.assertIsNone(filtered["next"])
        for page in (True, -1, 0, "2"):
            self.web("inventory", 400, page=page)
        self.web("inventory", 400, status="invalid")
        self.web("inventory", 400, prefix="%")

    def test_password_rotation_revokes_sessions_and_keeps_mfa(self):
        self.sign_in()
        self.enroll()
        self.web("mfa", ticket=self.login()["ticket"], code=self.otp.generate(self.now).decode())
        pending = self.login()["ticket"]
        cookies = self.client.cookies
        self.password = PASSWORD + "!"
        self.start()
        self.client.cookies.update(cookies)
        self.web("me", 401)
        self.web("refresh", 401)
        self.web("login", 403, username=USERNAME, password=PASSWORD)
        self.now += 30
        self.web("mfa", 403, ticket=pending, code=self.otp.generate(self.now).decode())
        self.assertTrue(self.login()["totp"])

    def test_only_owner_can_sign_in(self):
        for purpose in ("register", "recover"):
            self.web("send-code", 404, email="person@example.org", purpose=purpose)
            self.web("password", 404, purpose=purpose, code=random_id(), password=PASSWORD)
        self.web("login", 400, email="person@example.org", password=PASSWORD)
        self.web("login", 403, username="other", password=PASSWORD)
        self.web("login", 403, username=USERNAME, password="wrong")
        with self.server.transaction({}) as c:
            self.assertEqual(c.one("SELECT count(*) FROM users")[0], 0)

        def first_login(_):
            return self.client.post("/api/account/login", headers=WEB,
                                    json={"username": USERNAME, "password": PASSWORD}).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(first_login, range(2))), [200, 200])
        self.assertEqual(self.web("me")["username"], USERNAME)
        with self.server.transaction({}) as c:
            self.assertEqual(c.one("SELECT count(*) FROM users")[0], 1)

    def test_existing_non_owner_loses_access(self):
        self.sign_in()
        old_uid = self.uid
        cookies = self.client.cookies
        lid = random_id()
        self.admin = random_id()
        with self.server.transaction({}) as c:
            c.db.execute("INSERT INTO users(uid,email_hash,email,password) VALUES(?,?,?,?)",
                         (self.admin, random_id(), b"", "!"))
            c.db.execute("INSERT INTO licenses(lid,key_hash,days,uid) VALUES(?,?,0,?)",
                         (lid, random_id(), old_uid))
        self.start()
        self.client.cookies.update(cookies)
        self.web("me", 401)
        self.web("refresh", 401)
        self.api("challenge", 403, lid=lid)
        self.sign_in()
        self.assertEqual(self.uid, self.admin)
        self.assertEqual(self.web("me")["licenses"], [])

    def test_login_limit(self):
        for _ in range(10):
            self.web("login", 403, username=USERNAME, password="wrong")
        self.web("login", 429, username=USERNAME, password=PASSWORD)

    def test_cross_origin_headers_limits_and_audit(self):
        self.sign_in()
        for path in ("/server/schema.sql", "/.git/config", "/premium.zip"):
            self.assertEqual(self.client.get(path).status_code, 404)
        for headers in ({}, {"origin": ORIGIN}, {**WEB,"origin":"https://other.example"}):
            self.assertEqual(self.client.post("/api/account/me", headers=headers, json={}).status_code, 403)
        resp = self.client.get("/")
        self.assertIn("script-src 'self'", resp.headers["content-security-policy"])
        self.assertIn("Strict-Transport-Security", resp.headers)
        self.assertNotIn("Access-Control-Allow-Origin", resp.headers)
        with closing(self.server.connect()) as db:
            self.assertGreater(verify_audit(db, self.keys)[0], 0)
            self.assertIn("m=65536,t=3", self.server.password_hash)
            self.assertNotIn(USERNAME.encode(), db.execute("SELECT email FROM users").fetchone()[0])
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM audit")
            db.execute("DROP TRIGGER immutable_audit_update")
            db.execute("UPDATE audit SET event='changed'")
            with self.assertRaises(ValueError):
                verify_audit(db, self.keys)

    def test_passkey_enrollment_assertion_and_wrong_origin(self):
        from cryptography.hazmat.primitives.asymmetric import ec
        from fido2.cose import ES256
        from fido2.webauthn import (
            AttestationObject, AttestedCredentialData, AuthenticatorData, CollectedClientData,
        )
        self.sign_in()
        enroll = self.web("enroll", kind="passkey", password=PASSWORD)
        private = ec.generate_private_key(ec.SECP256R1())
        key_id = os.urandom(32)
        key = AttestedCredentialData.create(bytes(16), key_id, ES256.from_cryptography_key(private.public_key()))
        rp = hashlib.sha256(b"aethra.example").digest()
        data = AuthenticatorData.create(rp, 0x45, 0, key)
        attestation = AttestationObject.create("none", data, {})
        client = CollectedClientData.create("webauthn.create", enroll["options"]["challenge"], ORIGIN)
        cred = {"id": encode(key_id), "rawId": encode(key_id), "type":"public-key", "clientExtensionResults":{}}
        cred["response"] = {"clientDataJSON":encode(client), "attestationObject":encode(attestation)}
        self.web("confirm", kind="passkey", ticket=enroll["ticket"], credential=cred)
        self.web("me", 401)
        for origin, flags, status in [("https://other.example", 5, 403), (ORIGIN, 1, 403), (ORIGIN, 5, 200)]:
            challenge = self.login()
            client = CollectedClientData.create("webauthn.get", challenge["options"]["challenge"], origin)
            data = AuthenticatorData.create(rp, flags, 1)
            signature = private.sign(data + client.hash, ec.ECDSA(hashes.SHA256()))
            cred["response"] = {"clientDataJSON":encode(client), "authenticatorData":encode(data),
                                "signature":encode(signature), "userHandle": self.uid}
            self.web("mfa", status, ticket=challenge["ticket"], credential=cred)
        self.assertEqual(self.web("me")["passkeys"], 1)

    def test_backup_restore_and_field_rotation(self):
        from cryptography.exceptions import InvalidTag
        from server.maintenance import backup, restore, rotate
        self.sign_in()
        self.enroll()
        snap, restored = self.root / "backup", self.root / "restored.db"
        key = os.urandom(32)
        with closing(self.server.connect()) as db:
            backup(db, snap, key)
        self.assertNotIn(b"SQLite format", snap.read_bytes())
        with self.assertRaises(InvalidTag):
            restore(snap, restored, os.urandom(32))
        restore(snap, restored, key)
        with closing(sqlite3.connect(restored)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            verify_audit(db, self.keys)
            uid, email, totp = db.execute("SELECT uid,email,totp FROM users").fetchone()
            new = Keys(self.master, field_key=os.urandom(32))
            rotate(db, self.keys, new)
            after = db.execute("SELECT email,totp FROM users").fetchone()
            self.assertEqual(new.open("email:"+uid, after[0]), USERNAME.encode())
            self.assertEqual(new.open("totp:"+uid, after[1]), self.keys.open("totp:"+uid, totp))
            with self.assertRaises(InvalidTag):
                self.keys.open("email:"+uid, after[0])

    def test_premium_redirect_requires_fresh_proof(self):
        from unittest.mock import Mock
        from starlette.responses import RedirectResponse
        self.setup_license()
        storage = Mock()
        self.server.storage = storage
        storage.download.return_value = RedirectResponse("https://storage.example/file", status_code=303)
        token = self.api("lease", **self.lease_args(self.pair))
        bad = self.premium_args(token)
        bad["signature"] = encode(os.urandom(64))
        self.api("premium", 403, **bad)
        storage.download.assert_not_called()
        args = self.premium_args(token)
        response = self.client.post("/api/client/premium", json=args, follow_redirects=False)
        self.assertEqual(response.status_code, 303)
        self.assertIn("no-store", response.headers["cache-control"])
        storage.download.assert_called_once_with("premium.zip", 30)
        self.api("premium", 403, **args)
        storage.download.assert_called_once()
