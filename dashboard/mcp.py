"""A local, newline-delimited MCP server. Run with python -B cli.py mcp."""
from collections import deque
import json
from pathlib import Path
import sys
from time import monotonic

from .queries import ArgumentError, SCHEMAS, execute


DATABASE = Path(__file__).resolve().parents[1] / "local" / "dashboard.sqlite3"
PROTOCOL_VERSION = "2025-06-18"
MAX_INPUT = 64 * 1024
_DESCRIPTIONS = {
    "list_terms": "分页列出本地学期快照和活动标记，可用 term 筛选。历史数据不代表实时余位。",
    "search_classes": "用 term 或 snapshot_id 查询。q 搜课号、班号、名称、教师和时间，"
                      "精确班号展开同课全部班。day 为周一至日 1–7，start、end 为相交时段的分钟数。",
    "get_section": "用 term 或 snapshot_id 和保留前导零的 number 取教学班及同课各班。空值代表未知。",
    "compare_plans": "用 term 或 snapshot_id 对比显式给定的两组班号，仅分析课表，不核实选课资格。",
    "diff_snapshots": "比较 before 和 after 快照。范围不明或不同时，单侧记录仅表明该侧可见。",
    "get_course_catalog": "按完整课号查询本机独立目录及人工大纲入口提示。明确指定 local 或 demo。"
                          "不能证明某学期开课、大纲适用版本、下载权限或个人资格。不联网、不打开课程附件。",
}


def list_tools():
    return [{"name": name, "description": _DESCRIPTIONS[name], "inputSchema": schema,
             "annotations": {"readOnlyHint": True, "destructiveHint": False,
                             "idempotentHint": True, "openWorldHint": False}}
            for name, schema in SCHEMAS.items()]


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("重复 JSON 字段")
    return result


def _invalid_number(_):
    raise ValueError("非 JSON 数值")


def parse_json(raw):
    """Decode one bounded UTF-8 request without silently replacing duplicate keys."""
    if len(raw) > MAX_INPUT:
        raise ValueError("输入过长")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_object, parse_constant=_invalid_number)
    except (ValueError, RecursionError):
        raise ValueError("无效 JSON") from None


def _json(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def write_json(stream, data):
    stream.write((_json(data) + "\n").encode("utf-8"))
    stream.flush()


def _error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _tool_error(message):
    return {"isError": True, "content": [{"type": "text", "text": message}]}


class Session:
    """One sequential stdio connection. Notifications never trigger queries."""

    def __init__(self, db_path):
        self.db_path = db_path
        self.initialized = False
        self.calls = deque()

    def _call(self, params):
        name = params.get("name")
        if params.keys() - {"name", "arguments", "_meta"} or type(name) is not str or name not in SCHEMAS:
            raise ArgumentError("未知工具或无效参数")
        now = monotonic()
        while self.calls and self.calls[0] <= now - 1:
            self.calls.popleft()
        if len(self.calls) >= 30:
            return _tool_error("查询过于频繁，请稍后重试")
        self.calls.append(now)
        try:
            data = execute(self.db_path, name, params.get("arguments", {}))
        except ArgumentError:
            raise
        except ValueError as exc:
            return _tool_error(str(exc))
        return {"isError": False, "structuredContent": data,
                "content": [{"type": "text", "text": _json(data)}]}

    def handle(self, request):
        if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
            return _error(None, -32600, "Invalid Request")
        method = request.get("method")
        if not isinstance(method, str):
            if "result" in request or "error" in request:
                return None
            return _error(None, -32600, "Invalid Request")
        if "id" not in request:
            return None
        rid = request["id"]
        if type(rid) not in (str, int) or (isinstance(rid, str) and
                (len(rid) > 256 or any(0xD800 <= ord(c) <= 0xDFFF for c in rid))):
            return _error(None, -32600, "Invalid Request")
        params = request.get("params", {})
        if not isinstance(params, dict) or not isinstance(params.get("_meta", {}), dict):
            return _error(rid, -32602, "Invalid params")
        if method == "initialize":
            if self.initialized:
                return _error(rid, -32600, "Already initialized")
            if (not isinstance(params.get("protocolVersion"), str)
                    or not isinstance(params.get("capabilities", {}), dict)
                    or not isinstance(params.get("clientInfo", {}), dict)):
                return _error(rid, -32602, "Invalid initialize params")
            self.initialized = True
            result = {"protocolVersion": PROTOCOL_VERSION,
                      "capabilities": {"tools": {"listChanged": False}},
                      "serverInfo": {"name": "course-dashboard", "version": "1.0.0"}}
        elif method == "ping":
            result = {}
        elif not self.initialized:
            return _error(rid, -32002, "Initialize first")
        elif method == "tools/list":
            if params.keys() - {"_meta"}:
                return _error(rid, -32602, "Invalid params")
            result = {"tools": list_tools()}
        elif method == "tools/call":
            try:
                result = self._call(params)
            except ArgumentError as exc:
                return _error(rid, -32602, str(exc))
            except Exception:
                # No database, traceback or host details go on the wire.
                return _error(rid, -32603, "Internal error")
        else:
            return _error(rid, -32601, "Method not found")
        return {"jsonrpc": "2.0", "id": rid, "result": result}


def serve(db_path=DATABASE, stdin=None, stdout=None):
    """Serve binary streams until EOF, draining oversized frames in bounded chunks."""
    source = stdin if stdin is not None else sys.stdin.buffer
    sink = stdout if stdout is not None else sys.stdout.buffer
    session = Session(db_path)
    while line := source.readline(MAX_INPUT + 1):
        if len(line) > MAX_INPUT:
            while line and not line.endswith(b"\n"):
                line = source.readline(MAX_INPUT + 1)
            reply = _error(None, -32600, "Request too large")
        else:
            try:
                request = parse_json(line)
            except ValueError:
                reply = _error(None, -32700, "Parse error")
            else:
                reply = session.handle(request)
        if reply is not None:
            write_json(sink, reply)


if __name__ == "__main__":
    serve()
