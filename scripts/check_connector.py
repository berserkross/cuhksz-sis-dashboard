"""Offline, synthetic DOM integration. Never open a school or user page."""
import json
import time
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dashboard.class_search import ClassSearchError, search_classes
from dashboard.versions import prepare
from dashboard.catalog import CatalogError, read_catalog
from scripts.browser_worker import ENTRY, Window


MOCK = """
<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<body><main id="panel"></main>
<script>
const panel = document.getElementById('panel')
const render = html => panel.innerHTML = html
function displayForm(){
  render(`<select id="CLASS_SRCH_WRK2_STRM"><option value="0101">A</option><option value="0102">示例春季</option></select>
  <select id="SSR_CLSRCH_WRK_ACAD_CAREER$2"><option value="UGRD">本科</option><option value="">全部</option></select>
  <select id="SSR_CLSRCH_WRK_SUBJECT$0"><option value=""></option><option value="PAP">纸艺</option></select>
  <input id="SSR_CLSRCH_WRK_CATALOG_NBR$1">
  <input type="checkbox" checked id="SSR_CLSRCH_WRK_SSR_OPEN_ONLY$3">
  <button id="CLASS_SRCH_WRK2_SSR_PB_CLASS_SRCH" onclick="results(false)">查询</button>`)
}
function line(i) {
  return `<tr><td><a href="#" id="MTG_CLASS_NBR$${i}" onclick="detail(${i});return false">000${i+1}</a></td>
  <td id="MTG_CLASSNAME$${i}">${i?'T01-TUT':'L01-LEC'}</td>
  <td id="MTG_DAYTIME$${i}">${i?'Tu 11:30AM - 12:20PM':'周一 09:00 - 10:20'}</td>
  <td id="MTG_ROOM$${i}">Lab ${i+1}</td><td id="MTG_INSTR$${i}">合成教师</td>
  <td id="MTG_TOPIC$${i}">2030/01/07 - 2030/04/28</td><td><img width="15" height="15" alt="开放"></td></tr>`
}
function results(all){
  render(`<div id="DERIVED_CLSRCH_SSS_PAGE_KEYDESCR">示例春季</div>
    <div id="DERIVED_CLSRCH_DESCR200$0">找到 2 个教学班</div>
    <span class="PAGROUPDIVIDER">PAP 1001H - 纸艺工坊</span>
    <span class="PSGRIDCOUNTER">1 - ${all?2:1} of 2</span>
    ${all?'':'<a id="SSR_CLSRSLT_WRK_GROUPBOX3$hviewall$0" href="#" onclick="results(true);return false">查看全部</a>'}
    <table>${line(0)}${all?line(1):''}</table>
    <button id="CLASS_SRCH_WRK2_SSR_PB_MODIFY" onclick="displayForm()">修改查询</button>`)
}
function detail(i){
  render(`<span id="SSR_CLS_DTL_WRK_CLASS_NBR">000${i+1}</span>
  <span id="SSR_CLS_DTL_WRK_UNITS_RANGE">3</span><span id="SSR_CLS_DTL_WRK_ENRL_CAP">24</span>
  <span id="SSR_CLS_DTL_WRK_ENRL_TOT">${10+i}</span>
  <button id="SSR_CLS_DTL_WRK_SSR_PB_BACK" onclick="results(true)">返回查询结果</button>`)
}
displayForm()
</script></body></html>
"""


CATALOG = """
<html lang="en"><meta charset="utf-8">
<h1>Browse Course Catalog</h1><span id="DERIVED_SSS_BCC_SSR_ALPHANUM$1">P</span>
<a href="#" id="DERIVED_SSS_BCC_SSR_EXPAND_COLLAPS$1" aria-expanded="true">Collapse PAP</a>
<table><tr><td><span id="CRSE_NBR$0">1001H</span></td>
<td><a href="#" id="CRSE_TITLE$0" onclick="readCourse(); return false">Paper Art</a></td></tr></table>
<script>
function readCourse(){
 document.body.innerHTML = '<h1 id="DERIVED_CRSECAT_DESCR200">PAP 1001H - Paper Art</h1>' +
   '<dl><dt>Units</dt><dd>3</dd><dt>Description</dt><dd>Folded objects</dd></dl>' +
   '<span>Enrollment Requirements: Introductory course</span><p>Currently no course outline</p>'
}
</script></html>
"""


