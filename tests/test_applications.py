"""Synthetic, in-memory locator doubles. No Playwright installation or SIS."""

import re
import unittest

from dashboard import applications as app
from dashboard.applications import ApplicationError, read_applications, validate_summary


class Node:
    def __init__(self, tag, key="", text="", **attrs):
        self.tag = tag
        self.text = text
        self.attrs = {"id": key, **attrs}
        self.children = []
        self.evaluations = []
        self.mask_reply = None
        self.error = None
        self.after = None

    def add(self, *args, **kwargs):
        child = Node(*args, **kwargs)
        self.children.append(child)
        return child

    def visible(self):
        return [n for n in self.children if not n.attrs.get("hidden")]

    def descendants(self):
        for child in self.visible():
            yield child
            yield from child.descendants()

    def matches(self, rule):
        if rule.startswith("#"):
            return self.attrs["id"] == rule[1:]
        if rule.startswith("."):
            return self.attrs.get("cls") == rule[1:]
        match = re.fullmatch(r'(\w*)\[(\w+)(?:(\^?=)"?([\w$]+)"?)?\]', rule)
        if not match:
            return rule == self.tag
        tag, attr, op, value = match.groups()
        if (tag and tag != self.tag) or attr not in self.attrs:
            return False
        return not op or (self.attrs[attr].startswith(value) if op == "^=" else self.attrs[attr] == value)

    def locator(self, selector):
        if ":is(" in selector:
            ids = set(re.findall(r'\[id="([^"]+)"\]', selector))
            cells = [c for c in self.visible() if c.tag == "td"]
            spans = [s for c in cells for s in c.visible() if s.tag == "span"]
            return Locator([e for e in cells + spans if e.attrs["id"] in ids])
        found = []
        for rule in selector.split(", "):
            assert rule.endswith(":visible"), rule
            steps = rule.replace(":visible", "").split(" > ")
            if steps[0] == ":scope":
                nodes = [self]
                for step in steps[1:]:
                    nodes = [c for n in nodes for c in n.visible() if c.matches(step)]
            else:
                nodes = [n for n in self.descendants() if n.matches(rule.removesuffix(":visible"))]
            found.extend(n for n in nodes if n not in found)
        return Locator(found)

    def get_by_text(self, pattern):
        return Locator([n for n in self.descendants() if pattern.search(n.text)])

    def frame_locator(self, selector):
        return self.locator(selector).one()


class Locator:
    def __init__(self, nodes):
        self.nodes = nodes

    def count(self):
        return len(self.nodes)

    def nth(self, i):
        return Locator(self.nodes[i:i + 1])

    def one(self):
        node, = self.nodes
        return node

    def locator(self, selector):
        return self.one().locator(selector)

    def filter(self, *, visible=False, has_text=None):
        if visible:
            return self
        return Locator([n for n in self.nodes if has_text.search(n.text)])

    def evaluate(self, expression, arg=None, *, timeout):
        # Simulate the browser boundary. An optional number has only a
        # pre-masked reply in this double. No raw number is needed in Python.
        node = self.one()
        node.evaluations.append(expression)
        if node.error:
            raise node.error
        if node.after:
            node.after()
        if expression == app._LOAD_GRID:
            node.strict_number = arg["strictNumber"]
            return node.projection
        if expression == app._MASK:
            return node.mask_reply
        assert expression == app._PROJECT and timeout > 0
        value = node.text.strip()
        if node.children or len(value) > 64:
            return None
        if not value:
            return ""
        if arg["statuses"]:
            if value.lower() in arg["statuses"]:
                return arg["statuses"][value.lower()]
            return "未知" if re.fullmatch(r"[a-zA-Z]{1,24}|[\u4e00-\u9fff]{1,12}", value) else None
        return value if re.fullmatch(arg["pattern"], value, re.I) else None


