"""Optional end-to-end regression in system Chrome. Every input is synthetic."""
import argparse
import json
import os
from pathlib import Path
import sys
import threading
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app
from scripts.check_support import fresh_directory


@contextmanager
def running(path, bridge=None):
    store = app.Store(path)
    if not store.list():
        store.ingest("演示", app.TEMPLATE.read_bytes())
    with app.DashboardServer(store, port=0) as server:
        if bridge is not None:
            server.online.bridge = bridge
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        try:
            yield "http://" + server.authority
        finally:
            server.shutdown()
            thread.join()


def open_page(browser, url, width, height, faults, *, interrupt=False):
    """Record only fixed start-up paths and status codes in synthetic CI diagnostics."""
    from playwright.sync_api import expect
    page = browser.new_page(viewport={"width": width, "height": height}, locale="zh-CN")
    page.set_default_timeout(10000)
    page.on("pageerror", lambda exc: faults.append(type(exc).__name__))
    page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url + "/")
               else route.abort())
    failed = []

    def note_failure(request, status):
        path = request.url.removeprefix(url).split("?", 1)[0]
        if path in app.STATIC or path in ("/api/snapshots", "/api/snapshot"):
            failed.append((path, status))

    page.on("requestfailed", lambda req: note_failure(req, req.failure))
    page.on("response", lambda r: note_failure(r.request, r.status) if r.status >= 400 else None)
    if interrupt:
        page.route(url + "/planner.js", lambda route: route.abort(), times=1)
    page.goto(url)
    if interrupt:
        expect(page.locator("#error")).to_contain_text("页面组件加载失败")
        assert any(path == "/planner.js" for path, _ in failed)
        failed.clear()
        page.locator("#error button").click()
    try:
        expect(page.locator("#snapshot option:checked")).to_be_attached(timeout=15000)
    except AssertionError as error:
        print("Startup diagnostics:", failed, faults, "alert:", page.locator("#error").is_visible(), flush=True)
        raise AssertionError("Dashboard did not finish loading after navigation") from error
    assert not failed, failed
    return page


def import_file(page, filename, term=""):
    page.locator("#importBtn").click()
    page.locator("#file").set_input_files(ROOT / "fixtures" / filename)
    page.locator("#term").fill(term)
    page.locator("#upload").click()
    page.locator("#mode").wait_for()
    page.locator("#upload").click()
    page.locator("#importDialog").wait_for(state="hidden")


def choose(page, view):
    page.locator('nav button[data-tab="' + view + '"]').click()