def verify_manual_navigation(browser):
    # Simulate a user following a client-side redirect while the worker waits on stdin.
    window = Window(None)
    window.browser = browser
    window.context = browser.new_context(offline=True, service_workers="block")
    try:
        markup = "<script>setTimeout(()=>history.replaceState(null,'','/psp/mock'),80)</script>"
        window.context.route("**/*", lambda r: r.fulfill(content_type="text/html", body=markup))
        page = window.context.new_page()
        page.goto(ENTRY, wait_until="load")
        time.sleep(0.45)
        assert window.handle({"action": "check"})["state"] == "ready"
        print("PASS: manual navigation during idle input")
    finally:
        window.context.close()


CATALOG_GRID = """
<!doctype html><meta charset="utf-8"><h1>浏览目录</h1>
<span id="DERIVED_SSS_BCC_SSR_ALPHANUM_P$span"><a href="#"
 id="DERIVED_SSS_BCC_SSR_ALPHANUM_P" onclick="showGroup();return false">P</a></span>
<div id="group"></div><span class="PSGRIDCOUNTER">1/1</span>
<script>
function showGroup(){
 document.getElementById("group").innerHTML = `
 <table id="ACE_DERIVED_SSS_BCC_GROUP_BOX_1$2">
 <tr><td>PAP - Paper</td></tr><tr><td>
 <a href="#" id="DERIVED_SSS_BCC_SSR_EXPAND_COLLAPS$2" onclick="expandGroup();return false">
 <img alt="展开/折叠" width="12" height="12"></a></td></tr>
 <tr><td id="grid"></td></tr></table>`
}
function expandGroup(){
 document.getElementById("grid").innerHTML = `
 <table><tr><td><span id="CRSE_NBR$span$5">1001H</span></td>
 <td><span id="CRSE_TITLE$span$5"><a href="#" id="CRSE_TITLE$5"
 onclick="viewEntry();return false">Paper Art</a></span></td></tr></table>`
}
function viewEntry(){
 document.body.innerHTML = `
 <h1 id="DERIVED_CRSECAT_DESCR200">PAP 1001H - Paper Art</h1>
 <span id="DERIVED_CRSECAT_UNITS_RANGE$0">3.00</span>
 <span id="SSR_CRSE_OFF_VW_DESCRLONG$0">Folded shapes</span>
 <span id="DERIVED_CRSECAT_DESCR254A$0">Workshop</span>
 <span id="CUSZ_SAA_DVW_SSR_RSLT_OUTCOME$span">
 <a href="#" id="CUSZ_SAA_DVW_SSR_RSLT_OUTCOME" onclick="document.body.textContent='forbidden'">view course outline</a></span>`
}
</script>
"""


def verify_catalog_navigation(browser):
    context = browser.new_context(offline=True, service_workers="block", accept_downloads=False)
    origin = "https://sis.cuhk.edu.cn"
    prefix = "/psp/mock/EMPLOYEE/HRMS/"
    folder = prefix + "s/WEBLIB_PTPP_SC.HOMEPAGE.FieldFormula.IScript_AppHP"
    browse = prefix + "c/ESTABLISH_COURSES.SSS_BROWSE_CATLG.GBL"
    pages = {
        "/psp/mock/menu": '<a href="' + folder + '?a">课程管理</a>',
        folder + "?a": '<a href="' + folder + '?b">课程目录</a>',
        folder + "?b": '<a target="_parent" href="' + browse + '">浏览目录</a>',
        browse: '<iframe name="TargetContent" width="1000" height="500" src="/psp/mock/grid"></iframe>',
        "/psp/mock/grid": CATALOG_GRID,
    }

    def respond(route):
        url = route.request.url
        if url.startswith(origin) and url[len(origin):] in pages:
            route.fulfill(content_type="text/html; charset=utf-8", body=pages[url[len(origin):]])
        else:
            route.abort()

    context.route("**/*", respond)
    try:
        page = context.new_page()
        page.goto(origin + "/psp/mock/menu")
        entries = read_catalog(page, "PAP1001H")
        assert len(entries) == 1 and entries[0]["outline"] == "available"
        assert entries[0]["description"] == "Folded shapes" and entries[0]["requirements"] == "Workshop"
        assert page.frame(name="TargetContent").get_by_text("view course outline").is_visible()
        print("PASS: catalog folders, letter link, nested group and visible outline entry only")
    finally:
        context.close()