class Grid:
    def __init__(self, module="load", count=1, framed=False):
        self.page = Node("page")
        self.root = self.page.add("iframe", name="TargetContent") if framed else self.page
        title, self.prefix = {
            "load": ("我的申请", "CUSZ_CRSL_SMTLS"),
            "late_drop": ("Late Course Drop", "CUSZ_LCD_SMTLS"),
            "approval": ("Approval History", "CUSZ_EXCDAPRHIS"),
        }[module]
        self.title = self.root.add("h1", text=title)
        self.table = self.root.add("table", self.prefix + "$scroll$0")
        self.caption = self.table.add("caption")
        self.pager = self.caption.add("span", text=f"1-{count} of {count}", cls="PSGRIDCOUNTER")
        self.body = self.table.add("tbody")
        self.rows, self.status, self.date = [], [], []
        date = "_APPR_DTTM$" if module == "approval" else "_SUBMIT_DT$"
        for i in range(count):
            row = self.body.add("tr")
            self.rows.append(row)
            self.status.append(row.add("td").add("span", self.prefix + "_APPR_STATUS$" + str(i), "已通过"))
            self.date.append(row.add("td", self.prefix + date + str(i), "2096年2月29日"))


class Cases(unittest.TestCase):
    def fails(self, code, func, *args):
        with self.assertRaises(ApplicationError) as caught:
            func(*args)
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(str(caught.exception), app._MESSAGES[code])
        self.assertNotIn("sensitive", str(caught.exception))
        self.assertIsNone(caught.exception.__context__)

    def nested(self, reply):
        page = Node("page")
        grid = page.add("iframe", name="TargetContent").add("table", "DERIVED_SSTSNAV$scroll$0")
        grid.projection = reply
        return page, grid

    def test_nested_failures_preserve_codes_without_leaking_the_projection(self):
        for reason, state in app.LOAD_DIAGNOSTICS.items():
            with self.subTest(reason=reason):
                page, grid = self.nested(reason)
                with self.assertRaises(ApplicationError) as caught:
                    read_applications(page, "load", strict_number=True)
                self.assertEqual(grid.evaluations, [app._LOAD_GRID])
                self.assertIs(grid.strict_number, True)
                self.assertEqual(caught.exception.code, state)
                self.assertEqual(caught.exception.diagnostic, reason)
                self.assertEqual(str(caught.exception), app._MESSAGES[state])
                self.assertIsNone(caught.exception.__context__)

    def test_nested_success_legacy_format_and_invalid_calendar_day(self):
        for strict in (False, True):
            page, grid = self.nested([dict(status="待审批", date="2096/2/29 7:31:02 PM", masked="••••42")])
            summary = (read_applications(page, "load", strict_number=True) if strict
                       else read_applications(page, "load"))
            self.assertIs(grid.strict_number, strict)
            self.assertEqual(summary, dict(module="load", rows=[
                dict(status="待审批", date="2096-02-29 19:31:02", masked="••••42")]))
        page, _ = self.nested([dict(status="待审批", date="2097/2/29")])
        with self.assertRaises(ApplicationError) as caught:
            read_applications(page, "load")
        self.assertEqual(caught.exception.code, "schema")
        self.assertEqual(caught.exception.diagnostic, "date_unsupported")
        self.assertIsNone(caught.exception.__context__)

    def test_nested_empty_partial_foreign_and_untrusted_replies(self):
        for reply, state in [
            ("empty", "empty"), ([], "partial"), ("partial", "partial"),
            ("empty_unconfirmed", "partial"), ("mismatch", "mismatch"), ("limit", "limit"),
            (None, "schema"), ("number_sensitive", "schema"), ({"raw": "sensitive"}, "schema"),
            ([dict(status="待审批", date="2096-02-29", reason="sensitive")], "schema"),
        ]:
            page, _ = self.nested(reply)
            self.fails(state, read_applications, page, "load")
        page, grid = self.nested("empty")
        grid.error = RuntimeError("sensitive")
        self.fails("schema", read_applications, page, "load")
        page, grid = self.nested("empty")
        self.fails("navigate", read_applications, page, "approval")
        self.assertFalse(grid.evaluations)

    def test_only_matching_load_diagnostics_cross_the_service_boundary(self):
        # The injected bridge never opens a window, starts a worker or uses a store.
        from dashboard.online import Online
        from types import SimpleNamespace

        task = dict(action="applications", module="load", consent=True)
        bridge = SimpleNamespace(call=lambda request: reply)
        service = Online(None, bridge=bridge)
        for reason, state in app.LOAD_DIAGNOSTICS.items():
            reply = dict(state=state, diagnostic=reason, message="sensitive", raw="sensitive")
            answer = service.request(task)
            self.assertEqual(set(answer), {"state", "message", "diagnostic"})
            self.assertEqual((answer["state"], answer["diagnostic"]), (state, reason))
            self.assertNotIn("sensitive", str(answer))
            for other in ("late_drop", "approval"):
                answer = service.request(dict(task, module=other))
                self.assertEqual(answer["state"], "schema")
                self.assertNotIn("diagnostic", answer)
        for reply in [
            dict(state="partial", diagnostic="date_unsupported"),
            dict(state="empty", diagnostic="empty_unconfirmed"),
            dict(state="success", diagnostic="status_missing"),
            dict(state="partial", diagnostic="pagination", summary={"rows": []}),
            *(dict(state="partial", diagnostic=bad) for bad in (None, ["pagination"], {}, "sensitive")),
        ]:
            answer = service.request(task)
            self.assertEqual(answer["state"], "schema")
            self.assertEqual(set(answer), {"state", "message"})
            self.assertNotIn("sensitive", str(answer))
        for state in ("partial", "schema", "empty", "permission", "login"):
            reply = dict(state=state)
            answer = service.request(task)
            self.assertEqual(answer["state"], state)
            self.assertEqual(set(answer), {"state", "message"})

    def test_load_chinese_and_optional_mask(self):
        grid = Grid(count=2)
        grid.pager.text = "第 1-2 条，共 2 条"
        grid.status[1].text = "待审核"
        grid.date[1].text = "2099/3/1 8:02"
        field = grid.rows[0].add("td").add("span", "CUSZ_CRSL_SMTLS_APPLICATION_NBR$0")
        field.mask_reply = "••••42"
        unrelated = [grid.rows[0].add("td", grid.prefix + "_" + name + "$0", "sensitive")
                     for name in ("NAME", "EMPLID", "REASON", "COURSE", "COMMENTS", "ATTACHMENT")]
        unrelated.append(grid.rows[0].add("td").add("a", text="sensitive"))
        unrelated.append(grid.root.add("input", "CUSZ_CRLOAD_DVW_APPL_NBR"))
        self.assertEqual(read_applications(grid.page, "load"), {"module": "load", "rows": [
            {"status": "已批准", "date": "2096-02-29", "masked": "••••42"},
            {"status": "待审批", "date": "2099-03-01 08:02"}]})
        self.assertEqual(field.evaluations, [app._MASK])
        self.assertFalse(any(n.evaluations for n in unrelated))

    def test_late_drop_english_frame(self):
        grid = Grid("late_drop", 2, framed=True)
        grid.title.text = "My Application"
        grid.root.add("h2", text="Access denied", hidden=True)
        grid.root.add("table", "CUSZ_CRSL_SMTLS", hidden=True)
        grid.status[0].text = "Pending Approval"
        grid.status[1].text = "Rejected"
        grid.date[0].text = "03/31/2099 12:05 AM"
        grid.date[1].text = "04/01/2099 1:02:03 PM"
        grid.date[1].attrs["id"] = "CUSZ_LCD_SMTLS_SUBMIT_DTTM$1"
        self.assertEqual(read_applications(grid.page, "late_drop"), {"module": "late_drop", "rows": [
            {"status": "待审批", "date": "2099-03-31 00:05"},
            {"status": "已拒绝", "date": "2099-04-01 13:02:03"}]})

    def test_approval_history(self):
        grid = Grid("approval", 2)
        grid.status[0].text = "IN PROGRESS"
        grid.status[1].text = "unrecognized"
        grid.date[0].text = "2099-04-05 14:01:00"
        unused = grid.rows[0].add("td", grid.prefix + "_APPL_NBR$0")
        self.assertEqual(read_applications(grid.page, "approval")["rows"], [
            {"status": "审批中", "date": "2099-04-05 14:01:00"},
            {"status": "未知", "date": "2096-02-29"}])
        self.assertFalse(unused.evaluations)
        grid.title.text = "审批流程"
        grid.date[0].attrs["id"] = grid.prefix + "_SUBMIT_DT$0"
        self.fails("partial", read_applications, grid.page, "approval")

    def test_ambiguous_or_unsafe_number(self):
        grid = Grid("late_drop")
        field = grid.rows[0].add("td", grid.prefix + "_APPL_NBR$0")
        self.assertNotIn("masked", read_applications(grid.page, "late_drop")["rows"][0])
        field.mask_reply = "sensitive"
        self.fails("schema", read_applications, grid.page, "late_drop")
        field.evaluations.clear()
        other = grid.rows[0].add("td", grid.prefix + "_APPLICATION_NBR$0")
        self.assertNotIn("masked", read_applications(grid.page, "late_drop")["rows"][0])
        self.assertFalse(field.evaluations or other.evaluations)

    def test_no_results_requires_positive_scoped_evidence(self):
        for text in ("无记录", "No matching records were found."):
            grid = Grid(count=0)
            grid.pager.text = "0 of 0"
            self.fails("partial", read_applications, grid.page, "load")
            grid.root.add("span", text=text, role="status")
            self.fails("partial", read_applications, grid.page, "load")
            grid.caption.add("span", text=text, role="status")
            self.fails("empty", read_applications, grid.page, "load")
            grid.body.add("tr").add("td", text=" ")
            self.fails("partial", read_applications, grid.page, "load")
        grid = Grid(count=0)
        grid.pager.attrs["hidden"] = True
        grid.body.add("tr").add("td", text="未找到记录", colspan="2")
        self.fails("empty", read_applications, grid.page, "load")
        grid = Grid()
        grid.caption.add("span", text="无记录", role="status")
        self.fails("partial", read_applications, grid.page, "load")

    def test_pager_coverage_and_limit(self):
        for text in ("", "1-", "1-1 of 2", "2 / 2", "1-3 共 3", "1-2 of 1", "1 of 1 sensitive"):
            with self.subTest(text=text):
                grid = Grid()
                grid.pager.text = text
                self.fails("partial", read_applications, grid.page, "load")
        grid = Grid()
        grid.pager.attrs["hidden"] = True
        self.fails("partial", read_applications, grid.page, "load")
        grid.root.add("span", text="1 of 1", cls="PSLEVEL1GRIDCOUNTER")
        self.fails("partial", read_applications, grid.page, "load")
        grid = Grid()
        grid.pager.text = "1-1 / 51"
        self.fails("limit", read_applications, grid.page, "load")
        self.fails("limit", read_applications, Grid(count=51).page, "load")
        self.assertEqual(len(read_applications(Grid(count=50).page, "load")["rows"]), 50)

    def test_blank_placeholder_missing_hidden_and_duplicate_cells(self):
        for field in ("status", "date"):
            grid = Grid()
            node = getattr(grid, field)[0]
            node.text = " \u00a0"
            self.fails("partial", read_applications, grid.page, "load")
            node.attrs["hidden"] = True
            self.fails("partial", read_applications, grid.page, "load")
        grid = Grid()
        grid.rows[0].add("td", grid.prefix + "_APPR_STS$0", "Approved")
        self.fails("partial", read_applications, grid.page, "load")
        grid = Grid()
        grid.rows[0].children.clear()
        grid.rows[0].add("td", text=" ", colspan="2")
        self.fails("partial", read_applications, grid.page, "load")

    def test_table_and_field_ownership(self):
        grid = Grid()
        grid.table.attrs["id"] = "CUSZ_CRLOAD_DVW"
        self.fails("schema", read_applications, grid.page, "load")
        grid = Grid()
        grid.root.add("table", grid.prefix + "$0")
        self.fails("schema", read_applications, grid.page, "load")
        grid = Grid()
        grid.rows[0].add("td").add("table")
        self.fails("schema", read_applications, grid.page, "load")
        for suffix in ("APPR_STATUS$1", "APPR_STATUS_EXTRA$0", "APPR_STATUS$0$1", "NAME$0"):
            grid = Grid()
            grid.status[0].attrs["id"] = grid.prefix + "_" + suffix
            self.fails("partial", read_applications, grid.page, "load")
            self.assertFalse(grid.status[0].evaluations)
        grid = Grid()
        grid.root.add("table", "OTHER").add("tr").children.append(grid.rows[0].children.pop())
        self.fails("partial", read_applications, grid.page, "load")
        grid = Grid()
        grid.date[0].attrs["id"] = "CUSZ_LCD_SMTLS_SUBMIT_DT$0"
        self.fails("mismatch", read_applications, grid.page, "load")

    def test_wrong_page_and_module(self):
        for module in ("LOAD", "any", [], None):
            self.fails("mismatch", read_applications, object(), module)
        grid = Grid()
        self.fails("mismatch", read_applications, grid.page, "late_drop")
        grid.title.attrs["hidden"] = True
        self.fails("navigate", read_applications, grid.page, "load")
        grid.root.add("h2", text="逾期退课")
        self.fails("mismatch", read_applications, grid.page, "load")
        grid = Grid(framed=True)
        grid.page.add("iframe", name="TargetContent")
        self.fails("navigate", read_applications, grid.page, "load")
        grid = Grid()
        grid.root.add("input", "CUSZ_LCD_AP_WRK_SEARCH")
        self.fails("mismatch", read_applications, grid.page, "load")

    def test_changed_page_cannot_be_reported_as_a_complete_or_empty_result(self):
        grid = Grid()
        grid.date[0].after = lambda: grid.body.add("tr")
        self.fails("partial", read_applications, grid.page, "load")
        grid = Grid()

        def replace_results():
            grid.body.children.clear()
            grid.pager.text = "0 of 0"
            grid.caption.add("span", text="无记录", role="status")

        grid.date[0].after = replace_results
        self.fails("partial", read_applications, grid.page, "load")
        grid = Grid()
        grid.date[0].after = lambda: grid.page.children.append(Grid(framed=True).root)
        self.fails("partial", read_applications, grid.page, "load")

    def test_expiry_permission_busy_and_limit(self):
        for code, notice in (("login", "会话已过期"), ("login", "Your session has expired"),
                             ("permission", "没有查看权限"), ("permission", "Access denied"),
                             ("limit", "Too many requests"), ("partial", "仅显示前 5 条")):
            grid = Grid(framed=True)
            grid.root.add("div", text=notice)
            self.fails(code, read_applications, grid.page, "load")
            self.assertFalse(grid.status[0].evaluations)
        grid = Grid(framed=True)
        grid.page.add("input", type="password")
        self.fails("login", read_applications, grid.page, "load")
        grid = Grid()
        grid.root.add("div", "WAIT_win0")
        self.fails("partial", read_applications, grid.page, "load")
        grid = Grid()
        grid.date[0].after = lambda: grid.root.add("div", text="请重新登录")
        self.fails("login", read_applications, grid.page, "load")

    def test_driver_diagnostics_never_propagate(self):
        for code, error in (("timeout", TimeoutError), ("timeout", type("TimeoutError", (Exception,), {})),
                            ("schema", RuntimeError)):
            grid = Grid()
            grid.status[0].error = error("sensitive")
            self.fails(code, read_applications, grid.page, "load")

    def test_injected_and_invalid_fields(self):
        for status in ("Approved 42", "已通过#sensitive", "Approved\nsensitive", "<a>", "1234"):
            grid = Grid()
            grid.status[0].text = status
            self.fails("schema", read_applications, grid.page, "load")
        for date in ("2099-02-29", "2099-11-31", "2099-09-01 24:00", "2099-09-01 5:70 PM",
                     "2099-09-01 13:00 AM", "2099-09-01 00:00:60", "2099-09-01 sensitive",
                     "2099-09-01 08:00 42", "２０９９-０１-０１", "42"):
            grid = Grid()
            grid.date[0].text = date
            self.fails("schema", read_applications, grid.page, "load")
        grid = Grid()
        grid.date[0].add("a", text="sensitive")
        self.fails("schema", read_applications, grid.page, "load")

    def test_summary_is_copied_and_revalidated(self):
        row = {"status": "已批准", "date": "2099-03-01 01:02:03", "masked": "••••07"}
        data = {"module": "load", "rows": [row]}
        result = validate_summary(data, "load")
        self.assertEqual(result, data)
        self.assertIsNot(result["rows"][0], row)
        self.fails("mismatch", validate_summary, data, "approval")
        self.fails("partial", validate_summary, dict(data, rows=[]), "load")
        self.fails("limit", validate_summary, dict(data, rows=[row] * 51), "load")
        for bad in (None, [], {}, dict(data, note="sensitive"), dict(data, rows={}), dict(data, rows=(row,))):
            self.fails("schema", validate_summary, bad, "load")
        for bad in (None, {}, dict(row, extra="sensitive"), {"date": row["date"]},
                    dict(row, status="已批准 sensitive"), dict(row, status="Approved"),
                    dict(row, status=1), dict(row, date="2099-02-29"), dict(row, date="2099/03/01"),
                    dict(row, date="2099-03-01\nsensitive"), dict(row, date=[])):
            self.fails("schema", validate_summary, dict(data, rows=[row, bad]), "load")
        for mask in (None, False, 42, "42", "****42", "••••４２", "••••042", "••••42\n", "••••42 sensitive"):
            self.fails("schema", validate_summary, dict(data, rows=[dict(row, masked=mask)]), "load")


if __name__ == "__main__":
    unittest.main()