def verify_planner(page, work):
    from playwright.sync_api import expect
    page.locator(".moreFilters summary").click()
    page.locator("#teacher").fill("示例甲")
    page.locator("#starts").fill("10:30")
    page.locator("#ends").fill("16:00")
    expect(page.locator("#results .section")).to_have_count(1)
    expect(page.locator("#results")).to_contain_text("#0002")
    page.locator("#ends").fill("09:30")
    expect(page.locator("#timeHint")).to_contain_text("晚于")
    page.locator("#clear").click()
    page.locator(".moreFilters summary").click()
    page.locator('[data-candidate="PAP1001H"]').first.click()
    expect(page.locator("#candidateCount")).to_contain_text("1 门")
    page.locator('#picked [data-pin="PAP1001H/0001"]').click()
    expect(page.locator('#picked [data-toggle="PAP1001H/0001"]')).to_be_disabled()
    choose(page, "week")
    expect(page.locator("#manualReport")).to_contain_text("须选至少")
    page.locator("#preferences summary").click()
    page.locator("#early").fill("10:00")
    page.locator("#freeDays").fill("6")
    page.locator("#gap").fill("12")
    expect(page.locator("#solve")).to_be_disabled()
    page.locator("#prefsForm button").click()
    expect(page.locator("#preferences summary")).to_contain_text("10:00")
    page.locator("#solve").click()
    expect(page.locator("#solution")).to_contain_text("完整可行")
    expect(page.locator("#solution")).to_contain_text("0002")
    expect(page.locator("#solution")).to_contain_text("85")
    expect(page.locator("#picked .picked")).to_have_count(1)
    page.once("dialog", lambda dialog: dialog.dismiss())
    page.locator("[data-adopt]").first.click()
    expect(page.locator("#picked .picked")).to_have_count(1)
    page.once("dialog", lambda dialog: dialog.accept())
    page.locator("[data-adopt]").first.click()
    expect(page.locator("#manualReport")).to_contain_text("完整可行")
    expect(page.locator("#picked .picked")).to_have_count(2)
    expect(page.locator(".meeting")).to_have_count(2)
    assert page.locator(".meeting").evaluate_all(
        "(items) => items.every(e=>e.getAttribute('aria-label').includes('周') && e.scrollHeight <= e.clientHeight+1)")
    expect(page.locator(".meeting").nth(1).locator("span")).to_have_count(3)
    # Exercise the same copy handler without modifying the user's clipboard.
    page.evaluate("""() => Object.defineProperty(navigator,'clipboard',
                    {value:{writeText:async t=>{window.syntheticCopy=t}}})""")
    page.locator("#planCopy").click()
    assert page.evaluate("window.syntheticCopy") == "0001\n0002"
    with page.expect_download() as pending:
        page.locator("#exportWeek").click()
    content = pending.value.path().read_text(encoding="utf-8")
    assert content.count("BEGIN:VEVENT") == 2 and "Asia/Shanghai" in content
    with page.expect_response("**/api/plan"):
        page.locator("#duplicatePlan").click()
    expect(page.locator("#toast")).to_contain_text("已复制到")
    page.locator("#comparePlans").click()
    expect(page.locator(".compareGrid .proposal")).to_have_count(2)
    expect(page.locator(".compareGrid")).to_contain_text("方案 B")
    expect(page.locator("#toast")).to_be_hidden(timeout=6000)
    page.screenshot(path=work / "scheduling.png", full_page=True)
    choose(page, "browse")


def overview_check(page, work):
    from playwright.sync_api import expect
    expect(page.locator("nav button")).to_have_count(6)
    expect(page.locator("#stamp")).to_contain_text("合成示例")
    choose(page, "overview")
    expect(page.locator(".statCards b")).to_have_text(["4", "6", "2", "1"])
    expect(page.locator(".statusLegend b")).to_have_text(["3", "1", "1", "1"])
    expect(page.locator(".daily b")).to_have_text(["2", "1", "1", "1", "1", "0", "0"])
    page.screenshot(path=work / "overview.png", full_page=True)
    page.locator('[data-subject="ART"]').click()
    expect(page.locator("#subject")).to_have_value("ART")
    expect(page.locator("#results .section")).to_have_count(2)
    page.go_back()
    expect(page.locator("#overview")).to_be_visible()
    page.locator('[data-day="1"]').click()
    expect(page.locator("#weekday")).to_have_value("1")
    expect(page.locator("#results .section")).to_have_count(2)
    choose(page, "overview")
    page.locator("[data-openonly]").click()
    expect(page.locator("#open")).to_be_checked()
    expect(page.locator("#results .section")).to_have_count(3)
    choose(page, "overview")
    page.locator('[data-plan="A"]').click()
    expect(page.locator("#week")).to_be_visible()
    choose(page, "browse")
    page.locator("#clear").click()
    expect(page.locator("#results .section")).to_have_count(6)


