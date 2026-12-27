"""Offline, synthetic DOM integration. Never open a school or user page."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dashboard.class_search import ClassSearchError, search_classes
from dashboard.versions import prepare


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


def verify_classes(browser):
    context = browser.new_context(offline=True, service_workers="block", accept_downloads=False)
    context.route("**/*", lambda route: route.abort())
    try:
        page = context.new_page()
        page.on("pageerror", lambda exc: print("Synthetic page error", exc))
        page.set_content('<iframe name="TargetContent" width="1000" height="500"></iframe>')
        target = page.frame(name="TargetContent")
        target.set_content(MOCK)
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
            verify_classes(chrome)
        finally:
            chrome.close()
