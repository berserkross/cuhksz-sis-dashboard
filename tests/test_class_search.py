"""Synthetic, in-memory Class Search pages. No browser or external fixtures."""

import json
import re
import unittest

from dashboard import class_search as search
from dashboard.importers import parse_json


class Element:
    def __init__(self, tag, key="", text="", **attrs):
        self.tag = tag
        self.attrs = {"id": key, **attrs}
        self.text = text
        self.children = []
        self.parent = None
        self.action = None

    def add(self, *args, **kwargs):
        child = Element(*args, **kwargs)
        child.parent = self
        self.children.append(child)
        return child

    def select(self, key, choices):
        select = self.add("select", key, value=choices[0][0])
        for value, label in choices:
            select.add("option", text=label, value=value)
        return select

    def descendants(self):
        for child in self.children:
            if not child.attrs.get("hidden"):
                yield child
                yield from child.descendants()

    def matches(self, rule):
        rule = rule.removesuffix(":visible")
        if rule == 'iframe[name="TargetContent"]':
            return self.tag == "iframe" and self.attrs.get("name") == "TargetContent"
        if rule == "img[alt]":
            return self.tag == "img" and "alt" in self.attrs
        if rule.startswith("option"):
            if self.tag != "option" or self.attrs.get("disabled"):
                return False
            value = re.search(r'\[value="([^"]*)"\]', rule)
            return value is None or value[1] == self.attrs.get("value")
        if rule.startswith("#"):
            return self.attrs["id"] == rule[1:]
        if "." in rule:
            tag, cls = rule.split(".")
            return (not tag or tag == self.tag) and self.attrs.get("cls") == cls
        match = re.fullmatch(r'(\w*)\[id([\^*]?=)"([^"]+)"\]', rule)
        if not match:
            raise AssertionError(rule)
        tag, op, value = match.groups()
        key = self.attrs["id"]
        return (not tag or tag == self.tag) and {
            "=": key == value, "^=": key.startswith(value), "*=": value in key,
        }[op]

    def locator(self, selector):
        if selector.startswith("xpath=ancestor::tr"):
            row = self.parent
            while row and row.tag != "tr":
                row = row.parent
            return Locator([row] if row else [])
        rules = selector.split(", ")
        return Locator([n for n in self.descendants() if any(n.matches(r) for r in rules)])

    def get_by_text(self, pattern):
        return Locator([n for n in self.descendants() if pattern.search(n.text)])


class Locator:
    def __init__(self, nodes):
        self.nodes = nodes

    def count(self):
        return len(self.nodes)

    @property
    def first(self):
        return self.nth(0)

    def nth(self, i):
        return Locator(self.nodes[i:i + 1])

    def one(self):
        node, = self.nodes
        return node

    def filter(self, *, visible=False, has_text=None):
        if visible:
            return self
        return Locator([n for n in self.nodes if has_text.search(n.text)])

    def locator(self, selector):
        return self.one().locator(selector)

    def wait_for(self, *, state, timeout):
        if (state == "visible") != bool(self.nodes):
            raise TimeoutError("synthetic private diagnostic")

    def all_inner_texts(self):
        return [node.text for node in self.nodes]

    def inner_text(self, *, timeout):
        return self.one().text

    def get_attribute(self, name, *, timeout):
        return self.one().attrs.get(name)

    def input_value(self, *, timeout):
        return self.one().attrs["value"]

    def select_option(self, *, value, timeout):
        assert any(o.attrs["value"] == value for o in self.one().children)
        self.one().attrs["value"] = value

    def fill(self, value, *, timeout):
        assert self.one().tag == "input"
        self.one().attrs["value"] = value

    def is_checked(self, *, timeout):
        return self.one().attrs["checked"]

    def uncheck(self, *, timeout):
        self.one().attrs["checked"] = False

    def click(self, *, timeout):
        self.one().action()