def layout_check(page, work):
    from playwright.sync_api import expect
    for width in (320, 390, 768, 1024, 1280):
        page.set_viewport_size({"width": width, "height": 860})
        if width <= 390:
            assert page.locator("#snapshot").evaluate("(el) => el.clientWidth >= innerWidth - 34")
        for tab in ("overview", "catalog", "week", "personal", "history", "browse"):
            choose(page, tab)
            expect(page.locator("#" + tab)).to_be_visible()
            if tab == "catalog":
                expect(page.locator("#catRows")).not_to_have_attribute("aria-busy", "true")
            if tab == "week":
                expect(page.locator("#manualReport .reportTitle")).to_be_visible()
            if tab == "history":
                expect(page.locator("#diff")).to_contain_text("差异")
            assert page.locator("html").evaluate("(el) => el.scrollWidth <= el.clientWidth + 1"), (width, tab)
            if width == 390 and tab == "overview":
                page.screenshot(path=work / "mobile-overview.png")
            if width == 1280 and tab == "browse":
                page.screenshot(path=work / "laptop.png")


def reject_bad_imports(page):
    from playwright.sync_api import expect
    fixture = json.loads((ROOT / "fixtures" / "synthetic-v3.json").read_bytes())
    before = page.locator("#snapshot").input_value()
    count = page.locator("#snapshot option").count()
    page.locator("#importBtn").click()
    for raw, term in [(b"", ""), (b"{", ""), (b'{"schema_version":99}', ""),
                      (json.dumps(fixture).encode(), "0987"),
                      (json.dumps(dict(fixture, partial=True)).encode(), "")]:
        page.locator("#file").set_input_files({"name": "fixture.json", "mimeType": "application/json",
                                               "buffer": raw})
        page.locator("#term").fill(term)
        page.locator("#upload").click()
        expect(page.locator("#importError")).not_to_be_empty()
        expect(page.locator("#mode")).to_have_count(0)
    page.locator("#importDialog .close").click()
    expect(page.locator("#snapshot")).to_have_value(before)
    expect(page.locator("#snapshot option")).to_have_count(count)


class FixtureBridge:
    """Only the test server receives this stand-in. No school or browser driver is consulted."""
    def __init__(self):
        self.state = "success"
        self.calls = []

    def call(self, task):
        assert task["action"] == "query" and task["term"] == "0188"
        self.calls.append(task["code"])
        if self.state != "success":
            return {"state": self.state}
        doc = json.loads((ROOT / "fixtures" / "synthetic-v3.json").read_bytes())
        assert doc.pop("synthetic") is True
        item = next(i for i in doc["offerings"] if i["course"]["course_code"].replace(" ", "") == task["code"])
        doc.update(term="0188", term_label="回归测试", source="sis-class-search",
                   scope="course", subjects=[task["code"][:3]], offerings=[item])
        return dict(state="success", document=doc)

    def close(self):
        pass


def verify_on_demand(browser, work):
    from playwright.sync_api import expect
    path = work / "on-demand.sqlite3"
    bridge = FixtureBridge()
    with running(path, bridge) as url:
        faults = []
        page = open_page(browser, url, 390, 844, faults, interrupt=True)
        expect(page.locator("#results article")).to_have_count(4)

        def query(code):
            page.locator("#sisBtn").click()
            expect(page.locator("#liveStatus")).to_contain_text("尚未检查")
            page.locator("#liveTerm").fill("0188")
            page.locator("#liveCode").fill(code)
            page.locator("#liveForm button").click()

        apply = page.locator('[data-live="apply"]')
        query("PAP 1001H")
        expect(apply).to_have_text("保存为单课快照")
        assert len(app.Store(path).list()) == 1
        page.locator("#liveCode").fill("CLR2010")
        expect(apply).to_have_count(0)
        expect(page.locator("#liveStatus")).not_to_contain_text("已完成")
        page.locator("#live .close").click()
        query("PAP1001H")
        apply.click()
        expect(page.locator("#live")).to_be_hidden()
        expect(page.locator("#stamp")).to_contain_text("单课")
        expect(page.locator("#coverageTag")).to_contain_text("局部数据")
        page.locator('#results [data-toggle="PAP1001H/0001"]').click()
        expect(page.locator("#picked")).to_contain_text("PAP1001H")
        for failure, message in (("login", "登录"), ("permission", "权限"), ("empty", "无匹配"),
                                 ("partial", "完整"), ("limit", "受限")):
            bridge.state = failure
            query("CLR2010")
            expect(page.locator("#liveStatus")).to_contain_text(message)
            expect(apply).to_have_count(0)
            page.locator("#live .close").click()
        assert len(app.Store(path).list()) == 2
        bridge.state = "success"
        query("CLR2010")
        expect(apply).to_have_text("增量同步至本机")
        expect(page.locator("#liveRows")).to_contain_text("新见 1 班")
        assert page.locator("#live").evaluate("(e) => e.scrollWidth <= e.clientWidth + 1")
        apply.click()
        expect(page.locator("#live")).to_be_hidden()
        expect(page.locator("#stamp")).to_contain_text("增量合并")
        expect(page.locator("#results .section")).to_have_count(3)
        expect(page.locator("#picked")).to_contain_text("PAP1001H")
        assert bridge.calls == ["PAP1001H"] * 2 + ["CLR2010"] * 6
        assert not faults, faults
        page.close()
    store = app.Store(path)
    merged = store.list()[0]
    assert len(store.list()) == 3 and merged["scope"] == "merged" and not merged["complete"]
    assert store.read(merged["id"])["plans"]["A"]["items"] == ["PAP1001H/0001"]
    print("PASS: synthetic query, edit invalidation, explicit local save, five error states, merge, restart")


