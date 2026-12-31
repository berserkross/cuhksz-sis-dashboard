"""The catalog contract is independent of both active and archived offerings."""
import hashlib
import json
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

from dashboard import catalog, queries, versions

TOOL = "get_course_catalog"
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic-catalog.json"


class CatalogQueryTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        with self.db:
            catalog.ensure_catalog(self.db)
            catalog.save_catalog(self.db, catalog.parse_catalog(FIXTURE.read_bytes()), "file")

    def lookup(self, code="PAP1001H", scope="demo", **filters):
        return queries.on_connection(self.db, TOOL, dict(code=code, scope=scope, **filters))

    def test_independent_catalog_and_manual_locator(self):
        result = self.lookup("  paP  1001h ")
        self.assertEqual((result["code"], result["display_code"]), ("PAP1001H", "PAP 1001H"))
        self.assertEqual(result["locator"], dict(
            kind="demo_only", menu=["课程管理", "课程目录", "浏览目录"], initial="P",
            subject="PAP", number="1001H", label_hint="View Course Outline"))
        self.assertEqual((result["total"], result["limit"], result["offset"]), (2, 2, 0))
        self.assertEqual({(r["version"], r["outline"], r["units"]) for r in result["versions"]},
                         {("1", "unavailable", "2"), ("2", "available", "3")})
        self.assertEqual(result["term_mapping"], "unverified")
        self.assertIsNone(result["outline_version"])
        self.assertEqual(result["download_permission"], "not_checked")
        self.assertFalse({"term", "terms", "snapshot_id", "url"} & result.keys())
        self.assertEqual(self.lookup("PAP1001")["status"], "not_recorded")
        self.assertEqual(self.lookup("zz 003a")["locator"]["number"], "003A")
        ink, = self.lookup("INK3070")["versions"]
        self.assertEqual(ink["outline"], "unknown")
        for key in ("effective", "version", "checked_at", "requirements"):
            self.assertIsNone(ink[key])

    def test_scopes_never_substitute_for_each_other(self):
        self.assertEqual(self.lookup(scope="local")["total"], 0)
        with self.db:
            catalog.save_catalog(self.db, [dict(code="PAP1001H", title="Local synthetic marker",
                                                outline="restricted")], "sis")
        local = self.lookup(scope="local")
        item, = local["versions"]
        self.assertEqual((local["locator"]["kind"], item["outline"], item["source"]),
                         ("manual", "restricted", "sis"))
        demo = self.lookup()
        self.assertNotIn("marker", str(demo))
        self.assertEqual(self.lookup(revision_id=item["revision_id"])["status"], "revision_not_found")
        self.assertEqual(self.lookup("INK3070", revision_id=demo["versions"][0]["revision_id"])["total"], 0)

    def test_page_order_and_revision_pinning(self):
        entries = self.lookup()["versions"]
        keys = [r["revision_id"] for r in entries]
        self.assertEqual(keys, sorted(keys))
        self.assertEqual(self.lookup(limit=1)["versions"] + self.lookup(limit=1, offset=1)["versions"],
                         entries)
        after = self.lookup(offset=2)
        self.assertEqual((after["status"], after["total"], after["versions"]), ("found", 2, []))
        for row in entries:
            pinned = self.lookup(revision_id=row["revision_id"])
            self.assertEqual((pinned["total"], pinned["versions"]), (1, [row]))
        self.assertEqual(self.lookup(revision_id="0" * 64)["versions"], [])

    def test_refresh_keeps_content_key_and_status_change_does_not(self):
        item = dict(code="XY031A", title="Studio", version="a", checked_at="2030-01-01")
        with self.db:
            catalog.save_catalog(self.db, [item], "file")
        old, = self.lookup(item["code"], "local")["versions"]
        with self.db:
            catalog.save_catalog(self.db, [dict(item, checked_at="2030-01-02")], "sis")
            catalog.save_catalog(self.db, [item, dict(item, outline="available")], "file")
        new, = self.lookup(item["code"], "local", revision_id=old["revision_id"])["versions"]
        self.assertEqual(new, dict(old, source="sis", checked_at="2030-01-02"))
        self.assertEqual(self.lookup(item["code"], "local")["total"], 2)

    def test_invalid_arguments_before_connect(self):
        valid = dict(scope="demo", code="PAP1001H")
        bad = [{}, {"code": "PAP1001H"}, {"scope": "demo"}]
        for key, values in {
            "scope": ["all", True, None], "code": ["PAP10", "PAP1 001H", "PAP1001%", "ＰＡＰ1001H",
                                                    "PAP1001H\n", "XY003" + " " * 60, 123],
            "revision_id": ["a" * 63, "A" * 64, None], "limit": [0, True, 4, 2.0],
            "offset": [-1, False, 1000001],
        }.items():
            bad.extend({**valid, key: v} for v in values)
        bad.extend({**valid, key: "x"} for key in
                   ("term", "snapshot_id", "action", "synthetic", "url", "sql", "db_path", "live"))
        with patch.object(sqlite3, "connect") as connect:
            for args in bad:
                with self.subTest(args=args), self.assertRaises(queries.ArgumentError):
                    queries.execute(None, TOOL, args)
            connect.assert_not_called()

    def test_legacy_or_incompatible_schema_is_never_upgraded(self):
        for definition in ("", "CREATE TABLE catalog_entry (code TEXT)",
                           "CREATE VIEW catalog_entry AS SELECT 1 AS code"):
            db = sqlite3.connect(":memory:")
            self.addCleanup(db.close)
            db.executescript(definition)
            before = list(db.iterdump())
            with self.assertRaisesRegex(ValueError, "^本地目录不可用$"):
                queries.on_connection(db, TOOL, dict(code="XY123", scope="local"))
            self.assertEqual(list(db.iterdump()), before)

    def test_only_reads_the_catalog_in_a_single_transaction(self):
        before = list(self.db.iterdump()), self.db.total_changes
        seen = set()

        def audit(op, table, column, db, origin):
            if op == sqlite3.SQLITE_READ:
                seen.add(table)
            return sqlite3.SQLITE_OK

        self.db.set_authorizer(audit)
        try:
            with patch.object(catalog, "browse", side_effect=AssertionError), \
                    patch.object(catalog, "read_catalog", side_effect=AssertionError):
                self.lookup()
                self.lookup("CLR2010")
        finally:
            self.db.set_authorizer(None)
        self.assertEqual(seen, {"catalog_entry", "sqlite_master"})
        self.assertEqual((list(self.db.iterdump()), self.db.total_changes), before)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.execute("PRAGMA query_only").fetchone(), (0,))

    def test_tainted_row_rejects_entire_page_even_when_hash_matches(self):
        raw = self.db.execute("SELECT body FROM catalog_entry WHERE code='PAP1001H' "
                              "ORDER BY fingerprint LIMIT 1").fetchone()[0]
        for change in (dict(description="https://example.invalid/x"), dict(requirements="href=PRIVATE"),
                       dict(title="Go to /psc/PRIVATE"), dict(attachment="PRIVATE"),
                       dict(outline="approved"), dict(code="PAP1001"), dict(synthetic=False),
                       dict(title="student_id=PRIVATE"), dict(description="javascript:PRIVATE")):
            body = versions.pack({**json.loads(raw), **change})
            with self.subTest(change=change):
                self.replace_row(body, hashlib.sha256(body.encode()).hexdigest(), raw)
                try:
                    with self.assertRaisesRegex(ValueError, "^目录记录无效$"):
                        self.lookup()
                finally:
                    self.replace_row(raw, hashlib.sha256(raw.encode()).hexdigest(), body)

    def replace_row(self, text, digest, previous):
        with self.db:
            cursor = self.db.execute("UPDATE catalog_entry SET body=?, fingerprint=? WHERE body=?",
                                     (text, digest, previous))
        self.assertEqual(cursor.rowcount, 1)

    def test_invalid_evidence_never_becomes_no_results(self):
        for field, bad in (("fingerprint", "f" * 64), ("body", "{"), ("body", "x" * 196609),
                           ("checked_at", "not a date"), ("source", "sis")):
            with self.subTest(field=field):
                original = self.db.execute(f"SELECT {field} FROM catalog_entry WHERE code='INK3070'").fetchone()[0]
                statement = f"UPDATE catalog_entry SET {field}=? WHERE code='INK3070'"
                with self.db:
                    self.db.execute(statement, (bad,))
                try:
                    with self.assertRaisesRegex(ValueError, "^目录记录无效$"):
                        self.lookup("INK3070")
                finally:
                    with self.db:
                        self.db.execute(statement, (original,))

    def test_bounded_page_preserves_long_unicode(self):
        rows = [dict(code="ZZ123", title="Data: Studio", version=str(i), description="𠀀" * 16384,
                     requirements="𠀀" * 16384, synthetic=True) for i in range(4)]
        with self.db:
            catalog.save_catalog(self.db, rows, "file")
        result = self.lookup("ZZ123", limit=3)
        self.assertEqual((len(result["versions"]), result["total"]), (3, 4))
        self.assertEqual(result["versions"][0]["description"], rows[0]["description"])
        self.assertLess(len(versions.pack(result).encode()), 1024 * 1024)

    def test_legacy_navigation_text_is_not_a_locator(self):
        # Syntactically valid imports can contain sensitive navigation hints.
        for i, text in enumerate(("ICSID=TEST_ONLY", "ICAction=TEST_ONLY", "PS_TOKEN=TEST_ONLY",
                                  "/folder/example.pdf", "see [link](/materials/example)",
                                  "attachment=TEST_ONLY", "JSESSIONID=TEST_ONLY", "view outline.docx")):
            code = f"ZZX{9100 + i}"
            with self.db:
                catalog.save_catalog(self.db, [dict(code=code, synthetic=True, title="Studio",
                                                    description=text)], "file")
            with self.subTest(case=i), self.assertRaisesRegex(ValueError, "^目录记录无效$"):
                self.lookup(code)
        plain = "Data: A/B/C, theory/practice, LEC / TUT, 2026/27"
        with self.db:
            catalog.save_catalog(self.db, [dict(code="ZZX9900", synthetic=True,
                                                title="Studio", description=plain)], "file")
        self.assertEqual(self.lookup("ZZX9900")["versions"][0]["description"], plain)
