"""Independent, invented snapshots for the offline JSON importer."""

import json
import unittest
from datetime import date

from dashboard.importers import parse_json


def encode(value):
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


def static_snapshot():
    return {
        "term_code": "0102", "term": "Imaginary term", "snapshot_date": "2041-02-05",
        "provenance": {"source": "Synthetic art classes", "url": "not-for-export"},
        "subjects": ["ZZ", "ZZ"], "count": 1,
        "courses": [{
            "code": "zz \t 0007x", "title": "纸雕", "subject": "ZZ", "catalog": "0007X",
            "detail": {
                "sample_section": "W01-LEC(0018)", "units": 1.5, "description": "折纸",
                "requirements_text": "限工坊成员", "capacity": 42, "enrolled": 6,
                "class_dates": "02/15/2041 - 04/25/2041",
                "components": [{"type": "LEC", "label": "主课", "required": True,
                                "hidden": "not-for-export"}],
            },
            "sections": [
                {"class_number": "0018", "section": "W01", "type": "LEC",
                 "instructor": "纸艺老师", "room": "工坊甲", "status": "Closed",
                 "meetings": [{"day": "We", "start": "09:00", "end": "10:15"}]},
                {"class_number": "0019", "section": "W02", "type": "LEC",
                 "status": "", "meetings": [{"day": "Su", "start": "14:00", "end": "15:00"}]},
            ],
        }],
    }


def v3_snapshot():
    return {
        "schema_version": 3, "term": "0102", "term_label": "Imaginary term",
        "source": "Synthetic workshop", "subjects": ["ZZ", "zz"],
        "collected_at": "2041-02-05T10:00:00+08:00",
        "per_subject": {"ZZ": {"at": "2041-02-05T09:55:00+08:00"}},
        "offerings": [{
            "course": {"course_code": "zz 0007x", "title": "纸雕", "units": 0,
                       "enrollment_requirements": {"raw_text": "需自备彩纸",
                                                   "private": "not-for-export"}},
            "sections": [
                {"class_number": "0001", "section": "W01", "component": "LEC",
                 "kind": "lecture", "status": "开放", "capacity": 10, "enrolled": 0,
                 "meetings": [{"weekdays": [1, 6], "start_minutes": 530, "end_minutes": 600,
                               "start_date": "2041-02-16", "end_date": "2041-04-15",
                               "room": "工坊乙", "instructor": "蓝老师"},
                              {"weekdays": [], "start_minutes": None, "end_minutes": None,
                               "room": "工坊丙", "instructor": "白老师"}],
                 "tutorial_selection": {"status": "known", "class_numbers": ["0002"],
                                        "min_select": 0, "max_select": 1}},
                {"class_number": "0002", "section": "T01", "component": "TUT",
                 "kind": "tutorial", "status": "Waitlist", "capacity": None, "meetings": []},
            ],
        }],
    }


