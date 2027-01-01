"""Synthetic checks for repeated meetings in one section, without a snapshot file."""
import json
import sqlite3
import unittest
from contextlib import closing

from dashboard import plan_service, planning, queries


def monday(first=7, last=21, *, room="R1", start=480, end=540):
    return {"day": 1, "start": start, "end": end, "room": room,
            "from": f"2030-01-{first:02}", "to": f"2030-01-{last:02}"}


def section(number, *slots, code="SIM1001"):
    return dict(number=number, code=code, type="LEC", units="3", meetings=list(slots),
                pairing=dict(status="known", min_select=0, max_select=0, class_numbers=[]))


class RepeatedMeetingTests(unittest.TestCase):
    def test_unknown_rooms_agree_across_planning_and_comparison(self):
        rows = [section("01", monday(room=""), monday(room=" TBA ")),
                section("02", monday(start=545, end=600), code="SIM1002")]
        items = [r["code"] + "/" + r["number"] for r in rows]
        prefs = dict(early=540, gap=10, freeDays=2)
        options = dict(candidates=[], locks=items, preferences=prefs)
        with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
            db.executescript("""
                CREATE TABLE snapshot(id);
                INSERT INTO snapshot VALUES(1);
                CREATE TABLE section(snapshot_id, number, body);
            """)
            db.executemany("INSERT INTO section VALUES(1,?,?)",
                           [(r["number"], json.dumps(r)) for r in rows])
            solved = plan_service.run(db, 1, "solve", items, options)
            db.rollback()
            manual = plan_service.run(db, 1, "analyse", items, options)
            compared = queries._compare_plans(db, 1, dict(left=["01", "02"], right=[], **prefs))
        self.assertEqual(solved["plans"][0]["analysis"], manual)
        self.assertEqual(manual, compared["left"])
        self.assertEqual((manual["early"], manual["commutes"], manual["score"]), (1, 0, 95))
        self.assertTrue(any("教室未知" in w for w in manual["warnings"]))

    def test_csv_normalizes_each_room_before_counting_overlapping_runs(self):
        row = section("01")
        del row["meetings"]
        row.update(time="周一 08:00-09:00", rooms="待定 | TBD",
                   dates="2030-01-07 - 2030-01-14 | 2030-01-14 - 2030-01-21")
        self.assertEqual(planning.analyse([row]), planning.analyse([section("01", monday(room=""))]))

    def test_overlapping_runs_score_like_their_union_and_keep_the_same_rank(self):
        # Out of order, with a contained run and an overlapping extension.
        split = section("01", monday(14, 21), monday(7, 14), monday(14, 14))
        single = section("02", monday())
        after = section("03", monday(room="R2", start=545, end=600), code="SIM1002")
        expected = planning.analyse([single, after])
        self.assertEqual((expected["early"], expected["commutes"], expected["score"]), (1, 1, 90))
        self.assertEqual(planning.analyse([split, after]), expected)
        plans = planning.solve([single, split, after], ["SIM1001", "SIM1002"])["plans"]
        self.assertEqual([set(p["numbers"]) for p in plans], [{"03", "01"}, {"03", "02"}])
        self.assertEqual([p["analysis"] for p in plans], [expected, expected])

    def test_distinct_runs_and_uncertainty_are_preserved(self):
        for other in (monday(21, 21), monday(7, 7, room="R2"), monday(7, 7, start=510)):
            a = planning.analyse([section("01", monday(7, 7), other)])
            self.assertEqual((a["early"], a["conflicts"]), (2, []))
        unknown = dict(monday(), to="")
        a = planning.analyse([section("01", monday(), unknown, unknown)])
        self.assertEqual((a["status"], a["unknownDates"], a["early"]), ("review", ["01"], 2))
        split = section("01", monday(7, 7), monday(21, 21))
        middle = section("02", monday(14, 14), code="SIM1002")
        self.assertEqual(planning.analyse([split, middle])["status"], "feasible")
        extended = section("01", monday(7, 14), monday(14, 21))
        tail = section("02", monday(21, 21), code="SIM1002")
        self.assertEqual(planning.solve([extended, tail], ["SIM1001", "SIM1002"])["status"],
                         "infeasible")