def synthetic_frame(context, markup):
    """Serve the two known documents entirely inside the offline context."""
    base = "https://sis.cuhk.edu.cn/psp/mock/"
    pages = {base: '<iframe name="TargetContent" src="view" width="1000" height="500"></iframe>',
             base + "view": markup}
    def respond(route):
        body = pages.get(route.request.url)
        if body is None:
            route.abort()
        else:
            route.fulfill(content_type="text/html; charset=utf-8", body=body)
    context.route("**/*", respond)
    page = context.new_page()
    page.goto(base)
    return page, page.frame(name="TargetContent")


def verify_catalog(browser):
    context = browser.new_context(offline=True, service_workers="block", accept_downloads=False)
    try:
        page, target = synthetic_frame(context, CATALOG)
        entries = read_catalog(page, "PAP1001H")
        assert len(entries) == 1
        row = entries[0]
        assert row["requirements"] == "Introductory course" and row["units"] == "3"
        assert row["outline"] == "unavailable" and row["code"] == "PAP1001H"
        target.set_content("<h2>Permission denied</h2>")
        try:
            read_catalog(page, "PAP1001H")
        except CatalogError as exc:
            assert exc.code == "permission"
        else:
            raise AssertionError("Catalog permission notice missed")
        print("PASS: Browse Catalog, frame, details, missing outline and denied access")
    finally:
        context.close()


def stacked_fixture():
    # Synthetic translation and split grid with repeated controls and indexed wrappers.
    mock = MOCK.replace('<select id="CLASS_SRCH_WRK2_STRM">',
                        '<label id="CLASS_SRCH_WRK2_STRM$9$_LBL">学期</label>'
                        '<select id="CLASS_SRCH_WRK2_STRM$9$">')
    mock = mock.replace('<input id="SSR_CLSRCH_WRK_CATALOG_NBR$1">',
                        '<select id="SSR_CLSRCH_WRK_SSR_EXACT_MATCH1$1">'
                        '<option value="C">包含</option><option value="E">完全相等</option></select>'
                        '<input id="SSR_CLSRCH_WRK_CATALOG_NBR$1">')
    mock = mock.replace('value="UGRD">本科', 'value="UG">Undergraduate')
    mock = mock.replace('<button id="CLASS_SRCH_WRK2_SSR_PB_CLASS_SRCH"',
                        '<span id="CLASS_SRCH_WRK2_SSR_PB_CLASS_SRCH$span">'
                        '<a id="CLASS_SRCH_WRK2_SSR_PB_CLASS_SRCH" href="#"')
    mock = mock.replace('>查询</button>', '>搜索</a></span>')
    mock = mock.replace('SSR_CLSRSLT_WRK_GROUPBOX3$hviewall$0', '$ICField701$hviewall$0')
    mock = mock.replace('查看全部', '查看所有区段').replace('UNITS_RANGE">3<', 'UNITS_RANGE">3 units<')
    mock = mock.replace('<button id="SSR_CLS_DTL_WRK_SSR_PB_BACK" onclick="results(true)">返回查询结果</button>',
                        '<a id="CLASS_SRCH_WRK2_SSR_PB_BACK" onclick="results(false)">查看搜索结果</a>'
                        '<a id="CLASS_SRCH_WRK2_SSR_PB_BACK$85$">查看搜索结果</a>')
    mock = mock.replace('<button id="CLASS_SRCH_WRK2_SSR_PB_MODIFY" onclick="displayForm()">修改查询</button>',
                        '<a id="CLASS_SRCH_WRK2_SSR_PB_MODIFY" onclick="displayForm()">修改搜索</a>'
                        '<a id="CLASS_SRCH_WRK2_SSR_PB_MODIFY$81$">修改搜索</a>')
    return mock[:mock.index("function line")] + """
function line(i) {
  return `<tr><td><span id="DERIVED_CLSRCH_SSR_CLASSNAME_LONG$span$${i}">
    <a href="#" id="DERIVED_CLSRCH_SSR_CLASSNAME_LONG$${i}" onclick="detail(${i});return false">${i?'T01-TUT':'L01-LEC'}(000${i+1})</a></span></td></tr>
    <tr><td><img width="15" height="15" alt="开放"></td></tr>
    <tr><td>Test</td></tr>
    <tr><td><table><tr><td id="MTG_DAYTIME$${i}">${i?'星期三 11:30 - 12:20':'星期一星期四 09:00 - 10:20'}</td>
    <td id="MTG_ROOM$${i}">Lab ${i+1}</td><td id="MTG_INSTR$${i}">示例教师</td>
    <td id="MTG_TOPIC$${i}">2030/01/07 - 2030/04/28</td></tr></table></td></tr>`
}
""" + mock[mock.index("function results"):]