class ImportTests(unittest.TestCase):
    def test_public_contract(self):
        for doc, fmt in ((static_snapshot(), "static"), (v3_snapshot(), "v3")):
            with self.subTest(fmt=fmt):
                out = parse_json(b"\xef\xbb\xbf" + encode(doc), "0102")
                self.assertEqual(set(out), set(
                    "term label source format observed subjects rows synthetic warnings courses".split()))
                self.assertEqual(out["format"], fmt)
                self.assertEqual(out["term"], "0102")
                self.assertEqual(out["subjects"], ["ZZ"])
                self.assertTrue(out["synthetic"])
                self.assertTrue(all(isinstance(w, str) for w in out["warnings"]))
                self.assertEqual(list(out["courses"]), ["ZZ0007X"])
                self.assertNotIn(b"not-for-export", encode(out))
                for r in out["rows"]:
                    self.assertEqual(r["code"], "ZZ0007X")
                    self.assertEqual(r["display_code"], out["courses"][r["code"]]["display_code"])
                    for field in ("code title number section type status enrolled capacity teachers "
                                  "rooms time dates units seen requirements").split():
                        self.assertIsInstance(r[field], str)

    def test_representative_only(self):
        out = parse_json(encode(static_snapshot()))
        self.assertEqual(out["observed"], "2041-02-05")
        info = out["courses"]["ZZ0007X"]
        self.assertEqual(info["description"], "折纸")
        self.assertTrue(info["components"][0]["required"])
        a, b = out["rows"]
        self.assertEqual((a["number"], a["units"], a["requirements"]), ("0018", "1.5", "限工坊成员"))
        self.assertEqual((a["raw_status"], a["status"]), ("Closed", "closed"))
        self.assertEqual((a["teachers"], a["rooms"]), ("纸艺老师", "工坊甲"))
        self.assertEqual(a["meetings"], [{"day": 3, "start": 540, "end": 615, "room": "工坊甲",
                                          "from": "2041-02-15", "to": "2041-04-25"}])
        self.assertEqual(b["meetings"][0]["day"], 7)
        self.assertEqual(b["status"], "unknown")
        self.assertIsNone(b["pairing"])
        for k in ("dates", "requirements", "capacity", "enrolled", "teachers", "rooms"):
            self.assertEqual(b[k], "")
        self.assertEqual(b["meetings"][0]["from"], "")
        self.assertEqual(b["meetings"][0]["to"], "")

    def test_structured_meetings_and_pairing(self):
        doc = v3_snapshot()
        out = parse_json(encode(doc))
        a, b = out["rows"]
        self.assertEqual(out["observed"], doc["collected_at"])
        self.assertEqual(a["seen"], doc["per_subject"]["ZZ"]["at"])
        self.assertEqual((a["status"], b["status"]), ("open", "waitlist"))
        self.assertEqual((a["capacity"], a["enrolled"], a["units"]), ("10", "0", "0"))
        self.assertEqual((b["capacity"], b["enrolled"]), ("", ""))
        self.assertEqual(a["requirements"], "需自备彩纸")
        self.assertEqual(a["teachers"], "蓝老师 | 白老师")
        self.assertEqual([m["day"] for m in a["meetings"]], [1, 6])
        self.assertEqual(a["meetings"][1], {"day": 6, "start": 530, "end": 600, "room": "工坊乙",
                                            "from": "2041-02-16", "to": "2041-04-15"})
        self.assertIn("周一 08:50 - 10:00", a["time"])
        self.assertTrue(a["unknown_time"])
        self.assertEqual(b["meetings"], [])
        self.assertEqual(a["pairing"], doc["offerings"][0]["sections"][0]["tutorial_selection"])
        self.assertIsNone(b["pairing"])

    def test_unknown_is_not_zero_or_open(self):
        doc = v3_snapshot()
        del doc["collected_at"], doc["per_subject"]
        item = doc["offerings"][0]
        item["course"]["units"] = None
        item["sections"][0].update(status=None, tutorial_selection={"status": "unknown"})
        out = parse_json(encode(doc))
        date.fromisoformat(out["observed"])
        self.assertTrue(any("导入日期" in w for w in out["warnings"]))
        a = out["rows"][0]
        self.assertEqual((a["seen"], a["units"], a["raw_status"]), ("", "", ""))
        self.assertEqual(a["status"], "unknown")
        self.assertEqual(a["pairing"]["status"], "unknown")
        self.assertIsNone(a["pairing"]["min_select"])

    def test_missing_static_detail(self):
        doc = static_snapshot()
        del doc["courses"][0]["detail"]
        a, b = parse_json(encode(doc))["rows"]
        self.assertEqual(a["units"], "")
        self.assertTrue(all(not row["dates"] for row in (a, b)))

    def test_invalid_representative_and_excessive_units(self):
        for change in ({"sample_section": "W01-LEC(0019)"}, {"units": "0." + "1" * 4096}):
            doc = static_snapshot()
            doc["courses"][0]["detail"].update(change)
            with self.assertRaises(ValueError):
                parse_json(encode(doc))

    def test_explicit_zero_selection_is_known(self):
        doc = v3_snapshot()
        rule = dict(status="known", min_select=0, max_select=0, class_numbers=[])
        doc["offerings"][0]["sections"][0]["tutorial_selection"] = rule
        self.assertEqual(parse_json(encode(doc))["rows"][0]["pairing"], rule)

    def test_reject_ambiguous_or_wrong_term(self):
        for doc in (static_snapshot(), v3_snapshot()):
            with self.assertRaisesRegex(ValueError, "学期"):
                parse_json(encode(doc), "0103")
        for k, value in (("schema_version", 4), ("schema_version", 3.0), ("schema_version", True),
                         ("term", "010"), ("term", 102), ("courses", []),
                         ("collected_at", "2041-02-29"), ("synthetic", "true")):
            with self.subTest(k=k), self.assertRaises(ValueError):
                parse_json(encode({**v3_snapshot(), k: value}))
        for patch in ({"count": 2}, {"schema_version": 3}, {"term_code": "000a"}):
            with self.assertRaises(ValueError):
                parse_json(encode({**static_snapshot(), **patch}))

    def test_reject_repeated_identifiers(self):
        doc = v3_snapshot()
        second = v3_snapshot()["offerings"][0]
        second["course"]["course_code"] = "ZZ0007X"
        second["sections"] = [dict(second["sections"][1], class_number="0812")]
        doc["offerings"].append(second)
        with self.assertRaisesRegex(ValueError, "课程代码重复"):
            parse_json(encode(doc))
        second["course"]["course_code"] = "ZZ0007Y"
        second["sections"][0]["class_number"] = "0001"
        with self.assertRaisesRegex(ValueError, "重复"):
            parse_json(encode(doc))

    def test_pairing_must_be_local_and_valid(self):
        for patch in ({"class_numbers": ["0001"]}, {"class_numbers": ["0099"]},
                      {"class_numbers": ["0002", "0002"]}, {"class_numbers": [2]},
                      {"min_select": -1}, {"max_select": 2}, {"min_select": True},
                      {"status": "unknown"}, {"status": "invalid"}):
            doc = v3_snapshot()
            doc["offerings"][0]["sections"][0]["tutorial_selection"].update(patch)
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                parse_json(encode(doc))
        doc = v3_snapshot()
        tut = doc["offerings"][0]["sections"].pop()
        doc["offerings"].insert(0, {"course": {"course_code": "ZZ0007Y", "title": "剪纸"},
                                    "sections": [tut]})
        with self.assertRaisesRegex(ValueError, "配对"):
            parse_json(encode(doc))

    def test_reject_invalid_fields(self):
        for k, v in (("weekdays", [True]), ("weekdays", [8]), ("weekdays", [1, 1]),
                     ("start_minutes", -1), ("end_minutes", 530), ("end_minutes", 1440),
                     ("start_date", "2041-02-30"), ("end_date", "2041-01-01")):
            doc = v3_snapshot()
            doc["offerings"][0]["sections"][0]["meetings"][0][k] = v
            with self.subTest(k=k), self.assertRaises(ValueError):
                parse_json(encode(doc))
        for k, v in (("class_number", 1), ("capacity", -1), ("enrolled", True),
                     ("section", ""), ("status", {}), ("meetings", "bad")):
            doc = static_snapshot()
            doc["courses"][0]["sections"][1][k] = v
            with self.subTest(k=k), self.assertRaises(ValueError):
                parse_json(encode(doc))

    def test_bad_input_never_echoed(self):
        valid = encode(v3_snapshot())
        for raw in (b'{"term":"marker",' + valid[1:], b'{"marker":NaN}', b'{"marker":1e9999}',
                    b"\xffmarker", b"[" * 1500 + b"marker", b'{"marker":"\\ud800"}',
                    b'{"marker":', b'{"__proto__":"marker"}', b"null", b"[]",
                    b"x" * (12 * 1024 * 1024 + 1)):
            with self.assertRaises(ValueError) as caught:
                parse_json(raw)
            self.assertNotIn("marker", str(caught.exception))
        with self.assertRaisesRegex(ValueError, "复杂"):
            parse_json(b"[" + b"[]," * 250000 + b"[]]")
        for value in ("marker\x00", "marker<script>", "marker" * 800):
            doc = v3_snapshot()
            doc["offerings"][0]["course"]["title"] = value
            with self.assertRaises(ValueError) as caught:
                parse_json(encode(doc))
            self.assertNotIn("marker", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
