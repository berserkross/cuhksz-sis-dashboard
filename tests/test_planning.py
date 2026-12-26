"""Synthetic, offline checks for the standard-library timetable planner."""
import json
import random
import unittest
from copy import deepcopy
from datetime import date, timedelta
from itertools import combinations
from unittest.mock import patch

from dashboard import planning
from dashboard.planning import analyse, solve


MONDAY = date(2030, 1, 7)


def day_at(offset):
    return (MONDAY + timedelta(days=offset)).isoformat()


def slot(day=1, start=600, end=660, left=0, right=27, room="北楼"):
    return {
        "day": day, "start": start, "end": end, "room": room,
        "from": day_at(left), "to": day_at(right),
    }


def rule(numbers=(), low=0, high=0):
    return {
        "status": "known", "min_select": low,
        "max_select": high, "class_numbers": list(numbers),
    }


def section(number, code="SIM4100", **changes):
    row = dict(
        code=code, number=number, section="L01", type="LEC", title="合成课程",
        status="unknown", enrolled="", capacity="", teachers="", rooms="",
        time="", dates="", units="3", seen="", requirements="",
        meetings=[slot()], pairing=rule(),
    )
    row.update(changes)
    return row


def tutorial(number, code="SIM4100", day=2, **changes):
    row = section(number, code, type="TUT", section="T01", units="0",
                  meetings=[slot(day)], pairing=None)
    row.update(changes)
    return row


def legacy(number, time, dates, **changes):
    row = section(number, "OLD" + number, time=time, dates=dates, **changes)
    del row["meetings"], row["pairing"]
    return row


def number_sets(result):
    return {frozenset(p["numbers"]) for p in result["plans"]}


def catalog(second=False):
    # Two independent snapshots with the same structure and one changed meeting.
    return [
        section("0071", pairing=rule(["0072"], 1, 1), enrolled="15" if second else "14"),
        tutorial("0072", day=3 if second else 2),
        section("0073", "SIM4100Q", meetings=[], units="", pairing={"status": "unknown"}),
        section("0074", "SIM4200", meetings=[slot(1, 640, 700)]),
    ]


