"""Serialize explicit reads. Only the private child process owns the browser."""
import importlib.util
import json
import os
from pathlib import Path
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time

from .applications import LOAD_DIAGNOSTICS, ApplicationError, authorised, validate_summary
from .catalog import parse_catalog, save_catalog
from .versions import prepare, pack

ROOT = Path(__file__).resolve().parents[1]
SUPPORT = ("--offline", "--no-project", "--no-python-downloads", "--python", "3.12",
           "--with", "playwright==1.65.2", "--with", "greenlet==3.5.6")
_MESSAGES = {
    "offline": "尚未连接。请打开专用 Chrome 窗口，登录后进入对应页面。",
    "install": "在线组件不可用。请运行 setup-online.cmd 准备依赖，再重试连接。",
    "login": "请在专用 Chrome 内完成学校登录和验证，随后打开目标页面。",
    "ready": "已打开学校页面。请进入相应查询页后操作。",
    "navigate": "未找到对应页面。请在专用 Chrome 中打开指定查询入口。",
    "permission": "当前账号没有查看权限，已停止读取。",
    "empty": "校方明确返回无匹配记录，本地版本保持不变。",
    "limit": "查询超量或受限，请缩小范围，稍后手动再试。",
    "mismatch": "查询回显与预期不一致，请核对学期、层次及代码。",
    "schema": "页面或数据结构与预期不符，已停止读取。",
    "partial": "无法确认数据完整，当前版本未更改。",
    "busy": "同一窗口正在处理另一项查询，请等它结束再试。",
    "timeout": "本次读取等待超时，未自动重试。请检查专用 Chrome。",
    "expired": "预览已失效，请重新执行查询。",
    "closed": "查询窗口已关闭，临时结果已清除。",
    "success": "已完成只读查询。",
}


def result(state, **data):
    if state not in _MESSAGES:
        state = "schema"
    return dict(state=state, message=_MESSAGES[state], **data)


def _command():
    suffix = ["-I", "-B", str(ROOT / "scripts" / "browser_worker.py")]
    if importlib.util.find_spec("playwright"):
        return [sys.executable, *suffix]
    uv = shutil.which("uv")
    if not uv:
        return None
    return [uv, "run", *SUPPORT, "python", *suffix]