class Page(Element):
    """Rebuild the target frame after each transition, including detail returns."""

    def __init__(self, framed=True):
        super().__init__("page")
        self.framed = framed
        self.actions = []
        self.hook = lambda page, action: None
        self.expanded = False
        self.detail_links = True
        self.form()

    def frame_locator(self, selector):
        assert self.locator(selector).count() == 1
        return self.content

    def reset(self):
        self.children.clear()
        self.content = Element("frame") if self.framed else self
        if self.framed:
            self.add("iframe", name="TargetContent")
            self.add("iframe", name="TargetContent", hidden=True)
        for key, caption in (("CART", "购物车"), ("PREVIEW", "预览"), ("ENROLL", "注册")):
            self.content.add("a", key, caption).action = lambda: self.actions.append("forbidden")
        self.content.add("div", text="synthetic private diagnostic")
        self.content.add("div", text="登录已失效", hidden=True)

    def form(self):
        self.reset()
        self.term = self.content.select("CLASS_SRCH_WRK2_STRM", [("8420", "演示甲"), ("8430", "演示乙")])
        self.subject = self.content.select("SSR_CLSRCH_WRK_SUBJECT$1", [("", ""), ("ZZQ", "样例")])
        self.career = self.content.select("SSR_CLSRCH_WRK_ACAD_CAREER$6",
                                          [("UGRD", "本科"), (" ", "全部"), ("RPG", "研究型硕士")])
        self.mode = self.content.select("SSR_CLSRCH_WRK_SSR_EXACT_MATCH1$2",
                                        [("C", "包含"), ("E", "等于")])
        self.catalog = self.content.add("input", "SSR_CLSRCH_WRK_CATALOG_NBR$2", value="")
        self.open = self.content.add("input", "SSR_CLSRCH_WRK_SSR_OPEN_ONLY$7", checked=True)
        self.search = self.content.add("input", "CLASS_SRCH_WRK2_SSR_PB_CLASS_SRCH", value="搜索")
        self.search.action = lambda: self.transition("search")

    def transition(self, action):
        self.actions.append(action)
        if action == "modify":
            self.form()
        elif action.startswith("detail"):
            self.detail(action.split()[1])
        else:
            self.expanded |= action == "expand"
            self.results()
        self.hook(self, action)

    def results(self):
        self.reset()
        career = self.career.attrs["value"].strip()
        self.key = self.content.add("span", "DERIVED_CLSRCH_SSS_PAGE_KEYDESCR",
                                    "演示乙" + (" | " + career if career else ""))
        self.summary = self.content.add("span", "DERIVED_CLSRCH_DESCR200", "找到 2 个教学班")
        self.heading = self.content.add("span", "DERIVED_CLSRCH_SSR_CLASSNAME_LONG$4",
                                        "ZZQ 0042HX - 合成示范课")
        self.modify = self.content.add("a", "CLASS_SRCH_WRK2_SSR_PB_MODIFY", "修改搜索")
        self.modify.action = lambda: self.transition("modify")
        self.pager = self.content.add("span", text="1 - 2 of 2" if self.expanded else "1 - 1 of 2",
                                      cls="PSGRIDCOUNTER")
        if not self.expanded:
            self.view = self.content.add("a", "SSR_CLSRSLT_WRK_GROUPBOX3$hviewall$0", "查看全部")
            self.view.action = lambda: self.transition("expand")
        self.rows = []
        for i, (number, name, status) in enumerate([("00041", "L07-LEC", "开放"),
                                                     ("00042", "T09-TUT", "Closed")]):
            if i and not self.expanded:
                break
            row = self.content.add("tr")
            suffix = "$" + str(13 + i + len(self.actions))
            tag = "a" if self.detail_links else "span"
            row.number = row.add(tag, "MTG_CLASS_NBR" + suffix, number)
            row.number.action = lambda n=number: self.transition("detail " + n)
            row.name = row.add("span", "MTG_CLASSNAME" + suffix, name)
            row.time = row.add("span", "MTG_DAYTIME" + suffix,
                               "周五 下午1:30 - 下午2:20" if i else "MoWe 11:00AM - 12:20PM\nTBA")
            row.room = row.add("span", "MTG_ROOM" + suffix, "演示室乙" if i else "演示室甲\n待定")
            row.teacher = row.add("span", "MTG_INSTR" + suffix, "示例教师")
            row.dates = row.add("span", "MTG_TOPIC" + suffix, "02/29/2032 - 05/31/2032")
            row.icon = row.add("img", alt=status)
            row.add("img", alt="其他图标")
            self.rows.append(row)

    def detail(self, number):
        self.reset()
        self.detail_no = self.content.add("span", "SSR_CLS_DTL_WRK_CLASS_NBR", number)
        self.cap = self.content.add("span", "SSR_CLS_DTL_WRK_ENRL_CAP", "12" if number == "00041" else "8")
        self.enrolled = self.content.add("span", "SSR_CLS_DTL_WRK_ENRL_TOT", "0" if number == "00041" else "8")
        self.units = self.content.add("span", "SSR_CLS_DTL_WRK_UNITS_RANGE", "2.50")
        self.back = self.content.add("input", "CLASS_SRCH_WRK2_SSR_PB_BACK", value="返回搜索结果")
        self.back.action = lambda: self.transition("back")


