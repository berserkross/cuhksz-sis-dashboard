"""Synthetic catalog exports, visible DOM doubles and in-memory SQLite only."""

import json
import re
import sqlite3
import unittest

from dashboard import catalog, versions


def encoded(value):
    return json.dumps(value, ensure_ascii=False).encode()


def sample(code="ZZQ 8100X", title="Synthetic Studio", **fields):
    return dict(code=code, title=title, **fields)


class CatalogCase(unittest.TestCase):
    def fails(self, reason, func, *args, **kwargs):
        with self.assertRaises(catalog.CatalogError) as caught:
            func(*args, **kwargs)
        self.assertEqual(caught.exception.code, reason)
        self.assertEqual(str(caught.exception), catalog._MESSAGES[reason])
        self.assertNotIn("sensitive", str(caught.exception))


class Files(CatalogCase):
    def test_map_without_term_is_allowlisted(self):
        doc = {"ZZQ 8100X": {
            "units_raw": "2.00", "units": 2.0, "course_code": "zzq8100x",
            "title": "Synthetic Studio", "description": "练习", "checked_at": "2099-03-05",
            "enrollment_requirements": {"raw_text": "先修 ZZQ 8100", "parse_status": "ok",
                                        "prerequisite": ["sensitive"], "corequisite": [],
                                        "exclusion": [], "restrictions": []},
            "extra": "sensitive", "term": "sensitive", "source": "sis"}}
        result = catalog.parse_catalog(b"\xef\xbb\xbf" + encoded(doc))
        self.assertEqual(result, [dict(
            code="ZZQ8100X", display_code="ZZQ 8100X", title="Synthetic Studio",
            description="练习", requirements="先修 ZZQ 8100", units="2.0",
            checked_at="2099-03-05", version="", effective="", outline="unknown", synthetic=False)])
        doc["ZZQ 8100X"].update(units=None, units_raw="1.00 - 3.00")
        self.assertEqual(catalog.parse_catalog(encoded(doc))[0]["units"], "1.00 - 3.00")

    def test_list_versions_and_explicit_demo_marker(self):
        items = [sample(version=i, outline=status, effective_date=f"2099-01-0{i}")
                 for i, status in enumerate(("available", "unavailable", "restricted"), 1)]
        records = catalog.parse_catalog(encoded(items))
        self.assertEqual([v["version"] for v in records], ["1", "2", "3"])
        self.assertFalse(any(v["synthetic"] for v in records))
        self.assertEqual(records[2]["effective"], "2099-01-03")
        self.assertEqual(records[2]["outline"], "restricted")
        demo = dict(synthetic=True, entries=items)
        self.assertTrue(all(v["synthetic"] for v in catalog.parse_catalog(encoded(demo))))
        items[0]["synthetic"] = False
        self.fails("schema", catalog.parse_catalog, encoded(demo))

    def test_decoder_limits_unsafe_text_and_structure(self):
        for bad in (b"\xff", b"[", b'{"x":1,"x":2}', b'{"__proto__":0}', b'[NaN]',
                    b'[],"other":[]', b'[{"code":"ZZQ8100","title":"a","title":"b"}]',
                    encoded([None]), encoded([sample(description="<div>")]),
                    encoded([sample(title="authorization" + ": sensitive")]),
                    encoded([sample(checked_at="2099-02-29")]), encoded([sample(units=True)]),
                    encoded([sample(outline="sensitive")]), encoded([sample(synthetic="false")]),
                    encoded([sample(enrollment_requirements=[])]), encoded([sample(code="8100")]),
                    encoded([sample(title="   ")]), encoded([sample(version={})])):
            self.fails("schema", catalog.parse_catalog, bad)
        for raw in (b"", b"   ", b"[]", b"{}"):
            self.fails("empty", catalog.parse_catalog, raw)
        self.fails("limit", catalog.parse_catalog, encoded([{}] * 20001))
        self.fails("mismatch", catalog.parse_catalog, encoded({"ZZQ8100": sample()}))
        self.fails("mismatch", catalog.parse_catalog, encoded([sample(display_code="ZZQ8100")]))
        self.fails("mismatch", catalog.parse_catalog,
                   encoded({"ZZQ8100X": sample(), "zzq 8100x": sample()}))