class BrowserBridge:
    """A single request/reply pipe. Never expose a URL, browser selector or command input."""

    def __init__(self):
        self.proc = None

    @property
    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def close(self):
        proc, self.proc = self.proc, None
        if proc is not None:
            try:
                proc.stdin.close()
                proc.wait(timeout=6)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=3)
            finally:
                proc.stdout.close()

    def call(self, task):
        op = task["action"]
        if op == "disconnect":
            self.close()
            return result("closed")
        if not self.alive:
            self.close()
            if op != "open":
                return result("offline")
            command = _command()
            if not command:
                return result("install")
            child_env = dict(os.environ)
            for key in ("DEBUG", "PWDEBUG", "PW_TEST_CONNECT_WS_ENDPOINT", "NODE_OPTIONS"):
                child_env.pop(key, None)
            child_env.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
            try:
                self.proc = subprocess.Popen(command, cwd=ROOT, env=child_env, shell=False,
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except OSError:
                return result("install")
        proc = self.proc
        replies = queue.Queue(maxsize=1)

        def receive():
            try:
                replies.put(proc.stdout.readline(12 * 1024 * 1024 + 1))
            except (ValueError, OSError):
                replies.put(b"")

        try:
            proc.stdin.write((pack(task) + "\n").encode())
            proc.stdin.flush()
            threading.Thread(target=receive, daemon=True).start()
            line = replies.get(timeout=120 if op in ("query", "catalog", "applications") else 40)
            if not line.endswith(b"\n"):
                raise ValueError()
            reply = json.loads(line)
            if not isinstance(reply, dict) or reply.get("state") not in _MESSAGES:
                raise ValueError()
            return reply
        except queue.Empty:
            self.close()
            return result("timeout")
        except (OSError, ValueError, TypeError, RecursionError):
            self.close()
            return result("install" if op == "open" else "closed")


_CODE = re.compile(r"[A-Z]{2,10}[0-9]{3,6}[A-Z]{0,3}")


def _course(value):
    if not isinstance(value, str) or not re.fullmatch("[a-zA-Z0-9 ]{1,40}", value):
        raise ValueError("请填写准确的课程代码")
    code = value.replace(" ", "").upper()
    if not _CODE.fullmatch(code):
        raise ValueError("请填写准确的课程代码，保留字母后缀")
    return code


def _exact(data, *names):
    if data.keys() != {"action", *names}:
        raise ValueError("不支持该查询参数")


class Online:
    def __init__(self, store, bridge=None):
        self.store = store
        self.bridge = bridge or BrowserBridge()
        self.guard = threading.Lock()
        self.pending = None
        self.last = "offline"

    def close(self):
        with self.guard:
            self.pending = None
            self.bridge.close()

    def request(self, data):
        if not isinstance(data, dict) or not isinstance(data.get("action"), str):
            raise ValueError("请指定查询操作")
        if not self.guard.acquire(blocking=False):
            return result("busy")
        try:
            reply = self._request(data)
            self.last = reply["state"]
            return reply
        finally:
            self.guard.release()

    def _request(self, data):
        action = data["action"]
        if action in ("open", "disconnect", "check"):
            _exact(data)
            self.pending = None
            # Never relay diagnostics or uncontrolled driver text to the web UI.
            state = self.bridge.call({"action": action})["state"]
            return result(state)
        if action == "apply":
            _exact(data, "receipt")
            return self._apply(data["receipt"])
        if action == "applications":
            if not authorised(data):
                raise ValueError("请单独同意读取指定的申请模块")
            self.pending = None
            module = data["module"]
            reply = self.bridge.call(dict(action=action, module=module, consent=True))
            if "diagnostic" in reply:
                reason = reply["diagnostic"]
                if (module != "load" or type(reason) is not str or reason not in LOAD_DIAGNOSTICS
                        or reply["state"] != LOAD_DIAGNOSTICS[reason] or "summary" in reply):
                    return result("schema")
                return result(reply["state"], diagnostic=reason)
            if reply["state"] != "success":
                return result(reply["state"])
            try:
                return result("success", summary=validate_summary(reply.get("summary"), module))
            except ApplicationError as exc:
                return result(exc.code)
        if action == "catalog":
            _exact(data, "code")
            code = _course(data["code"])
            self.pending = None
            reply = self.bridge.call(dict(action=action, code=code))
            if reply["state"] != "success":
                return result(reply["state"])
            try:
                entries = parse_catalog(pack(reply["entries"]).encode())
                if len(entries) > 100 or any(e["code"] != code or e["synthetic"] for e in entries):
                    return result("mismatch")
            except (KeyError, TypeError, ValueError, RecursionError):
                return result("mismatch")
            receipt = secrets.token_urlsafe(18)
            self.pending = (receipt, time.monotonic() + 600, entries, None)
            return result("success", entries=entries, receipt=receipt)
        if action != "query":
            raise ValueError("只支持已验证的只读查询")
        _exact(data, "term", "code", "career")
        code = _course(data["code"])
        term, career = data["term"], data["career"]
        if not isinstance(term, str) or not re.fullmatch("[0-9]{4}", term):
            raise ValueError("学期号应为四位数字")
        if career not in ("", "UGRD", "TPG", "RPG"):
            raise ValueError("请从列表选择修读层次")
        self.pending = None
        reply = self.bridge.call(dict(action="query", term=term, code=code, career=career))
        if reply["state"] != "success":
            return result(reply["state"])
        try:
            parsed = prepare(pack(reply["document"]).encode(), term, live_code=code, career=career)
        except (KeyError, TypeError, ValueError, RecursionError):
            return result("mismatch")
        preview = self.store.preview(parsed)
        receipt = None
        if preview["can_merge"] or not preview["baseline"]:
            receipt = secrets.token_urlsafe(18)
            self.pending = (receipt, time.monotonic() + 600, parsed, preview["baseline"])
        return result("success", rows=parsed["rows"], preview=preview, receipt=receipt)

    def _apply(self, receipt):
        if not isinstance(receipt, str) or len(receipt) > 64 or not receipt.isascii():
            raise ValueError("预览标识无效")
        if not self.pending or not secrets.compare_digest(self.pending[0], receipt):
            return result("expired")
        _, expires, snap, base = self.pending
        self.pending = None
        if time.monotonic() > expires:
            return result("expired")
        if base is None:
            with self.store.db() as db:
                db.execute("BEGIN IMMEDIATE")
                return result("success", catalog=save_catalog(db, snap, "sis"))
        saved = self.store.install(snap, mode="merge" if base else "first_read", expected=base)
        return result("success", saved=saved)
