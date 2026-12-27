"""One read-only Class Search query on a caller-authorized sync Playwright page.

The caller owns navigation, origin checks, authentication and serialization.
Only rendered search controls, course fields and specific notices are inspected.
"""

import json
import re
from urllib.parse import urljoin, urlsplit
from datetime import datetime, timezone

from .importers import parse_json


_MESSAGES = {
    "login": "登录已失效，请本人登录后重新打开开课查询。",
    "limit": "查询超出限制，请缩小查询范围或稍后再试。",
    "empty": "开课查询明确提示没有匹配的教学班。",
    "schema": "无法识别开课查询页面或字段，请人工核对。",
    "partial": "无法确认教学班或时段完整，已停止读取。",
    "mismatch": "学期、课程、修读层次或教学班与查询条件不符。",
    "permission": "当前账号无权查看此开课查询。",
    "timeout": "等待开课查询页面响应超时，请人工检查。",
    "navigate": "请先在已登录的浏览器中打开开课查询页面。",
}


class ClassSearchError(ValueError):
    """Safe to display without exposing page contents or browser diagnostics."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(_MESSAGES[code])


_TIMEOUT = 8000
_FRAME = 'iframe[name="TargetContent"]:visible'
_BUSY = '#processing:visible, #processing0:visible, #WAIT_win0:visible'
_NOTICES = {
    "login": r"会话(?:已)?(?:过期|超时|失效)|登录(?:已)?(?:超时|失效|过期)|请重新登[录入]|"
             r"session (?:has )?(?:expired|timed out)|sign in again|^(?:登录|用户登录|sign in|log in)$",
    "permission": r"无权(?:限)?(?:访问|查看|使用)|没有.*权限|拒绝访问|权限不足|未获授权|"
                  r"not authori[sz]ed|access denied|permission denied",
    "limit": r"(?:超过|大于)\s*\d+\s*(?:条|个|门|班)|超出.*(?:限制|上限|条)|结果过多|请求过于频繁|"
             r"too many (?:results|requests|classes)|exceed(?:s|ed)?.*limit|more than \d+ (?:classes|results)",
    "empty": r"(?:未找到|找不到|没有(?:找到)?|无)(?:任何)?(?:符合|匹配|满足|相符|搜索结果|查询结果|可用班级)|"
             r"^(?:无结果|无记录|未找到记录|no (?:results|matches|classes))[。.!]?$|"
             r"no (?:matching )?(?:classes|results|matches|sections)(?: were)? found|"
             r"search returns? no results|未返回(?:任何)?(?:结果|记录|班级)|没有找到与.+相符的班级",
}


def _ids(*names, tag=""):
    # Index suffixes change across PeopleSoft component refreshes.
    return ", ".join(f'{tag}[id="{n}"]:visible, {tag}[id^="{n}$"]:visible' for n in names)


def _buttons(*names):
    return ", ".join(_ids(*names, tag=t) for t in ("a", "input", "button"))


_TERM = _ids("CLASS_SRCH_WRK2_STRM", tag="select")
_SUBJECT = _ids("SSR_CLSRCH_WRK_SUBJECT", "SSR_CLSRCH_WRK_SUBJECT_SRCH")
_CATALOG = _ids("SSR_CLSRCH_WRK_CATALOG_NBR")
_CAREER = _ids("SSR_CLSRCH_WRK_ACAD_CAREER")
_OPEN = _ids("SSR_CLSRCH_WRK_SSR_OPEN_ONLY")
_EXACT = _ids("SSR_CLSRCH_WRK_SSR_EXACT_MATCH1")
_EXTRA_FILTERS = _ids(*("SSR_CLSRCH_WRK_" + name for name in (
    "CLASS_NBR", "SESSION_CODE", "CAMPUS", "LOCATION", "INSTRUCTION_MODE", "SSR_COMPONENT",
    "SSR_START_TIME", "SSR_END_TIME", "SSR_MTG_START_TIME", "SSR_MTG_END_TIME",
    "SSR_UNITS_MIN", "SSR_UNITS_MAX", "CRSE_ATTR", "SSR_INSTR_LAST_NAME",
)))
_ALL = {"", "all", "all careers", "全部", "所有", "不限", "全部层次", "所有层次"}
_KEY = _ids("DERIVED_CLSRCH_SSS_PAGE_KEYDESCR")
_SUMMARY = _ids("DERIVED_CLSRCH_DESCR200")
_LONG = _ids("DERIVED_CLSRCH_SSR_CLASSNAME_LONG")
_TITLE = _LONG + ", td.PAGROUPDIVIDER:visible, span.PAGROUPDIVIDER:visible"
_PAGER = ".PSGRIDCOUNTER:visible, .PSLEVEL1GRIDCOUNTER:visible, .PSLEVEL2GRIDCOUNTER:visible"
_NUMBER = _ids("MTG_CLASS_NBR")
_NAME = _ids("MTG_CLASSNAME")
_NUMBER_LINK = _ids("MTG_CLASS_NBR", tag="a")
_NAME_LINK = _ids("MTG_CLASSNAME", "DERIVED_CLSRCH_SSR_CLASSNAME_LONG", tag="a")
_TIME = _ids("MTG_DAYTIME")
_ROOM = _ids("MTG_ROOM")
_TEACHER = _ids("MTG_INSTR")
_DATES = _ids("MTG_TOPIC", "MTG_DATES")
_ROW = ('xpath=ancestor::tr[.//*[starts-with(@id,"MTG_CLASS_NBR") or '
        'starts-with(@id,"MTG_CLASSNAME") or '
        'starts-with(@id,"DERIVED_CLSRCH_SSR_CLASSNAME_LONG")]][1]')
_DETAIL = _ids("SSR_CLS_DTL_WRK_CLASS_NBR")
_SEARCH = (_buttons("CLASS_SRCH_WRK2_SSR_PB_CLASS_SRCH"), {"search", "搜索", "查询", "查找"})
_MODIFY = (_buttons("CLASS_SRCH_WRK2_SSR_PB_MODIFY"),
           {"modify search", "修改搜索", "修改查询", "修改搜索条件", "修改查询条件"})
_VIEW = ('a[id*="$hviewall"]:visible',
         {"view all", "查看全部", "显示全部", "查看所有", "查看所有区段", "全部显示"})
_BACK = (_buttons("CLASS_SRCH_WRK2_SSR_PB_BACK", "SSR_CLS_DTL_WRK_SSR_PB_BACK",
              "CLASS_SRCH_WRK2_SSR_PB_RETURN"),
         {"return to search results", "back to search results", "返回搜索结果", "返回查询结果",
          "查看搜索结果", "查看查询结果", "返回到搜索结果", "返回到查询结果"})


def _one(root, selector, *, required=True):
    nodes = root.locator(selector)
    n = nodes.count()
    if not n and not required:
        return None
    if n != 1:
        raise ClassSearchError("schema")
    return nodes


def _text(node):
    return node.inner_text(timeout=_TIMEOUT).strip()


def _texts(root, selector):
    return [v.strip() for v in root.locator(selector).all_inner_texts()]


def _compact(value):
    return " ".join(value.split()).casefold()


def _check_notices(root):
    for code, pattern in _NOTICES.items():
        if root.get_by_text(re.compile(pattern, re.I)).filter(visible=True).count():
            raise ClassSearchError(code)


def _root(page):
    _check_notices(page)
    if _one(page, _FRAME, required=False) is None:
        return page
    frame = page.frame_locator(_FRAME)
    _check_notices(frame)
    return frame


def _ready(page, marker, *, previous=None):
    # Wait for DOM transitions only. Never resubmit a search or dismiss a dialog.
    root = _root(page)
    try:
        root.locator(_BUSY).first.wait_for(state="hidden", timeout=_TIMEOUT)
        if previous:
            root.locator(previous).first.wait_for(state="hidden", timeout=_TIMEOUT)
        root.locator(marker).first.wait_for(state="visible", timeout=_TIMEOUT)
    except Exception:
        _root(page)  # A notice may have appeared instead of the expected page.
        raise
    return _root(page)


def _control(root, action, *, required=True):
    selector, captions = action
    if action in (_MODIFY, _BACK) and root.locator(selector).count() > 1:
        # Some components repeat the same back/modify link at the bottom.
        suffix = "MODIFY" if action == _MODIFY else "BACK"
        selector = f'a[id="CLASS_SRCH_WRK2_SSR_PB_{suffix}"]:visible'
    node = _one(root, selector, required=required)
    if node is not None:
        key = node.get_attribute("id", timeout=_TIMEOUT) or ""
        if action == _VIEW:
            valid = re.fullmatch(r"(?:SSR_CLSRSLT_WRK_[A-Z0-9_]+|\$ICField[0-9]+)\$hviewall(?:\$[0-9]+)?", key)
        else:
            valid = re.fullmatch(r"[A-Z0-9_]+(?:\$[0-9]+)?", key)
        caption = _text(node) or node.get_attribute("value", timeout=_TIMEOUT) or ""
        if not valid or _compact(caption) not in captions:
            raise ClassSearchError("schema")
    return node


def _select(root, selector, value):
    control = _one(root, selector)
    if selector == _SUBJECT and control.get_attribute("type", timeout=_TIMEOUT) == "text":
        control.fill(value, timeout=_TIMEOUT)
        return value, ""
    # Values are restricted to letters, digits and spaces at the API boundary.
    # Locate a single displayed choice without copying the whole subject list.
    enabled = ":not([hidden]):not([disabled])"
    if selector == _EXACT:
        option = control.locator("option" + enabled).filter(
            has_text=re.compile(r"^\s*(?:is exactly|等于|完全相等|完全匹配|精确匹配|正好是|=)\s*$", re.I))
    elif selector == _CAREER and not value:
        option = control.locator("option" + enabled).filter(
            has_text=re.compile(r"^\s*(?:" + "|".join(sorted(_ALL)) + r")\s*$", re.I))
    else:
        option = control.locator(f'option[value="{value}"]' + enabled)
        if selector == _CAREER and value == "UGRD" and not option.count():
            option = control.locator('option[value="UG"]' + enabled).filter(
                has_text=re.compile(r"^\s*(?:Undergraduate|本科生?)\s*$", re.I))
        if selector == _CAREER and not option.count():
            option = control.locator("option" + enabled).filter(
                has_text=re.compile(r"^\s*" + re.escape(value) + r"\s*$", re.I))
    if option.count() != 1:
        raise ClassSearchError("mismatch")
    raw, label = option.get_attribute("value", timeout=_TIMEOUT), _text(option)
    if raw is None or (selector == _CAREER and not value and raw.strip().upper() not in {"", "*", "ALL"}):
        raise ClassSearchError("mismatch")
    if control.input_value(timeout=_TIMEOUT) != raw:
        control.select_option(value=raw, timeout=_TIMEOUT)
    return raw, label


_PORTAL = re.compile(r"^/psp/[a-zA-Z0-9_-]{1,40}/EMPLOYEE/HRMS/c/SA_LEARNER_SERVICES\.CLASS_SEARCH\.GBL$")
_PORTAL_LABEL = re.compile(r"^(?:课程搜索|开课查询|Class Search|Search for Classes)$", re.I)


def _entry_link(base, href):
    try:
        host = urlsplit(base)
        link = urlsplit(urljoin(base, href))
        return (host.scheme == link.scheme == "https" and host.netloc == link.netloc
                and host.netloc.lower() in ("sis.cuhk.edu.cn", "sis.cuhk.edu.cn:443")
                and not host.path.lower().startswith("/sso/")
                and bool(_PORTAL.fullmatch(link.path)))
    except (TypeError, ValueError):
        return False


def _enter_search(page):
    """Open only the validated, visible Class Search link of the top-level portal."""
    if not getattr(page, "url", ""):
        raise ClassSearchError("navigate")
    links = page.locator('a[href*="SA_LEARNER_SERVICES.CLASS_SEARCH.GBL"]:visible').filter(
        has_text=_PORTAL_LABEL)
    if links.count() != 1:
        raise ClassSearchError("navigate")
    link = links
    base = page.url
    if (not _PORTAL_LABEL.fullmatch(_text(link))
            or not _entry_link(base, link.get_attribute("href", timeout=_TIMEOUT))
            or link.get_attribute("target", timeout=_TIMEOUT) not in (None, "", "_parent", "_self")
            or any(link.get_attribute(k, timeout=_TIMEOUT) is not None for k in ("download", "onclick"))):
        raise ClassSearchError("navigate")
    link.click(timeout=_TIMEOUT)
    page.locator(_FRAME + ", " + _TERM).first.wait_for(state="visible", timeout=_TIMEOUT)
    if urlsplit(page.url).netloc != urlsplit(base).netloc or urlsplit(page.url).scheme != "https":
        raise ClassSearchError("login")
    for frame in page.frames:
        if frame.name == "TargetContent":
            frame.locator(_TERM).first.wait_for(state="visible", timeout=_TIMEOUT)
            if urlsplit(frame.url).netloc != urlsplit(base).netloc or urlsplit(frame.url).scheme != "https":
                raise ClassSearchError("login")
    return _ready(page, _TERM)


def _form(page, term, subject, catalog, career):
    root = _root(page)
    if root is page and not root.locator(_TERM).count() and not root.locator(_KEY).count():
        root = _enter_search(page)
    if not root.locator(_TERM).count():
        if not root.locator(_KEY).count() or not root.locator(_MODIFY[0]).count():
            raise ClassSearchError("navigate")
        _control(root, _MODIFY).click(timeout=_TIMEOUT)
        root = _ready(page, _TERM)

    _control(root, _SEARCH)
    if root.locator(_TIME).count():
        raise ClassSearchError("navigate")
    for field in (_SUBJECT, _CATALOG, _CAREER, _OPEN):
        _one(root, field)
    values = {}
    values[_TERM], term_label = _select(root, _TERM, term)
    root = _ready(page, _SUBJECT)
    values[_CAREER], career_label = _select(root, _CAREER, career)
    root = _ready(page, _SUBJECT)
    values[_SUBJECT], _ = _select(root, _SUBJECT, subject)
    root = _ready(page, _CATALOG)
    if _one(root, _EXACT, required=False) is not None:
        values[_EXACT], _ = _select(root, _EXACT, "E")
    _one(root, _CATALOG).fill(catalog, timeout=_TIMEOUT)
    values[_CATALOG] = catalog
    _one(root, _OPEN).uncheck(timeout=_TIMEOUT)
    root = _ready(page, _SEARCH[0])
    for selector, value in values.items():
        if _one(root, selector).input_value(timeout=_TIMEOUT) != value:
            raise ClassSearchError("mismatch")
    if _one(root, _OPEN).is_checked(timeout=_TIMEOUT):
        raise ClassSearchError("partial")
    filters = root.locator(_EXTRA_FILTERS)
    for index in range(filters.count()):
        if _compact(filters.nth(index).input_value(timeout=_TIMEOUT)) not in _ALL:
            raise ClassSearchError("partial")
    _control(root, _SEARCH).click(timeout=_TIMEOUT)
    return term_label, values[_CAREER].strip() if career else "", career_label


def _contains(text, value):
    if not value:
        return False
    return re.search(r"(?<![a-z0-9])" + re.escape(_compact(value)) + r"(?![a-z0-9])",
                     _compact(text)) is not None


_COURSE = re.compile(r"(?<![a-z0-9])([A-Z]{2,10})\s*([0-9]{3,6}[A-Z]{0,3})(?![a-z0-9])", re.I | re.ASCII)
_CAREER_ECHO = re.compile(
    r"(?:academic career|course career|修读层次|课程层次|学业层次)\s*[:：=]\s*([^,，;；|。\n]+)", re.I)
_CAREER_NAMES = re.compile(r"\b(?:UGRD|TPG|RPG|undergraduate|(?:taught|research) postgraduate)\b|"
                           r"本科(?:生)?|授课(?:型|类|式)?(?:研究生|硕士)|研究(?:型|类|式)(?:研究生|硕士)", re.I)


def _identity(root, summary, term, subject, catalog, labels):
    term_label, career, career_label = labels
    key = _text(_one(root, _KEY))
    if not (_contains(key, term) or _contains(key, term_label)):
        raise ClassSearchError("mismatch")
    other_codes = re.findall(r"(?<![A-Za-z0-9/-])([0-9]{4})(?![A-Za-z0-9/-])", key.replace(term_label, ""))
    if any(v != term for v in other_codes):
        raise ClassSearchError("mismatch")
    if re.search(r"仅(?:显示|限)?开放|open classes only", summary, re.I):
        raise ClassSearchError("partial")
    combined = key + "\n" + summary
    for value in re.findall(r"(?:term|学期)\s*[:：=]\s*([0-9]{4})(?![0-9/-])", combined, re.I):
        if value != term and not _contains(term_label, value):
            raise ClassSearchError("mismatch")
    names = {_compact(career), _compact(career_label)}
    echoes = _CAREER_ECHO.findall(combined) + _CAREER_NAMES.findall(combined)
    if (career and not any(_contains(combined, v) for v in names)) or any(
            _compact(v) not in (names if career else _ALL) for v in echoes):
        raise ClassSearchError("mismatch")

    # A single exact offering must account for every visible course group.
    titles = set()
    headings = _texts(root, _TITLE)
    # A result summary may contain the course heading on a separate line.
    # Never use a whole criteria summary as the title.
    headings.extend(line.strip() for line in summary.splitlines()
                    if re.match(r"^[A-Za-z]{2,10}\s*[0-9]{3,6}[A-Za-z]{0,3}\s+[-–—]\s+", line.strip()))
    for heading in headings:
        match = _COURSE.match(heading)
        if not match:
            continue
        if (match[1].upper(), match[2].upper()) != (subject, catalog):
            raise ClassSearchError("mismatch")
        title = heading[match.end():].lstrip(" \t-–—:：").strip()
        if title:
            titles.add(title)
    for value in re.finditer(r"(?:course(?: code)?|课程代码|课号)\s*[:：=]\s*", summary, re.I):
        echo = _COURSE.match(summary, value.end())
        if echo and (echo[1].upper(), echo[2].upper()) != (subject, catalog):
            raise ClassSearchError("mismatch")
    for field, expected in ((r"subject|学科", subject),
                            (r"catalog (?:number|nbr)|course number|目录号|目录编号|课程编号", catalog)):
        for value in re.findall(rf"(?:{field})\s*(?:[:：=]|为|is exactly)\s*([A-Za-z0-9]+)", summary, re.I):
            if value.upper() != expected:
                raise ClassSearchError("mismatch")
    if len(titles) != 1:
        raise ClassSearchError("schema")
    return titles.pop()


_RANGE = re.compile(r"([0-9]+)\s*(?:[-–—至到]|to)\s*([0-9]+)\s*"
                    r"(?:条|个|行)?\s*[,，(（]?\s*(?:of|/|共)\s*([0-9]+)", re.I)
_TOTAL = re.compile(r"([0-9]+)\s*(?:个?教学班|个?班(?:级|次)?|条(?:记录|结果)|"
                    r"class(?:es)?\b|sections?\b|results?\b)", re.I)


def _counts(root, summary):
    pagers = _texts(root, _PAGER)
    if any(not _RANGE.search(p) for p in pagers):
        raise ClassSearchError("partial")
    text = "\n".join([summary, *pagers])
    ranges = [tuple(map(int, m)) for m in _RANGE.findall(text)]
    totals = {n for _, _, n in ranges} | {int(n) for n in _TOTAL.findall(_RANGE.sub("", text))}
    if any(n > 50 for n in totals):
        raise ClassSearchError("limit")
    if len(totals) != 1:
        raise ClassSearchError("partial")
    total = totals.pop()
    if total == 0:
        raise ClassSearchError("partial" if root.locator(_TIME).count() else "empty")
    count = root.locator(_TIME).count()
    if (not count or count > total or
            any(left != 1 or right != count for left, right, _ in ranges)):
        raise ClassSearchError("partial")
    return count, total


def _grid(root, query):
    summary = "\n".join(_texts(root, _SUMMARY))
    count, total = _counts(root, summary)
    return _identity(root, summary, *query), count, total


def _results(page, query, previous):
    # The page key can already be rendered on the outgoing search form.
    root = _ready(page, _KEY, previous=previous)
    title, count, total = _grid(root, query)
    if count < total:
        view = _control(root, _VIEW, required=False)
        if view is None:
            raise ClassSearchError("partial")
        view.click(timeout=_TIMEOUT)
        root = _ready(page, _KEY)
        # Classic grids can reuse the View All ID for a View N link.
        try:
            root.locator(_TIME).nth(total - 1).wait_for(state="visible", timeout=_TIMEOUT)
        except Exception as exc:
            _root(page)
            if type(exc).__name__ == "TimeoutError":
                raise ClassSearchError("partial") from None
            raise
        root = _root(page)
        if _grid(root, query) != (title, total, total):
            raise ClassSearchError("partial")
    if any(_compact(caption) in _VIEW[1] for caption in _texts(root, _VIEW[0])):
        raise ClassSearchError("partial")
    for selector in (_NUMBER, _NAME):
        if root.locator(selector).count() not in (0, total):
            raise ClassSearchError("partial")
    return root, title, total


_DAY_WORDS = (("mo", "mon", "monday", "一"), ("tu", "tue", "tuesday", "二"),
              ("we", "wed", "wednesday", "三"), ("th", "thu", "thursday", "四"),
              ("fr", "fri", "friday", "五"), ("sa", "sat", "saturday", "六"),
              ("su", "sun", "sunday", "日", "天"))
_DAYS = {word: day for day, words in enumerate(_DAY_WORDS, 1) for word in words}
_DAY = re.compile("|".join(sorted(_DAYS, key=len, reverse=True)))
_CLOCK = r"((?:(?:上午|下午|AM|PM)\s*)?[0-9]{1,2}[:：][0-5][0-9](?:\s*(?:上午|下午|AM|PM))?)"
_HOURS = re.compile(r"(.+?)\s*" + _CLOCK + r"\s*[-–—至]\s*" + _CLOCK, re.I)
_DATE = r"([0-9]{4}[-/][0-9]{1,2}[-/][0-9]{1,2}|[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}|[0-9]{4}年[0-9]{1,2}月[0-9]{1,2}日)"
_SPAN = re.compile(_DATE + r"\s*(?:[-–—至]|to)\s*" + _DATE, re.I)
_UNKNOWN = {"tba", "tbd", "待定", "待安排", "未定"}


def _minutes(value):
    value = value.upper().replace("上午", "AM").replace("下午", "PM").replace("：", ":")
    markers = re.findall("AM|PM", value)
    hour, minute = map(int, re.sub("AM|PM", "", value).split(":"))
    if markers:
        if len(markers) != 1 or not 1 <= hour <= 12:
            raise ClassSearchError("schema")
        hour = hour % 12 + (12 if markers[0] == "PM" else 0)
    elif hour >= 24:
        raise ClassSearchError("schema")
    return hour * 60 + minute, bool(markers)


def _time(value):
    if _compact(value) in _UNKNOWN:
        return {}
    match = _HOURS.fullmatch(value)
    if not match:
        raise ClassSearchError("schema")
    days = re.sub(r"星期|礼拜|周|[\s,，、/]+", "", match[1].casefold())
    words = _DAY.findall(days)
    weekdays = [_DAYS[word] for word in words]
    start, first = _minutes(match[2])
    end, last = _minutes(match[3])
    if (not weekdays or len(set(weekdays)) != len(weekdays) or "".join(words) != days
            or first != last or start >= end):
        raise ClassSearchError("schema")
    return dict(weekdays=weekdays, start_minutes=start, end_minutes=end)


def _dates(value):
    if _compact(value) in _UNKNOWN:
        return {}
    match = _SPAN.fullmatch(value)
    if match:
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%Y年%m月%d日"):
            try:
                start, end = (datetime.strptime(s, fmt).date().isoformat() for s in match.groups())
            except ValueError:
                continue
            if start <= end:
                return dict(start_date=start, end_date=end)
    raise ClassSearchError("schema")


def _meetings(row):
    times = _text(_one(row, _TIME)).splitlines()
    if not 1 <= len(times) <= 128:
        raise ClassSearchError("partial")
    records = [_time(t.strip()) for t in times]
    for key, selector in (("room", _ROOM), ("instructor", _TEACHER), ("dates", _DATES)):
        cells = _texts(row, selector)
        if len(cells) != 1:
            raise ClassSearchError("partial")
        lines = cells[0].splitlines() or [""]
        if key == "instructor" and len(records) == 1:
            lines = [", ".join(lines)]
        if len(lines) == 1:
            lines *= len(records)
        if len(lines) != len(records):
            raise ClassSearchError("partial")
        for meeting, value in zip(records, lines):
            if key == "dates":
                meeting.update(_dates(value.strip()))
            elif value.strip():
                meeting[key] = value.strip()
    return records


_SECTION = re.compile(r"([A-Z0-9]{1,12})\s*[-–—]\s*([A-Z]{1,24}|[\u4e00-\u9fff]{1,12})"
                      r"(?:\s*[(（]\s*([0-9]{1,7})\s*[)）])?", re.I)
_STATUS = {"open": "open", "开放": "open", "可选": "open",
           "closed": "closed", "关闭": "closed", "已关闭": "closed", "已满": "closed",
           "wait list": "waitlist", "waitlist": "waitlist", "waitlisted": "waitlist",
           "候补": "waitlist", "等候名单": "waitlist", "unknown": "unknown", "未知": "unknown"}


def _component_rows(root, clock):
    """Join a stacked component only within its own group and numeric grid index."""
    clock_id = clock.get_attribute("id", timeout=_TIMEOUT) or ""
    match = re.fullmatch(r"MTG_DAYTIME\$([0-9]+)", clock_id)
    if not match:
        return _one(clock, _ROW)
    index = match[1]
    anchor_id = "DERIVED_CLSRCH_SSR_CLASSNAME_LONG$" + index
    links = root.locator(f'a[id="{anchor_id}"]:visible')
    if links.count() == 0:
        return _one(clock, _ROW)
    header = _one(_one(root, f'a[id="{anchor_id}"]:visible'), "xpath=ancestor::tr[1]")
    if header.locator(_TIME).count():
        return _one(clock, _ROW)
    # Class Search can use separate header, status and meeting rows, with
    # optional rows in between. Never combine siblings across class headers.
    status = _one(header, "xpath=following-sibling::tr[1]")
    timing = _one(header, 'xpath=following-sibling::tr[.//*[starts-with(@id,"MTG_DAYTIME") '
                  'or starts-with(@id,"DERIVED_CLSRCH_SSR_CLASSNAME_LONG")]][1]')
    if timing.locator(_NAME_LINK).count() or _one(timing, _TIME).get_attribute("id") != clock_id:
        raise ClassSearchError("mismatch")
    for selector in (_ROOM, _TEACHER, _DATES):
        if not (_one(timing, selector).get_attribute("id") or "").endswith("$" + index):
            raise ClassSearchError("mismatch")
    return header.or_(status).or_(timing)


def _row(root, index):
    clock = root.locator(_TIME).nth(index)
    row = _component_rows(root, clock)
    names = _texts(row, _NAME) or _texts(row, _NAME_LINK) or _texts(row, _LONG)
    if len(names) != 1 or not names[0]:
        raise ClassSearchError("partial")
    match = _SECTION.fullmatch(names[0]) or _SECTION.fullmatch(names[0].splitlines()[0].strip())
    if not match:
        raise ClassSearchError("schema")
    section, component, number = match.groups()
    numbers = _texts(row, _NUMBER)
    if numbers:
        if len(numbers) != 1 or (number and number != numbers[0]):
            raise ClassSearchError("mismatch")
        number = numbers[0]
    if not number or not re.fullmatch("[0-9]{1,7}", number):
        raise ClassSearchError("schema")
    return row, number, section, component


def _link(row, number, section, component):
    link = _one(row, _NUMBER_LINK, required=False)
    if link is not None:
        if _text(link) != number:
            raise ClassSearchError("mismatch")
    else:
        link = _one(row, _NAME_LINK, required=False)
        if link is None:
            return None
        name = _SECTION.fullmatch(_text(link))
        if not name or name.groups() not in ((section, component, number), (section, component, None)):
            raise ClassSearchError("mismatch")
    key = link.get_attribute("id", timeout=_TIMEOUT) or ""
    if not re.fullmatch(r"(?:MTG_CLASS_NBR|MTG_CLASSNAME|DERIVED_CLSRCH_SSR_CLASSNAME_LONG)(?:\$[0-9]+)?", key):
        raise ClassSearchError("mismatch")
    return link


def _sections(root, total):
    sections, links = [], []
    for index in range(total):
        row, number, section, component = _row(root, index)
        icons = row.locator("img[alt]:visible")
        states = []
        for i in range(icons.count()):
            alt = _compact(icons.nth(i).get_attribute("alt", timeout=_TIMEOUT) or "")
            if alt in _STATUS:
                states.append(_STATUS[alt])
        if len(states) != 1:
            raise ClassSearchError("partial")
        item = dict(class_number=number, section=section, component=component,
                    status=states[0], meetings=_meetings(row))
        if component.upper() in {"LEC", "LECTURE", "讲课", "讲授"}:
            item["tutorial_selection"] = {"status": "unknown"}
        sections.append(item)
        if _link(row, number, section, component) is not None:
            links.append(index)
    if (len({s["class_number"] for s in sections}) != total or
            len({(s["section"].upper(), s["component"].upper()) for s in sections}) != total):
        raise ClassSearchError("partial")
    return sections, links


def _details(page, root, query, course, sections, links):
    term, subject, catalog, (label, career, career_label) = query
    for index in links:
        item = sections[index]
        row, number, section, component = _row(root, index)
        if (number, section, component) != (item["class_number"], item["section"], item["component"]):
            raise ClassSearchError("mismatch")
        link = _link(row, number, section, component)
        if link is None:
            raise ClassSearchError("partial")
        link.click(timeout=_TIMEOUT)
        detail = _ready(page, _DETAIL)
        if _text(_one(detail, _DETAIL)) != number:
            raise ClassSearchError("mismatch")
        for field, allowed in (("STRM", (term, label)), ("SUBJECT", (subject,)),
                               ("CATALOG_NBR", (catalog,)), ("ACAD_CAREER", (career, career_label))):
            if field == "ACAD_CAREER" and not career:
                continue
            node = _one(detail, _ids("SSR_CLS_DTL_WRK_" + field), required=False)
            if node is not None and _text(node) not in allowed:
                raise ClassSearchError("mismatch")
        for name, key in (("ENRL_CAP", "capacity"), ("ENRL_TOT", "enrolled"), ("UNITS_RANGE", "units")):
            node = _one(detail, _ids("SSR_CLS_DTL_WRK_" + name), required=False)
            if node is None:
                raise ClassSearchError("partial")
            value = _text(node)
            if key == "units":
                units = re.fullmatch(r"([0-9]{1,2}(?:\.[0-9]+)?)\s*(?:units?|credits?|学分)?", value, re.I)
                if not units:
                    raise ClassSearchError("schema")
                value = units[1]
                if "units" in course and float(course["units"]) != float(value):
                    raise ClassSearchError("mismatch")
                course[key] = value
            else:
                if not re.fullmatch("[0-9]{1,6}", value):
                    raise ClassSearchError("schema")
                item[key] = value
        _control(detail, _BACK).click(timeout=_TIMEOUT)
        root, title, total = _results(page, query, _DETAIL)
        if title != course["title"] or total != len(sections):
            raise ClassSearchError("partial")
        returned = _texts(root, _NUMBER)
        if returned and returned != [s["class_number"] for s in sections]:
            raise ClassSearchError("mismatch")


def _search(page, term, code, career):
    if (not isinstance(term, str) or not re.fullmatch("[0-9]{4}", term)
            or not isinstance(code, str) or not isinstance(career, str)
            or not re.fullmatch(r"[A-Za-z0-9\u4e00-\u9fff ]{0,32}", career)):
        raise ClassSearchError("mismatch")
    match = _COURSE.fullmatch(code.strip())
    if not match or len(code) > 64:
        raise ClassSearchError("mismatch")
    subject, catalog = match[1].upper(), match[2].upper()
    labels = _form(page, term, subject, catalog, career.strip().upper())
    query = (term, subject, catalog, labels)
    root, title, total = _results(page, query, _SEARCH[0])
    course = dict(course_code=subject + catalog, title=title)
    sections, links = _sections(root, total)
    _details(page, root, query, course, sections, links)
    doc = dict(schema_version=3, term=term, source="sis-class-search", scope="course",
               synthetic=False, collected_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
               offerings=[dict(course=course, sections=sections)])
    parse_json(json.dumps(doc).encode(), expected_term=term)
    return doc


def search_classes(page, term: str, code: str, *, career: str = "") -> dict:
    """Return one complete v3 course or raise ClassSearchError. No login or retry."""
    try:
        return _search(page, term, code, career)
    except ClassSearchError as exc:
        failure = exc.code
    except Exception as exc:
        # Do not retain exception chains containing page text or driver details.
        failure = "timeout" if type(exc).__name__ == "TimeoutError" else "schema"
    raise ClassSearchError(failure)
