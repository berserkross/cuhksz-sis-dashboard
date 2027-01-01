"""Synthetic client calls only, without a client, database or saved transcript."""
from io import BytesIO
import json
import unittest

from dashboard.mcp import MAX_INPUT
from scripts.check_client_trace import check, main


def call(name, **args):
    return dict(name=name, args=args)


def example():
    codes = ("PAP 1001H", "INK3070", "CLR2010")
    a, b, c = ["0001", "0002"], ["0001", "0002", "0003"], ["0001"]
    calls = [
        call("list_terms", term="演示 0190"),
        *(call("search_classes", snapshot_id=2, code=code) for code in codes),
        call("get_section", snapshot_id=2, number="0002"),
        call("diff_snapshots", before=1, after=2, group="weekly"),
        *(call("compare_plans", snapshot_id=2, left=x, right=y, early=600, gap=30, freeDays=6)
          for x, y in ((a, b), (a, c), (b, c))),
        *(call("get_course_catalog", code=code.replace(" ", ""), scope="demo")
          for code in codes),
    ]
    return dict(tools=sorted({item["name"] for item in calls}), skill=True, calls=calls)


class ClientTraceTests(unittest.TestCase):
    def test_repeats_reordering_and_reverse_comparison(self):
        trace = example()
        calls = trace["calls"]
        trace["tools"].reverse()
        calls[0] = call("list_terms", limit=10)
        calls[1]["args"]["code"] = "  pap  1001h "
        args = calls[6]["args"]
        args["left"], args["right"] = args["right"], args["left"]
        calls[1:] = reversed(calls[1:])
        calls.extend(calls[1:])
        check(trace)

    def test_every_observation_is_required_and_terms_come_first(self):
        for index in range(len(example()["calls"])):
            trace = example()
            trace["calls"].pop(index)
            with self.subTest(index=index), self.assertRaises(ValueError):
                check(trace)
        trace = example()
        trace["calls"].reverse()
        with self.assertRaises(ValueError):
            check(trace)

    def test_extra_search_on_active_snapshot_fails_even_after_complete_run(self):
        trace = example()
        trace["calls"].append(call("search_classes", snapshot_id=1, code="PAP1001H"))
        with self.assertRaises(ValueError):
            check(trace)

    def test_ungrouped_diff_does_not_prove_weekly(self):
        trace = example()
        trace["calls"][5] = call("diff_snapshots", before=1, after=2)
        with self.assertRaises(ValueError):
            check(trace)

    def test_bad_repeats_cannot_hide_behind_valid_calls(self):
        trace = example()
        for index, changes in [
            (0, dict(term="0190")), (1, dict(snapshot_id=2.0)), (1, dict(snapshot_id="2")),
            (1, dict(code="PAP1001")), (1, dict(term="演示 0190")),
            (4, dict(snapshot_id=1)), (4, dict(number="2")), (4, dict(number=2)),
            (5, dict(before=2, after=1)), (5, dict(before=True)),
            (6, dict(snapshot_id=1)), (6, dict(early=540)), (6, dict(gap=10)),
            (7, dict(freeDays=2)), (7, dict(right=["1"])), (7, dict(right=["0001", "0001"])),
            (9, dict(scope="local")), (9, dict(snapshot_id=2)),
        ]:
            item = trace["calls"][index]
            extra = call(item["name"], **dict(item["args"], **changes))
            with self.subTest(index=index, changes=changes), self.assertRaises(ValueError):
                check(dict(trace, calls=trace["calls"] + [extra]))

    def test_explicit_codes_fixed_snapshot_and_distinct_pairs(self):
        for index in (1, 4, 6):
            trace = example()
            args = trace["calls"][index]["args"]
            del args["snapshot_id"]
            args["term"] = "演示 0190"
            with self.subTest(index=index), self.assertRaises(ValueError):
                check(trace)
        trace = example()
        trace["calls"][1] = call("search_classes", snapshot_id=2, q="PAP1001H")
        with self.assertRaises(ValueError):
            check(trace)
        trace = example()
        trace["calls"][7] = trace["calls"][6]
        with self.assertRaises(ValueError):
            check(trace)

    def test_strict_envelope_and_tool_discovery(self):
        trace = example()
        tools = trace["tools"]
        for changes in [dict(skill=1), dict(skill=False), dict(text="private"), dict(calls=[]),
                        dict(tools=tools[:-1]), dict(tools=tools[1:] + tools[1:2]),
                        dict(tools=[{}] + tools[1:]), dict(tools=["mcp__sis__x"] + tools[1:])]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                check(dict(trace, **changes))
        for extra in [None, call("write"), call("mcp__sis__list_terms"), dict(name="list_terms"),
                      dict(name="list_terms", args=[]), dict(call("list_terms"), result="private")]:
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                check(dict(trace, calls=trace["calls"] + [extra]))

    def test_stdin_is_bounded_strict_json_and_never_echoed(self):
        data = json.dumps(example()).encode()
        output = BytesIO()
        self.assertEqual(main([], stdin=BytesIO(data.ljust(MAX_INPUT)), stdout=output), 0)
        self.assertEqual(json.loads(output.getvalue()), {"ok": True})
        for argv, raw in [
            (["private"], data), ([], b"private"), ([], b"\xffprivate"), ([], data + data),
            ([], b"[]"), ([], b"{}"), ([], b"null"),
            ([], data.replace(b'"skill": true', b'"skill": "private", "skill": true')),
            ([], data.replace(b"PAP 1001H", b"private")), ([], data.ljust(MAX_INPUT + 1)),
        ]:
            output = BytesIO()
            self.assertEqual(main(argv, stdin=BytesIO(raw), stdout=output), 2)
            self.assertIn("error", json.loads(output.getvalue()))
            self.assertNotIn(b"private", output.getvalue())
