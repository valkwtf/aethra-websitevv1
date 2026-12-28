"""Re-run the security suite against a disposable PostgreSQL cluster."""
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from starlette.testclient import TestClient

from server.app import create_app
from server.core import Settings
from server.postgres import Postgres
from server.security import verify_audit
from tests import test_service


@unittest.skipUnless(os.environ.get("AETHRA_TEST_PORT"), "run sh tests/postgres.sh")
class HostedTest(test_service.ServiceTest):
    def start(self):
        import psycopg
        port = int(os.environ["AETHRA_TEST_PORT"])
        if not hasattr(self, "database"):
            self.database = Postgres(f"postgresql://aethra_runtime@127.0.0.1:{port}/aethra_ci", local_test=True)
            with psycopg.connect(host="127.0.0.1", port=port, dbname="aethra_ci",
                                 user="aethra_ci_owner", autocommit=True) as db:
                db.execute("DROP SCHEMA IF EXISTS aethra CASCADE")
                for _ in range(2):
                    db.execute(Path("deploy/postgres.sql").read_text())
        self.settings = Settings(self.database, test_service.ORIGIN, self.keys, 7,
                                 test_service.USERNAME, self.admin, releases=self.root)
        app = create_app(self.settings, self.password, clock=lambda: self.now)
        self.server = app.state.service
        self.client = TestClient(app, base_url=test_service.ORIGIN)
        self.addCleanup(self.client.close)

    def test_cross_origin_headers_limits_and_audit(self):
        import psycopg
        self.sign_in()
        with self.database.connect() as db:
            self.assertGreater(verify_audit(db, self.keys)[0], 0)
        with self.assertRaises(psycopg.errors.InsufficientPrivilege), self.database.connect() as db:
            db.execute("DELETE FROM audit")

    def test_backup_restore_and_field_rotation(self):
        self.skipTest("SQLite-specific maintenance")

    def test_concurrent_refresh_revokes_family(self):
        self.sign_in()
        cookie = test_service.REFRESH+"="+self.client.cookies[test_service.REFRESH]

        def refresh(_):
            with TestClient(create_app(self.settings, self.password, clock=lambda: self.now),
                            base_url=test_service.ORIGIN) as client:
                return client.post("/api/account/refresh", json={},
                                   headers={**test_service.WEB, "cookie":cookie})

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(refresh, range(2)))
        self.assertEqual(sorted(r.status_code for r in responses), [200,401])
        with self.database.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 0)
            verify_audit(db, self.keys)