class AnalysisTests(unittest.TestCase):
    def test_snapshot_structure_unknowns_and_exact_identities(self):
        for second in (False, True):
            rows = catalog(second)
            before = deepcopy(rows)
            a = analyse(rows)
            self.assertEqual(a["credits"], 6)
            self.assertEqual(a["unknownCredits"], ["SIM4100Q"])
            self.assertEqual(a["unknown"], ["0073"])
            self.assertEqual(a["status"], "infeasible")
            self.assertEqual(len(a["conflicts"]), 1)
            clash = a["conflicts"][0]
            self.assertEqual((clash["a"], clash["b"]), ("0071", "0074"))
            self.assertIn("周一", clash["reason"])
            paired = solve(rows, ["sim 4100", "SIM4100"])
            self.assertEqual(paired["status"], "feasible")
            self.assertEqual(paired["plans"][0]["numbers"], ["0071", "0072"])
            self.assertEqual(solve(rows, ["SIM4100Q"])["status"], "review")
            impossible = solve(rows, ["SIM4100", "SIM4200"])
            self.assertEqual(impossible["status"], "infeasible")
            for part in ("0071", "0074", "周一"):
                self.assertIn(part, " ".join(impossible["warnings"]))
            self.assertEqual(rows, before)
            json.dumps(paired, ensure_ascii=False, allow_nan=False)

    def test_only_the_tutorial_moves_between_snapshots(self):
        extra = section("0099", "SIM4900", meetings=[slot(2)])
        codes = ["SIM4100", "SIM4900"]
        self.assertEqual(solve(catalog() + [extra], codes)["status"], "infeasible")
        self.assertEqual(solve(catalog(True) + [extra], codes)["status"], "feasible")

    def test_actual_weekday_occurrence_and_touching_endpoints(self):
        a = section("01", meetings=[slot(left=0, right=8)])
        b = section("02", "SIM4200", meetings=[slot(left=8, right=14)])
        self.assertEqual(analyse([a, b])["status"], "feasible")  # Only Tuesday is shared.
        b["meetings"] = [slot(left=7, right=14)]
        self.assertEqual(analyse([a, b])["status"], "infeasible")
        b["meetings"] = [slot(1, 660, 710, 7, 7)]
        self.assertEqual(analyse([a, b])["conflicts"], [])
        a["meetings"] = [slot(7, 660, 710, 6, 6)]
        self.assertEqual(analyse([a, b])["conflicts"], [])

    def test_partial_times_do_not_hide_confirmed_collisions(self):
        a = section("01", meetings=[None, slot(4), slot(day=9)])
        b = section("02", "SIM4200", meetings=[slot(4)])
        result = analyse([a, b])
        self.assertEqual(result["unknown"], ["01"])
        self.assertEqual(result["status"], "infeasible")
        self.assertIn("周四", result["conflicts"][0]["reason"])

    def test_explicit_missing_meetings_override_legacy_text(self):
        for bad in ([], None, [None], [slot(day=True)], [slot(start=660)], [slot(end=1500)]):
            row = section("01", meetings=bad, time="一 10:00-11:00",
                          dates="2030-01-07 - 2030-01-28")
            result = analyse([row, section("02", "SIM4200")])
            self.assertEqual(result["unknown"], ["01"])
            self.assertEqual(result["conflicts"], [])
            self.assertEqual(result["status"], "review")

    def test_legacy_broadcast_and_empty_column_alignment(self):
        span = "2030-01-07 – 2030-01-13"
        a = legacy("01", "星期一 9:00—10:00 | | 周天 10:00–11:00", span + "||" + span,
                   rooms="北楼 | | 南楼")
        b = legacy("02", "日 10:20-11:10", span)
        result = analyse([a, b])
        self.assertEqual(result["unknown"], ["01"])
        self.assertIn("周日", result["conflicts"][0]["reason"])
        a = legacy("01", "一 10:00-11:00", span + "|2030-01-21—2030-01-27")
        middle = legacy("02", "周一 10:00–11:00", "2030-01-14 - 2030-01-20")
        self.assertEqual(analyse([a, middle])["conflicts"], [])
        middle["dates"] = "2030-01-21 - 2030-01-21"
        self.assertEqual(len(analyse([a, middle])["conflicts"]), 1)

    def test_undated_overlap_is_advisory(self):
        for dates in ("", "未知", "2030-02-29 - 2030-03-05", "2030-05-01 - 2030-03-01",
                      "2030-01-01 - 2030-02-02 | |"):
            a = legacy("01", "一 10:00-11:00 | 三 10:00-11:00", dates)
            a["pairing"] = rule()
            rows = [a, section("02", "SIM4200")]
            result = analyse(rows)
            self.assertEqual(result["unknownDates"], ["01"])
            self.assertIn("可能", result["conflicts"][0]["reason"])
            self.assertEqual(result["status"], "review")
            match = solve(rows, ["OLD01", "SIM4200"])
            self.assertEqual(match["status"], "review")
            self.assertEqual(len(match["plans"]), 1)

    def test_credits_by_course_and_duplicate_input(self):
        main = section("01", units="3.50 学分", pairing=rule(["02"], 1, 1))
        result = analyse([
            main, main, tutorial("02"), section("03", "SIM4200", units="0"),
            section("04", "SIM4300", units="1-4"), section("05", "SIM4400", units="2 units"),
            tutorial("06", "SIM4400", units="3"), section("07", "SIM4500", units="1 credit"),
        ])
        self.assertEqual(result["credits"], 4.5)
        self.assertEqual(result["unknownCredits"], ["SIM4300", "SIM4400"])
        self.assertEqual(analyse([main, main, tutorial("02")])["status"], "feasible")
        self.assertEqual(analyse([])["status"], "partial")

    def test_manual_cardinality_and_membership(self):
        main = section("01", pairing=rule(["02", "03"], 1, 1))
        t, u = tutorial("02"), tutorial("03", day=4)
        self.assertEqual(analyse([main])["status"], "partial")
        self.assertEqual(analyse([t])["status"], "partial")
        self.assertEqual(analyse([main, u])["status"], "feasible")
        for selection in ([main, t, u], [main, tutorial("04")],
                          [section("01"), t], [main, section("05", meetings=[slot(5)])]):
            result = analyse(selection)
            self.assertEqual(result["status"], "infeasible")
            self.assertTrue(result["conflicts"])

    def test_zero_credit_tutorial_does_not_fill_missing_main_credits(self):
        for units in ("", "?", "9" * 400):
            rows = [section("01", units=units, pairing=rule(["02"], 1, 1)), tutorial("02")]
            result = analyse(rows)
            self.assertEqual(result["unknownCredits"], ["SIM4100"])
            self.assertEqual(result["status"], "review")
            json.dumps(result, allow_nan=False)
        self.assertEqual(analyse([section("01", units="0")])["unknownCredits"], [])

    def test_multiple_reasons_for_one_pair_keep_one_conflict(self):
        result = analyse([section("01"), section("02")])
        self.assertEqual(len(result["conflicts"]), 1)
        self.assertIn("重复", result["conflicts"][0]["reason"])
        self.assertIn("周一", result["conflicts"][0]["reason"])

    def test_eligibility_and_seats_are_not_inferred(self):
        rows = [section("01", status="closed", capacity="1", enrolled="1", requirements="待核")]
        result = analyse(rows)
        self.assertEqual(result["status"], "feasible")
        self.assertTrue(any("资格" in warning for warning in result["warnings"]))
        self.assertEqual(len(solve(rows, ["SIM4100"])["plans"]), 1)


