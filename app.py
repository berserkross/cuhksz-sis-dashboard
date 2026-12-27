"""Loopback-only HTTP interface for the local course dashboard."""
import argparse
import base64
import binascii
import csv
import json
import re
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from dashboard import catalog_service, plan_service, queries
from scripts.launch import build_id
from dashboard.online import Online
from dashboard.importers import _object
from dashboard.store import LIMIT, Store, prepare


ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "local" / "dashboard.sqlite3"
TEMPLATE = ROOT / "fixtures" / "synthetic.csv"
HOST = "127.0.0.1"
PORT = 8716
STATIC = {
    "/": (ROOT / "web/index.html", "text/html"),
    "/boot.js": (ROOT / "web/boot.js", "text/javascript"),
    "/app.js": (ROOT / "web/app.js", "text/javascript"),
    "/common.js": (ROOT / "web/common.js", "text/javascript"),
    "/versions.js": (ROOT / "web/versions.js", "text/javascript"),
    "/online.js": (ROOT / "web/online.js", "text/javascript"),
    "/catalog.js": (ROOT / "web/catalog.js", "text/javascript"),
    "/personal.js": (ROOT / "web/personal.js", "text/javascript"),
    "/synthetic-catalog.json": (ROOT / "fixtures/synthetic-catalog.json", "application/json"),
    "/synthetic-static.json": (ROOT / "fixtures/synthetic-static.json", "application/json"),
    "/synthetic-v3.json": (ROOT / "fixtures/synthetic-v3.json", "application/json"),
    "/planner.js": (ROOT / "web/planner.js", "text/javascript"),
    "/schedule.js": (ROOT / "web/schedule.js", "text/javascript"),
    "/overview.js": (ROOT / "web/overview.js", "text/javascript"),
    "/style.css": (ROOT / "web/style.css", "text/css"),
    "/template.csv": (TEMPLATE, "text/csv"),
}
UPLOAD_LIMIT = 16 * 1024 * 1024 + 2048
BODY_LIMITS = {"/api/plan": 64 * 1024, "/api/import": UPLOAD_LIMIT, "/api/sis": 4096,
               "/api/catalog": UPLOAD_LIMIT, "/api/planning": 64 * 1024,
               "/api/preview": UPLOAD_LIMIT, "/api/activate": 1024, "/api/query": 64 * 1024}
CSP = (
    "default-src 'none'; img-src data:; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
)


class DashboardServer(ThreadingHTTPServer):
    # Several ES modules and browser preconnects can arrive in the same burst.
    request_queue_size = 32

    def __init__(self, store, port=PORT):
        self.store = store
        self.build = build_id()
        # A running server keeps one coherent release even during a source update.
        self.assets = {}
        for route, (file, mime) in STATIC.items():
            if file.resolve() != file or file.parent not in (ROOT / "web", TEMPLATE.parent):
                raise ValueError("网页资源路径异常")
            download = file.name if file.parent == TEMPLATE.parent else None
            self.assets[route] = (file.read_bytes(), mime, download)
        if self.build != build_id():
            raise RuntimeError("启动期间版本已更改，请重新启动")
        self.online = Online(store)
        super().__init__((HOST, port), Handler)
        self.authority = HOST if self.server_port == 80 else f"{HOST}:{self.server_port}"

    def server_close(self):
        super().server_close()
        self.online.close()

    def handle_error(self, request, client_address):
        # socketserver's default traceback includes client information.
        pass


