"""Read an already-open My Application grid via synchronous Playwright.

The caller checks the origin, serializes reads and obtains consent per module.
The course-load adapter checks the observed nested grid. Other shapes are
synthetic contracts and require separate verification.
"""

import re
from datetime import datetime


_MESSAGES = {
    "login": "登录已失效，请本人重新登录。",
    "permission": "没有查看此申请页面的权限。",
    "navigate": "请本人打开相应的申请搜索结果或审批流程。",
    "empty": "当前申请页面明确提示没有记录。",
    "limit": "结果或请求超出限制，请缩小查询范围或稍后再试。",
    "schema": "无法核实申请页面或摘要格式。",
    "partial": "申请记录不完整，已停止读取。",
    "mismatch": "申请模块与当前页面不符。",
    "timeout": "核对申请页面超时。",
}


# The browser only returns these fixed reasons. Keep the legacy error codes
# for callers that do not display a more specific explanation.
LOAD_DIAGNOSTICS = {
    "pagination": "partial",
    "empty_unconfirmed": "partial",
    "number_missing": "partial",
    "status_missing": "partial",
    "date_missing": "partial",
    "number_ambiguous": "schema",
    "status_ambiguous": "schema",
    "date_ambiguous": "schema",
    "number_unsupported": "schema",
    "status_unsupported": "schema",
    "date_unsupported": "schema",
}


class ApplicationError(ValueError):
    def __init__(self, code: str):
        self.diagnostic = code if code in LOAD_DIAGNOSTICS else None
        self.code = LOAD_DIAGNOSTICS.get(code, code)
        super().__init__(_MESSAGES[self.code])


_MAX_ROWS = 50
_TIMEOUT = 5000
_FRAME = 'iframe[name="TargetContent"]:visible'
_BUSY = "#processing:visible, #processing0:visible, #WAIT_win0:visible"
_HEADINGS = "h1:visible, h2:visible, h3:visible, [role=heading]:visible, .PAPAGETITLE:visible"
_PAGER = ".PSGRIDCOUNTER:visible, .PSLEVEL1GRIDCOUNTER:visible, .PSLEVEL2GRIDCOUNTER:visible"
_ROWS = ":scope > tbody > tr:visible"
# Search controls can contradict a selection, never supply result values.
_SEARCH = {"load": "CUSZ_CRLOAD_DVW", "late_drop": "CUSZ_LCD_AP_WRK"}
_RECORDS = {"load": "CUSZ_CRSL_SMTLS", "late_drop": "CUSZ_LCD_SMTLS",
            "approval": "CUSZ_EXCDAPRHIS"}
_TITLES = {
    "load": r"课业负荷变动|Course Load (?:Change|Adjustment)|Change of Course Load",
    "late_drop": r"逾期退课|Late (?:Course )?Drop",
    "approval": r"审批流(?:程)?|审批记录|审批历史|Approval (?:History|Process|Flow|Workflow)",
}
_NOTICES = {
    "login": r"会话(?:已)?(?:过期|超时|失效)|登录(?:已)?(?:超时|过期|失效)|请重新登[录入]|"
             r"session (?:has )?(?:expired|timed out)|sign in again|^(?:登录|用户登录|sign in|log in)$",
    "permission": r"无权(?:限)?(?:访问|查看|使用)|没有.*权限|权限不足|拒绝访问|未获授权|"
                  r"not authori[sz]ed|access denied|permission denied|do not have permission",
    "limit": r"结果过多|请求过于频繁|超出.*(?:限制|上限)|too many (?:requests|results)|"
             r"exceed(?:s|ed)?.*limit|rate limit",
    "partial": r"仅显示前\s*[0-9]+\s*条|结果不完整|partial results|only the first [0-9]+ results",
}
_EMPTY = re.compile(
    r"^\s*(?:无记录|无结果|没有记录|未找到(?:符合条件的|匹配的)?记录|没有符合条件的记录|"
    r"no (?:matching )?(?:records|results|applications)(?: (?:were )?found)?)[。.!]?\s*$", re.I)
