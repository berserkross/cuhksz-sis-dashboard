"""Candidate courses, locked sections and preferences live in the same plan revision."""
from pathlib import Path
import unittest

from dashboard import plan_service, queries
from scripts.maintenance import check
from test_store import MemoryStore, RAW

FILE = (Path(__file__).resolve().parents[1] / "fixtures/synthetic-v3.json").read_bytes()
LEC, TUT, OTHER = "PAP1001H/0001", "PAP1001H/0002", "CLR2010/0003"
PREFS = {"early": 600, "gap": 12, "freeDays": 6}
OPTIONS = {"locks": [LEC], "candidates": ["PAP1001H"], "preferences": PREFS}


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.addCleanup(self.store.conn.close)
        self.sid = self.store.ingest("0190", FILE)

    def analyse(self, items, action="analyse", opts=OPTIONS):
        with self.store.db() as db:
            return plan_service.run(db, self.sid, action, items, opts)

    def test_pairing_and_solver_pins(self):
        self.assertEqual(self.analyse([LEC])["status"], "partial")
        solution = self.analyse([LEC], "solve")
        self.assertEqual(solution["status"], "feasible")
        self.assertEqual(solution["plans"][0]["items"], [LEC, TUT])
        report = self.analyse([LEC, TUT])
        self.assertEqual(solution["plans"][0]["analysis"], report)
        self.assertEqual((report["early"], report["freeDays"], report["score"]), (1, 5, 85))
        self.assertEqual(self.store.read(self.sid)["plans"], {})
        self.assertEqual(self.analyse([LEC, OTHER])["status"], "infeasible")
        both = dict(OPTIONS, candidates=["CLR2010"])
        result = self.analyse([LEC], "solve", both)
        self.assertEqual((result["plans"], result["status"]), ([], "infeasible"))

    def test_missing_never_invents_or_silently_drops_a_lock(self):
        stale = "PAP1001H/9999"
        opts = dict(OPTIONS, locks=[stale])
        self.assertEqual(self.analyse([LEC, TUT, stale], opts=opts)["status"], "partial")
        result = self.analyse([stale], "solve", opts)
        self.assertEqual((result["plans"], result["status"]), ([], "partial"))
        with self.assertRaises(ValueError):
            self.analyse([TUT])
        with self.assertRaises(ValueError):
            self.analyse([LEC], "send")

    def test_locked_edit_requires_explicit_unlock_and_current_revision(self):
        self.store.save(self.sid, "B", 0, [LEC], options=OPTIONS)
        for opts in [None, OPTIONS, dict(OPTIONS, locks=[])]:
            with self.assertRaises(ValueError):
                self.store.save(self.sid, "B", 1, [], options=opts)
        with self.assertRaises(RuntimeError):
            self.store.save(self.sid, "B", 0, [LEC], options=OPTIONS)
        self.store.save(self.sid, "B", 1, [LEC, TUT])
        current = self.store.read(self.sid)["plans"]["B"]
        self.assertEqual(current, {"items": [LEC, TUT], "revision": 2, "options": OPTIONS})
        self.store.save(self.sid, "B", 2, [LEC, TUT], options=dict(OPTIONS, locks=[]))
        self.assertEqual(self.store.save(self.sid, "B", 3, []), 4)

    def test_invalid_settings_roll_back_the_entire_save(self):
        for opts in [{}, dict(OPTIONS, extra=True), dict(OPTIONS, candidates=["FAKE1020"]),
                     dict(OPTIONS, candidates=["PAP1001H"] * 2), dict(OPTIONS, locks=[TUT]),
                     dict(OPTIONS, preferences={}), dict(OPTIONS, preferences=dict(PREFS, freeDays=8)),
                     dict(OPTIONS, preferences=dict(PREFS, early=True)),
                     dict(OPTIONS, preferences=dict(PREFS, gap=-1))]:
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                self.store.save(self.sid, "A", 0, [LEC], options=opts)
        self.assertEqual(self.store.read(self.sid)["plans"], {})

    def test_same_term_history_and_integrity(self):
        self.store.save(self.sid, "A", 0, [LEC], options=OPTIONS)
        other = self.store.ingest("separate", RAW)
        self.assertEqual(self.store.read(other)["plans"], {})
        newer = self.store.ingest("0190", FILE.replace(b'"enrolled": 19', b'"enrolled": 20'))
        self.assertEqual(self.store.read(newer)["plans"]["A"]["options"], OPTIONS)
        self.store.activate(self.sid, expected=newer)
        self.assertEqual(self.store.read(self.sid)["plans"]["A"]["options"], OPTIONS)
        with self.store.db() as db:
            self.assertEqual(check(db)[2], 1)
            db.execute("UPDATE plan_options SET body='{}'")
            with self.assertRaises(ValueError):
                check(db)

    def test_compare_uses_the_same_preferences(self):
        args = dict(snapshot_id=self.sid, left=["0001","0002"], right=["0003"], **PREFS)
        with self.store.db() as db:
            result = queries.on_connection(db, "compare_plans", args)
            with self.assertRaises(ValueError):
                queries.on_connection(db, "compare_plans", dict(args, gap=True))
        self.assertEqual(result["left"], self.analyse([LEC, TUT]))
        self.assertEqual(result["right"]["score"], 95)