def snapshot_id(value):
    if type(value) is not int or not 1 <= value < 2**63:
        raise ValueError("快照编号无效")
    return value


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, *args):
        pass

    def reply(self, status, data, mime, *, download=False):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Connection", "close")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{download}"')
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def respond(self, payload, status=200):
        data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
        self.reply(status, data, "application/json")

    def fail(self, status, message):
        self.respond({"error": message}, status)

    def send_error(self, code, message=None, explain=None):
        # Also cover malformed requests and unsupported methods from http.server.
        if code == 501:
            self.fail(405, "不支持该请求方法")
        else:
            self.fail(code, "请求格式错误")

    def parse_request(self):
        if not super().parse_request():
            return False
        authority = self.server.authority
        if self.headers.get_all("Host") != [authority]:
            self.fail(403, "仅允许本机地址")
            return False
        origins = self.headers.get_all("Origin")
        if (self.command == "POST" or origins) and origins != ["http://" + authority]:
            self.fail(403, "仅允许同源请求")
            return False
        # A link from another app can open the empty shell, never the data API.
        landing = (self.command == "GET" and self.path == "/"
                   and self.headers.get("Sec-Fetch-Mode") == "navigate"
                   and self.headers.get("Sec-Fetch-Dest") == "document")
        if not landing and self.headers.get_all("Sec-Fetch-Site") not in (None, ["same-origin"], ["none"]):
            self.fail(403, "禁止跨站请求")
            return False
        # BaseHTTPRequestHandler normalizes leading double slashes.
        if self.requestline.split()[1] != self.path:
            self.fail(400, "请求路径无效")
            return False
        return True

    def do_GET(self):
        self.dispatch(self.get)

    def do_POST(self):
        self.dispatch(self.post)

    def dispatch(self, route):
        try:
            route()
        except RuntimeError:
            self.fail(409, "版本或方案已变化，请刷新并重新预览")
        except (csv.Error, UnicodeError):
            self.fail(400, "CSV 格式或编码无效")
        except json.JSONDecodeError:
            self.fail(500, "本地记录格式错误")
        except ValueError as exc:
            # Store validation errors contain Chinese guidance and CSV line numbers.
            self.fail(404 if str(exc) == "快照不存在" else 400, str(exc))
        except FileNotFoundError:
            self.fail(404, "文件不存在")
        except ConnectionError:
            return
        except Exception:
            # Never include database paths, request data or tracebacks in a response.
            self.fail(500, "本地服务处理失败")

    def get(self):
        path, _, query = self.path.partition("?")
        if path in self.server.assets:
            raw, mime, download = self.server.assets[path]
            return self.reply(200, raw, mime, download=download)
        if path == "/api/health" and not query:
            return self.respond(self.server.build)
        if path == "/api/history" and not query:
            return self.respond(self.server.store.history())
        if path == "/api/snapshots" and not query:
            return self.respond(self.server.store.list())
        if path == "/api/snapshot":
            match = re.fullmatch(r"id=([1-9][0-9]{0,18})", query)
            if not match:
                return self.fail(400, "快照编号无效")
            sid = snapshot_id(int(match[1]))
            return self.respond(self.server.store.read(sid))
        self.fail(404, "资源不存在")

    def post(self):
        if self.path not in BODY_LIMITS:
            return self.fail(404, "资源不存在")
        if "Transfer-Encoding" in self.headers or "Content-Encoding" in self.headers:
            return self.fail(400, "不支持该请求编码")
        if (len(self.headers.get_all("Content-Type", [])) != 1
                or self.headers.get_content_type() != "application/json"):
            return self.fail(415, "请提交 JSON 数据")
        sizes = self.headers.get_all("Content-Length", [])
        if not sizes:
            return self.fail(411, "缺少请求长度")
        if len(sizes) != 1 or not re.fullmatch("[0-9]+", sizes[0]):
            return self.fail(400, "请求长度无效")
        if len(sizes[0]) > 9 or int(sizes[0]) > BODY_LIMITS[self.path]:
            return self.fail(413, "请求过大")
        size = int(sizes[0])
        try:
            raw = self.rfile.read(size)
            if len(raw) != size:
                return self.fail(400, "请求不完整")
            body = json.loads(raw.decode("utf-8"), object_pairs_hook=_object)
        except TimeoutError:
            return self.fail(408, "请求超时")
        except (ValueError, RecursionError):
            return self.fail(400, "请提交有效的 UTF-8 JSON")
        if not isinstance(body, dict):
            return self.fail(400, "需要 JSON 对象")
        store = self.server.store
        if self.path == "/api/planning":
            if body.keys() != {"id", "action", "items", "options"}:
                raise ValueError("请提供快照、操作、课程及排课设置")
            with store.db() as db:
                return self.respond(plan_service.run(db, snapshot_id(body["id"]), body["action"],
                                                     body["items"], body["options"]))
        if self.path == "/api/catalog":
            return self.respond(catalog_service.request(store, body))
        if self.path == "/api/sis":
            return self.respond(self.server.online.request(body))
        if self.path == "/api/query":
            if body.keys() != {"name", "args"}:
                raise ValueError("需要查询名和参数")
            with store.db() as db:
                return self.respond(queries.on_connection(db, body["name"], body["args"]))
        if self.path == "/api/activate":
            if body.keys() != {"id", "expected"}:
                raise ValueError("请提供原版本和目标版本")
            result = store.activate(snapshot_id(body["id"]), expected=snapshot_id(body["expected"]))
            return self.respond(result)
        if self.path == "/api/preview" or self.path == "/api/import" and "file" in body:
            fields = {"term", "file"}
            if self.path == "/api/import":
                fields.update(("mode", "expected"))
            if (body.keys() != fields or not isinstance(body["file"], str)
                    or not isinstance(body["term"], str) or len(body["term"]) > 32):
                raise ValueError("文件参数不完整")
            try:
                content = base64.b64decode(body["file"], validate=True)
            except (ValueError, binascii.Error):
                raise ValueError("文件内容损坏，请重新选择") from None
            if len(content) > LIMIT:
                return self.fail(413, "文件过大")
            snapshot = prepare(content, body["term"].strip() or None)
            if self.path == "/api/preview":
                return self.respond(store.preview(snapshot))
            expected = body["expected"]
            if type(expected) is not int or not 0 <= expected < 2**63:
                raise ValueError("请先预览文件")
            return self.respond(store.install(snapshot, mode=body["mode"], expected=expected))
        if self.path == "/api/import":
            if (body.keys() != {"term", "csv"} or not isinstance(body["term"], str)
                    or not isinstance(body["csv"], str)):
                return self.fail(400, "请提供学期和 CSV 文本")
            raw_csv = body["csv"].encode("utf-8")
            if len(raw_csv) > LIMIT:
                return self.fail(413, "文件过大")
            return self.respond({"id": self.server.store.ingest(body["term"], raw_csv)})
        fields = {"id", "name", "revision", "items"}
        if (body.keys() not in (fields, fields | {"options"})
                or "options" in body and not isinstance(body["options"], dict)):
            return self.fail(400, "方案字段无效")
        try:
            revision = self.server.store.save(
                snapshot_id(body["id"]), body["name"], body["revision"], body["items"],
                options=body.get("options")
            )
        except RuntimeError:
            return self.fail(409, "其他窗口已修改方案，请刷新")
        self.respond({"revision": revision})