_STATUS = ("APPR_STATUS", "APPR_STS", "APPROVAL_STATUS")
_SUBMITTED = ("SUBMIT_DT", "SUBMIT_DTTM", "SUBMIT_DATE", "APPL_DT")
_APPROVED = ("APPR_DTTM", "APPR_DT", "APPROVAL_DTTM", "ACTION_DTTM")
_NUMBER = ("APPLICATION_NBR", "APPL_NBR")
_ALIASES = {
    "已批准": ("批准", "已通过", "审批通过", "通过", "approved"),
    "已拒绝": ("拒绝", "已驳回", "驳回", "未通过", "denied", "rejected", "not approved"),
    "待审批": ("待审核", "待批准", "pending", "pending approval"),
    "审批中": ("审核中", "处理中", "in progress", "in review", "under review"),
    "已提交": ("提交", "submitted"),
    "已退回": ("退回", "returned"),
    "已撤回": ("撤回", "已撤销", "withdrawn"),
    "已取消": ("取消", "canceled", "cancelled"),
    "草稿": ("draft",),
    "未知": ("unknown",),
}
_STATUSES = {alias: name for name, aliases in _ALIASES.items() for alias in (name, *aliases)}
_DATE = (r"(?:[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}|[0-9]{4}/[0-9]{1,2}/[0-9]{1,2}|"
         r"[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}|[0-9]{4}年[0-9]{1,2}月[0-9]{1,2}日)"
         r"(?: [0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?(?: [AP]M)?)?")
_RANGE = (r"(?:第\s*)?([0-9]{1,5})(?:\s*(?:[-–至]|to)\s*([0-9]{1,5}))?"
          r"\s*(?:条\s*)?[,，]?\s*(?:of|/|共)\s*([0-9]{1,5})\s*(?:条)?")


def _date(value):
    if type(value) is not str or not re.fullmatch(_DATE, value, re.I | re.ASCII):
        raise ApplicationError("schema")
    day, _, clock = value.upper().partition(" ")
    parts = list(map(int, re.findall("[0-9]+", day)))
    if re.match(r"[0-9]{1,2}/", day):  # English display is month/day/year.
        parts.insert(0, parts.pop())
    time, _, period = clock.partition(" ")
    components = list(map(int, time.split(":"))) if time else []
    if period:
        if not 1 <= components[0] <= 12:
            raise ApplicationError("schema")
        components[0] = components[0] % 12 + (12 if period == "PM" else 0)
    try:
        parsed = datetime(*parts, *components)
    except ValueError:
        parsed = None
    if parsed is None:
        raise ApplicationError("schema")
    if not clock:
        return parsed.date().isoformat()
    return parsed.isoformat(" ", timespec="seconds" if len(components) == 3 else "minutes")


def _module(module):
    if type(module) is not str or module not in _RECORDS:
        raise ApplicationError("mismatch")
    return _RECORDS[module]


def authorised(request):
    return (type(request) is dict and request.keys() == {"action", "module", "consent"}
            and request["action"] == "applications" and request["consent"] is True
            and type(request["module"]) is str and request["module"] in _RECORDS)


def validate_summary(value, module) -> dict:
    """Rebuild a canonical, nonempty summary across the process boundary."""
    _module(module)
    if type(value) is not dict or value.keys() != {"module", "rows"}:
        raise ApplicationError("schema")
    if type(value["module"]) is not str or value["module"] != module:
        raise ApplicationError("mismatch")
    rows = value["rows"]
    if type(rows) is not list:
        raise ApplicationError("schema")
    if not rows:
        raise ApplicationError("partial")
    if len(rows) > _MAX_ROWS:
        raise ApplicationError("limit")
    clean = []
    for row in rows:
        if type(row) is not dict or row.keys() not in ({"status", "date"}, {"status", "date", "masked"}):
            raise ApplicationError("schema")
        status, date = row["status"], row["date"]
        if type(status) is not str or status not in _ALIASES or _date(date) != date:
            raise ApplicationError("schema")
        item = {"status": status, "date": date}
        if "masked" in row:
            mask = row["masked"]
            if type(mask) is not str or not re.fullmatch(r"••••[0-9]{2}", mask):
                raise ApplicationError("schema")
            item["masked"] = mask
        clean.append(item)
    return {"module": module, "rows": clean}


