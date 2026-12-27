"""Transactional import, migration and recovery with invented data only."""
import json
import sqlite3
import unittest
from copy import deepcopy

from dashboard.store import Store
from dashboard.versions import prepare
from scripts import maintenance
from test_importers import encode, static_snapshot, v3_snapshot
from test_store import MemoryStore


def example(term="0102"):
    doc = v3_snapshot()
    doc.update(term=term, source="File fixture")
    return doc


def candidate(doc, term=None, **kw):
    return prepare(encode(doc), term, **kw)


def extra_course(doc):
    extra = deepcopy(doc["offerings"][0])
    extra["course"].update(course_code="ZZ 1020", title="工艺设计")
    extra["sections"] = [dict(extra["sections"][0], class_number="0051", tutorial_selection=None)]
    doc["offerings"].append(extra)
    return doc


class Versions(unittest.TestCase):
    def setUp(self):
        self.s = MemoryStore()
        self.addCleanup(self.s.conn.close)
        self.raw = example()
        self.sid = self.s.install(candidate(self.raw))["id"]
        self.key = "ZZ0007X/0001"
        self.s.save(self.sid, "A", 0, [self.key])

    def current(self):
        return [r["id"] for r in self.s.list() if r["term"] == "0102" and r["active"]]

    def intact(self):
        self.assertEqual(self.current(), [self.sid])
        self.assertEqual(self.s.read(self.sid)["plans"]["A"], {"revision": 1, "items": [self.key]})

    def test_failed_and_incomplete_payloads_keep_active_plan(self):
        bad = [
            {"offerings": []}, {"partial": True}, {"complete": False}, {"has_more": True},
            {"error": "expired"}, {"status": "login"}, {"failed_subjects": ["ZZ"]},
            {"term": "0103"}, {"term_code": "1234"}, {"count": 2},
            {"per_subject": {"ZZ": {"sections": 3, "courses": 1}}},
            {"per_subject": {"ZZ": {"courses": 0, "sections": 2}}},
            {"subjects": ["XX"]}, {"schema_version": 4}
        ]
        for delta in bad:
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                self.s.install(candidate({**self.raw, **delta}, "0102"))
            self.intact()
        for invalid in [b"", b"<html>Sign in</html>", b"{", b"\xff"]:
            with self.assertRaises(ValueError):
                self.s.install(prepare(invalid, "0102"))
        self.assertEqual(len(self.s.list()), 1)

    def test_idempotent_preview_version_rollback_and_restart(self):
        self.assertEqual(self.s.preview(candidate(self.raw))["duplicate"], self.sid)
        self.assertEqual(len(self.s.list()), 1)
        first = self.s.read(self.sid)
        changed = extra_course(example())
        changed["offerings"][0]["sections"][0]["enrolled"] = 2
        staged = candidate(changed)
        preview = self.s.preview(staged)
        self.assertEqual((preview["added"], preview["changed"], preview["missing"]), (1, 1, 0))
        second = self.s.install(staged, expected=self.sid)["id"]
        self.assertEqual(self.current(), [second])
        self.assertEqual(self.s.read(second)["plans"], first["plans"])
        self.assertEqual(self.s.read(self.sid)["rows"], first["rows"])
        with self.assertRaises(RuntimeError):
            self.s.activate(self.sid, expected=self.sid)
        self.s.activate(self.sid, expected=second)
        self.intact()
        self.assertEqual(self.s.install(staged)["id"], second)
        self.intact()  # repeated import does not implicitly undo a rollback
        self.assertEqual(len(self.s.list()), 2)
        self.s.activate(second, expected=self.sid)
        self.assertEqual(self.current(), [second])
        Store.__init__(self.s, ":memory:")
        self.assertEqual(self.current(), [second])
        self.assertEqual(maintenance.check(self.s.conn), (2, 5, 1))

    def test_unknown_time_stays_unknown_on_new_and_legacy_snapshots(self):
        doc = example("0187")
        doc.pop("collected_at")
        first = candidate(doc)
        self.assertEqual(first["observed"], "")
        self.assertTrue(first["rows"][0]["seen"])
        sid = self.s.install(first)["id"]
        self.assertEqual(self.s.list()[0]["observed"], "")
        with self.s.conn:
            self.s.conn.execute("UPDATE snapshot_meta SET observed=?,warnings=? WHERE snapshot_id=?",
                                ("2040-04-01", json.dumps(["缺少快照采集时间，observed 使用本地导入日期，未补写教学班采集时间。"]), sid))
        self.assertEqual(self.s.list()[0]["observed"], "")
        self.assertEqual(self.s.conn.execute("SELECT observed FROM snapshot_meta WHERE snapshot_id=?",
                                             (sid,)).fetchone()[0], "2040-04-01")

    def test_cross_term_and_demo_isolation(self):
        other = self.s.install(candidate(example("0203")))["id"]
        fixture = self.s.install(candidate(v3_snapshot()))["id"]
        self.assertEqual(self.s.read(other)["plans"], {})
        self.assertNotEqual(self.s.read(fixture)["term"], "0102")
        self.assertEqual(self.s.read(fixture)["plans"], {})
        self.assertEqual(self.s.read(fixture)["term"], self.s.install(candidate(static_snapshot()))["term"])
        with self.assertRaises(ValueError):
            self.s.save(other, "A", 0, ["BAD1001/0001"])
        self.intact()

    def test_stale_partial_and_mismatched_baseline(self):
        older = example()
        older["collected_at"] = "2040-01-01"
        older["per_subject"]["ZZ"]["at"] = "2040-01-01"
        old = candidate(older)
        self.assertTrue(self.s.preview(old)["stale"])
        self.assertFalse(self.s.install(old)["active"])
        with self.assertRaises(ValueError):
            self.s.install(old, mode="merge")
        with self.assertRaises(RuntimeError):
            self.s.install(candidate(extra_course(example())), expected=0)
        partial = example()
        partial["scope"] = "course"
        partial["offerings"][0]["sections"][0]["enrolled"] = 2
        with self.assertRaises(ValueError):
            self.s.install(candidate(partial))
        self.intact()

    def test_on_demand_merge_never_drops_an_unseen_course(self):
        full = self.s.install(candidate(extra_course(example())))["id"]
        update = example()
        update["offerings"][0]["sections"][0]["enrolled"] = 8
        slice_ = candidate(update, "0102", live_code="ZZ0007X")
        self.assertEqual(self.s.preview(slice_)["missing"], 1)
        merged = self.s.install(slice_, mode="merge", expected=full)
        self.assertTrue(merged["active"])
        rows = {r["number"]: r for r in self.s.read(merged["id"])["rows"]}
        self.assertEqual(rows["0001"]["enrolled"], "8")
        self.assertEqual(rows["0051"]["code"], "ZZ1020")
        self.assertEqual(self.s.install(slice_, mode="merge")["id"], merged["id"])
        self.assertEqual(len(self.s.list()), 3)
        with self.assertRaises(ValueError):
            candidate(update, "0102", live_code="ZZ0007")
        with self.assertRaises(ValueError):
            candidate(extra_course(example()), "0102", live_code="ZZ0007X")
        self.s.activate(self.sid, expected=merged["id"])
        self.intact()

    def test_no_automatic_replacement_if_coverage_shrinks(self):
        full = self.s.install(candidate(extra_course(example())))["id"]
        subset = example()
        subset["offerings"][0]["sections"][0]["enrolled"] = 8
        self.assertFalse(self.s.install(candidate(subset))["active"])
        self.assertEqual(self.current(), [full])
        reassigned = example()
        reassigned["offerings"][0]["course"]["course_code"] = "ZZ9900"
        with self.assertRaises(ValueError):
            self.s.install(candidate(reassigned), mode="merge")
        self.assertEqual(self.current(), [full])

    def test_mid_transaction_failure_rolls_back(self):
        self.s.conn.execute("""CREATE TRIGGER abort_insertion BEFORE INSERT ON section
                             WHEN new.number='0051' BEGIN SELECT RAISE(ABORT,'test'); END;""")
        with self.assertRaises(sqlite3.DatabaseError):
            self.s.install(candidate(extra_course(example())))
        self.assertEqual(len(self.s.list()), 1)
        self.intact()

    def test_reject_tampering_with_unchanged_counts_before_activation(self):
        archive = self.s.install(candidate(extra_course(example())), mode="archive")["id"]
        for table, update in (("meeting", "body='{}'"), ("pairing", "body='{}'"),
                              ("section", "body=json_set(body,'$.number','8888')"),
                              ("offering", "body='{}'"), ("snapshot_meta", "filters='null'")):
            with self.subTest(table=table):
                db = self.s.conn
                rows = db.execute(f"SELECT rowid,* FROM {table} WHERE snapshot_id=?", (archive,)).fetchall()
                self.assertTrue(rows)
                before = self.s.history()
                with db:
                    db.execute(f"UPDATE {table} SET {update} WHERE snapshot_id=?", (archive,))
                try:
                    with self.assertRaises(ValueError):
                        self.s.activate(archive, expected=self.sid)
                    with self.assertRaises(ValueError):
                        maintenance.check(db)
                    self.assertEqual(self.s.history(), before)
                    self.intact()
                finally:
                    with db:
                        db.executemany(f"INSERT OR REPLACE INTO {table} VALUES("
                                       + ",".join("?" for _ in rows[0][1:]) + ")",
                                       (r[1:] for r in rows))
        self.assertEqual(maintenance.check(self.s.conn)[0], 2)

    def test_restore_checks_earlier_activation_chain_and_merge_provenance(self):
        full = self.s.install(candidate(extra_course(example())))["id"]
        with self.s.conn:
            self.s.conn.execute("UPDATE activation SET previous_id=NULL WHERE snapshot_id=?", (full,))
        with self.assertRaises(ValueError):
            maintenance.check(self.s.conn)
        with self.s.conn:
            self.s.conn.execute("UPDATE activation SET previous_id=? WHERE snapshot_id=?", (self.sid, full))
            self.s.conn.execute("UPDATE snapshot_meta SET parent_id=? WHERE snapshot_id=?", (full, self.sid))
        with self.assertRaises(ValueError):
            maintenance.check(self.s.conn)

    def test_upgrade_and_unknown_schema_protection(self):
        other = MemoryStore()
        self.addCleanup(other.conn.close)
        db = other.conn
        db.executescript("""
            DROP TABLE active_snapshot;
            DROP TABLE snapshot_meta;
            PRAGMA user_version=1;
            INSERT INTO snapshot VALUES(3,'Term','digest','now',1,1);
            INSERT INTO section VALUES(3,'05','{"code":"XW0500","title":"纸雕","number":"05"}');
            INSERT INTO plan VALUES('Term','A',1,'["XW0500/05"]');
        """)
        Store.__init__(other, ":memory:")
        self.assertTrue(other.list()[0]["active"])
        self.assertEqual(other.read(3)["plans"]["A"]["items"], ["XW0500/05"])
        self.assertEqual(maintenance.check(db), (1, 1, 1))
        db.execute("PRAGMA user_version=99")
        with self.assertRaises(ValueError):
            Store.__init__(other, ":memory:")
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 99)