class SearchTests(unittest.TestCase):
    def test_known_optional_required_and_forbidden(self):
        main = section("01")
        rows = [main, tutorial("02"), tutorial("03", day=3), tutorial("04", day=4)]
        for low, high, expected in (
            (0, 0, [("01",)]),
            (0, 1, [("01",), ("01", "02"), ("01", "03")]),
            (1, 1, [("01", "02"), ("01", "03")]),
            (2, 2, [("01", "02", "03")]),
        ):
            main["pairing"] = rule(["02", "03"] if high else [], low, high)
            result = solve(rows, ["SIM4100"])
            self.assertEqual(result["status"], "feasible")
            self.assertEqual(number_sets(result), set(map(frozenset, expected)))
            self.assertFalse(result["truncated"])

    def test_null_unknown_and_missing_rules_do_not_choose_a_tutorial(self):
        for value in (None, {"status": "unknown"}, {}, rule(["02"], 2, 1)):
            rows = [section("01", pairing=value), tutorial("02")]
            result = solve(rows, ["SIM4100"])
            self.assertEqual(result["status"], "review")
            self.assertEqual(result["plans"][0]["numbers"], ["01"])
            pinned = solve(rows, ["SIM4100"], ["02"])
            self.assertEqual(pinned["status"], "review")
            self.assertEqual(pinned["plans"][0]["numbers"], ["01", "02"])
            self.assertIn("配对", " ".join(pinned["plans"][0]["analysis"]["warnings"]))
        text = legacy("03", "周三 10:00-11:00", "2030-01-01 - 2030-01-25")
        self.assertEqual(solve([text], ["OLD03"])["status"], "review")

    def test_locks_constrain_main_and_tutorial_without_losing_other_courses(self):
        rows = [
            section("01", pairing=rule(["03"], 1, 1)),
            section("02", pairing=rule(["04"], 1, 1)),
            tutorial("03"), tutorial("04", day=3),
            section("05", "SIM5200", meetings=[slot(5)]),
        ]
        result = solve(rows, ["SIM4100"], ["04", "04", "05"])
        self.assertEqual(number_sets(result), {frozenset(["02", "04", "05"])})
        for locks in (["01", "04"], ["01", "02"], ["03", "04"]):
            self.assertEqual(solve(rows, ["SIM4100"], locks)["status"], "infeasible")
        missing = solve(rows, ["SIM4100"], ["3"])
        self.assertEqual(missing["status"], "partial")
        self.assertFalse(missing["plans"])

    def test_missing_candidates_do_not_prove_impossibility(self):
        cases = [
            ([], []), ([], ["SIM4100"]), ([tutorial("02")], ["SIM4100"]),
            ([section("01", pairing=rule(["02"], 1, 1))], ["SIM4100"]),
            ([section("01", pairing=rule(["02"], 1, 1)), tutorial("02", "SIM4500")],
             ["SIM4100"]),
        ]
        for rows, codes in cases:
            result = solve(rows, codes)
            self.assertEqual(result["status"], "partial")
            self.assertTrue(result["warnings"])
            self.assertEqual(result["plans"], [])
        result = solve([section("01")], ["SIM4100", "SIM4500"])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["plans"][0]["numbers"], ["01"])
        self.assertIn("SIM4500", " ".join(result["warnings"]))

    def test_missing_alternative_prevents_false_exhaustion(self):
        main = section("01", pairing=rule(["02", "03"], 1, 1))
        rows = [main, tutorial("02", day=1)]
        self.assertEqual(solve(rows, ["SIM4100"])["status"], "partial")
        main["pairing"] = rule(["02"], 1, 1)
        self.assertEqual(solve(rows, ["SIM4100"])["status"], "infeasible")
        rows[1]["meetings"] = []
        self.assertEqual(solve(rows, ["SIM4100"])["status"], "review")

    def test_real_time_and_node_budgets(self):
        rows = [section("01"), section("02")]
        result = solve(rows, ["SIM4100"], timeout_ms=0)
        self.assertEqual(result["status"], "timeout")
        self.assertTrue(result["truncated"])
        self.assertEqual(result["plans"], [])
        with patch.object(planning, "_MAX_NODES", 2):
            result = solve(rows, ["SIM4100"])
        self.assertEqual(result["status"], "timeout")
        self.assertTrue(result["truncated"])
        self.assertIn("节点", " ".join(result["warnings"]))
        self.assertEqual(len(result["plans"]), 1)
        self.assertEqual(result["plans"][0]["analysis"], analyse([rows[0]]))

    def test_combinatorial_domain_is_lazy_and_bounded(self):
        numbers = [str(n) for n in range(20, 36)]
        rows = [section("01", pairing=rule(numbers, 8, 8))]
        rows.extend(tutorial(n) for n in numbers)
        with patch.object(planning, "_MAX_NODES", 4):
            result = solve(rows, ["SIM4100"])
        self.assertEqual(result["status"], "timeout")
        self.assertTrue(result["truncated"])

    def test_limit_keeps_best_not_first_and_ties_are_stable(self):
        rows = [
            section("01", meetings=[slot(1, 480, 540)]), section("03"), section("02"),
            section("00", meetings=[]),
        ]
        prefs = {"early": 540}
        best = solve(rows, ["SIM4100"], preferences=prefs, limit=1)
        self.assertEqual(best["plans"][0]["numbers"], ["02"])
        self.assertEqual(best["status"], "feasible")
        self.assertTrue(best["truncated"])
        all_plans = solve(rows[::-1], ["SIM4100"], preferences=prefs, limit=4)
        self.assertFalse(all_plans["truncated"])
        self.assertEqual([p["numbers"][0] for p in all_plans["plans"]], ["02", "03", "01", "00"])
        self.assertEqual(all_plans["plans"][0], best["plans"][0])
        self.assertEqual(all_plans["plans"][2]["analysis"]["early"], 1)

    def test_soft_preferences_and_distinct_adjacent_transfers(self):
        rows = [
            section("11", meetings=[slot(1, 480, 540)]),
            section("12", "SIM4200", meetings=[slot(1, 545, 580, room="南楼")]),
            section("13", "SIM4300", meetings=[slot(1, 580, 620, room="南楼")]),
            section("14", "SIM4400", meetings=[slot(7)]),
        ]
        strict = analyse(rows, {"gap": 60, "early": 545, "freeDays": 6})
        relaxed = analyse(rows, {"gap": 5, "early": 480, "freeDays": 5})
        self.assertEqual(strict["status"], "feasible")
        self.assertEqual((strict["early"], strict["commutes"], strict["freeDays"]), (1, 1, 5))
        self.assertEqual((relaxed["early"], relaxed["commutes"]), (0, 0))
        self.assertLess(strict["score"], relaxed["score"])
        self.assertGreater(analyse(rows, {"freeDays": 5})["score"],
                           analyse(rows, {"freeDays": 6})["score"])
        rows[0]["meetings"][0]["to"] = day_at(6)
        rows[1]["meetings"][0]["from"] = day_at(7)
        self.assertEqual(analyse(rows, {"gap": 10})["commutes"], 0)

    def test_preference_changes_top_plan_without_excluding_other_plans(self):
        rows = [section("01", meetings=[slot(1, 480, 540)]), section("02", meetings=[slot(2)]),
                section("03", "SIM4200", meetings=[slot(1)])]
        codes = ["SIM4100", "SIM4200"]
        early = solve(rows, codes, preferences={"early": 540, "freeDays": 0})
        free = solve(rows, codes, preferences={"early": 0, "freeDays": 6})
        self.assertEqual(number_sets(early), number_sets(free))
        self.assertIn("02", early["plans"][0]["numbers"])
        self.assertIn("01", free["plans"][0]["numbers"])