def _guard(root):
    for code, pattern in _NOTICES.items():
        if root.get_by_text(re.compile(pattern, re.I)).filter(visible=True).count():
            raise ApplicationError(code)
    if root.locator('input[type="password"]:visible').count():
        raise ApplicationError("login")
    if root.locator(_BUSY).count():
        raise ApplicationError("partial")


def _grid(page, module, record):
    _guard(page)
    frames = page.locator(_FRAME).count()
    if frames > 1:
        raise ApplicationError("navigate")
    root = page
    if frames:
        root = page.frame_locator(_FRAME)
        _guard(root)
    headings = root.locator(_HEADINGS)
    for other, title in _TITLES.items():
        if other != module and headings.filter(has_text=re.compile(rf"^\s*(?:{title})\s*$", re.I)).count():
            raise ApplicationError("mismatch")
    title = _TITLES[module]
    if module != "approval":
        title += r"|我的申请|My Applications?"
    if not headings.filter(has_text=re.compile(rf"^\s*(?:{title})\s*$", re.I)).count():
        raise ApplicationError("navigate")
    foreign = ", ".join(f'[id^="{prefix}"]:visible' for source in (_RECORDS, _SEARCH)
                        for owner, prefix in source.items() if owner != module)
    if root.locator(foreign).count():
        raise ApplicationError("mismatch")
    table = root.locator(", ".join(f'table[id="{record}{suffix}"]:visible'
                                   for suffix in ("", "$0", "$scroll$0")))
    if table.count() != 1 or root.locator(f'table[id^="{record}"]:visible').count() != 1:
        raise ApplicationError("schema")
    if table.locator("table:visible").count():
        raise ApplicationError("schema")
    return root, table


# Never transfer unrecognized text, even if it is in a whitelisted field.
_PROJECT = r"""(node, {pattern, statuses}) => {
    if (node.childElementCount) return null;
    const text = node.innerText.trim();
    if (!text) return "";
    if (text.length > 64) return null;
    if (statuses) {
        const key = text.toLowerCase();
        if (Object.hasOwn(statuses, key)) return statuses[key];
        return /^(?:[a-zA-Z]{1,24}|[\u4e00-\u9fff]{1,12})$/.test(text) ? "未知" : null;
    }
    return new RegExp("^(?:" + pattern + ")$", "i").test(text) ? text : null;
}"""


def _project(node, pattern=None):
    if node.count() != 1:
        raise ApplicationError("partial")
    value = node.evaluate(_PROJECT, {"pattern": pattern, "statuses": None if pattern else _STATUSES},
                          timeout=_TIMEOUT)
    if value == "":
        raise ApplicationError("partial")
    if type(value) is not str:
        raise ApplicationError("partial" if pattern == _RANGE else "schema")
    return value