class Database(CatalogCase):
    def setUp(self):
        db = self.db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        versions.migrate(db)
        catalog.ensure_catalog(db)
        db.commit()

    def snapshot(self, term, identity, *entries, active=True):
        db = self.db
        sid = db.execute("INSERT INTO snapshot VALUES(NULL,?,?,?,?,?)",
                         (term, str(db.total_changes), "", len(entries), len(entries))).lastrowid
        db.execute("INSERT INTO snapshot_meta(snapshot_id, identity) VALUES(?,?)", (sid, identity))
        for item in entries:
            code = item["code"].replace(" ", "")
            db.execute("INSERT OR IGNORE INTO course VALUES(?)", (code,))
            db.execute("INSERT INTO offering VALUES(?,?,?)", (sid, code, versions.pack(item)))
        if active:
            db.execute("INSERT INTO active_snapshot VALUES(?,?)", (term, sid))
        return sid

    def test_transaction_and_version_ownership(self):
        db = self.db
        db.execute("BEGIN")
        catalog.ensure_catalog(db)
        catalog.save_catalog(db, [sample()], "file")
        self.assertTrue(db.in_transaction)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (2,))
        db.rollback()
        self.assertEqual(catalog.browse(db)["total"], 0)
        self.assertEqual(catalog.browse(db)["subjects"], [])
        with sqlite3.connect(":memory:") as bare:
            catalog.ensure_catalog(bare)
            self.assertEqual(bare.execute("PRAGMA user_version").fetchone(), (0,))
            self.assertEqual(catalog.browse(bare)["rows"], [])
        bare.close()

    def test_preserve_history_refresh_only_newer_observations(self):
        item = sample(checked_at="2099-01-01T10:00:00+08:00", version="a", unknown="sensitive")
        save = lambda rows, source="file": catalog.save_catalog(self.db, rows, source)
        self.assertEqual(save([item]), dict(count=1, added=1, updated=0))
        self.assertEqual(save([item]), dict(count=1, added=0, updated=0))
        later = dict(item, checked_at="2099-01-01T03:00:00Z")
        self.assertEqual(save([later], "sis")["updated"], 1)
        self.assertEqual(save([item])["updated"], 0)
        self.assertEqual(save([dict(item, version="b"), dict(item, title="Correction"),
                               dict(item, effective="2099-01-01")])["added"], 3)
        row, = catalog.browse(self.db)["rows"]
        self.assertEqual(len(row["versions"]), 4)
        self.assertEqual(row["versions"][0]["source"], "sis")
        self.assertEqual(row["versions"][0]["checked_at"], later["checked_at"])
        self.assertNotIn("sensitive", str(self.db.execute("SELECT * FROM catalog_entry").fetchall()))
        self.assertEqual(row["terms"], [])
        self.assertEqual(row["origin"], "catalog")

    def test_scoped_union_includes_unoffered_and_offering_only_courses(self):
        db = self.db
        catalog.save_catalog(db, [sample(), sample("ZZQ 8222"), sample(title="Demo", synthetic=True),
                                  sample("ZZD 7000", synthetic=True)], "file")
        self.snapshot("A", "file", sample(), sample("ZZR 8200", title="Offering", units="3"))
        self.snapshot("B", "browser", sample(title="Snapshot"))
        archived = self.snapshot("B", "file", sample("ZZS 8500"), active=False)
        self.snapshot("C", "demo", sample(title="Demo section"), sample("ZZD 7001"))
        self.snapshot("D", "legacy", sample("ZZR 8200", title="New", extra="sensitive"))
        real = catalog.browse(db)
        self.assertEqual(real["subjects"], ["ZZQ", "ZZR"])
        self.assertFalse(real["synthetic"])
        linked, standalone, local = real["rows"]
        self.assertEqual((linked["title"], linked["terms"]), ("Synthetic Studio", ["B", "A"]))
        self.assertEqual(standalone["terms"], [])
        self.assertEqual((local["title"], local["origin"], local["versions"]), ("New", "offering", []))
        self.assertEqual(local["terms"], ["D", "A"])
        self.assertNotIn("sensitive", str(real))
        demo = catalog.browse(db, synthetic=True)
        self.assertTrue(demo["synthetic"])
        self.assertEqual(demo["subjects"], ["ZZD", "ZZQ"])
        self.assertEqual(demo["rows"][-1]["terms"], ["C"])
        self.assertEqual(demo["rows"][-1]["title"], "Demo")
        self.assertEqual(catalog.browse(db, q="Demo")["total"], 0)
        self.assertEqual(catalog.browse(db, q="Synthetic Studio", code="ZZQ8100X",
                                        synthetic=True)["total"], 0)
        db.execute("UPDATE active_snapshot SET snapshot_id=? WHERE term='B'", (archived,))
        db.row_factory = sqlite3.Row
        self.assertEqual(catalog.browse(db, code="zzq 8100X")["rows"][0]["terms"], ["A"])
        self.assertEqual(catalog.browse(db, code="ZZS8500")["total"], 1)

    def test_search_pagination_and_validation(self):
        db = self.db
        catalog.save_catalog(db, [sample(description="独立样例"), sample("ZZQ 8100", version="1"),
                                  sample("ZZR 8100", requirements="100% practice")], "file")
        self.assertEqual(catalog.browse(db, q="zzq 81")["total"], 2)
        self.assertEqual(catalog.browse(db, q="%")["total"], 1)
        self.assertEqual(catalog.browse(db, q="独立")["total"], 1)
        self.assertEqual(catalog.browse(db, code="ZZQ8100")["total"], 1)
        hit = catalog.browse(db, subject="zzq", offset=1, limit=1)
        self.assertEqual((hit["total"], hit["rows"][0]["code"]), (2, "ZZQ8100X"))
        self.assertEqual(catalog.browse(db, offset=100)["rows"], [])
        for kwargs in ({"offset": -1}, {"limit": 0}, {"limit": True}, {"subject": "Q%"},
                       {"code": "any"}, {"synthetic": "0"}):
            self.fails("schema", catalog.browse, db, **kwargs)
        self.fails("schema", catalog.save_catalog, db, [sample()], "other")
        self.fails("mismatch", catalog.save_catalog, db, [sample(synthetic=True)], "sis")
        self.fails("empty", catalog.save_catalog, db, [], "file")
        self.fails("schema", catalog.save_catalog, db, [sample("ZZW 9000"), {}], "file")
        self.assertEqual(catalog.browse(db)["total"], 3)

    def test_actual_snapshot_writer_and_demo_csv(self):
        def install(code, term):
            row = dict(code=code, title="Local only", number="27", type="Lecture",
                       section="L01", units="2")
            raw = (",".join(versions.FIELDS) + "\n" +
                   ",".join(row.get(key, "") for key in versions.FIELDS)).encode()
            with self.db:
                versions.install(self.db, versions.prepare(raw, term), "version", None)

        install("ZZQ8100X", "Synthetic-A")
        install("DEMO8100X", "Synthetic-B")
        self.assertEqual(catalog.browse(self.db)["subjects"], ["ZZQ"])
        demo = catalog.browse(self.db, synthetic=True)
        self.assertEqual(demo["subjects"], ["DEMO"])
        self.assertEqual(demo["rows"][0]["terms"], ["Synthetic-B"])
        self.assertEqual(demo["rows"][0]["units"], "2")