def random_problem(rng):
    def meetings():
        items = []
        for day in rng.sample([1, 2, 3], 1 + (rng.random() < 0.2)):
            start = rng.choice([480, 510, 540, 570])
            left = rng.randrange(0, 12)
            right = rng.randrange(left + 6, 28)  # At least one full week.
            items.append(slot(day, start, start + rng.choice([30, 60, 90]), left, right))
        return items

    codes = [f"RND{3000 + i}" for i in range(rng.randint(1, 3))]
    rows = []
    for i, code in enumerate(codes):
        numbers = [f"{i:02d}2{j}" for j in range(rng.randrange(3))]
        for n in numbers:
            rows.append(tutorial(n, code, meetings=meetings()))
        for j in range(rng.randint(1, 2)):
            allowed = rng.sample(numbers, rng.randint(0, len(numbers)))
            high = rng.randint(0, len(allowed))
            low = rng.randint(0, high)
            rows.append(section(f"{i:02d}1{j}", code, meetings=meetings(),
                                pairing=rule(allowed, low, high)))
    rng.shuffle(rows)
    locks = rng.sample([r["number"] for r in rows], min(len(rows), rng.choice([0, 0, 0, 1, 2])))
    return rows, codes, locks


def exhaustive(rows, codes, locks):
    """Independent oracle: expand the 28 days, then try every section subset."""
    events = {}
    for row in rows:
        intervals = []
        for meeting in row["meetings"]:
            for i in range(28):
                d = MONDAY + timedelta(days=i)
                if (meeting["from"] <= d.isoformat() <= meeting["to"]
                        and d.isoweekday() == meeting["day"]):
                    intervals.append((d, meeting["start"], meeting["end"]))
        events[row["number"]] = intervals

    expected = set()
    for size in range(len(codes), len(rows) + 1):
        for selection in combinations(rows, size):
            ids = frozenset(r["number"] for r in selection)
            if not ids.issuperset(locks):
                continue
            for code in codes:
                main = [r for r in selection if r["code"] == code and r["type"] == "LEC"]
                if len(main) != 1:
                    break
                chosen = {r["number"] for r in selection if r["code"] == code and r["type"] == "TUT"}
                req = main[0]["pairing"]
                if not chosen.issubset(req["class_numbers"]):
                    break
                if not req["min_select"] <= len(chosen) <= req["max_select"]:
                    break
            else:
                timeline = sorted(event for n in ids for event in events[n])
                if all(a[0] != b[0] or a[2] <= b[1] for a, b in zip(timeline, timeline[1:])):
                    expected.add(ids)
    return expected


class ExhaustiveTests(unittest.TestCase):
    def test_one_thousand_small_catalogs_against_calendar_oracle(self):
        rng = random.Random(713049)
        solved = unsolved = 0
        for case in range(1000):
            rows, codes, locks = random_problem(rng)
            with self.subTest(case=case, locks=locks):
                expected = exhaustive(rows, codes, locks)
                result = solve(rows, codes, locks, limit=1024)
                self.assertFalse(result["truncated"])
                self.assertEqual(number_sets(result), expected)
                self.assertEqual(len(result["plans"]), len(expected))
                self.assertEqual(result["status"], "feasible" if expected else "infeasible")
                if expected:
                    solved += 1
                else:
                    unsolved += 1
                index = {r["number"]: r for r in rows}
                for plan in result["plans"]:
                    selected = [index[n] for n in plan["numbers"]]
                    self.assertEqual(plan["analysis"], analyse(selected))
                    self.assertEqual(plan["analysis"]["status"], "feasible")
        self.assertGreater(solved, 0)
        self.assertGreater(unsolved, 0)