def verify_large_list(browser, work):
    from playwright.sync_api import expect
    path = work / "large.sqlite3"
    # The first course alone spans many paint frames. All data is invented.
    header = app.TEMPLATE.read_text(encoding="utf-8-sig").splitlines()[0]
    lines = [header]
    for i in range(3000):
        code = "AA9000" if i < 1000 else "ZZ" + str(i)
        lines.append(f"{code},测试课程,{i:05},L{i},LEC,open,5,10,合成教师,示例教室,"
                     "一 09:00–09:50,2030-01-01 – 2030-05-01,3,,")
    app.Store(path).ingest("演示", "\n".join(lines).encode("utf-8"))
    # A second version changes the first 30 sections and crosses a result page.
    for i in range(1, 31):
        lines[i] = lines[i].replace("09:50", "09:40")
    app.Store(path).ingest("演示", "\n".join(lines).encode("utf-8"))
    with running(path) as url:
        faults = []
        page = open_page(browser, url, 1280, 820, faults)
        expect(page.locator("#count")).to_contain_text("2,001 门课程")
        expect(page.locator("#count")).to_contain_text("3,000 个教学班")
        # Dispatch both changes synchronously so an unfinished render must be superseded.
        partial = page.locator("#q").evaluate("""input => {
            const find = value => {
                input.value = value
                input.dispatchEvent(new Event('input', {bubbles:true}))
            }
            find('AA 9000')
            const before = document.querySelectorAll('#results .section').length
            find('ZZ2999')
            return before
        }""")
        assert 0 < partial < 1000
        page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(true))))")
        expect(page.locator("#results .section")).to_have_count(1)
        expect(page.locator("#results")).to_contain_text("#02999")
        page.locator("#q").fill("AA9000")
        expect(page.locator("#results .section")).to_have_count(1000, timeout=20000)
        expect(page.locator("#results")).not_to_have_attribute("aria-busy", "true")
        assert page.locator("#results .coursehead .units").inner_text() == "3 学分"
        page.locator("#q").fill("02999")
        expect(page.locator("#results .section")).to_have_count(1)
        expect(page.locator("#results")).to_contain_text("ZZ2999")
        choose(page, "history")
        expect(page.locator("#diff .change")).to_have_count(25)
        page.locator('#diff [data-group="weekly"]').click()
        page.locator('#diff [data-shift="25"]').click()
        expect(page.locator("#diff .change")).to_have_count(5)
        expect(page.locator("#diff .change").first).to_contain_text("#00025")
        expect(page.locator('#diff [data-group="weekly"]')).to_have_attribute("aria-pressed", "true")
        page.locator('#diff [data-shift="-25"]').click()
        expect(page.locator("#diff .change").first).to_contain_text("#00000")
        page.close()
        assert not faults, faults
    print("PASS: 2001 courses, 3000 sections, render interrupted, full 1000-section course restored")


