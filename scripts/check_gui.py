"""Optional end-to-end regression in system Chrome. Every input is synthetic."""
import argparse
import os
from pathlib import Path
import sys
import threading
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app


@contextmanager
def running(path):
    store = app.Store(path)
    if not store.list():
        store.ingest("演示", app.TEMPLATE.read_bytes())
    with app.DashboardServer(store, port=0) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        try:
            yield "http://" + server.authority
        finally:
            server.shutdown()
            thread.join()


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


def verify_ui(browser, work):
    from playwright.sync_api import expect

    path = work / "example.sqlite3"
    faults = []
    with running(path) as url:
        page = browser.new_page(viewport={"width": 1440, "height": 950}, locale="zh-CN")
        page.set_default_timeout(6000)
        page.on("pageerror", lambda exc: faults.append(type(exc).__name__))
        page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url + "/")
                   else route.abort())
        page.goto(url)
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
        page.screenshot(path=work / "personal.png")
        choose(page, "browse")
        expect(page.locator("#personal")).to_be_empty()
        import_file(page, "synthetic.csv", "示例春季")
        import_file(page, "synthetic-static.json")
        import_file(page, "synthetic-v3.json")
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
        page.locator("#q").fill("CLR2010")
        page.locator('#results [data-toggle="CLR2010/0003"]').click()
        expect(page.locator("#warnings")).to_contain_text("冲突")
        choose(page, "week")
        page.locator("#solve").click()
        expect(page.locator("#solution")).to_contain_text("穷举无解")
        expect(page.locator("[data-adopt]")).to_have_count(0)
        choose(page, "history")
        expect(page.locator("#diff")).to_contain_text("差异")
        page.once("dialog", lambda dialog: dialog.accept())
        page.locator("#history [data-use]").first.click()
        expect(page.locator("#snapshot option:checked")).to_contain_text("静态")
        expect(page.locator("#picked")).to_contain_text("PAP1001H")
        page.screenshot(path=work / "versions.png", full_page=True)
        page.close()

    # Re-open the exact file through a new Store and server with another port.
    with running(path) as url:
        page = browser.new_page(viewport={"width": 390, "height": 844}, locale="zh-CN")
        page.set_default_timeout(6000)
        page.on("pageerror", lambda exc: faults.append(type(exc).__name__))
        page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url + "/")
                   else route.abort())
        page.goto(url)
        expect(page.locator("#snapshot option:checked")).to_contain_text("静态")
        expect(page.locator("#picked")).to_contain_text("PAP1001H")
        expect(page.locator("#picked")).to_contain_text("CLR2010")
        page.screenshot(path=work / "narrow.png", full_page=True)
        assert page.locator("html").evaluate("(el) => el.scrollWidth <= el.clientWidth + 1"), "narrow overflow"
        choose(page, "week")
        expect(page.locator(".weekgrid")).to_be_visible()
        expect(page.locator("#preferences summary")).to_contain_text("10:00")
        expect(page.locator('#picked [data-toggle="PAP1001H/0001"]')).to_be_disabled()
        expect(page.locator("#manualReport")).to_contain_text("配对未知")
        assert page.locator("html").evaluate("(el) => el.scrollWidth <= el.clientWidth + 1")
        page.screenshot(path=work / "mobile-planning.png", full_page=True)
        layout_check(page, work)
        page.close()
    assert not faults, faults
    print("PASS: CSV + static + v3, catalog, consent, filters, solving, comparison, ICS, rollback, restart, narrow")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="A new subdirectory of project tmp")
    args = parser.parse_args()
    work = args.output.resolve()
    if not work.is_relative_to(ROOT / "tmp") or work == ROOT / "tmp":
        parser.error("Choose a new directory below project tmp")
    work.mkdir(parents=True, exist_ok=False)
    for name in ("TEMP", "TMP", "TMPDIR"):
        os.environ[name] = str(work)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as driver:
        browser = driver.chromium.launch(channel="chrome", headless=True, chromium_sandbox=True,
                                         args=["--disable-background-networking", "--no-first-run"])
        try:
            verify_ui(browser, work)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