def verify_portal(browser):
    context = browser.new_context(offline=True, service_workers="block", accept_downloads=False)
    path = "/psp/mock/EMPLOYEE/HRMS/c/SA_LEARNER_SERVICES.CLASS_SEARCH.GBL"
    home = '<a href="' + path + '" target="_parent">课程搜索</a>'
    def route(r):
        if r.request.url.endswith(path):
            html = '<iframe name="TargetContent" src="/psp/mock/form" width="900" height="600"></iframe>'
        elif r.request.url.endswith("/psp/mock/form"):
            html = stacked_fixture()
        else:
            html = home
        r.fulfill(content_type="text/html; charset=utf-8", body=html)
    context.route("**/*", route)
    try:
        page = context.new_page()
        page.goto("https://sis.cuhk.edu.cn/psp/mock/landing")
        doc = search_classes(page, "0102", "PAP1001H")
        assert [s["class_number"] for s in doc["offerings"][0]["sections"]] == ["0001", "0002"]
        assert doc["offerings"][0]["course"]["units"] == "3"
        frame = page.frame(name="TargetContent")
        frame.locator('[id="MTG_ROOM$1"]').evaluate("n=>n.id='MTG_ROOM$8'")
        from dashboard import class_search as search
        try:
            search._sections(frame, 2)
        except ClassSearchError:
            pass
        else:
            raise AssertionError("Accepted a cross-section meeting")
        print("PASS: portal, indexed controls, split grid, return pagination and mixed IDs")
    finally:
        context.close()


def application_grid():
    labels = ["分类", "占位", "申请单号", "备注", "说明", "类型", "占位", "审批状态", "已提交日期 时间"]
    heads = "".join(f'<th scope="col"><a>{label}</a></th>' for label in labels)
    cells = ["<td>EXCLUDED</td>"] * len(labels)
    for col, field, value in [(2, "CUSZ_APPL_ID", "000042"), (7, "CHN_APPR_STATUS", "Pending"),
                              (8, "PTSUBMITDTTM", "2096/2/29 7:31:02 PM")]:
        key = f"CUSZ_CRSL_SMTLS_{field}$0"
        cells[col] = f'<td><div id="win0div{key}"><span id="{key}">{value}</span></div></td>'
    return f"""
        <span class="PATRANSACTIONTITLE">课业负荷变动申请</span>
        <a id="CUSZ_CRLOAD_DVW_SEARCH_BTN" onclick="document.body.textContent='forbidden'">搜索</a>
        <table id="DERIVED_SSTSNAV$scroll$0"><tr><td><span class="PSGRIDCOUNTER">1/1</span>
        <table class="PSLEVEL1GRID"><tr>{heads}</tr>
        <tr id="trDERIVED_SSTSNAV$0_row1">{''.join(cells)}</tr></table></td></tr></table>
    """