def verify_ui(browser, work):
    from playwright.sync_api import expect

    path = work / "example.sqlite3"
    faults = []
    with running(path) as url:
        page = open_page(browser, url, 1440, 950, faults)
        expect(page.locator("#results article")).to_have_count(4)
        page.screenshot(path=work / "classes.png")
        overview_check(page, work)
        choose(page, "personal")
        expect(page.locator("#personal-read-load")).to_be_disabled()
        page.locator("#personal-demo summary").click()
        expect(page.locator("#personal-demo")).to_contain_text("••••08")
        page.locator("#personal-consent-approval").check()
        page.locator("#personal-consent-load").check()
        expect(page.locator("#personal-read-approval")).to_be_disabled()
        page.locator("#personal-read-load").click()
        expect(page.locator("#personal-result-load")).to_contain_text("未连接")
        expect(page.locator("#personal-read-load")).to_be_disabled()
        expect(page.locator("#personal-consent-load")).not_to_be_checked()
        page.locator("#personal-clear").click()
        page.locator("#personal-demo summary").click()
        expect(page.locator("#toast")).to_be_hidden(timeout=6000)
        page.screenshot(path=work / "personal.png")
        choose(page, "browse")
        expect(page.locator("#personal")).to_be_empty()
        reject_bad_imports(page)
        import_file(page, "synthetic.csv", "示例春季")
        other_term = page.locator("#snapshot").input_value()
        import_file(page, "synthetic-static.json")
        import_file(page, "synthetic-v3.json")
        active_term = page.locator("#snapshot").input_value()
        import_file(page, "synthetic-v3.json")
        expect(page.locator("#snapshot option")).to_have_count(4)
        expect(page.locator("#snapshot")).to_have_value(active_term)
        choose(page, "catalog")
        expect(page.locator("#catCount")).to_contain_text("门课程")
        page.locator("#catOpen").click()
        page.locator("#catFile").set_input_files(ROOT / "fixtures" / "synthetic-catalog.json")
        page.locator('[data-cat-action="file"]').click()
        expect(page.locator("#catOutput")).to_contain_text("3 条记录")
        page.locator("#catSave").click()
        expect(page.locator("#catDialog")).to_be_hidden()
        expect(page.locator("#catRows")).to_contain_text("水墨印迹")
        page.locator("#catSearch").fill("PAP 1001H")
        expect(page.locator(".catalogCard")).to_have_count(1)
        page.locator("#catRows [data-catalog]").first.click()
        expect(page.locator("#detail .catVersion")).to_have_count(2)
        page.locator("#detail .close").click()
        expect(page.locator("#toast")).to_be_hidden(timeout=6000)
        page.screenshot(path=work / "catalog.png")
        page.locator("#catRows [data-offering]").first.click()
        expect(page.locator("#q")).to_have_value("PAP1001H")
        page.locator("#q").fill("0001")
        expect(page.locator("#results .section")).to_have_count(2)
        page.locator('[data-detail="PAP1001H/0001"]').first.click()
        expect(page.locator("#detail")).to_contain_text("纸艺")
        expect(page.locator("#detail")).to_contain_text("支撑性能")
        expect(page.locator("#detail")).to_contain_text("必选 1 个辅导班")
        page.locator('#detail [data-toggle]').click()
        expect(page.locator("#picked")).to_contain_text("PAP1001H")
        verify_planner(page, work)
        page.locator("#snapshot").select_option(other_term)
        expect(page.locator("#picked .picked")).to_have_count(0)
        expect(page.locator("#results article")).to_have_count(4)
        page.locator("#snapshot").select_option(active_term)
        expect(page.locator("#picked .picked")).to_have_count(2)
        page.locator("#q").fill("CLR2010")
        page.locator('#results [data-toggle="CLR2010/0003"]').click()
        expect(page.locator("#warnings")).to_contain_text("冲突")
        choose(page, "week")
        page.locator("#solve").click()
        expect(page.locator("#solution")).to_contain_text("穷举无解")
        expect(page.locator("[data-adopt]")).to_have_count(0)
        choose(page, "history")
        expect(page.locator("#diff")).to_contain_text("差异")
        expect(page.locator("#diff .change")).to_have_count(3)
        page.locator('#diff [data-group="weekly"]').click()
        expect(page.locator("#diff .change")).to_have_count(1)
        page.locator("#diff .change summary").click()
        expect(page.locator("#diff .change")).to_contain_text("#0002")
        expect(page.locator("#diff .change dd").first).to_contain_text("周二")
        expect(page.locator("#diff .change dd").first).to_contain_text("周三")
        page.locator("#diffQuery").fill("0001")
        page.locator("#diffQuery").press("Enter")
        expect(page.locator("#diff .change")).to_have_count(0)
        expect(page.locator("#diff")).to_contain_text("筛选")
        page.locator('#diff [data-group=""]').click()
        expect(page.locator("#diff .change")).to_have_count(1)
        expect(page.locator("#diff .change")).to_contain_text("#0001")
        page.locator("#diffReset").click()
        expect(page.locator("#diff .change")).to_have_count(3)
        page.once("dialog", lambda dialog: dialog.accept())
        page.locator("#history [data-use]").first.click()
        expect(page.locator("#snapshot option:checked")).to_contain_text("静态")
        expect(page.locator("#picked")).to_contain_text("PAP1001H")
        expect(page.locator("#toast")).to_be_hidden(timeout=6000)
        page.screenshot(path=work / "versions.png", full_page=True)
        page.close()

    # Re-open the exact file through a new Store and server with another port.
    with running(path) as url:
        page = open_page(browser, url, 390, 844, faults)
        expect(page.locator("#snapshot option:checked")).to_contain_text("静态")
        expect(page.locator("#picked")).to_contain_text("PAP1001H")
        expect(page.locator("#picked")).to_contain_text("CLR2010")
        page.screenshot(path=work / "narrow.png")
        assert page.locator("html").evaluate("(el) => el.scrollWidth <= el.clientWidth + 1"), "narrow overflow"
        choose(page, "week")
        expect(page.locator(".weekgrid")).to_be_visible()
        expect(page.locator("#preferences summary")).to_contain_text("10:00")
        expect(page.locator('#picked [data-toggle="PAP1001H/0001"]')).to_be_disabled()
        expect(page.locator("#manualReport")).to_contain_text("配对未知")
        assert page.locator("html").evaluate("(el) => el.scrollWidth <= el.clientWidth + 1")
        page.screenshot(path=work / "mobile-planning.png")
        layout_check(page, work)
        page.close()
        # Cold loads use independent Chrome contexts, never reload-and-ignore a failure.
        for width in (320, 768, 1280):
            page = open_page(browser, url, width, 820, faults)
            expect(page.locator("#snapshot option:checked")).to_contain_text("静态")
            expect(page.locator("#picked")).to_contain_text("PAP1001H")
            page.close()
    assert not faults, faults
    print("PASS: CSV + static + v3, catalog, consent, filters, solving, comparison, ICS, rollback, restart, narrow")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="A new subdirectory of project tmp")
    args = parser.parse_args()
    try:
        work = fresh_directory(args.output)
    except (OSError, ValueError):
        parser.error("Choose a new directory below project tmp")
    for name in ("TEMP", "TMP", "TMPDIR"):
        os.environ[name] = str(work)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as driver:
        browser = driver.chromium.launch(channel="chrome", headless=True, chromium_sandbox=True,
                                         args=["--disable-background-networking", "--no-first-run"])
        try:
            verify_ui(browser, work)
            verify_on_demand(browser, work)
            verify_large_list(browser, work)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
