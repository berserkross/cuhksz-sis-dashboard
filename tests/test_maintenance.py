import json
import unittest
from unittest.mock import patch

from scripts import maintenance, launch
from test_store import MemoryStore, RAW


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.addCleanup(self.store.conn.close)
        self.sid = self.store.ingest("demo", RAW)

    def test_backup_keeps_plans(self):
        self.store.save(self.sid, "A", 0, ["DEMO1001/101"])
        backup = MemoryStore()
        self.addCleanup(backup.conn.close)
        self.store.conn.backup(backup.conn)
        self.assertEqual(maintenance.check(backup.conn), (1, 6, 1))
        self.assertEqual(backup.read(self.sid), self.store.read(self.sid))

    def test_catalog_body_checked_even_when_counts_match(self):
        from dashboard.catalog import save_catalog
        save_catalog(self.store.conn, [dict(code="PPR7777", title="Studio")], "file")
        self.assertEqual(maintenance.check(self.store.conn), (1, 6, 0))
        self.store.conn.execute("UPDATE catalog_entry SET fingerprint='broken'")
        with self.assertRaises(ValueError):
            maintenance.check(self.store.conn)

    def test_invalid_totals(self):
        self.store.conn.execute("UPDATE snapshot SET total=15")
        with self.assertRaises(ValueError):
            maintenance.check(self.store.conn)

    def test_reject_invalid_reference(self):
        self.store.conn.execute("""INSERT INTO plan VALUES('demo','A',1,'["wrong"]')""")
        with self.assertRaises(ValueError):
            maintenance.check(self.store.conn)

    def test_wrong_listener(self):
        with patch("scripts.launch.http.client.HTTPConnection") as conn:
            conn.return_value.getresponse.return_value.status = 404
            with self.assertRaises(SystemExit):
                launch.running()

    def test_reuse_server(self):
        with patch("scripts.launch.http.client.HTTPConnection") as conn:
            response = conn.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = (launch.ROOT / "web/index.html").read_bytes()
            with self.assertRaises(SystemExit):
                launch.running()
            response.read.return_value = json.dumps(dict(launch.build_id(), build="stale")).encode()
            with self.assertRaises(SystemExit):
                launch.running()
            response.read.return_value = json.dumps(launch.build_id()).encode()
            self.assertTrue(launch.running())
            conn.return_value.request.assert_called_with("GET", "/api/health")