class DOM:
    """Tiny sync locator double. No URL, scripting, account or document APIs."""
    def __init__(self, tag="page", key="", text="", **attrs):
        self.tag, self.text = tag, text
        self.attrs = {"id": key, **attrs}
        self.parent = None
        self.children = []
        self.clicked = None

    def add(self, *args, **kwargs):
        child = DOM(*args, **kwargs)
        child.parent = self
        self.children.append(child)
        return child

    def visible(self):
        for child in self.children:
            if not child.attrs.get("hidden"):
                yield child
                yield from child.visible()

    def matches(self, rule):
        assert rule.endswith(":visible")
        rule = rule.removesuffix(":visible")
        if rule.startswith("#"):
            return self.attrs["id"] == rule[1:]
        if rule.startswith("."):
            return self.attrs.get("cls") == rule[1:]
        if rule == 'iframe[name="TargetContent"]':
            return self.tag == "iframe" and self.attrs["name"] == "TargetContent"
        if rule == "img[alt]":
            return self.tag == "img" and "alt" in self.attrs
        field = re.fullmatch(r'(\w*)\[id\^="(\w+)"\]', rule)
        if field:
            return (not field[1] or field[1] == self.tag) and self.attrs["id"].startswith(field[2])
        return self.tag == rule

    def locator(self, selector):
        if selector == "xpath=ancestor::tr[1]":
            p = self.parent
            while p and p.tag != "tr":
                p = p.parent
            return Nodes([p] if p else [])
        if selector == catalog._VALUE_CELL:
            assert self.tag == "td"
            cells = self.parent.children
            i = cells.index(self) + 1
            return Nodes(cells[i:i + 1])
        return Nodes([x for x in self.visible() if any(x.matches(s) for s in selector.split(", "))])

    def get_by_text(self, pattern):
        return Nodes([x for x in self.visible() if pattern.search(x.text)])