def fetch(page, **kwargs):
    return search.search_classes(page, "8430", "zzq 0042hx", **kwargs)


class ClassSearchTests(unittest.TestCase):
    def failure(self, page, code, **kwargs):
        with self.assertRaises(search.ClassSearchError) as caught:
            fetch(page, **kwargs)
        error = caught.exception
        self.assertIsInstance(error, ValueError)
        self.assertEqual(error.code, code)
        self.assertEqual(error.args, (search._MESSAGES[code],))
        self.assertNotIn("diagnostic", str(error))
        self.assertIsNone(error.__context__)
        self.assertNotIn("forbidden", page.actions)
        self.assertLessEqual(page.actions.count("search"), 1)

    def test_exact_course_round_trip(self):
        page = Page()
        doc = fetch(page)
        self.assertEqual(page.actions, ["search", "expand", "detail 00041", "back", "detail 00042", "back"])
        self.assertEqual([n.attrs["value"] for n in (page.term, page.subject, page.catalog,
                                                     page.mode, page.career)],
                         ["8430", "ZZQ", "0042HX", "E", " "])
        self.assertFalse(page.open.attrs["checked"])
        self.assertEqual(doc["scope"], "course")
        self.assertEqual(doc["schema_version"], 3)
        raw = json.dumps(doc).encode()
        self.assertNotIn(b"diagnostic", raw)
        snapshot = parse_json(raw, expected_term="8430")
        self.assertEqual(snapshot["source"], "sis-class-search")
        self.assertFalse(snapshot["synthetic"])
        self.assertEqual(list(snapshot["courses"]), ["ZZQ0042HX"])
        lecture, tutorial = snapshot["rows"]
        self.assertEqual([lecture[k] for k in ("number", "section", "type", "units", "capacity",
                                              "enrolled", "status", "teachers")],
                         ["00041", "L07", "LEC", "2.50", "12", "0", "open", "示例教师"])
        self.assertEqual(lecture["pairing"]["status"], "unknown")
        self.assertEqual(lecture["pairing"]["class_numbers"], [])
        self.assertIsNone(tutorial["pairing"])
        self.assertTrue(lecture["unknown_time"])
        self.assertEqual(lecture["meetings"], [
            {"day": day, "start": 660, "end": 740, "room": "演示室甲",
             "from": "2032-02-29", "to": "2032-05-31"} for day in [1, 3]])
        self.assertEqual(tutorial["meetings"][0]["start"], 810)
        self.assertEqual(tutorial["meetings"][0]["end"], 860)
        self.assertEqual((tutorial["number"], tutorial["status"], tutorial["capacity"], tutorial["enrolled"]),
                         ("00042", "closed", "8", "8"))

    def test_existing_results_direct_page_and_no_details(self):
        page = Page(framed=False)
        page.results()
        page.detail_links = False
        doc = fetch(page, career="ugrd")
        self.assertEqual(page.actions, ["modify", "search", "expand"])
        self.assertEqual(page.career.attrs["value"], "UGRD")
        self.assertNotIn("units", doc["offerings"][0]["course"])
        for section in doc["offerings"][0]["sections"]:
            self.assertNotIn("capacity", section)
            self.assertNotIn("enrolled", section)

    def test_combined_class_name_and_chinese_counter(self):
        def change(p, action):
            p.pager.text = "第 1 至 2 条，共 2 条"
            p.key.text = "学期：8430 | 修读层次：本科"
            for row in p.rows:
                row.name.text += " (" + row.number.text + ")"
                row.number.attrs["hidden"] = True

        page = Page()
        page.hook = change
        page.expanded = True
        doc = fetch(page, career="本科")
        self.assertEqual(page.actions, ["search"])
        self.assertEqual(doc["offerings"][0]["sections"][1]["class_number"], "00042")

    def test_long_section_field_and_separate_summary_heading(self):
        def change(p, action):
            p.heading.attrs["hidden"] = True
            p.summary.text = "ZZQ 0042HX - 合成示范课\n2 classes found"
            for i, row in enumerate(p.rows):
                row.name.attrs["id"] = "DERIVED_CLSRCH_SSR_CLASSNAME_LONG$" + str(i)
                row.name.text += "(" + row.number.text + ")"
                row.number.attrs["hidden"] = True
            p.rows[1].icon.attrs["alt"] = "候补"
            p.rows[1].time.text = "TuTh 08:00 - 09:15\nFr 13:00 - 14:15"
            p.rows[1].dates.text = "2032/03/01 - 2032/03/28\n2032/04/05 - 2032/04/30"
            p.rows[1].room.text = "样例甲\n样例乙"

        page = Page()
        page.expanded = True
        page.hook = change
        doc = fetch(page)
        self.assertEqual(doc["offerings"][0]["course"]["title"], "合成示范课")
        tutorial = parse_json(json.dumps(doc).encode())["rows"][1]
        self.assertEqual(tutorial["status"], "waitlist")
        self.assertEqual([(m["day"], m["room"], m["from"]) for m in tutorial["meetings"]],
                         [(2, "样例甲", "2032-03-01"), (4, "样例甲", "2032-03-01"),
                          (5, "样例乙", "2032-04-05")])

    def test_only_section_name_is_a_detail_link(self):
        def change(p, action):
            if action in ("search", "back"):
                for row in p.rows:
                    row.name.text += "\n(" + row.number.text + ")"
                    row.name.tag = "a"
                    row.name.action = row.number.action
                    row.number.attrs["hidden"] = True

        page = Page()
        page.hook = change
        page.expanded = True
        doc = fetch(page)
        self.assertEqual(page.actions, ["search", "detail 00041", "back", "detail 00042", "back"])
        self.assertEqual([s["capacity"] for s in doc["offerings"][0]["sections"]], ["12", "8"])

    def test_disguised_class_link_does_not_open(self):
        page = Page()
        page.expanded = True
        page.hook = lambda p, a: p.rows[0].number.attrs.update(id="MTG_CLASS_NBR$PREVIEW")
        self.failure(page, "mismatch")
        self.assertEqual(page.actions, ["search"])

    def test_reject_bad_inputs_before_page_access(self):
        for term, code, career in (("842", "ZZQ0042HX", ""), ("８４３０", "ZZQ0042HX", ""),
                                   (8430, "ZZQ0042HX", ""), ("8430", "ZZQ%", ""),
                                   ("8430", "ZZQ0042HX*", ""), ("8430", "ZZQ042H", "}}")):
            with self.subTest(code=code), self.assertRaises(search.ClassSearchError) as caught:
                search.search_classes(None, term, code, career=career)
            self.assertEqual(caught.exception.code, "mismatch")

    def test_wrong_page_and_confusing_buttons_never_clicked(self):
        page = Page()
        page.reset()
        self.failure(page, "navigate")
        self.assertFalse(page.actions)
        page.form()
        page.search.attrs["value"] = "注册"
        self.failure(page, "schema")
        self.assertFalse(page.actions)
        page.results()
        page.modify.text = "加入购物车"
        self.failure(page, "schema")
        self.assertFalse(page.actions)
        page.form()
        page.hook = lambda p, a: setattr(p.view, "text", "预览")
        self.failure(page, "schema")
        self.assertEqual(page.actions, ["search"])

    def test_unavailable_filters(self):
        for field in ("term", "subject", "career"):
            with self.subTest(field=field):
                page = Page()
                getattr(page, field).children.clear()
                self.failure(page, "mismatch")
                self.assertFalse(page.actions)

    def test_old_search_key_is_not_a_new_response(self):
        page = Page()
        page.content.add("span", "DERIVED_CLSRCH_SSS_PAGE_KEYDESCR", "演示乙")
        page.search.action = lambda: page.actions.append("search")
        self.failure(page, "timeout")
        self.assertEqual(page.actions, ["search"])

    def test_form_with_old_grid_is_not_submitted(self):
        page = Page()
        page.content.add("span", "MTG_DAYTIME$0", "TBA")
        self.failure(page, "navigate")
        self.assertEqual(page.actions, [])

    def test_residual_filter_and_misleading_blank_option(self):
        page = Page()
        page.content.add("input", "SSR_CLSRCH_WRK_CLASS_NBR$4", value="00041")
        self.failure(page, "partial")
        self.assertFalse(page.actions)
        page.form()
        page.career.children[1].text = "本科"
        self.failure(page, "mismatch")
        self.assertFalse(page.actions)
        page.form()
        page.mode.children[1].text = "开头为"
        self.failure(page, "mismatch")
        self.assertFalse(page.actions)

    def test_view_all_can_become_view_one_without_changing_id(self):
        def change(p, action):
            if action == "expand":
                p.content.add("a", "SSR_CLSRSLT_WRK_GROUPBOX3$hviewall$0", "View 1")

        page = Page()
        page.detail_links = False
        page.hook = change
        self.assertEqual(len(fetch(page)["offerings"][0]["sections"]), 2)
        self.assertEqual(page.actions, ["search", "expand"])

    def test_unrelated_view_all_or_incomplete_grid(self):
        for mutation, code in (
            (lambda p: p.view.attrs.update(id="UNRELATED$hviewall$0"), "schema"),
            (lambda p: p.rows[1].attrs.update(hidden=True) if p.expanded else None, "partial"),
            (lambda p: p.content.add("span", "MTG_CLASS_NBR$99", "00099"), "partial"),
        ):
            page = Page()
            page.hook = lambda p, a: mutation(p)
            self.failure(page, code)
            self.assertNotIn("detail 00041", page.actions)

    def test_login_permission_limit_and_empty_notices(self):
        for message, code in (("会话已过期", "login"), ("Sign in again", "login"),
                              ("无权访问该功能", "permission"), ("Access denied", "permission"),
                              ("超过 50 个教学班", "limit"), ("Too many results", "limit"),
                              ("无结果", "empty"), ("No results.", "empty"),
                              ("没有符合条件的教学班", "empty"), ("No classes found", "empty")):
            with self.subTest(message=message):
                page = Page()
                page.hook = lambda p, a: p.content.add("span", text=message)
                self.failure(page, code)
                self.assertEqual(page.actions, ["search"])
        page = Page()
        page.add("span", text="请重新登录")
        self.failure(page, "login")
        self.assertFalse(page.actions)

    def test_query_echo_mismatch(self):
        for key, heading, summary, career in (
            ("演示甲", None, None, ""), ("8420 | 演示乙", None, None, ""), ("演示乙 | UGRD", None, None, ""),
            ("演示乙 | RPG", None, None, "UGRD"), ("演示乙", None, None, "UGRD"),
            (None, "ZZQ 0042H - 合成示范课", None, ""), (None, "ZZQ 042HX - 合成示范课", None, ""),
            (None, "ZZR 0042HX - 合成示范课", None, ""), (None, None, "2 classes | 目录号：0042", ""),
            (None, None, "2 classes | Course Code: ZZQ 0042H", ""),
        ):
            with self.subTest(key=key, heading=heading, summary=summary):
                def change(p, action):
                    p.key.text = key or p.key.text
                    p.heading.text = heading or p.heading.text
                    p.summary.text = summary or p.summary.text

                page = Page()
                page.hook = change
                self.failure(page, "mismatch", career=career)
                self.assertEqual(page.actions, ["search"])

    def test_pagination_must_be_complete_and_consistent(self):
        for summary, pager, code in (
            ("2 classes found", "1 - 1 of 3", "partial"),
            ("", "bad", "partial"), ("", "", "partial"), ("51 classes found", "", "limit"),
            ("2 classes found", "2 - 2 of 2", "partial"), ("0 classes found", "", "partial"),
        ):
            with self.subTest(summary=summary, pager=pager):
                def change(p, action):
                    p.summary.text = summary
                    p.pager.text = pager
                    p.pager.attrs["hidden"] = not pager
                    p.view.attrs["hidden"] = True

                page = Page()
                page.hook = change
                self.failure(page, code)
                self.assertEqual(page.actions, ["search"])

    def test_incomplete_expansion_and_rows(self):
        for mutation, code in (
            (lambda p: setattr(p.pager, "text", "1 - 1 of 2"), "partial"),
            (lambda p: setattr(p.key, "text", "演示甲"), "mismatch"),
            (lambda p: setattr(p.rows[1].number, "text", "00041"), "partial"),
            (lambda p: setattr(p.rows[1].name, "text", "L07-LEC"), "partial"),
            (lambda p: p.rows[1].icon.attrs.update(hidden=True), "partial"),
            (lambda p: p.rows[0].dates.attrs.update(hidden=True), "partial"),
            (lambda p: setattr(p.rows[0].room, "text", "A\nB\nC"), "partial"),
            (lambda p: setattr(p.rows[1].time, "text", "unrecognized"), "schema"),
            (lambda p: setattr(p.rows[1].dates, "text", "2031-02-29 - 2031-06-01"), "schema"),
        ):
            with self.subTest(mutation=mutation):
                page = Page()
                page.hook = lambda p, a: mutation(p) if a == "expand" else None
                self.failure(page, code)
                self.assertEqual(page.actions, ["search", "expand"])

    def test_detail_identity_and_return(self):
        for action, mutation, code in (
            ("detail 00041", lambda p: setattr(p.detail_no, "text", "41"), "mismatch"),
            ("detail 00041", lambda p: setattr(p.cap, "text", "12a"), "schema"),
            ("detail 00041", lambda p: p.enrolled.attrs.update(hidden=True), "partial"),
            ("detail 00041", lambda p: p.content.add("span", "SSR_CLS_DTL_WRK_STRM", "8420"), "mismatch"),
            ("detail 00041", lambda p: p.content.add("span", "SSR_CLS_DTL_WRK_CATALOG_NBR", "0042"), "mismatch"),
            ("detail 00041", lambda p: p.back.attrs.update(value="预览"), "schema"),
            ("detail 00041", lambda p: p.content.add("span", text="会话已过期"), "login"),
            ("detail 00042", lambda p: setattr(p.units, "text", "1"), "mismatch"),
            ("back", lambda p: setattr(p.rows[1].number, "text", "00049"), "mismatch"),
        ):
            with self.subTest(action=action):
                page = Page()
                page.hook = lambda p, a: mutation(p) if a == action else None
                self.failure(page, code)
                self.assertEqual(page.actions[-1], action)

    def test_driver_failures_are_sanitized(self):
        for error, code in ((TimeoutError, "timeout"), (RuntimeError, "schema")):
            def fail():
                raise error("synthetic private diagnostic")

            page = Page()
            page.search.action = fail
            self.failure(page, code)

    def test_no_data_with_explicit_zero(self):
        def empty(p, action):
            p.summary.text = "0 classes found"
            p.pager.attrs["hidden"] = True
            p.heading.attrs["hidden"] = True
            p.rows[0].attrs["hidden"] = True

        page = Page()
        page.hook = empty
        self.failure(page, "empty")
        self.assertEqual(page.actions, ["search"])