def _count(root, table, record, expected=None):
    n = table.locator(_ROWS).count()
    if n > _MAX_ROWS:
        raise ApplicationError("limit")
    empty = table.locator('[role="status"]:visible, .PSERROR:visible, '
                          ':scope > tbody > tr:visible > td[colspan]:visible').filter(has_text=_EMPTY).count()
    if expected is not None and (empty or n != expected):
        raise ApplicationError("partial")
    pager = table.locator(_PAGER)
    counters = pager.count()
    if root.locator(_PAGER).count() != counters:
        raise ApplicationError("partial")
    if counters:
        match = re.fullmatch(_RANGE, _project(pager, _RANGE), re.I)
        if not match:
            raise ApplicationError("partial")
        first, last, total = int(match[1]), int(match[2] or match[1]), int(match[3])
        if total > _MAX_ROWS:
            raise ApplicationError("limit")
        if (first, last, total) != ((0, 0, 0) if empty else (1, n, n)):
            raise ApplicationError("partial")
    elif not empty:
        raise ApplicationError("partial")
    if empty:
        cells = table.locator(':scope > tbody > tr:visible > td:visible')
        if (empty != 1 or root.locator(f'[id^="{record}_"]:visible').count()
                or (n and (n != 1 or cells.count() != 1 or not cells.filter(has_text=_EMPTY).count()))):
            raise ApplicationError("partial")
        raise ApplicationError("empty")
    if not n:
        raise ApplicationError("partial")
    return n


def _field(row, record, names, index):
    ids = ", ".join(f'[id="{record}_{name}${index}"]' for name in names)
    return row.locator(f":scope > td:is({ids}):visible, :scope > td:visible > span:is({ids}):visible")


# Require two independent signals before even touching the number text. The
# element ID and an unambiguous column heading must both identify an application.
_MASK = r"""(node) => {
    if (!/^CUSZ_(?:CRSL|LCD)_SMTLS_(?:APPLICATION|APPL)_NBR\$[0-9]{1,2}$/.test(node.id)
        || node.childElementCount) return null;
    const cell = node.closest("td"), table = node.closest("table");
    const heads = table.tHead?.rows;
    if (!cell || heads?.length !== 1 || (node !== cell && cell.id)
        || [node, cell].some(c => c.matches("[headers], [aria-labelledby], [aria-label]"))) return null;
    const heading = heads[0].cells[cell.cellIndex], row = cell.parentElement;
    if (row.cells.length !== heads[0].cells.length || !heading?.matches('th[scope="col"]')
        || heading.childElementCount || heading.matches("[aria-labelledby], [aria-label]")
        || !heading.getClientRects().length || getComputedStyle(heading).visibility !== "visible"
        || [...heads[0].cells, ...row.cells].some(c => c.colSpan !== 1 || c.rowSpan !== 1)
        || !/^(?:申请号|申请编号|Application (?:Number|No\.?))$/i.test(heading.innerText.trim()))
        return null;
    const raw = node.innerText.trim();
    return /^[0-9]{4,20}$/.test(raw) ? "••••" + raw.slice(-2) : null;
}"""