class Nodes:
    def __init__(self, items):
        self.items = items

    def count(self):
        return len(self.items)

    def nth(self, i):
        return Nodes(self.items[i:i + 1])

    @property
    def first(self):
        return self.nth(0)

    def single(self):
        node, = self.items
        return node

    def filter(self, *, has_text=None, visible=False):
        return Nodes([n for n in self.items
                      if (not has_text or has_text.search(n.attrs.get("all_text", n.text)))
                      and (not visible or not n.attrs.get("hidden"))])

    def locator(self, selector):
        return self.single().locator(selector)

    def get_by_text(self, pattern):
        return self.single().get_by_text(pattern)

    def all_inner_texts(self):
        return [x.text for x in self.items]

    def inner_text(self, *, timeout):
        node = self.single()
        assert node.tag not in ("input", "form", "iframe", "page")
        return node.text

    def get_attribute(self, name, *, timeout):
        assert name in ("id", "alt", "aria-disabled", "aria-expanded", "target", "download")
        return self.single().attrs.get(name)

    def wait_for(self, *, state, timeout):
        if bool(self.items) != (state == "visible"):
            raise TimeoutError("sensitive browser diagnostic")

    def click(self, *, timeout):
        self.single().clicked()


class Page(DOM):
    def __init__(self, framed=True, hook=lambda page, step: None):
        super().__init__()
        self.framed = framed
        self.hook = hook
        self.actions = []
        self.render("start")

    def frame_locator(self, selector):
        assert self.locator(selector).count() == 1
        return self.root

    def render(self, step):
        if step != "start":
            self.actions.append(step)
        self.children.clear()
        if self.framed:
            self.add("iframe", name="TargetContent")
            self.add("iframe", name="TargetContent", hidden=True)
        root = self.root = DOM() if self.framed else self
        root.add("div", text="Session expired", hidden=True)
        root.add("input", "unrelated")
        for name in ("Enroll", "Cart", "Apply", "Download"):
            root.add("a", name, name).clicked = lambda: self.actions.append("forbidden")
        if step != "detail":
            self.banner = root.add("h1", text="Browse Course Catalog")
            root.add("a", "DERIVED_SSS_BCC_SSR_ALPHANUM$0", "A")
            self.letter = root.add("a", "DERIVED_SSS_BCC_SSR_ALPHANUM_26", "Z")
            self.letter.clicked = lambda: self.render("letter")
        if step in ("letter", "expand"):
            for i, subject in enumerate(("ZZQA", "ZZQ")):
                row = root.add("tr")
                toggle = row.add("a", "DERIVED_SSS_BCC_SSR_EXPAND_COLLAPS$" + str(i))
                toggle.add("img", alt="Collapse" if step == "expand" and i else "Expand")
                row.add("td", text=subject + " - Synthetic")
                toggle.clicked = lambda: self.actions.append("forbidden")
            self.toggle = toggle
            toggle.clicked = lambda: self.render("expand")
        if step == "expand":
            for i, number in enumerate(("8100", "8100XX", "8100X")):
                row = root.add("tr")
                self.number = row.add("span", "CRSE_NBR$" + str(i), number)
                self.title = row.add("a", "CRSE_TITLE$" + str(i), "Synthetic Studio")
                self.title.clicked = lambda: self.actions.append("forbidden")
            self.title.clicked = lambda: self.render("detail")
        if step == "detail":
            self.heading = root.add("h2", "DERIVED_CRSECAT_DESCR200", "ZZQ 8100X - Synthetic Studio")
            self.version = self.add_version("1")
        self.hook(self, step)

    def add_version(self, label):
        row = self.root.add("tr")
        for key, value in (("Description", "Studio exercises"), ("Units", "2.00"),
                           ("Enrollment Requirements", "Prior practice"), ("Version", label),
                           ("Effective Date", "2099-01-01")):
            row.add("td", text=key)
            row.add("td", text=value)
        self.outline = row.add("a", "CUSZ_SAA_DVW_SSR_RSLT_OUTCOME$" + label, "1/1")
        self.outline.clicked = lambda: self.actions.append("forbidden")
        return row



