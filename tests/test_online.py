"""No browser or authentication secrets in this suite."""
import json
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from dashboard.online import Online, BrowserBridge
from scripts.browser_worker import allowed, school_page, Window
from test_store import MemoryStore
from test_versions import example, candidate


READ = {"action": "query", "term": "0102", "code": "zz 0007x", "career": ""}
APPLY = {"action": "apply"}


class MockBrowser:
    def __init__(self):
        self.alive = False
        self.tasks = []
        self.state = "success"
        self.doc = example()
        self.doc.update(scope="course", source="sis-class-search")

    def call(self, task):
        self.tasks.append(task)
        if task["action"] == "open":
            self.alive = True
            return {"state": "login"}
        return {"state": self.state, "document": self.doc, "detail": "EXCLUDED"}

    def close(self):
        self.alive = False


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.addCleanup(self.store.conn.close)
        self.browser = MockBrowser()
        self.gate = Online(self.store, self.browser)

    def test_invalid_fields_never_contact_browser(self):
        for value in [None, 0, {}, dict(READ, term=102), dict(READ, career="anything"),
                      dict(READ, code=""), dict(READ, code="ZZ1?"), dict(READ, term="0102\n"),
                      dict(READ, url="external"), dict(READ, code="*"), {"action": "submit"},
                      {"action": "open", "script": "x"}, dict(READ, code=["X"])]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.gate.request(value)
        self.assertEqual(self.browser.tasks, [])
        self.assertEqual(self.store.list(), [])

    def test_preview_isolated_first_course_and_no_replay(self):
        message = self.gate.request(READ)
        self.assertEqual(self.browser.tasks[0]["code"], "ZZ0007X")
        self.assertNotIn("EXCLUDED", json.dumps(message))
        self.assertNotIn("not-for-export", json.dumps(message))
        self.assertFalse(message["preview"]["complete"])
        self.assertFalse(self.store.list())
        call = dict(APPLY, receipt=message["receipt"])
        self.assertEqual(self.gate.request(dict(call, receipt="invalid"))["state"], "expired")
        self.assertTrue(self.gate.request(call)["saved"]["active"])
        self.assertEqual(self.gate.request(call)["state"], "expired")
        meta, = self.store.list()
        self.assertEqual((meta["scope"],meta["identity"]), ("course","browser"))
        self.assertEqual(len(self.browser.tasks), 1)

    def test_preview_expiration_and_concurrent_import(self):
        first = self.gate.request(READ)
        with patch("dashboard.online.time.monotonic", return_value=10**12):
            self.assertEqual(self.gate.request(dict(APPLY, receipt=first["receipt"]))["state"], "expired")
        second = self.gate.request(READ)
        self.store.install(candidate(example()))
        with self.assertRaises(RuntimeError):
            self.gate.request(dict(APPLY, receipt=second["receipt"]))
        self.assertEqual(len(self.store.list()), 1)

    def test_failed_attempts_never_reuse_old_observation(self):
        base = self.store.install(candidate(example()))["id"]
        self.store.save(base,"A",0,["ZZ0007X/0001"])
        saved = self.store.read(base)
        first = self.gate.request(READ)
        for self.browser.state in ["login", "empty", "partial", "limit", "timeout", "permission", "schema"]:
            reply = self.gate.request(READ)
            self.assertEqual(reply["state"], self.browser.state)
            self.assertNotIn("EXCLUDED", json.dumps(reply))
        self.browser.state = "success"
        self.browser.doc["term"] = "0103"
        self.assertEqual(self.gate.request(READ)["state"], "mismatch")
        self.assertEqual(self.gate.request(dict(APPLY, receipt=first["receipt"]))["state"], "expired")
        self.assertEqual(self.store.read(base), saved)
        self.assertEqual(len(self.store.list()), 1)

    def test_catalog_separate_preview_and_one_use(self):
        from dashboard.catalog import browse
        task = dict(action="catalog", code="ZZ 0007X")
        entry = dict(code="ZZ0007X", title="Synthetic subject", other="EXCLUDED")
        with patch.object(self.browser, "call", return_value=dict(state="success", entries=[entry])):
            preview = self.gate.request(task)
            self.assertNotIn("EXCLUDED", json.dumps(preview))
            with self.store.db() as db:
                self.assertEqual(browse(db)["total"], 0)
            save = dict(APPLY, receipt=preview["receipt"])
            self.assertEqual(self.gate.request(save)["catalog"]["added"], 1)
            self.assertEqual(self.gate.request(save)["state"], "expired")
            with self.store.db() as db:
                self.assertEqual(browse(db)["rows"][0]["versions"][0]["source"], "sis")
            self.assertEqual(self.store.list(), [])
            for bad in [dict(entry, synthetic=True), dict(entry, code="ZZ0007"), {}]:
                self.browser.call.return_value = dict(state="success", entries=[bad])
                self.assertEqual(self.gate.request(task)["state"], "mismatch")
            self.browser.call.return_value = dict(state="permission")
            self.assertEqual(self.gate.request(task)["state"], "permission")

    def test_consent_module_and_operation_are_all_required(self):
        task = dict(action="applications", module="load", consent=True)
        for bad in [dict(action="applications", module="load"), dict(task, consent=1),
                    dict(task, module=[]), dict(task, module="all"), dict(task, consent=False),
                    dict(task, content=True), dict(task, selector=".untrusted")]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.gate.request(bad)
            self.assertEqual(Window(None).handle(bad)["state"], "permission")
        self.assertFalse(self.browser.tasks)
        with self.gate.guard:
            self.assertEqual(self.gate.request(task)["state"], "busy")
        self.assertFalse(self.browser.tasks)

    def test_transient_summary_is_revalidated_and_never_saved(self):
        self.gate.request(READ)
        self.assertIsNotNone(self.gate.pending)
        for module in ("load", "late_drop", "approval"):
            task = dict(action="applications", module=module, consent=True)
            row = dict(status="待审批", masked="••••18", date="2058-01-29")
            summary = dict(module=module, rows=[row])
            with patch.object(self.browser, "call") as call:
                call.return_value = dict(state="success", summary=summary, raw="EXCLUDED")
                reply = self.gate.request(task)
                call.assert_called_once_with(task)
                self.assertEqual(reply["summary"], summary)
                self.assertNotIn("EXCLUDED", json.dumps(reply))
                self.assertNotIn("receipt", reply)
                self.assertIsNone(self.gate.pending)
                for bad in (dict(summary, rows=[dict(row, masked="EXCLUDED")]),
                            dict(summary, rows=[dict(row, name="EXCLUDED")]),
                            dict(summary, module="other"), None):
                    call.return_value = dict(state="success", summary=bad)
                    self.assertIn(self.gate.request(task)["state"], ("mismatch", "schema"))
                for state in ("login", "permission", "empty", "partial", "schema"):
                    call.return_value = dict(state=state, summary=summary)
                    rejected = self.gate.request(task)
                    self.assertEqual(rejected["state"], state)
                    self.assertNotIn("summary", rejected)
        self.assertFalse(self.store.list())

    def test_one_request_at_a_time(self):
        with self.gate.guard:
            self.assertEqual(self.gate.request(READ)["state"], "busy")
        self.assertEqual(self.browser.tasks, [])
        self.assertEqual(self.gate.request({"action":"open"})["state"], "login")
        self.gate.close()
        self.assertFalse(self.browser.alive)

    def test_strict_origin_and_frame_gate(self):
        good = "https://sis.cuhk.edu.cn/psp/example"
        self.assertTrue(school_page(good))
        for bad in ("http://sis.cuhk.edu.cn/", "https://sis.cuhk.edu.cn.invalid/",
                    "https://sis.cuhk.edu.cn:12345/", "https://sis.cuhk.edu.cn/sso/login.html",
                    "https://sis.cuhk.edu.cn@host.invalid/", "about:blank"):
            self.assertFalse(school_page(bad))
            frame = SimpleNamespace(name="TargetContent",url=bad)
            self.assertFalse(allowed(SimpleNamespace(url=good, frames=[frame])))
        window = Window(None)
        self.assertEqual(window.handle(READ)["state"], "closed")
        window.browser = SimpleNamespace(is_connected=lambda: True)
        page = SimpleNamespace(url=good, frames=[], is_closed=lambda: False, wait_for_timeout=lambda _: None)
        window.context = SimpleNamespace(pages=[page, page])
        self.assertEqual(window.handle(READ)["state"], "navigate")

    def test_refresh_after_manual_navigation_and_close(self):
        window = Window(None)
        window.browser = SimpleNamespace(is_connected=lambda: True)
        tab = SimpleNamespace(url="https://sis.cuhk.edu.cn/sso/login.html", frames=[], is_closed=lambda: False)
        window.context = SimpleNamespace(pages=[tab])
        tab.wait_for_timeout = lambda _: setattr(tab, "url", "https://sis.cuhk.edu.cn/psp/example")
        self.assertEqual(window.handle({"action": "check"})["state"], "ready")
        tab.wait_for_timeout = lambda _: setattr(tab, "url", "https://other.invalid/psp/example")
        self.assertEqual(window.handle(READ)["state"], "login")
        tab.wait_for_timeout = lambda _: setattr(window.context, "pages", [])
        self.assertEqual(window.handle(READ)["state"], "closed")

    def test_no_implicit_process_start_or_retry(self):
        with patch.object(subprocess, "Popen") as launch:
            bridge = BrowserBridge()
            self.assertEqual(bridge.call(READ)["state"], "offline")
            self.assertEqual(bridge.call({"action":"check"})["state"], "offline")
            launch.assert_not_called()
            with patch("dashboard.online._command", return_value=None):
                self.assertEqual(bridge.call({"action":"open"})["state"], "install")
            launch.assert_not_called()