# The school uses a shared navigation grid. Refuse to project it unless the
# course-load title, search control, row ownership, headings and pager agree.
# A single synchronous DOM pass prevents pairing fields from different renders.
_LOAD_GRID = r"""(outer, {statuses, date, range, limit, strictNumber}) => {
    const visible = n => n && n.getClientRects().length > 0 &&
        getComputedStyle(n).visibility === "visible";
    const matches = (root, sel) => [...root.querySelectorAll(sel)].filter(visible);
    const one = (root, sel) => {
        const nodes = matches(root, sel);
        return nodes.length === 1 ? nodes[0] : null;
    };
    const text = n => n.innerText.trim().replace(/\s+/g, " ");
    const doc = outer.ownerDocument;
    const title = one(doc, ".PATRANSACTIONTITLE");
    const search = one(doc, 'a[id="CUSZ_CRLOAD_DVW_SEARCH_BTN"]');
    if (!title || !/^(?:课业负荷变动申请|课业负荷变动|Course Load Change)$/i.test(text(title))
        || !search || !/^(搜索|查询|Search)$/i.test(text(search))) return "mismatch";
    if (matches(doc, '[id^="CUSZ_LCD_"],[id^="CUSZ_EXCDAPRHIS"]').length) return "mismatch";
    const pager = one(doc, ".PSGRIDCOUNTER,.PSLEVEL1GRIDCOUNTER,.PSLEVEL2GRIDCOUNTER");
    if (!pager || !outer.contains(pager) || pager.childElementCount) return "pagination";
    const page = text(pager).match(new RegExp("^(?:" + range + ")$", "i"));
    if (!page) return "pagination";
    const total = +page[3];
    if (total > limit) return "limit";
    const prefix = "CUSZ_CRSL_SMTLS_";
    const notices = matches(outer, '[role="status"],.PSERROR');
    const isEmpty = n => !n.childElementCount &&
        /^(?:无记录|没有记录|未找到匹配的记录|No records found)[。.!]?$/i.test(text(n));
    if (!total) {
        if (+page[1] || +(page[2] || 0)) return "pagination";
        // A blank initial row, even without known field IDs, contradicts an empty result.
        if (notices.length !== 1 || matches(doc, '[id^="' + prefix + '"]').length ||
            matches(outer, 'tr[id^="trDERIVED_SSTSNAV$0_row"],:scope table td').length ||
            !isEmpty(notices[0]))
            return "empty_unconfirmed";
        return "empty";
    }
    if (+page[1] !== 1 || +(page[2] || page[1]) !== total) return "pagination";
    // A role on a data cell is not a license to inspect it as a notice.
    if (notices.some(n => n !== pager && n.closest("table") === outer && isEmpty(n)))
        return "empty_unconfirmed";
    const grid = one(outer, 'table[class*="GRID"]:has(> tbody > tr[id^="trDERIVED_SSTSNAV$0_row"])');
    if (!grid) return "partial";
    if (grid.rows.length !== total + 1) return "pagination";
    const header = grid.rows[0];
    const fields = [
        ["number", "CUSZ_APPL_ID", /^(?:申请单号|申请编号|Application (?:No\.?|Number))$/i],
        ["status", "CHN_APPR_STATUS", /^(?:审批状态|Approval Status)$/i],
        ["date", "PTSUBMITDTTM", /^(?:已提交日期\s*时间|提交时间|Submitted Date Time|Submitted Date\/Time)$/i],
    ];
    const columns = [];
    for (const [name, field, heading] of fields) {
        const base = prefix + field + "$";
        const nodes = matches(doc, '[id^="' + base + '"]');
        const byId = new Map(nodes.map(n => [n.id, n]));
        if (byId.size !== nodes.length || nodes.length > total) return name + "_ambiguous";
        if (nodes.length < total) return name + "_missing";
        columns.push({name, base, byId, heading});
    }
    function checkField(n, row, heading) {
        if (!n) return "_missing";
        const cell = n.closest("td");
        if (!cell || cell.parentElement !== row) return "_ambiguous";
        const h = header.cells[cell.cellIndex];
        if (!visible(h) || !n.matches("span") || n.childElementCount ||
            n.parentElement.id !== "win0div" + n.id || !h.matches('th[scope="col"]') ||
            h.querySelector("input,select,textarea,img") || h.childElementCount > 1) return "_unsupported";
        if ([n, n.parentElement, cell, h].some(el => el.matches("[aria-label],[aria-labelledby],[headers]")))
            return "_ambiguous";
        return heading.test(text(h)) ? null : "_unsupported";
    }
    const rows = [];
    for (let i = 0; i < total; i++) {
        const row = grid.rows[i + 1];
        if (row.id !== "trDERIVED_SSTSNAV$0_row" + (i + 1) || !visible(row)
            || row.cells.length !== header.cells.length ||
            [...row.cells, ...header.cells].some(c => c.colSpan !== 1 || c.rowSpan !== 1)) return "partial";
        const cells = {};
        for (const {name, base, byId, heading} of columns) {
            const n = byId.get(base + i);
            const issue = checkField(n, row, heading);
            if (issue) {
                // Older callers allow an unverifiable optional mask to be omitted.
                if (name === "number" && !strictNumber && issue !== "_missing") continue;
                return name + issue;
            }
            cells[name] = n;
        }
        const state = text(cells.status).toLowerCase();
        if (!state) return "status_missing";
        if (state.length > 48 || !Object.hasOwn(statuses, state)) return "status_unsupported";
        const when = text(cells.date).replace(/(\d)([ap]m)$/i, "$1 $2");
        if (!when) return "date_missing";
        if (when.length > 48 || !new RegExp("^(?:" + date + ")$", "i").test(when))
            return "date_unsupported";
        const item = {status: statuses[state], date: when};
        if (cells.number) {
            const digits = text(cells.number);
            if (/^[0-9]{4,20}$/.test(digits)) item.masked = "••••" + digits.slice(-2);
            else if (strictNumber) return digits ? "number_unsupported" : "number_missing";
        }
        rows.push(item);
    }
    return rows;
}"""


