import json
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import Mock

from server.turso import Connection, database, bind, unpack

URL = "libsql://test.aws-us-west-2.turso.io"


class TursoTest(unittest.TestCase):
    def test_license_metadata_upgrade_preserves_inventory(self):
        with sqlite3.connect(":memory:") as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript(Path("server/schema.sql").read_text())
            db.execute("DROP TABLE license_metadata")
            db.execute("DROP INDEX audit_license_target")
            db.execute("INSERT INTO licenses(lid,key_hash,days) VALUES('existing','hash',30)")
            db.execute("INSERT INTO audit VALUES(1,123,'license_issued','owner','existing','tag')")
            migration = Path("deploy/license-metadata-turso.sql").read_text()
            for _ in range(2):
                for statement in migration.split(";"):
                    db.execute(statement)
            self.assertEqual(db.execute("""SELECT key_hash,days,at FROM licenses
                                          JOIN audit ON target=lid""").fetchone(), ("hash", 30, 123))
            db.execute("INSERT INTO license_metadata(lid) VALUES('existing')")
            self.assertEqual(db.execute("SELECT label,notes,suspended FROM license_metadata").fetchone(), ("", "", 0))

    def test_selection(self):
        env = {"TURSO_DATABASE_URL": URL, "TURSO_AUTH_TOKEN": "private"}
        self.assertNotIn("private", repr(database(env)))
        for override in ({"DATABASE_URL": "postgres://test"}, {"TURSO_AUTH_TOKEN": ""},
                         {"TURSO_DATABASE_URL": URL + ".invalid"}):
            with self.assertRaises(ValueError):
                database(env | override)

    def test_pipeline(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript((Path(__file__).parents[1] / "server/schema.sql").read_text())
        http = Mock()
        baton = None
        sequence = 0

        def respond(method, path, body, headers):
            nonlocal baton, sequence
            data = json.loads(body)
            self.assertEqual(data["baton"], baton)
            self.assertEqual(path, "/v2/pipeline")
            self.assertEqual(headers["Authorization"], "Bearer private")
            stmt = data["requests"][0]["stmt"]
            cursor = db.execute(stmt["sql"], tuple(map(unpack, stmt["args"])))
            result = {"cols": [{"name": c[0]} for c in cursor.description or ()],
                      "rows": [list(map(bind, row)) for row in cursor]}
            sequence += 1
            baton = None if data["requests"][-1]["type"] == "close" else str(sequence)
            response = http.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps({"baton": baton, "results": [
                {"type": "ok", "response": {"result": result}}]})

        http.request.side_effect = respond
        with Connection(http, "private") as conn:
            conn.execute("INSERT INTO tickets VALUES(?,?,?,?,?)", ("d", "p", "s", b"\xff", 42))
        with self.assertRaises(ValueError), Connection(http, "private") as conn:
            conn.execute("DELETE FROM tickets")
            raise ValueError("rollback")
        with self.assertRaises(PermissionError), Connection(http, "private") as conn:
            row = conn.execute("DELETE FROM tickets RETURNING *").fetchone()
            self.assertEqual((row[4], row["payload"]), (42, b"\xff"))
            conn.commit()
            raise PermissionError("burn ticket even on denial")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM tickets").fetchone()[0], 0)
        self.assertIsNone(baton)