class VisibleCatalog(CatalogCase):
    def test_relocate_frame_exact_suffix_and_no_outline_click(self):
        for framed in (True, False):
            page = Page(framed)
            item, = catalog.read_catalog(page, "zzq 8100x")
            self.assertEqual(page.actions, ["letter", "expand", "detail"])
            self.assertEqual(item["title"], "Synthetic Studio")
            self.assertEqual(item["code"], "ZZQ8100X")
            self.assertEqual(item["units"], "2.00")
            self.assertEqual(item["description"], "Studio exercises")
            self.assertEqual(item["requirements"], "Prior practice")
            self.assertEqual((item["version"], item["effective"]), ("1", "2099-01-01"))
            self.assertEqual(item["outline"], "unknown")
            self.assertFalse(item["synthetic"])
            self.assertTrue(item["checked_at"])
            self.assertNotIn("term", item)

    def test_visible_versions_and_outline_evidence(self):
        def versions_hook(page, step):
            if step == "detail":
                page.outline.text = "当前无大纲"
                page.add_version("2")
                page.outline.text = "View Course Outline"
                page.add_version("3")
                page.outline.text = "无权查看课程大纲"

        page = Page(hook=versions_hook)
        result = catalog.read_catalog(page, "ZZQ8100X")
        self.assertEqual([v["version"] for v in result], ["1", "2", "3"])
        self.assertEqual([v["outline"] for v in result], ["unavailable", "available", "restricted"])
        self.assertEqual(page.actions, ["letter", "expand", "detail"])

    def test_number_link_inline_values_and_unknown_version(self):
        def hook(page, step):
            if step == "expand":
                page.number.tag = "a"
                page.number.text = "ZZQ 8100X"
                page.number.clicked = lambda: page.render("detail")
                page.title.tag = "span"
            if step == "detail":
                page.version.children.clear()
                page.root.add("div", text="学分：2")
                page.root.add("div", text="课程描述：示例")
                page.root.add("div", text="No course outline is currently available.")

        page = Page(hook=hook)
        record, = catalog.read_catalog(page, "ZZQ8100X")
        self.assertEqual((record["version"], record["effective"], record["requirements"]), ("", "", ""))
        self.assertEqual((record["description"], record["units"]), ("示例", "2"))
        self.assertEqual(record["outline"], "unavailable")
        self.assertEqual(page.actions, ["letter", "expand", "detail"])

    def test_ambiguous_subject_and_hidden_suffix(self):
        def second_subject(page):
            other = page.root.locator(catalog._selector(catalog._TOGGLE, "a")).first.single()
            other.children[0].attrs["alt"] = "Collapse"

        def hidden_suffix(page):
            page.number.attrs["all_text"] = "8100X"
            page.number.text = "8100"

        for change, error in ((second_subject, "partial"), (hidden_suffix, "mismatch")):
            page = Page(hook=lambda p, stage: change(p) if stage == "expand" else None)
            self.fails(error, catalog.read_catalog, page, "ZZQ8100X")
            self.assertEqual(page.actions, ["letter", "expand"])

    def test_notices_missing_course_and_stale_session(self):
        for text, code in (("Sign in", "login"), ("Access denied", "permission"),
                           ("Only the first 5 results are displayed.", "partial"),
                           ("No matching courses found", "empty"), ("请求过于频繁", "limit")):
            page = Page()
            page.root.add("div", text=text)
            self.fails(code, catalog.read_catalog, page, "ZZQ8100X")
            self.assertEqual(page.actions, [])
        self.fails("navigate", catalog.read_catalog, DOM(), "ZZQ8100X")
        page = Page()
        self.fails("empty", catalog.read_catalog, page, "ZZQ8100Z")
        self.assertEqual(page.actions, ["letter", "expand"])
        page = Page(hook=lambda p, step: p.add("div", text="请重新登录") if step == "letter" else None)
        self.fails("login", catalog.read_catalog, page, "ZZQ8100X")
        self.assertEqual(page.actions, ["letter"])

    def test_drift_incomplete_or_ambiguous_is_fail_closed(self):
        def ambiguous(page):
            page.root.add("span", "CRSE_NBR$11", "8100X")

        def bad_structure(page):
            raise RuntimeError("sensitive browser diagnostic")

        for step, change, expected in (
            ("letter", lambda p: p.banner.attrs.update(hidden=True), "navigate"),
            ("letter", lambda p: p.toggle.attrs.update(id="DERIVED_SSS_BCC_SSR_EXPAND_COLLAPS_OTHER"), "schema"),
            ("expand", lambda p: p.title.attrs.update(download=""), "schema"),
            ("expand", lambda p: setattr(p.title, "text", "Apply"), "schema"),
            ("expand", lambda p: p.title.attrs.update(id="CRSE_TITLE_OTHER"), "schema"),
            ("expand", lambda p: p.root.add("span", text="1-3 of 8", cls="PSGRIDCOUNTER"), "partial"),
            ("expand", ambiguous, "partial"),
            ("expand", bad_structure, "schema"),
            ("detail", lambda p: setattr(p.heading, "text", "ZZQ 8100 - Synthetic Studio"), "mismatch"),
            ("detail", lambda p: setattr(p.outline, "text", "1/2"), "partial"),
            ("detail", lambda p: p.root.add("span", text="1-2 of 2", cls="PSGRIDCOUNTER"), "partial"),
            ("detail", lambda p: p.version.children[2].attrs.update(hidden=True), "partial"),
            ("detail", lambda p: p.heading.attrs.update(hidden=True), "timeout"),
        ):
            with self.subTest(step=step, expected=expected):
                page = Page(hook=lambda p, stage: change(p) if stage == step else None)
                self.fails(expected, catalog.read_catalog, page, "ZZQ8100X")
                self.assertNotIn("forbidden", page.actions)
                if step != "detail":
                    self.assertNotIn("detail", page.actions)

    def test_invalid_query_does_not_touch_page(self):
        self.fails("schema", catalog.read_catalog, None, "ZZQ8100X#other")
