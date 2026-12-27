"""Synthetic snapshots only. SQLite runs in memory, including the plan-read trap."""
import json
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

from dashboard import queries


SCHEMA = """
CREATE TABLE snapshot(id INTEGER PRIMARY KEY, term, digest, created, total, courses);
CREATE TABLE section(snapshot_id INTEGER, number TEXT, body TEXT, PRIMARY KEY(snapshot_id, number));
CREATE TABLE plan(term, name, revision, body);
INSERT INTO plan VALUES ('Demo', 'A', 1, 'PRIVATE');
"""
EXTRA = """
CREATE TABLE active_snapshot(term TEXT PRIMARY KEY, snapshot_id INTEGER);
CREATE TABLE snapshot_meta(snapshot_id INTEGER PRIMARY KEY, format, source, label,
    observed, scope, complete, parser, identity, subjects, filters, parent_id);
INSERT INTO active_snapshot VALUES('Demo', 1);
"""
PATH = Path("synthetic #%.sqlite3")


def section(number, code, **values):
    row = dict(number=number, code=code, title="Demo", section="L1", type="LEC",
               status="unknown", enrolled="", capacity="", teachers="", rooms="",
               time="", dates="", units="", seen="", requirements="")
    row.update(values)
    return row


def populate(db):
    db.executescript(SCHEMA)
    original = [
        section("0001", "ABC 1001H", title="信号示例", teachers="Example Tutor",
                units="3", enrolled="0", private="PRIVATE", unknown_time=True,
                meetings=[dict(day=1, start=540, end=600, room="Lab", private="PRIVATE",
                               **{"from": "2032-01-01", "to": "2032-04-01"}),
                          dict(day=3, start=0, end=60, room="")],
                pairing=dict(status="known", min_select=0, max_select=1,
                             class_numbers=["0002"], private="PRIVATE")),
        section("0002", "ABC1001H", type="TUT", time="星期二 14:00-15:30"),
        section("0003", "ABC1001", time="周一 09:30-11:00", units="4",
                dates="2032-01-01 - 2032-04-01"),
        section("0004", "XYZ2000"),
    ]
    updated = [dict(original[0], enrolled="7"), dict(original[1], seen="later"),
               original[2], section("0005", "EFG2000")]
    for sid, term, rows in ((1, "Demo", original), (2, "Demo", updated), (3, "Next", updated)):
        db.execute("INSERT INTO snapshot VALUES(?,?,?,?,?,?)",
                   (sid, term, "PRIVATE", "2032-01-01", len(rows), 3))
        db.executemany("INSERT INTO section VALUES(?,?,?)",
                       [(sid, r["number"], json.dumps(r)) for r in rows])


def metadata(db):
    db.executescript(EXTRA)
    for sid in (1, 2, 3):
        subjects = ["ABC", "XYZ", "EFG"]
        filters = {"all": True, "level": "UG"}
        if sid == 2:
            subjects.reverse()
            filters = {"level": "UG", "all": True}
        db.execute("INSERT INTO snapshot_meta VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                   (sid, "v1", "demo", "PRIVATE", "2032", "catalog", 1, "p", "demo-identity",
                    json.dumps(subjects), json.dumps(filters), None))


class QueryTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        populate(self.db)
        connect = sqlite3.connect
        self.reads = set()

        def open_copy(database, **options):
            self.assertEqual(database, PATH.absolute().as_uri() + "?mode=ro")
            self.assertTrue(options["uri"])
            copy = connect(":memory:")
            self.db.commit()
            self.db.backup(copy)
            copy.set_authorizer(self.authorize)
            return copy

        self.connect = self.enterContext(patch.object(queries.sqlite3, "connect", side_effect=open_copy))

    def authorize(self, action, table, column, database, source):
        if action == sqlite3.SQLITE_READ:
            self.reads.add(table)
            if table not in {"sqlite_master", "snapshot", "section", "snapshot_meta", "active_snapshot"}:
                return sqlite3.SQLITE_DENY
        if action in (sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_INSERT, sqlite3.SQLITE_DELETE):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def run_query(self, name, **args):
        data = queries.execute(PATH, name, args)
        self.assertNotIn("PRIVATE", json.dumps(data))
        self.assertNotIn("plan", self.reads)
        return data

    def search(self, **args):
        return [r["number"] for r in self.run_query("search_classes", snapshot_id=1, **args)["rows"]]

    def diff(self, after=2, **args):
        return self.run_query("diff_snapshots", before=1, after=after, **args)

    def test_legacy_active_metadata_and_paging(self):
        data = self.run_query("list_terms", term="Demo", limit=1)
        self.assertEqual(data["total"], 2)
        self.assertEqual(data["snapshots"][0]["id"], 2)
        self.assertTrue(data["snapshots"][0]["active"])
        self.assertEqual(self.run_query("search_classes", term="Demo")["snapshot_id"], 2)
        metadata(self.db)
        data = self.run_query("list_terms", offset=1)
        self.assertEqual([(s["id"], s["active"]) for s in data["snapshots"]], [(2, False), (1, True)])
        self.assertEqual(self.run_query("search_classes", term="Demo")["snapshot_id"], 1)
        self.assertEqual(self.run_query("search_classes", term="Next")["snapshot_id"], 3)

    def test_metadata_is_typed_and_excludes_arbitrary_source_and_labels(self):
        self.assertIsNone(self.run_query("list_terms")["snapshots"][0]["coverage"])
        metadata(self.db)
        self.db.execute("""UPDATE snapshot_meta SET format='v3', identity='file', source='PRIVATE',
                           observed='2032-01-02', scope='subject', complete=0 WHERE snapshot_id=2""")
        records = self.run_query("list_terms", term="Demo")["snapshots"]
        self.assertEqual(records[0]["coverage"], {
            "format": "v3", "scope": "subject", "complete": False, "origin": "file",
            "observed": "2032-01-02", "subject_count": 3})
        self.assertIsNone(records[1]["coverage"]["observed"])
        self.assertIsNone(records[1]["coverage"]["origin"])

    def test_legacy_fallback_import_date_is_not_a_collection_timestamp(self):
        metadata(self.db)
        self.db.execute("ALTER TABLE snapshot_meta ADD COLUMN warnings TEXT DEFAULT '[]'")
        self.db.execute("UPDATE snapshot_meta SET observed=?,warnings=? WHERE snapshot_id=1",
                        ("2032-01-02", json.dumps(["缺少快照采集时间，observed 使用本地导入日期，未补写教学班采集时间。"])))
        records = self.run_query("list_terms", term="Demo")["snapshots"]
        self.assertIsNone(records[1]["coverage"]["observed"])

    def test_code_suffix_and_number_expand_only_same_course(self):
        for args in ({"q": "abc 1001 h"}, {"q": "0002"}, {"number": "0001"}, {"code": "abc 1001H"}):
            self.assertEqual(self.search(**args), ["0001", "0002"])
        self.assertEqual(self.search(code="ABC1001"), ["0003"])
        self.assertEqual(self.search(q="abC 1001"), ["0003"])
        self.assertEqual(self.search(q="abc 100"), ["0001", "0002", "0003"])
        self.assertEqual(self.search(q="信号 Tutor"), ["0001"])
        self.assertEqual(self.search(number="1"), [])
        self.assertEqual(self.search(q="0002", limit=1, offset=1), ["0002"])
        data = self.run_query("get_section", snapshot_id=1, number="0002", limit=1)
        self.assertEqual(data["section"]["number"], "0002")
        self.assertEqual(data["total"], 2)
        self.assertEqual(data["rows"][0]["number"], "0001")

    def test_search_text_and_filters(self):
        for args in ({"q": "信号"}, {"title": "示例"}, {"teacher": "tutor"}, {"q": "eXample"}):
            self.assertEqual(self.search(**args), ["0001"])
        self.assertEqual(self.search(subject="abc"), ["0001", "0002", "0003"])
        self.assertEqual(self.search(q="' OR 1=1 --"), [])
        self.assertEqual(self.search(q="%"), [])
        self.assertEqual(self.search(subject="xyz", teacher="example"), [])

    def test_times_are_half_open_on_the_same_meeting(self):
        self.assertEqual(self.search(time="周一"), ["0001", "0003"])
        self.assertEqual(self.search(q="14:00"), ["0002"])
        self.assertEqual(self.search(q="Monday"), ["0001", "0003"])
        self.assertEqual(self.search(day=1, start=600), ["0003"])
        self.assertEqual(self.search(day=1, end=540), [])
        self.assertEqual(self.search(day=3, start=0, end=10), ["0001"])
        self.assertEqual(self.search(day=3, start=540), [])
        self.assertEqual(self.search(day=2, start=900, end=1000), ["0002"])
        self.assertEqual(self.search(day=1, time="00:00"), [])

    def test_unknowns_and_nested_projection(self):
        result = self.run_query("search_classes", snapshot_id=1)["rows"]
        self.assertEqual(result[0]["enrolled"], "0")
        self.assertIsNone(result[0]["capacity"])
        self.assertEqual(result[0]["meetings"][1]["start"], 0)
        self.assertEqual(result[0]["pairing"]["class_numbers"], ["0002"])
        self.assertEqual(result[-1]["pairing"], {"status": "unknown"})
        self.assertIsNone(result[-1]["meetings"])
        self.assertIsNone(result[-1]["units"])

    def test_partial_schedule_keeps_known_meetings_and_unknown_warning(self):
        row = self.run_query("get_section", snapshot_id=1, number="0001")["section"]
        self.assertTrue(row.get("unknown_time"))
        self.assertEqual(len(row["meetings"]), 2)
        result = self.run_query("compare_plans", snapshot_id=1, left=["0001"], right=[])
        self.assertEqual(result["left"]["unknown"], ["0001"])
        self.assertEqual(result["left"]["status"], "review")

    def test_real_planner_explicit_numbers_only(self):
        data = self.run_query("compare_plans", snapshot_id=1, left=["0001", "0003"], right=["0004"])
        self.assertEqual(data["left"]["credits"], 7)
        self.assertEqual(data["left"]["status"], "infeasible")
        conflict = data["left"]["conflicts"][0]
        self.assertEqual({conflict["a"], conflict["b"]}, {"0001", "0003"})
        self.assertEqual(data["right"]["unknownCredits"], ["XYZ2000"])
        self.assertEqual(data["right"]["unknown"], ["0004"])
        self.assertEqual(self.run_query("compare_plans", term="Demo", left=[], right=[])["left"]["credits"], 0)

    def test_diff_optional_time_marker_is_symmetric(self):
        self.db.execute("""UPDATE section SET body=json_remove(body, '$.unknown_time')
                           WHERE snapshot_id=2 AND number='0001'""")
        for old, new, values in ((1, 2, [True, None]), (2, 1, [None, True])):
            change = self.run_query("diff_snapshots", before=old, after=new)["changes"][0]
            self.assertIn("unknown_time", change["fields"])
            self.assertEqual([change[side]["unknown_time"] for side in ("before", "after")], values)

    def test_diff_filter_counts_precede_group_and_paging(self):
        data = self.diff(group="details", offset=1)
        self.assertEqual(data["total"], 1)
        self.assertFalse(data["changes"])
        self.assertEqual(data["groups"], dict(after_only=1, before_only=1, reassigned=0,
                                             weekly=0, repeats=0, timing=0, details=1))
        for query in ("abc 1001 h", "0001", "abc"):
            one = self.diff(q=query)
            self.assertEqual([r["number"] for r in one["changes"]], ["0001"])
            self.assertEqual(sum(one["groups"].values()), 1)
        self.assertEqual(self.diff(q="ABC1001")["total"], 0)
        self.assertEqual(self.diff(q="1")["total"], 0)
        self.assertEqual(self.diff(q="0001", group="weekly")["total"], 0)
        cross = self.diff(after=3, q="0001")
        self.assertEqual([r["group"] for r in cross["changes"]], ["before_only", "after_only"])

    def test_diff_distinguishes_weekly_hours_repeats_and_missing_evidence(self):
        slot = dict(day=2, start=840, end=930)
        for values, group in (
            (dict(meetings=[slot, slot]), "repeats"),
            (dict(meetings=[dict(slot, day=1)]), "weekly"),
            (dict(meetings=[dict(slot, start=0, end=30)]), "weekly"),
            (dict(meetings=[dict(slot, end=920)]), "weekly"),
            (dict(meetings=[dict(slot, room="S"), dict(slot, room="N")]), "repeats"),
            (dict(meetings=[dict(slot, room="S")]), "details"),
            (dict(meetings=[dict(slot, end=920)], unknown_time=True), "timing"),
            (dict(meetings=[dict(slot, end=700)]), "timing"),
            (dict(time="星期二 14:00-15:20 | 待定"), "timing"),
            (dict(meetings=[], time="星期二 14:00-15:30"), "timing"),
            (dict(time=""), "timing"),
            (dict(meetings=[slot], unknown_time=True), "timing"),
        ):
            with self.subTest(values=values):
                row = section("0002", "ABC1001H", type="TUT", **values)
                self.db.execute("UPDATE section SET body=? WHERE snapshot_id=2 AND number='0002'",
                                (json.dumps(row),))
                for before, after in ((1, 2), (2, 1)):
                    result = self.run_query("diff_snapshots", before=before, after=after,
                                            q="0002", group=group)
                    self.assertEqual(result["groups"][group], 1)
                    self.assertEqual(result["changes"][0]["group"], group)

    def test_reused_number_has_distinct_identity(self):
        metadata(self.db)
        self.db.execute("""UPDATE section SET body=json_set(body, '$.code','XYZ2000')
                           WHERE snapshot_id=2 AND number='0001'""")
        change = self.diff()["changes"][0]
        self.assertEqual(change["kind"], "reassigned")
        for code in ("XYZ2000", "ABC 1001H"):
            self.assertEqual(self.diff(q=code, group="reassigned")["changes"], [change])
        self.assertEqual((change["before"], change["after"]),
                         ({"code": "ABC1001H"}, {"code": "XYZ2000"}))

    def test_same_scope_changes_ignore_observation_timestamp(self):
        metadata(self.db)
        data = self.diff()
        self.assertTrue(data["comparable"])
        self.assertEqual([c["kind"] for c in data["changes"]], ["changed", "removed", "added"])
        self.assertEqual(data["changes"][0]["before"], {"enrolled": "0"})
        self.assertEqual(data["changes"][0]["after"], {"enrolled": "7"})
        page = self.diff(limit=1, offset=1)
        self.assertEqual(page["total"], 3)
        self.assertEqual(page["changes"], data["changes"][1:2])
        self.assertEqual(self.diff(after=1)["total"], 0)

    def assert_observed(self, data):
        self.assertFalse(data["comparable"])
        self.assertEqual([c["kind"] for c in data["changes"]], ["changed", "only_before", "only_after"])

    def test_incomparable_legacy_incomplete_different_or_corrupt_scopes(self):
        self.assert_observed(self.diff())
        metadata(self.db)
        cross = self.diff(after=3)
        self.assertFalse(cross["comparable"])
        self.assertEqual(cross["total"], 8)
        self.assertEqual([c["kind"] for c in cross["changes"][:2]], ["only_before", "only_after"])
        for key, value in (("scope", "other"), ("source", "other"), ("identity", "other"),
                           ("complete", 0), ("subjects", '["XYZ"]'), ("filters", "{}"),
                           ("filters", "invalid"), ("subjects", None), ("identity", "")):
            with self.subTest(field=key, value=value):
                old = self.db.execute(f"SELECT {key} FROM snapshot_meta WHERE snapshot_id=2").fetchone()[0]
                self.db.execute(f"UPDATE snapshot_meta SET {key}=? WHERE snapshot_id=2", (value,))
                self.assert_observed(self.diff())
                self.db.execute(f"UPDATE snapshot_meta SET {key}=? WHERE snapshot_id=2", (old,))
        self.db.execute("DELETE FROM snapshot_meta WHERE snapshot_id=1")
        self.assert_observed(self.diff())

    def test_reject_before_open(self):
        invalid = [
            ("read_file", {}), ("list_terms", {"path": "elsewhere"}), ("list_terms", []),
            ("get_section", {"snapshot_id": 1, "number": 1}),
            ("get_section", {"snapshot_id": 1, "number": "1' OR 1=1"}),
            ("diff_snapshots", {"before": 1, "after": 2**63}),
            ("diff_snapshots", {"before": 1, "after": 2, "group": "status"}),
            ("diff_snapshots", {"before": 1, "after": 2, "q": 1}),
            ("compare_plans", {"term": "Demo", "left": ["0001"], "right": "A"}),
            ("compare_plans", {"term": "Demo", "left": [], "right": [], "preferences": {}}),
            ("compare_plans", {"term": "Demo", "left": ["1", "1"], "right": []}),
            ("compare_plans", {"term": "Demo", "left": list(map(str, range(33))), "right": []}),
            ("search_classes", {}), ("search_classes", {"term": " "}),
        ]
        for args in ({"limit": 0}, {"limit": 51}, {"offset": -1}, {"teacher": "\x00"},
                     {"day": True}, {"day": 8}, {"q": "x" * 129}, {"snapshot_id": True},
                     {"term": "Demo"}, {"start": 80, "end": 80}, {"sql": "SELECT 1"}):
            invalid.append(("search_classes", {"snapshot_id": 1, **args}))
        for name, args in invalid:
            with self.subTest(name=name, args=args), self.assertRaises(queries.ArgumentError):
                queries.execute(PATH, name, args)
        self.connect.assert_not_called()

    def test_missing_targets_and_invalid_data(self):
        for name, args in (
            ("get_section", dict(snapshot_id=1, number="999")),
            ("search_classes", dict(term="missing")),
            ("diff_snapshots", dict(before=1, after=999)),
            ("compare_plans", dict(snapshot_id=1, left=["999"], right=[])),
        ):
            with self.assertRaises(ValueError):
                self.run_query(name, **args)
        self.db.execute("UPDATE section SET body='invalid' WHERE number='0001'")
        with self.assertRaises(ValueError):
            self.search()