def main(argv=None):
    parser = argparse.ArgumentParser(description="本机课表服务")
    parser.add_argument("--port", type=int, default=PORT)
    files = parser.add_mutually_exclusive_group()
    files.add_argument("--import-csv", type=Path)
    files.add_argument("--import-json", type=Path)
    parser.add_argument("--mode", choices=("version", "merge", "archive"), default="version")
    parser.add_argument("--term")
    parser.add_argument("--no-serve", action="store_true")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("端口应为 1 至 65535")
    incoming = args.import_csv or args.import_json
    if args.import_csv and not args.term:
        parser.error("CSV 导入须指定 --term")
    if not incoming and (args.term or args.no_serve or args.mode != "version"):
        parser.error("请提供 --import-csv 或 --import-json")

    try:
        DATABASE.parent.mkdir(parents=True, exist_ok=True)
        store = Store(DATABASE)
        if incoming:
            with incoming.open("rb") as source:
                snap = prepare(source.read(LIMIT + 1), args.term, kind="json" if args.import_json else "csv")
            result = store.install(snap, mode=args.mode)
            print(json.dumps(result, ensure_ascii=True))
        elif not store.list():
            store.ingest("演示", TEMPLATE.read_bytes())
        if not args.no_serve:
            with DashboardServer(store, args.port) as server:
                print(f"http://{server.authority}/", flush=True)
                server.serve_forever()
    except KeyboardInterrupt:
        return
    except (OSError, sqlite3.Error, ValueError, csv.Error):
        parser.exit(1, "启动或导入失败，请检查端口、文件格式和本地数据库。\n")


if __name__ == "__main__":
    main()
