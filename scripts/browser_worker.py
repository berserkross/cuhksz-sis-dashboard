"""One isolated Chrome window per dashboard. No profile reuse or session exports."""
import json
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dashboard.class_search import ClassSearchError, search_classes
from dashboard.catalog import CatalogError, read_catalog
from dashboard.online import result
from dashboard.versions import pack


ENTRY = "https://sis.cuhk.edu.cn/sso/login.html"


def school_page(url):
    try:
        loc = urlsplit(url)
        return (loc.scheme == "https" and loc.netloc.lower() in ("sis.cuhk.edu.cn", "sis.cuhk.edu.cn:443")
                and not loc.path.lower().startswith("/sso/"))
    except (TypeError, ValueError):
        return False


def allowed(page):
    if not school_page(page.url):
        return False
    targets = [frame for frame in page.frames if frame.name == "TargetContent"]
    return len(targets) <= 1 and all(school_page(frame.url) for frame in targets)


class Window:
    def __init__(self, driver):
        self.driver = driver
        self.browser = None
        self.context = None

    def close(self):
        if self.browser is not None and self.browser.is_connected():
            self.browser.close()
        self.context = self.browser = None

    def handle(self, request):
        action = request.get("action")
        live = self.browser is not None and self.browser.is_connected()
        pages = [p for p in self.context.pages if not p.is_closed()] if live else []
        if pages:
            # The sync driver cannot pump navigation events while stdin is idle.
            # A local protocol round trip flushes queued events without reading
            # any fields, inspecting sign-in pages or initiating a network request.
            try:
                pages[0].wait_for_timeout(1)
            except Exception:
                if self.browser.is_connected() and not pages[0].is_closed():
                    return result("navigate")
            pages = ([p for p in self.context.pages if not p.is_closed()]
                     if self.browser.is_connected() else [])
        if action == "open" and not pages:
            self.close()
            self.browser = self.driver.chromium.launch(channel="chrome", headless=False,
                                                       chromium_sandbox=True, timeout=20000)
            self.context = self.browser.new_context(accept_downloads=False, no_viewport=True)
            page = self.context.new_page()
            page.set_default_timeout(8000)
            page.goto(ENTRY, wait_until="commit", timeout=16000)
            return result("login")
        if not pages:
            return result("closed")
        candidates = [p for p in pages if allowed(p)]
        if not candidates:
            return result("login")
        if len(candidates) != 1:
            return result("navigate")
        page = candidates[0]
        if action in ("check", "open"):
            if action == "open":
                page.bring_to_front()
            return result("ready")
        if action == "catalog":
            entries = read_catalog(page, request["code"])
            if not allowed(page):
                return result("login")
            return {"state": "success", "entries": entries}
        if action != "query":
            return result("schema")
        doc = search_classes(page, request["term"], request["code"], career=request["career"])
        if not allowed(page):
            return result("login")
        return {"state": "success", "document": doc}


def main():
    # Playwright disposes of its transient profile on exit. It is never the everyday profile.
    private = ROOT / "local" / "browser-runtime"
    private.mkdir(parents=True, exist_ok=True)
    for name in ("TEMP", "TMP", "TMPDIR"):
        os.environ[name] = str(private)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as driver:
        window = Window(driver)
        try:
            for raw in sys.stdin.buffer:
                try:
                    message = json.loads(raw)
                    reply = window.handle(message)
                except (ClassSearchError, CatalogError) as exc:
                    reply = result(exc.code)
                except Exception as exc:
                    reply = result("timeout" if type(exc).__name__ == "TimeoutError" else "schema")
                sys.stdout.buffer.write((pack(reply) + "\n").encode())
                sys.stdout.buffer.flush()
        finally:
            window.close()


if __name__ == "__main__":
    main()