def verify_applications(browser):
    from dashboard.applications import ApplicationError, read_applications
    win = Window(None)
    win.browser = browser
    win.context = browser.new_context(offline=True, service_workers="block", accept_downloads=False)
    try:
        html = application_grid()
        page, target = synthetic_frame(win.context, html)
        task = dict(action="applications", module="load", consent=True)
        assert win.handle(dict(task, consent=False))["state"] == "permission"
        row = dict(status="待审批", masked="••••42", date="2096-02-29 19:31:02")
        assert win.handle(task) == dict(state="success", summary=dict(module="load", rows=[row]))
        assert target.get_by_text("搜索").is_visible()
        for source, replacement, expected in [
            ("1/1", "1/3", "pagination"), ("1/1", "0/0", "empty_unconfirmed"),
            ("000042", "A000042", "number_unsupported"), ("000042", "", "number_missing"),
            ("Pending", "", "status_missing"), ("Pending", "EXCLUDED", "status_unsupported"),
            ("2096/2/29", "2097/2/29", "date_unsupported"),
            ("2096/2/29 7:31:02 PM", "", "date_missing"),
        ]:
            target.set_content(html.replace(source, replacement))
            try:
                win.handle(task)
            except ApplicationError as exc:
                assert exc.diagnostic == expected, (expected, exc.code, exc.diagnostic)
            else:
                raise AssertionError(f"Expected {expected}")
        assert target.get_by_text("搜索").is_visible()
        target.set_content(html.replace("申请单号", "其他编号"))
        assert "masked" not in read_applications(page, "load")["rows"][0]
        for source, replacement, reason in [
            ("1/1", "1/8", "partial"), ("Pending", "", "partial"),
            ("已提交日期 时间", "其他时间", "schema"), ("2096/2/29", "2097/2/29", "schema"),
            ("课业负荷变动申请", "其他模块", "mismatch"), ("row1", "row2", "partial"),
            ("Pending", "<a>Pending</a>", "schema"),
            ("申请单号", "申请单号</a><input><a>", None),
            ("PSGRIDCOUNTER", "other", "partial"),
        ]:
            target.set_content(html.replace(source, replacement))
            try:
                answer = read_applications(page, "load")
            except ApplicationError as exc:
                assert reason == exc.code, (source, reason, exc.code)
            else:
                assert reason is None and "masked" not in answer["rows"][0]
        target.set_content("""<h1>我的申请</h1><table id="CUSZ_CRSL_SMTLS$scroll$0">
            <tbody><tr><td colspan="3">无记录</td></tr></tbody></table>""")
        try:
            read_applications(page, "load")
        except ApplicationError as exc:
            assert exc.code == "empty", exc.code
        else:
            raise AssertionError("Explicit empty notice was missed")
        print("PASS: per-module consent, in-page masking, dates, blank rows, pager and explicit empty")
    finally:
        win.context.close()


def verify_classes(browser):
    context = browser.new_context(offline=True, service_workers="block", accept_downloads=False)
    try:
        page, target = synthetic_frame(context, MOCK)
        doc = search_classes(page, "0102", "PAP1001H")
        snapshot = prepare(json.dumps(doc).encode(), "0102", live_code="PAP1001H")
        first, second = snapshot["rows"]
        assert first["number"] == "0001" and first["enrolled"] == "10"
        assert second["meetings"][0]["day"] == 2 and second["meetings"][0]["end"] == 740
        assert second["enrolled"] == "11" and second["capacity"] == "24"
        try:
            search_classes(page, "0102", "PAP1001")
        except ClassSearchError as exc:
            assert exc.code == "mismatch", exc.code
        else:
            raise AssertionError("Course suffix mismatch went undetected")
        target.set_content("<p>会话已过期</p>")
        try:
            search_classes(page, "0102", "PAP1001H")
        except ClassSearchError as exc:
            assert exc.code == "login"
        else:
            raise AssertionError("Expired login went undetected")
        print("PASS: Class Search, exact match, view all, detail and return, suffix mismatch, expiry")
    finally:
        context.close()


if __name__ == "__main__":
    from playwright.sync_api import sync_playwright
    with sync_playwright() as driver:
        chrome = driver.chromium.launch(channel="chrome", headless=True, chromium_sandbox=True,
                                        args=["--disable-background-networking", "--no-first-run"])
        try:
            verify_manual_navigation(chrome)
            verify_classes(chrome)
            verify_portal(chrome)
            verify_catalog(chrome)
            verify_catalog_navigation(chrome)
            verify_applications(chrome)
        finally:
            chrome.close()
