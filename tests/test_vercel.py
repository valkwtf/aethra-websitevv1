import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from starlette.testclient import TestClient

from api import gateway
from deploy.build_static import build
from server.app import HEADERS, create_app
from server.core import Settings
from server.postgres import Postgres
from server.providers import R2
from server.security import Keys, random_id

ORIGIN = "https://aethra.example"
FORWARDED = {"x-forwarded-proto": "https", "x-vercel-forwarded-for": "192.0.2.1"}
WEB = {**FORWARDED, "Origin": ORIGIN, "X-Aethra": "1"}


class VercelTest(unittest.TestCase):
    def test_static_build(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            build(out, ORIGIN)
            self.assertEqual({p.name for p in out.iterdir()}, {
                "account.html", "account.js", "account.css", "site.js", "effects.css",
                "index.html", "inter.ttf", "inter.woff2", "OFL.txt", "mark.svg", "uk.svg",
                "peaks.webp", "watchtower.webp", "islands.webp", "aurora.webp",
                "og.png", "robots.txt", "sitemap.xml", "404.html", "404.css",
                "legal.html", "legal-ru.html", "legal.css",
            })
            html = (out/"index.html").read_text()
            self.assertIn('href="/account"', html)
            self.assertIn(f'<link rel="canonical" href="{ORIGIN}/">', html)
            self.assertIn(f'<meta property="og:image" content="{ORIGIN}/og.png?v=2">', html)
            self.assertIn(f'<meta name="twitter:image" content="{ORIGIN}/og.png?v=2">', html)
            self.assertIn('$9.99', html)
            self.assertIn('data-usd="9.99"', html)
            self.assertIn('Lifetime updates', html)
            self.assertNotIn("9.99", (out/"site.js").read_text())
            self.assertIn('id="faq-question-0"', html)
            self.assertIn('Aethra is a Fabric client', html)
            self.assertNotIn("__SITE_ORIGIN__", html)
            for name in ("legal.html", "legal-ru.html"):
                legal = (out/name).read_text()
                for section in ("privacy", "licenses", "security", "withdrawal",
                                "delivery", "refunds", "terms", "rules", "contact"):
                    self.assertIn(f'id="{section}"', legal)
                    self.assertIn(f'href="#{section}"', legal)
                self.assertNotIn("[name and address]", legal)
                self.assertIn("discord.gg/K3Z9QDzE2d", legal)
            self.assertIn("do not need to give a reason or provide a home address",
                          (out/"legal.html").read_text())
            self.assertIn("не нужны причина отказа и домашний адрес",
                          (out/"legal-ru.html").read_text())
            self.assertIn("inter.woff2", (out/"effects.css").read_text())
            self.assertIn("font-display:swap", (out/"effects.css").read_text())
            self.assertIn("inter.woff2", (out/"404.css").read_text())
            self.assertIn('name="robots" content="noindex', (out/"account.html").read_text())
            robots = (out/"robots.txt").read_text()
            self.assertIn("Disallow: /account", robots)
            self.assertIn(f"Sitemap: {ORIGIN}/sitemap.xml", robots)
            self.assertIn(f"<loc>{ORIGIN}/</loc>", (out/"sitemap.xml").read_text())
            config = json.loads(Path("vercel.json").read_text())
            headers = {h["key"]:h["value"] for h in config["headers"][0]["headers"]}
            self.assertEqual(headers["Content-Security-Policy"], HEADERS["Content-Security-Policy"])
            account_headers = {h["key"]:h["value"] for h in config["headers"][1]["headers"]}
            self.assertEqual(account_headers["X-Robots-Tag"], "noindex, nofollow")
            rewrites = {r["source"] for r in config["rewrites"]}
            self.assertFalse({"/manifest", "/client.jar"} & rewrites)
            redirects = {r["source"]:r["destination"] for r in config["redirects"]}
            self.assertEqual(redirects["/pricing"], "/#pricing")
            self.assertEqual(redirects["/features"], "/#features")
            self.assertIn("404", (out/"404.html").read_text())
            (out/"unwanted").touch()
            with self.assertRaises(RuntimeError):
                build(out)

    def test_forwarded_requests_and_rewrites(self):
        with tempfile.TemporaryDirectory() as folder:
            password = random_id()
            settings = Settings(Path(folder)/"db", ORIGIN, Keys(os.urandom(32), os.urandom(32)), 1, "owner")
            app = create_app(settings, password, vercel=True)
            with patch.object(gateway, "runtime", return_value=app), TestClient(
                    gateway.app, base_url="http://aethra.example") as client:
                body = {"username":"owner", "password":password}
                uri = "/api/gateway?route=/api/account/login"
                self.assertEqual(client.post(uri, json=body, headers=WEB).status_code, 200)
                for route in ("send-code", "password"):
                    removed = "/api/gateway?route=/api/account/" + route
                    self.assertEqual(client.post(removed, json={}, headers=WEB).status_code, 404)
                for bad in ({"x-forwarded-proto":"http"}, {"host":"bad.example"},
                            {"x-vercel-forwarded-for":"192.0.2.1, 192.0.2.2"}):
                    self.assertEqual(client.post(uri, json=body, headers={**WEB, **bad}).status_code, 400)
                self.assertEqual(client.post("/api/account/me", json={}, headers=WEB).status_code, 401)
                self.assertEqual(client.post("/api/account/me", json={}, headers=FORWARDED).status_code, 403)
                self.assertEqual(client.get("/api/gateway?route=/premium.zip", headers=WEB).status_code, 404)
                self.assertEqual(client.get("/server/schema.sql", headers=WEB).status_code, 404)

    def test_release_downloads_not_exposed_on_vercel(self):
        class Storage:
            def download(self, *args):
                raise AssertionError("release storage must not be used on Vercel")

        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(Path(folder)/"db", ORIGIN, Keys(os.urandom(32), os.urandom(32)), 1, "owner")
            app = create_app(settings, random_id(), vercel=True, storage=Storage())
            with patch.object(gateway, "runtime", return_value=app), TestClient(
                    gateway.app, base_url="http://aethra.example") as client:
                for path in ("/manifest", "/client.jar",
                             "/api/gateway?route=/manifest", "/api/gateway?route=/client.jar"):
                    response = client.get(path, headers=WEB, follow_redirects=False)
                    self.assertEqual(response.status_code, 404, path)

    def test_environment_fails_closed(self):
        self.addCleanup(gateway.runtime.cache_clear)
        gateway.runtime.cache_clear()
        with patch.dict(os.environ, {}, clear=True), TestClient(gateway.app, base_url=ORIGIN) as client:
            with self.assertLogs("aethra.security", level="ERROR"):
                self.assertEqual(client.post("/api/account/me", json={}, headers=WEB).status_code, 503)
        with patch.dict(os.environ, {
            "SITE_ORIGIN": ORIGIN, "DATABASE_URL":"postgresql://test@db.example/app",
            "MASTER_KEY":random_id(), "SIGNING_SEED":random_id(), "FIELD_KEY":random_id(),
            "OWNER_USERNAME":"owner",
        }, clear=True):
            with self.assertRaises(KeyError):
                gateway.runtime()
            os.environ["OWNER_PASSWORD"] = ""
            with self.assertRaises(ValueError):
                gateway.runtime()
            os.environ["OWNER_PASSWORD"] = random_id()
            service = gateway.runtime().state.service
            self.assertTrue(service.postgres)
            self.assertIsNone(service.storage)
            self.assertFalse(service.config.database.local_test)
        with self.assertRaises(ValueError):
            Postgres("sqlite:///tmp/db")

    @unittest.skipUnless(importlib.util.find_spec("botocore"), "requires botocore")
    def test_r2_private_redirect(self):
        storage = R2("a"*32, "client-releases", random_id(), random_id())
        response = storage.download("premium.zip", 20)
        url = urlsplit(response.headers["location"])
        self.assertEqual(response.status_code, 303)
        self.assertEqual(url.hostname, "a"*32+".r2.cloudflarestorage.com")
        self.assertEqual(url.path, "/client-releases/premium.zip")
        self.assertIn("X-Amz-Signature", parse_qs(url.query))
        self.assertEqual(parse_qs(url.query)["X-Amz-Expires"], ["20"])
        self.assertIn("no-store", response.headers["cache-control"])
        with self.assertRaises(ValueError):
            storage.download("unrelated-object")