def _load_grid(page, strict_number=False):
    _guard(page)
    if page.locator(_FRAME).count() > 1:
        raise ApplicationError("navigate")
    root = page.frame_locator(_FRAME) if page.locator(_FRAME).count() else page
    if root is not page:
        _guard(root)
    grid = root.locator('table[id="DERIVED_SSTSNAV$scroll$0"]:visible')
    if not grid.count():
        return None
    if grid.count() != 1:
        raise ApplicationError("schema")
    rows = grid.evaluate(_LOAD_GRID, {"statuses": _STATUSES, "date": _DATE, "range": _RANGE,
                                     "limit": _MAX_ROWS, "strictNumber": strict_number}, timeout=_TIMEOUT)
    if type(rows) is str and (rows in _MESSAGES or rows in LOAD_DIAGNOSTICS):
        raise ApplicationError(rows)
    if type(rows) is not list:
        raise ApplicationError("schema")
    for row in rows:
        try:
            row["date"] = _date(row["date"])
        except ApplicationError:
            raise ApplicationError("date_unsupported") from None
    return validate_summary({"module": "load", "rows": rows}, "load")


def _read(page, module, strict_number):
    record = _module(module)
    if module == "load":
        summary = _load_grid(page, strict_number)
        if summary is not None:
            return summary
    root, table = _grid(page, module, record)
    size = _count(root, table, record)
    dates = _APPROVED if module == "approval" else _SUBMITTED
    for names in (_STATUS, dates):
        selector = ", ".join(f'[id^="{record}_{name}"]:visible' for name in names)
        if root.locator(selector).count() != size:
            raise ApplicationError("partial")
    rows = table.locator(_ROWS)
    result = []
    for index in range(size):
        row = rows.nth(index)
        status = _project(_field(row, record, _STATUS, index))
        date = _date(_project(_field(row, record, dates, index), _DATE))
        item = {"status": status, "date": date}
        if module != "approval":
            number = _field(row, record, _NUMBER, index)
            if number.count() == 1:
                mask = number.evaluate(_MASK, timeout=_TIMEOUT)
                if mask is not None:
                    item["masked"] = mask
        result.append(item)
    final_root, final_table = _grid(page, module, record)
    if (root is page) != (final_root is page):
        raise ApplicationError("partial")
    _count(final_root, final_table, record, expected=size)
    return validate_summary({"module": module, "rows": result}, module)


def read_applications(page, module, *, strict_number=False) -> dict:
    """Read once. The worker requests diagnostics for unverifiable load numbers.

    Legacy callers may still omit an unverified mask. Neither path exports raw IDs.
    """
    try:
        return _read(page, module, strict_number)
    except ApplicationError as exc:
        code = exc.diagnostic or exc.code
    except Exception as exc:
        code = "timeout" if isinstance(exc, TimeoutError) or type(exc).__name__ == "TimeoutError" else "schema"
    # Driver exceptions may include arbitrary page content. Drop the exception chain.
    raise ApplicationError(code)
