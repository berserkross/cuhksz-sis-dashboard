"""Exercise CLI and MCP framing through binary streams with synthetic data."""
import io
import json
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

import cli
from dashboard import mcp


PATH = Path("synthetic.sqlite3")
INIT = {"jsonrpc": "2.0", "id": 0, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                   "clientInfo": {"name": "synthetic", "version": "1"}}}
READY = {"jsonrpc": "2.0", "method": "notifications/initialized"}


def request(method, rid=1, **params):
    return {"jsonrpc": "2.0", "id": rid, "method": method, "params": params}


def call(name="list_terms", rid=1, **args):
    return request("tools/call", rid, name=name, arguments=args)


def frame(message):
    return (message if isinstance(message, bytes) else json.dumps(message).encode()) + b"\n"


class StdioTests(unittest.TestCase):
    def setUp(self):
        connect = sqlite3.connect

        def synthetic(database, **options):
            self.assertEqual(database, PATH.absolute().as_uri() + "?mode=ro")
            self.assertTrue(options["uri"])
            db = connect(":memory:")
            db.executescript("""
                CREATE TABLE snapshot(id INTEGER PRIMARY KEY, term, digest, created, total, courses);
                CREATE TABLE section(snapshot_id INTEGER, number TEXT, body TEXT);
                INSERT INTO snapshot VALUES(1,'演示','PRIVATE','2032',1,1);
            """)
            row = {"code": "ABC1001H", "number": "0001", "title": "示例\n班", "private": "PRIVATE"}
            db.execute("INSERT INTO section VALUES(1,'0001',?)", (json.dumps(row),))
            db.commit()
            return db

        self.connect = self.enterContext(patch("dashboard.queries.sqlite3.connect", side_effect=synthetic))

    def cli(self, argv, data=b"", status=0):
        sink = io.BytesIO()
        code = cli.main(argv, db_path=PATH, stdin=io.BytesIO(data), stdout=sink)
        self.assertEqual(code, status)
        self.assertNotIn(b"PRIVATE", sink.getvalue())
        return [json.loads(line.decode("utf-8")) for line in sink.getvalue().splitlines()]

    def exchange(self, *messages):
        return self.cli(["mcp"], b"".join(frame(m) for m in messages))

    def test_handshake_tools_and_query(self):
        hello, tools, result, pong = self.exchange(
            INIT, READY, request("tools/list"), call("search_classes", "abc", term="演示", q="示例"),
            request("ping", 3))
        self.assertEqual(hello["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(set(hello["result"]["capabilities"]), {"tools"})
        listed = tools["result"]["tools"]
        self.assertEqual({t["name"] for t in listed},
                         {"list_terms", "search_classes", "get_section", "compare_plans", "diff_snapshots",
                          "get_course_catalog"})
        for tool in listed:
            self.assertTrue(tool["annotations"]["readOnlyHint"])
            schema = tool["inputSchema"]
            self.assertFalse(schema["additionalProperties"])
            self.assertFalse(set(schema["properties"]) & {"path", "db_path", "sql", "plan"})
        self.assertEqual(result["id"], "abc")
        data = result["result"]
        self.assertFalse(data["isError"])
        self.assertEqual(json.loads(data["content"][0]["text"]), data["structuredContent"])
        self.assertEqual(data["structuredContent"]["rows"][0]["title"], "示例\n班")
        self.assertEqual(pong, {"jsonrpc": "2.0", "id": 3, "result": {}})
        self.connect.assert_called_once()

    def test_missing_catalog_table_is_a_tool_error_and_old_queries_still_work(self):
        args = dict(scope="local", code="ABC1001H")
        _, bad, absent, terms = self.exchange(
            INIT, call("get_course_catalog", 1, **args, term="Demo"),
            call("get_course_catalog", 2, **args), call("list_terms", 3))
        self.assertEqual(bad["error"]["code"], -32602)
        self.assertTrue(absent["result"]["isError"])
        self.assertEqual(absent["result"]["content"][0]["text"], "本地目录不可用")
        self.assertNotIn("structuredContent", absent["result"])
        self.assertEqual(terms["result"]["structuredContent"]["total"], 1)
        self.assertEqual(self.connect.call_count, 2)

    def test_notifications_never_query_and_errors_are_distinct(self):
        notification = call()
        del notification["id"]
        replies = self.exchange(
            call(rid=10), INIT, READY, notification, request("resources/read", 2),
            call("read_file", 3), call("list_terms", 4, path="bad"),
            call("compare_plans", 5, term="演示", left="A", right=[]),
            call("get_section", 6, snapshot_id=1, number="0002"), call(rid=7))
        self.assertEqual([r["id"] for r in replies], [10, 0, 2, 3, 4, 5, 6, 7])
        self.assertEqual([r["error"]["code"] for r in replies if "error" in r],
                         [-32002, -32601, -32602, -32602, -32602])
        self.assertTrue(replies[-2]["result"]["isError"])
        self.assertFalse(replies[-1]["result"]["isError"])
        self.assertEqual(self.connect.call_count, 2)

    def test_bad_and_oversized_lines_do_not_break_next_request(self):
        replies = self.exchange(
            b"{", b"\xff", b'{"id":1,"id":2}', b'{"n":NaN}', b"X" * (2 * mcp.MAX_INPUT),
            [], request("ping", True), request("ping", None), INIT, READY, call())
        self.assertEqual([r["error"]["code"] for r in replies[:-2]],
                         [-32700] * 4 + [-32600] * 4)
        self.assertEqual(replies[-1]["result"]["structuredContent"]["total"], 1)

    def test_version_negotiation_and_rate_limit(self):
        hello = {**INIT, "params": {**INIT["params"], "protocolVersion": "other"}}
        with patch.object(mcp, "monotonic", side_effect=[1] * 31 + [2]):
            replies = self.exchange(hello, READY, *(call(rid=i) for i in range(1, 33)))
        self.assertEqual(replies[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertTrue(replies[-2]["result"]["isError"])
        self.assertFalse(replies[-1]["result"]["isError"])

    def test_safe_database_error(self):
        self.connect.side_effect = sqlite3.OperationalError("PRIVATE")
        replies = self.exchange(INIT, READY, call())
        self.assertTrue(replies[-1]["result"]["isError"])
        self.assertIn("error", self.cli(["list_terms"], status=2)[0])

    def test_cli_json_stdin_and_positional(self):
        args = {"snapshot_id": 1, "number": "0001"}
        expected = self.cli(["get_section", json.dumps(args)])
        self.assertEqual(expected, self.cli(["get_section", "-"], frame(args)))
        self.assertEqual(expected, self.cli([], frame({"name": "get_section", "args": args})))
        self.assertEqual(expected[0]["section"]["code"], "ABC1001H")
        self.assertEqual(self.cli(["list_terms"])[0]["total"], 1)

    def test_cli_describes_only_public_tools_without_database(self):
        tools = self.cli(["--schema"])[0]["tools"]
        self.assertEqual({t["name"] for t in tools}, set(mcp.SCHEMAS))
        self.assertTrue(all(t["annotations"]["readOnlyHint"] for t in tools))
        self.connect.assert_not_called()

    def test_cli_no_open_on_invalid_arguments(self):
        for argv, body in ((["--db", "elsewhere"], b""), (["mcp", "elsewhere"], b""),
                           (["list_terms", "[]"], b""), (["sync"], b""), ([], b"{"),
                           ([], frame({"name": "list_terms", "db_path": "bad"})),
                           (["search_classes", "-"], b"x" * (mcp.MAX_INPUT + 1))):
            self.assertIn("error", self.cli(argv, body, status=2)[0])
        self.connect.assert_not_called()