class ScheduleTests(unittest.TestCase):
    def test_portal_link_must_be_the_exact_component_and_origin(self):
        base = "https://sis.cuhk.edu.cn/psp/mock/EMPLOYEE/HRMS/s/home"
        target = "/psp/mock/EMPLOYEE/HRMS/c/SA_LEARNER_SERVICES.CLASS_SEARCH.GBL"
        self.assertTrue(search._entry_link(base, target))
        self.assertTrue(search._entry_link(base, "https://sis.cuhk.edu.cn" + target + "?language=zh"))
        for bad in ("http://sis.cuhk.edu.cn" + target, "//other.invalid" + target,
                    target.replace("CLASS_SEARCH", "PREVIEW"), target + "/else",
                    "https://sis.cuhk.edu.cn@other.invalid" + target):
            self.assertFalse(search._entry_link(base, bad))

    def test_clock_and_weekdays(self):
        for text, days, start, end in (
            ("TuTh 12:00AM - 1:05AM", [2, 4], 0, 65),
            ("周六、周日 上午11:30 - 下午12:15", [6, 7], 690, 735),
            ("星期一三五 08:05–09:25", [1, 3, 5], 485, 565),
            ("星期三星期五 08:05 - 09:25", [3, 5], 485, 565),
            ("Sat/Sun 12:00PM - 01:00PM", [6, 7], 720, 780),
            ("周二 1:00下午 至 2:00下午", [2], 780, 840),
        ):
            with self.subTest(text=text):
                self.assertEqual(search._time(text), dict(weekdays=days, start_minutes=start, end_minutes=end))
        self.assertEqual(search._time("待定"), {})
        self.assertEqual(search._dates("TBD"), {})

    def test_dates(self):
        for text in ("2032年2月9日至2032年5月6日", "2032/2/9 - 2032/5/6",
                     "02/09/2032 - 05/06/2032", "2032-02-09–2032-05-06"):
            self.assertEqual(search._dates(text), dict(start_date="2032-02-09", end_date="2032-05-06"))

    def test_malformed_or_ambiguous_times_fail_closed(self):
        for text in ("MoMo 9:00-10:00", "MoXX 9:00-10:00", "Mo 9:70-10:00",
                     "Mo 12:00-12:00", "Mo 22:10-24:00", "Mo 12:00-1:00PM",
                     "Mo 13:00PM-1:20PM", "Mo 9:00-8:59", "9:00-10:00"):
            with self.subTest(text=text), self.assertRaises(search.ClassSearchError):
                search._time(text)
        for text in ("2032-05-01 - 2032-01-01", "02/30/2032 - 05/01/2032", "2032-01-01"):
            with self.subTest(text=text), self.assertRaises(search.ClassSearchError):
                search._dates(text)


if __name__ == "__main__":
    unittest.main()
