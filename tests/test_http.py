"""Exercise the real HTTP handler with a private in-memory SQLite database."""
import contextlib
import http.client
import io
import json
import sqlite3
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import app
from dashboard.store import Store


class MemoryStore(Store):
    def __init__(self):
        self.connection = sqlite3.connect(":memory:", check_same_thread=False)
        self.connection.execute("PRAGMA temp_store=MEMORY")
        self.lock = threading.Lock()
        super().__init__(":memory:")

    @contextlib.contextmanager
    def db(self):
        # Store normally opens a new connection for each operation.
        with self.lock, self.connection:
            self.connection.row_factory = None
            yield self.connection


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.addCleanup(self.store.connection.close)
        self.server = app.DashboardServer(self.store, port=0)
        self.addCleanup(self.server.server_close)
        self.host, self.port = self.server.server_address
        self.assertEqual(self.host, "127.0.0.1")
        self.origin = f"http://127.0.0.1:{self.port}"
        thread = threading.Thread(target=self.server.serve_forever, args=(0.01,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, data=b"", headers=(), status=200):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=3)
        with contextlib.closing(conn):
            conn.putrequest(method, path, skip_host=True)
            for key, value in headers:
                conn.putheader(key, value)
            conn.endheaders(data)
            with conn.getresponse() as response:
                raw = response.read()
                self.assertEqual(response.status, status)
                self.assertNotIn("Access-Control-Allow-Origin", response.headers)
                self.assertEqual(response.getheader("Cache-Control"), "no-store")
                if response.headers.get_content_type() != "application/json":
                    self.assertEqual(status, 200)
                    return response.headers, raw
                result = json.loads(raw)
                if status >= 400:
                    self.assertEqual(set(result), {"error"})
                    self.assertRegex(result["error"], r"[\u4e00-\u9fff]")
                return result

    @property
    def host_header(self):
        return ("Host", f"127.0.0.1:{self.port}")

    def get(self, path, status=200):
        return self.request("GET", path, headers=[self.host_header], status=status)

    def post(self, path, payload, status=200):
        data = json.dumps(payload, ensure_ascii=False).encode()
        headers = [self.host_header, ("Origin", self.origin),
                   ("Content-Type", "application/json; charset=utf-8"),
                   ("Content-Length", str(len(data)))]
        return self.request("POST", path, data, headers, status)

    def test_health_is_frozen_at_startup(self):
        expected = app.build_id()
        with patch.object(app, "build_id", return_value={}):
            self.assertEqual(self.get("/api/health"), expected)
            self.get("/api/health?q=1", 404)

    def test_catalog_upload_preview_terms_and_isolation(self):
        import base64
        raw = (app.ROOT / "fixtures" / "synthetic-catalog.json").read_bytes()
        payload = dict(action="preview", file=base64.b64encode(raw).decode("ascii"))
        path = "/api/catalog"
        summary = self.post(path, payload)
        self.assertEqual((summary["count"], summary["courses"], summary["synthetic"]), (3, 2, True))
        search = dict(action="browse", synthetic=True)
        self.assertEqual(self.post(path, search)["total"], 0)
        save = dict(payload, action="import", digest=summary["digest"])
        self.post(path, dict(save, digest="stale"), 400)
        self.assertEqual(self.post(path, save)["added"], 3)
        self.assertEqual(self.post(path, save)["added"], 0)
        self.assertEqual(self.post(path, dict(action="browse"))["total"], 0)
        self.assertEqual(self.post(path, search)["total"], 2)
        row = self.post(path, dict(search, code="PAP 1001H"))["rows"][0]
        self.assertEqual([v["version"] for v in row["versions"]], ["2", "1"])
        self.assertEqual(row["terms"], [])
        self.assertEqual(self.get("/api/snapshots"), [])
        for bad in [dict(search, offset=-1), dict(search, synthetic=1), dict(search, url="x"),
                    dict(payload, file="!"), dict(payload, file={}), dict(action="submit")]:
            self.post(path, bad, 400)

    def test_catalog_tool_observes_only_saved_entries_without_contacting_sis(self):
        import base64
        raw = (app.ROOT / "fixtures" / "synthetic-catalog.json").read_bytes()
        payload = dict(action="preview", file=base64.b64encode(raw).decode("ascii"))
        args = dict(code="PAP 1001H", scope="demo")
        request = dict(name="get_course_catalog", args=args)
        with patch.object(self.server.online.bridge, "call") as bridge:
            preview = self.post("/api/catalog", payload)
            self.assertEqual(self.post("/api/query", request)["status"], "not_recorded")
            self.post("/api/catalog", dict(payload, action="import", digest=preview["digest"]))
            changes = self.store.connection.total_changes
            result = self.post("/api/query", request)
            self.assertEqual(result["total"], 2)
            self.assertEqual(result["locator"]["kind"], "demo_only")
            for extra in (dict(term="Test"), dict(snapshot_id=1), dict(action="apply"),
                          dict(receipt="x"), dict(download=True), dict(scope="all")):
                self.post("/api/query", dict(request, args=dict(args, **extra)), 400)
            self.assertEqual(self.store.connection.total_changes, changes)
            self.assertEqual(self.get("/api/snapshots"), [])
            bridge.assert_not_called()

    def test_personal_summary_never_reaches_plans_or_history(self):
        gate = self.server.online
        task = dict(action="applications", module="load", consent=True)
        rows = [dict(status="待审批", date="2052-02-29", masked="••••13")]
        summary = dict(module="load", rows=rows)
        before = self.store.connection.total_changes
        with patch.object(gate.bridge, "call") as call:
            self.get("/api/sis", 404)
            for bad in [dict(task, consent=False), dict(task, module="all"), dict(task, upload="x")]:
                self.post("/api/sis", bad, 400)
            call.assert_not_called()
            call.return_value = dict(state="success", summary=summary, debug="EXCLUDED")
            result = self.post("/api/sis", task)
            self.assertEqual(result["summary"], summary)
            self.assertNotIn("EXCLUDED", json.dumps(result))
            call.assert_called_once_with(task)
            call.return_value = dict(state="success", summary=dict(summary, note="EXCLUDED"))
            failure = self.post("/api/sis", task)
            self.assertEqual(failure["state"], "schema")
            self.assertNotIn("summary", failure)
        self.assertEqual(self.store.connection.total_changes, before)
        self.assertEqual(self.get("/api/history"), [])
        self.assertIsNone(gate.pending)

    def test_local_planning_contract_and_revision_guard(self):
        from test_plan_service import FILE, OPTIONS, LEC, TUT
        sid = self.store.ingest("0190", FILE)
        query = dict(id=sid, action="solve", items=[LEC], options=OPTIONS)
        result = self.post("/api/planning", query)
        self.assertEqual(result["plans"][0]["items"], [LEC, TUT])
        self.assertEqual(self.store.read(sid)["plans"], {})
        report = self.post("/api/planning", dict(query, action="analyse"))
        self.assertEqual(report["status"], "partial")
        for bad in (dict(query, extra=True), dict(query, action="enroll"),
                    dict(query, options=None), dict(query, id=True)):
            self.post("/api/planning", bad, 400)
        save = dict(id=sid, name="C", revision=0, items=[LEC], options=OPTIONS)
        self.post("/api/plan", save)
        self.post("/api/plan", save, 409)
        self.post("/api/plan", dict(save, revision=1, items=[]), 400)
        current = self.get(f"/api/snapshot?id={sid}")["plans"]["C"]
        self.assertEqual(current, dict(items=[LEC], revision=1, options=OPTIONS))

    def test_snapshot_and_plan_round_trip(self):
        self.assertEqual(self.get("/api/snapshots"), [])
        payload = {"term": "演示", "csv": app.TEMPLATE.read_bytes().decode()}
        self.assertEqual(self.post("/api/import", payload), {"id": 1})
        self.assertEqual(self.post("/api/import", payload), {"id": 1})
        self.assertEqual(self.get("/api/snapshots"), self.store.list())
        plan = {"id": 1, "name": "A", "revision": 0, "items": ["DEMO1001/101"]}
        self.assertEqual(self.post("/api/plan", plan), {"revision": 1})
        self.post("/api/plan", plan, 409)
        self.post("/api/plan", dict(plan, revision=1, items=["unknown"]), 400)
        snapshot = self.get("/api/snapshot?id=1")
        self.assertEqual(snapshot, self.store.read(1))
        self.assertEqual(snapshot["plans"]["A"], {"revision": 1, "items": plan["items"]})

    def test_preview_commit_and_switch_versions_with_stale_guard(self):
        from test_importers import encode, v3_snapshot, static_snapshot
        from base64 import b64encode
        def payload(doc):
            return {"term": "0102", "file": b64encode(encode(doc)).decode()}
        first = payload(v3_snapshot())
        preview = self.post("/api/preview", first)
        self.assertEqual((preview["baseline"], preview["total"]), (0, 2))
        self.assertEqual(self.get("/api/snapshots"), [])
        commit = dict(first, expected=0, mode="version")
        sid = self.post("/api/import", commit)["id"]
        self.post("/api/import", commit, 409)
        self.post("/api/import", dict(commit, term="0103"), 400)
        self.post("/api/import", dict(commit, file="@@@"), 400)
        second = payload(static_snapshot())
        other = self.post("/api/import", dict(second, expected=sid, mode="archive"))
        self.assertFalse(other["active"])
        self.post("/api/activate", {"id": other["id"], "expected": other["id"]}, 409)
        self.post("/api/activate", {"id": other["id"], "expected": sid})
        self.assertEqual(self.get("/api/history")[0]["previous_id"], sid)
        self.assertTrue(self.get("/api/snapshots")[0]["active"])
        self.post("/api/activate", {"id": sid, "expected": other["id"]})
        self.assertEqual(self.get("/api/snapshot?id=1")["rows"][0]["number"], "0001")

    def test_file_preview_and_read_only_queries(self):
        from base64 import b64encode
        data = {"term": "Demo", "file": b64encode(app.TEMPLATE.read_bytes()).decode()}
        self.assertEqual(self.post("/api/preview", data)["format"], "csv")
        self.post("/api/preview", dict(data, term=""), 400)
        self.post("/api/preview", dict(data, path="arbitrary"), 400)
        self.post("/api/import", dict(data, mode="version", expected=0))
        result = self.post("/api/query", {"name": "search_classes", "args": {"term": "Demo", "q": "101"}})
        self.assertGreaterEqual(len(result["rows"]), 2)
        self.post("/api/query", {"name": "search_classes", "args": {"term": "Demo", "db": "elsewhere"}}, 400)
        self.post("/api/query", {"name": "save", "args": {}}, 400)
        self.post("/api/activate", {"id": 1, "expected": 1})
        self.assertEqual(len(self.get("/api/history")), 1)

    def test_external_link_reaches_only_the_static_shell(self):
        headers = [self.host_header, ("Sec-Fetch-Site", "cross-site"),
                   ("Sec-Fetch-Mode", "navigate"), ("Sec-Fetch-Dest", "document")]
        self.request("GET", "/", headers=headers)
        self.request("GET", "/api/snapshots", headers=headers, status=403)

    def test_static_allowlist_and_policy(self):
        for route, filename, mime in [
            ("/", "index.html", "text/html"), ("/app.js", "app.js", "text/javascript"),
            ("/boot.js", "boot.js", "text/javascript"),
            ("/planner.js", "planner.js", "text/javascript"), ("/style.css", "style.css", "text/css"),
        ]:
            expected = (app.ROOT / "web" / filename).read_bytes()
            with self.subTest(route=route), patch.object(Path, "read_bytes", side_effect=AssertionError):
                headers, raw = self.get(route)
                self.assertEqual(raw, expected)
                self.assertEqual(headers.get_content_type(), mime)
                csp = headers["Content-Security-Policy"].split("; ")
                self.assertIn("default-src 'none'", csp)
                self.assertIn("script-src 'self'", csp)
                self.assertIn("style-src 'self' 'unsafe-inline'", csp)
                self.assertIn("connect-src 'self'", csp)
        headers, data = self.get("/template.csv")
        self.assertEqual(headers.get_content_disposition(), "attachment")
        self.assertEqual(data, (app.ROOT / "fixtures/synthetic.csv").read_bytes())
        with patch.object(Path, "read_bytes", side_effect=AssertionError):
            for path in ("/index.html", "/app.py", "/../app.py", "/%2e%2e/app.py",
                         "/local/dashboard.sqlite3", "/web/app.js", "/fixtures/synthetic.csv"):
                self.get(path, 404)
            self.get("//app.js", 400)

    def test_host_origin_and_fetch_metadata(self):
        other = "http://example.invalid"
        for headers in ([], [("Host", "example.invalid")], [("Host", "127.0.0.1:1")],
                        [self.host_header] * 2, [self.host_header, ("Origin", other)],
                        [self.host_header, ("Sec-Fetch-Site", "cross-site")]):
            self.request("GET", "/api/snapshots", headers=headers, status=403)
        for origins in ([], [other], ["null"], [self.origin, self.origin], ["http://127.0.0.1:1"]):
            headers = [self.host_header] + [("Origin", value) for value in origins]
            self.request("POST", "/api/import", headers=headers, status=403)
        self.request("OPTIONS", "/api/plan", headers=[self.host_header], status=405)

    def test_body_limits_and_framing(self):
        base = [self.host_header, ("Origin", self.origin)]
        self.request("POST", "/api/plan", headers=base, status=415)
        base.append(("Content-Type", "application/json"))
        length = ("Content-Length", "2")
        for extra, status in [([], 411), ([length, length], 400),
                              ([("Content-Length", "-1")], 400),
                              ([length, ("Transfer-Encoding", "chunked")], 400),
                              ([length, ("Content-Encoding", "gzip")], 400)]:
            self.request("POST", "/api/plan", headers=base + extra, status=status)
        for path, limit in app.BODY_LIMITS.items():
            self.request("POST", path, headers=base + [("Content-Length", str(limit + 1))],
                         status=413)
        for data in (b"\xff", b"{", b"[" * 1200):
            self.request("POST", "/api/import", data, base + [("Content-Length", str(len(data)))], 400)

    def test_invalid_data_and_no_logging(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            for query in ("", "?id=0", "?id=-1", "?id=1&id=2", "?id=9223372036854775808"):
                self.get("/api/snapshot" + query, 400)
            self.get("/api/snapshot?id=1", 404)
            for body in ([], {}, {"term": None, "csv": ""}, {"term": "演示", "csv": "invalid"}):
                self.post("/api/import", body, 400)
            self.post("/api/plan", {"id": True, "name": "A", "revision": 0, "items": []}, 400)
            self.post("/api/plan", {"id": 1, "name": "A", "revision": 0, "items": []}, 404)
            self.post("/api/other", {}, 404)
            self.assertEqual(self.get("/api/snapshots"), [])
        self.assertEqual(output.getvalue(), "")

    def test_internal_errors_hide_details(self):
        with patch.object(self.store, "list", side_effect=sqlite3.DatabaseError("private detail")):
            result = self.get("/api/snapshots", 500)
            self.assertNotIn("private detail", result["error"])
        with patch.object(self.store, "list", side_effect=FileNotFoundError("private path")):
            result = self.get("/api/snapshots", 404)
            self.assertNotIn("private path", result["error"])

    def test_server_rejects_drift_and_unlisted_assets(self):
        with patch.object(app, "build_id", side_effect=[{}, {"build":"changed"}]):
            with self.assertRaises(RuntimeError):
                app.DashboardServer(self.store, port=0)
        with patch.dict(app.STATIC, {"/unlisted": (app.ROOT / "app.py", "text/plain")}):
            self.get("/unlisted", 404)
            with self.assertRaises(ValueError):
                app.DashboardServer(self.store, port=0)
        original = Path.read_bytes
        def changed(file):
            return b"changed" if file == app.ROOT / "web/app.js" else original(file)
        with patch.object(Path, "read_bytes", changed):
            self.assertNotEqual(self.get("/api/health"), app.build_id())
            self.assertNotEqual(self.get("/app.js")[1], b"changed")


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.addCleanup(self.store.connection.close)
        self.enterContext(patch.object(Path, "mkdir"))
        self.factory = self.enterContext(patch("app.Store", return_value=self.store))
        self.server = self.enterContext(patch("app.DashboardServer"))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def test_default_and_custom_port(self):
        app.main([])
        self.factory.assert_called_once_with(app.ROOT / "local/dashboard.sqlite3")
        self.server.assert_called_once_with(self.store, 8716)
        self.server.return_value.__enter__.return_value.serve_forever.assert_called_once()
        self.assertEqual(self.store.read(1)["term"], "演示")
        with patch.object(self.store, "ingest") as ingest:
            app.main(["--port", "9000"])
            ingest.assert_not_called()
        self.server.assert_called_with(self.store, 9000)

    def test_import_only_skips_demo_and_server(self):
        app.main(["--import-csv", str(app.TEMPLATE), "--term", "春季", "--no-serve"])
        self.server.assert_not_called()
        self.assertEqual([row["term"] for row in self.store.list()], ["春季"])


if __name__ == "__main__":
    unittest.main()
