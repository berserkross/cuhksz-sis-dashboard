import sqlite3
import unittest
from contextlib import contextmanager
from pathlib import Path

from dashboard.store import Store, parse_csv

RAW = (Path(__file__).resolve().parents[1] / "fixtures/synthetic.csv").read_bytes()


class MemoryStore(Store):
    def __init__(self):
        self.conn = sqlite3.connect(":memory:")
        super().__init__(":memory:")

    @contextmanager
    def db(self):
        with self.conn:
            yield self.conn


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.addCleanup(self.store.conn.close)
        self.sid = self.store.ingest("test", RAW)

    def test_template(self):
        rows = parse_csv(RAW)
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows["106"]["units"], "")
        self.assertEqual(rows["105"]["code"], "ART2001H")
        self.assertEqual(self.store.list()[0]["courses"], 4)

    def test_rollback(self):
        for broken in (RAW.replace(b",102,", b",101,"), RAW.replace(b",24,", b",-1,"), b"bad"):
            with self.assertRaises(ValueError):
                self.store.ingest("test", broken)
        self.assertEqual(len(self.store.list()), 1)

    def test_history(self):
        self.assertEqual(self.store.ingest("test", RAW), self.sid)
        second = self.store.ingest("test", RAW.replace(b",24,", b",25,"))
        self.assertEqual(self.store.read(second)["rows"][0]["enrolled"], "25")
        self.assertEqual(self.store.read(self.sid)["rows"][0]["enrolled"], "24")

    def test_revision_and_term_isolation(self):
        key = "DEMO1001/101"
        self.store.save(self.sid, "A", 0, [key])
        with self.assertRaises(RuntimeError):
            self.store.save(self.sid, "A", 0, [])
        with self.assertRaises(ValueError):
            self.store.save(self.sid, "B", 0, ["bad"])
        other = self.store.ingest("new", RAW)
        self.assertEqual(self.store.read(other)["plans"], {})
        self.assertEqual(self.store.read(self.sid)["plans"]["A"]["items"], [key])
