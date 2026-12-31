"""Independent course catalog, visible single-course lookup and local term index."""

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timezone

from . import portal
from .importers import _BAD, _date, _load
from .versions import LIMIT, _stamp, now, pack


_MESSAGES = {
    "login": "登录已失效，请本人登录后重新打开浏览目录。",
    "navigate": "请先打开课程目录中的浏览目录页面。",
    "permission": "当前无权查看课程目录。",
    "empty": "当前查询范围内没有匹配的目录记录。",
    "partial": "目录内容或版本信息不完整，已停止读取。",
    "mismatch": "学科、课号或课程详情与查询条件不符。",
    "schema": "无法识别目录数据或页面结构，请人工核对。",
    "limit": "目录数据量或请求超出限制，请缩小范围或稍后再试。",
    "timeout": "等待目录响应超时，请人工检查。",
}


class CatalogError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(_MESSAGES[code])


_CODE = re.compile(r"([A-Z]{2,10})([0-9]{3,6}[A-Z]{0,3})")
_OUTLINES = ("unknown", "available", "unavailable", "restricted")
_PRIVATE = re.compile(
    r"(?i)://|javascript:|data:text/|[\w.+-]{1,64}@[\w.-]{1,255}\.\w+|"
    r"\b(?:bearer\s+\S+|(?:password|passwd|cookie|authorization|api[_-]?key|secret|"
    r"(?:access|refresh|auth|id)?[_-]?token|session(?:[_-]?id)?|"
    r"student[_ -]?(?:id|name|number)|emplid)\s*[:=])|"
    r"(?:学号|姓名|密码|手机号)\s*[:：=]|(?<!\d)\d{9,18}(?!\d)|\b[a-z]:[\\/]"
)
_MAX_ENTRIES = 20000


def _text(value, limit=16384):
    if value is None:
        return ""
    if (not isinstance(value, str) or len(value) > limit
            or _BAD.search(value) or _PRIVATE.search(value)):
        raise CatalogError("schema")
    return value.strip()


def _parts(value):
    raw = "".join(_text(value, 64).split())
    match = _CODE.fullmatch(raw.upper()) if raw.isascii() else None
    if not match:
        raise CatalogError("schema")
    return match.groups()


def _units(value, fallback=None):
    if value is None or value == "":
        value = fallback
    if type(value) in (int, float):
        value = str(value)
    value = _text(value, 64)
    number = r"[0-9]{1,2}(?:\.[0-9]+)?"
    if value and not re.fullmatch(
            rf"{number}(?:\s*(?:[-–—~至]|to)\s*{number})?(?:\s*(?:units?|credits?|学分))?",
            value, re.I):
        raise CatalogError("schema")
    return value


def _entry(item, key=None, default_demo=False):
    """Project only public catalog fields, including for direct save callers."""
    if not isinstance(item, dict):
        raise CatalogError("schema")
    subject, number = _parts(item.get("course_code", item.get("code")))
    for alias in (key, item.get("code"), item.get("display_code")):
        if alias is not None and _parts(alias) != (subject, number):
            raise CatalogError("mismatch")
    title = _text(item.get("title"), 1024)
    req = item.get("enrollment_requirements", {})
    outline = item.get("outline", "unknown")
    demo = item.get("synthetic", default_demo)
    if (not title or not isinstance(req, dict) or outline not in _OUTLINES
            or type(demo) is not bool or (default_demo and not demo)):
        raise CatalogError("schema")
    version = item.get("version")
    if type(version) is int:
        version = str(version)
    try:
        checked = _date(item.get("checked_at"), stamp=True)
        effective = _date(item.get("effective", item.get("effective_date")))
    except ValueError:
        raise CatalogError("schema") from None
    return dict(code=subject + number, display_code=subject + " " + number, title=title,
                units=_units(item.get("units"), item.get("units_raw")),
                description=_text(item.get("description")),
                requirements=_text(req.get("raw_text", item.get("requirements"))),
                checked_at=checked, version=_text(version, 128), effective=effective,
                outline=outline, synthetic=demo)


def parse_catalog(raw: bytes) -> list[dict]:
    """Read a term-independent code map or a list of explicitly marked versions."""
    if not isinstance(raw, bytes):
        raise CatalogError("schema")
    if len(raw) > LIMIT:
        raise CatalogError("limit")
    raw = raw.removeprefix(b"\xef\xbb\xbf").strip()
    if not raw:
        raise CatalogError("empty")
    # The shared safety decoder requires an object root. Disallow extra members
    # introduced by malformed input escaping the list wrapper.
    wrapped = raw.startswith(b"[")
    try:
        doc = _load(b'{"entries":' + raw + b'}' if wrapped else raw)
    except ValueError:
        raise CatalogError("schema") from None
    if wrapped and set(doc) != {"entries"}:
        raise CatalogError("schema")
    demo = doc.pop("synthetic", False)
    if type(demo) is not bool:
        raise CatalogError("schema")
    if "entries" in doc:
        rows = doc["entries"]
        if len(doc) != 1 or not isinstance(rows, list):
            raise CatalogError("schema")
        pairs = ((None, item) for item in rows)
    else:
        rows = doc
        pairs = doc.items()
    if not rows:
        raise CatalogError("empty")
    if len(rows) > _MAX_ENTRIES:
        raise CatalogError("limit")
    entries = [_entry(item, key, demo) for key, item in pairs]
    if isinstance(rows, dict) and len({e["code"] for e in entries}) != len(entries):
        raise CatalogError("mismatch")
    return entries



def ensure_catalog(db):
    """Called after versions.migrate. The caller owns the transaction."""
    db.execute("""
        CREATE TABLE IF NOT EXISTS catalog_entry(
            synthetic INTEGER NOT NULL CHECK(synthetic IN (0,1)),
            code TEXT NOT NULL, fingerprint TEXT NOT NULL, body TEXT NOT NULL,
            checked_at TEXT NOT NULL, source TEXT NOT NULL CHECK(source IN ('file','sis')),
            PRIMARY KEY(synthetic,code,fingerprint))
    """)


_EARLIEST = datetime.min.replace(tzinfo=timezone.utc)


def save_catalog(db, entries, source) -> dict:
    """Keep changed content as history. A later sighting only refreshes its provenance."""
    if source not in ("file", "sis") or not isinstance(entries, list):
        raise CatalogError("schema")
    if not entries:
        raise CatalogError("empty")
    if len(entries) > _MAX_ENTRIES:
        raise CatalogError("limit")
    rows = [_entry(item) for item in entries]
    if source == "sis" and any(item["synthetic"] for item in rows):
        raise CatalogError("mismatch")
    added = updated = 0
    for item in rows:
        checked = item.pop("checked_at")
        body = pack(item)
        key = (int(item["synthetic"]), item["code"], hashlib.sha256(body.encode()).hexdigest())
        insert = db.execute("""
            INSERT INTO catalog_entry(synthetic,code,fingerprint,body,checked_at,source)
            VALUES(?,?,?,?,?,?) ON CONFLICT(synthetic,code,fingerprint) DO NOTHING
        """, (*key, body, checked, source))
        if insert.rowcount:
            added += 1
        elif checked:
            previous = db.execute("""
                SELECT checked_at FROM catalog_entry WHERE synthetic=? AND code=? AND fingerprint=?
            """, key).fetchone()[0]
            if _stamp(checked) > (_stamp(previous) or _EARLIEST):
                db.execute("""
                    UPDATE catalog_entry SET checked_at=?,source=?
                    WHERE synthetic=? AND code=? AND fingerprint=?
                """, (checked, source, *key))
                updated += 1
    return dict(count=len(rows), added=added, updated=updated)


# The public tool exposes a page of verified catalog records and a static menu hint.
# The GUI's browse() also includes active offerings and must not serve this contract.
_PUBLIC_FIELDS = ("title", "units", "description", "requirements", "version", "effective", "outline")
_MAX_BODY = 192 * 1024
_NAVIGATION = re.compile(
    r"\b(?:href|src|onclick|redirect|attachment|ic_?(?:action|sessionid|sid|state(?:num)?)|"
    r"""ps_token|jsessionid|receipt|ticket|sid|samlresponse|relaystate)\s*['"]?\s*[:=：]|"""
    r"\b(?:mailto|blob|file|javascript)\s*:|\bdata:[^,\s]{0,96},|"
    r"""(?:^|[\s('"=])(?:\.{1,2})?[/\\]\S|/(?:psc|psp|sso)/|\bwww\.|\bsis\.cuhk\.edu\.cn\b|"""
    r"(?<=\w)\.(?:pdf|docx?|pptx?|xlsx?|zip)\b",
    re.I,
)


def _public_revision(row, code, demo):
    key, body, checked, source = row
    if (not isinstance(body, str) or not isinstance(checked, str)
            or source not in ("file", "sis") or (demo and source == "sis")):
        raise CatalogError("schema")
    raw = body.encode("utf-8")
    if hashlib.sha256(raw).hexdigest() != key:
        raise CatalogError("mismatch")
    entry = _entry(_load(raw), key=code)
    entry.pop("checked_at")
    # Only accept the exact normalized projection produced by save_catalog.
    # Observation time and source can change without changing the content key.
    if (entry["synthetic"] is not demo or pack(entry) != body
            or _date(checked, stamp=True) != checked
            or any(_NAVIGATION.search(entry[k]) for k in _PUBLIC_FIELDS)):
        raise CatalogError("schema")
    return dict(revision_id=key, checked_at=checked or None, source=source,
                **{k: entry[k] or None for k in _PUBLIC_FIELDS})


def lookup(db, args):
    """Exact, term-independent lookup inside the shared read-only query transaction."""
    subject, number = _parts(args["code"])
    code = subject + number
    demo = args["scope"] == "demo"
    limit, offset = args.get("limit", 2), args.get("offset", 0)
    where = "synthetic=? AND code=?"
    values = (int(demo), code)
    if "revision_id" in args:
        where += " AND fingerprint=?"
        values += (args["revision_id"],)
    try:
        if not db.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' "
                          "AND name='catalog_entry'").fetchone():
            raise ValueError("本地目录不可用")
        total = db.execute("SELECT COUNT(*) FROM main.catalog_entry WHERE " + where, values).fetchone()[0]
        # Bound the payload before materializing a page. Content-key order has no date semantics.
        rows = db.execute(
            "SELECT fingerprint, CASE WHEN typeof(body)='text' AND length(CAST(body AS BLOB)) <= ? "
            "THEN body END, checked_at, source FROM main.catalog_entry WHERE " + where
            + " ORDER BY fingerprint COLLATE BINARY LIMIT ? OFFSET ?",
            (_MAX_BODY, *values, limit, offset),
        )
        try:
            entries = [_public_revision(row, code, demo) for row in rows]
        except (TypeError, ValueError, KeyError, OverflowError, RecursionError):
            raise ValueError("目录记录无效") from None
    except sqlite3.Error:
        raise ValueError("本地目录不可用") from None
    status = "found" if total else ("revision_not_found" if "revision_id" in args else "not_recorded")
    return dict(code=code, display_code=f"{subject} {number}", scope=args["scope"],
                status=status, total=total, offset=offset, limit=limit, versions=entries,
                term_mapping="unverified", outline_version=None, download_permission="not_checked",
                locator=dict(kind="demo_only" if demo else "manual",
                             menu=["课程管理", "课程目录", "浏览目录"], initial=subject[0],
                             subject=subject, number=number, label_hint="View Course Outline"))


def _scope(db, synthetic):
    # Never use the global course table for discovery. Even its codes can cross scopes.
    query = """SELECT code,NULL AS term,source,checked_at,body,rowid AS seq
               FROM catalog_entry WHERE synthetic=:demo"""
    tables = db.execute("""
        SELECT count(*) FROM sqlite_master WHERE type='table'
        AND name IN ('active_snapshot','snapshot','snapshot_meta','offering')
    """).fetchone()[0]
    if tables == 4:
        query += """
            UNION ALL
            SELECT o.code,s.term,NULL,NULL,o.body,s.id
            FROM active_snapshot a
            JOIN snapshot s ON s.id=a.snapshot_id AND s.term=a.term
            JOIN snapshot_meta m ON m.snapshot_id=s.id
            JOIN offering o ON o.snapshot_id=s.id
            WHERE (m.identity='demo')=:demo
        """
    elif tables:
        raise CatalogError("schema")
    return "WITH scoped AS (" + query + ") ", {"demo": int(synthetic)}


def _matches(body, needle):
    return any(needle in str(body.get(k, "")).casefold()
               for k in ("title", "description", "requirements"))


def _summary(code, records, demo):
    versions = []
    offerings = {}
    for term, source, checked, body, seq in records:
        item = json.loads(body)
        if term is None:
            entry = _entry(item, code)
            if entry["synthetic"] != demo or source not in ("sis", "file"):
                raise CatalogError("mismatch")
            entry.update(checked_at=_date(checked, stamp=True), source=source)
            versions.append((entry, seq))
        else:
            # An observed term is evidence for this offering only.
            offerings[term] = {k: _text(item.get(k)) for k in
                               ("title", "description", "requirements", "units")}
    versions.sort(key=lambda pair: (_stamp(pair[0]["checked_at"]) or _EARLIEST,
                                    pair[0]["effective"], pair[1]), reverse=True)
    terms = sorted(offerings, reverse=True)
    selected = versions[0][0] if versions else offerings[terms[0]]
    return dict(code=code, display_code=" ".join(_parts(code)),
                title=selected["title"], units=selected["units"],
                description=selected["description"], requirements=selected["requirements"],
                terms=terms, versions=[item for item, _ in versions],
                origin="catalog" if versions else "offering", synthetic=demo)


def browse(db, *, q="", subject="", offset=0, limit=30, code="", synthetic=False) -> dict:
    """Search one local scope. Terms reflect only currently active snapshots."""
    if (type(synthetic) is not bool or type(offset) is not int or offset < 0
            or type(limit) is not int or not 1 <= limit <= 200
            or not all(isinstance(x, str) for x in (q, subject, code))):
        raise CatalogError("schema")
    subject = _text(subject, 10).upper()
    if subject and not re.fullmatch("[A-Z]{2,10}", subject):
        raise CatalogError("schema")
    exact = "".join(_parts(code)) if code.strip() else ""
    needle = _text(q, 256).casefold()
    compact = "".join(needle.split())
    scope, args = _scope(db, synthetic)
    subjects, matched = set(), set()
    # Avoid materializing every historical description for unfiltered browsing.
    projection = "SELECT code,body FROM scoped" if needle else "SELECT DISTINCT code,NULL FROM scoped"
    for name, body in db.execute(scope + projection, args):
        prefix, _ = _parts(name)
        subjects.add(prefix)
        if (subject and subject != prefix) or (exact and name != exact) or name in matched:
            continue
        if not needle or compact in name.casefold() or _matches(json.loads(body), needle):
            matched.add(name)
    page = sorted(matched)[offset:offset + limit]
    groups = {name: [] for name in page}
    if page:
        args.update({f"c{i}": name for i, name in enumerate(page)})
        slots = ",".join(f":c{i}" for i in range(len(page)))
        query = "SELECT code,term,source,checked_at,body,seq FROM scoped WHERE code IN (" + slots + ")"
        for name, *record in db.execute(scope + query, args):
            groups[name].append(record)
    rows = [_summary(name, groups[name], synthetic) for name in page]
    return dict(rows=rows, total=len(matched), subjects=sorted(subjects), offset=offset,
                limit=limit, synthetic=synthetic,
                coverage=("演示数据" if synthetic else "本机非演示数据")
                         + "，仅列出已收录目录和各学期当前快照。未观察到开课不代表停开。")



# Caller owns authentication, origin checks, entry navigation and serialization.
# Never inspect the document body, URLs, form values or browser state.
_TIMEOUT = 8000
_FRAME = 'iframe[name="TargetContent"]:visible'
_BUSY = '#processing:visible, #processing0:visible, #WAIT_win0:visible'
_LETTER = "DERIVED_SSS_BCC_SSR_ALPHANUM"
_TOGGLE = "DERIVED_SSS_BCC_SSR_EXPAND_COLLAPS"
_NUMBER = "CRSE_NBR"
_TITLE = "CRSE_TITLE"
_DETAIL = "DERIVED_CRSECAT_DESCR200"
_OUTCOME = "CUSZ_SAA_DVW_SSR_RSLT_OUTCOME"
_PAGER = ".PSGRIDCOUNTER:visible, .PSLEVEL1GRIDCOUNTER:visible, .PSLEVEL2GRIDCOUNTER:visible"
_NOTICES = {
    "login": r"^(?:登录|用户登录|sign in|log in)$|会话(?:已)?(?:过期|超时|失效)|请重新登[录入]|"
             r"登录(?:已)?(?:失效|过期|超时)|session (?:has )?(?:expired|timed out)|sign in again",
    "permission": r"^(?!.*(?:大纲|outline)).*(?:无权访问|无权查看|没有.*权限|权限不足|拒绝访问|"
                  r"not authori[sz]ed|do not have permission|permission denied|access denied)",
    "limit": r"请求过于频繁|超出.*(?:限制|上限)|结果过多|too many (?:requests|results)|"
             r"exceed(?:s|ed)?.*limit|rate limit",
    "partial": r"^(?:仅显示前\s*\d+\s*条|结果不完整|partial results|only the first \d+ results)",
    "empty": r"^(?:无结果|无记录|没有匹配的课程|未找到(?:匹配的)?课程|没有符合条件的课程|"
             r"no (?:matching )?(?:courses|results|records|matches)(?: (?:were )?found)?)[。.!]?$",
}


def _visible(root, pattern):
    return root.get_by_text(re.compile(pattern, re.I)).filter(visible=True)


def _notices(root):
    for reason, pattern in _NOTICES.items():
        if _visible(root, pattern).count():
            raise CatalogError(reason)


def _root(page):
    if hasattr(page, "url") and not portal.allowed(page):
        raise CatalogError("login")
    _notices(page)
    frames = page.locator(_FRAME).count()
    if frames > 1:
        raise CatalogError("navigate")
    if not frames:
        return page
    frame = page.frame_locator(_FRAME)
    _notices(frame)
    return frame


def _check_page(root):
    if not _visible(root, r"^(?:Browse Course Catalog|浏览(?:课程)?目录)$").count():
        raise CatalogError("navigate")


def _selector(name, tag=""):
    return f'{tag}[id^="{name}"]:visible'


def _ready(page, marker):
    root = _root(page)
    try:
        root.locator(_BUSY).first.wait_for(state="hidden", timeout=_TIMEOUT)
        root.locator(_selector(marker)).first.wait_for(state="visible", timeout=_TIMEOUT)
    except Exception:
        _root(page)  # Prefer an explicit notice that replaced the expected component.
        raise
    return _root(page)


def _one(nodes, missing="partial"):
    size = nodes.count()
    if size != 1:
        raise CatalogError("partial" if size else missing)
    return nodes


def _read(node):
    return _text(node.inner_text(timeout=_TIMEOUT))


def _field_id(node, name):
    key = node.get_attribute("id", timeout=_TIMEOUT) or ""
    if name == _LETTER and re.fullmatch(name + r"_[A-Z]", key):
        if _read(node).upper() != key[-1]:
            raise CatalogError("mismatch")
        return key
    if name == _NUMBER and re.fullmatch(name + r"\$span\$\d+", key):
        return key
    if not re.fullmatch(name + r"(?:[_$]+\d+)*", key):
        raise CatalogError("schema")
    return key


def _click(node, name, caption=None):
    # Only known catalog anchors with numeric grid indices may be activated.
    _field_id(node, name)
    if caption is not None and _read(node).casefold() != caption.casefold():
        raise CatalogError("mismatch")
    if (node.get_attribute("download", timeout=_TIMEOUT) is not None
            or node.get_attribute("target", timeout=_TIMEOUT) not in (None, "", "_self")
            or node.get_attribute("aria-disabled", timeout=_TIMEOUT) == "true"):
        raise CatalogError("schema")
    node.click(timeout=_TIMEOUT)


def _subject(root, subject):
    controls = root.locator(_selector(_TOGGLE, "a"))
    size = controls.count()
    if not size:
        raise CatalogError("schema")
    if size > 250:
        raise CatalogError("limit")
    found = []
    expanded = 0
    label = rf"^{subject}(?:$|\s+|[-:：–—])"
    for i in range(size):
        control = controls.nth(i)
        caption = _read(control)
        icon = control.locator("img[alt]:visible")
        if icon.count():
            caption = _one(icon).get_attribute("alt", timeout=_TIMEOUT) or caption
        state = control.get_attribute("aria-expanded", timeout=_TIMEOUT)
        if caption in ("展开/折叠", "Expand/Collapse"):
            key = _field_id(control, _TOGGLE)
            group = _one(control.locator("xpath=ancestor::table[1]"))
            suffix = key[len(_TOGGLE):]
            if (not re.fullmatch(r"\$[0-9]+", suffix)
                    or group.get_attribute("id", timeout=_TIMEOUT) != "ACE_DERIVED_SSS_BCC_GROUP_BOX_1" + suffix
                    or group.locator(_selector(_TOGGLE, "a")).count() != 1):
                raise CatalogError("mismatch")
            opened = bool(group.locator(_selector(_NUMBER)).count())
            expanded += int(opened)
            if _visible(group, label).count():
                found.append((control, opened))
            continue
        opened = state == "true" or bool(re.match(r"^(?:collapse\b|收起|折叠|[-−])", caption, re.I))
        expanded += int(opened)
        prefix = re.sub(r"^(?:(?:expand|collapse)(?: section)?\b|展开|折叠|收起|[+−-])"
                        r"[\s:：]*", "", caption, flags=re.I)
        if not re.match(label, prefix, re.I):
            row = control.locator("xpath=ancestor::tr[1]")
            if (not row.count() or row.locator(_selector(_TOGGLE, "a")).count() != 1
                    or not _visible(row, label).count()):
                continue
            if prefix and not re.fullmatch(r"(?:分区|部分|学科|区域)", prefix):
                raise CatalogError("schema")
        _field_id(control, _TOGGLE)
        found.append((control, opened))
    if not found:
        raise CatalogError("empty")
    if len(found) != 1:
        raise CatalogError("partial")
    control, opened = found[0]
    return control, opened, expanded


def _check_pager(root, expected=None):
    for text in root.locator(_PAGER).all_inner_texts():
        m = re.fullmatch(r"\s*(\d+)(?:\s*[-–至]\s*(\d+))?\s*(?:/|of|共)\s*(\d+)\s*",
                         text, re.I)
        if (not m or int(m[1]) != 1 or int(m[2] or m[1]) != int(m[3])
                or (expected is not None and int(m[3]) != expected)):
            raise CatalogError("partial")


def _select_course(page, subject, number):
    root = _root(page)
    if getattr(page, "url", "") and portal.allowed(page) and not root.locator(_selector(_LETTER)).count():
        if not portal.open_catalog(page):
            raise CatalogError("navigate")
        root = _ready(page, _LETTER)
    _check_page(root)
    letter = re.compile(rf"^\s*{subject[0]}\s*$", re.I)
    links = root.locator(_selector(_LETTER, "a")).filter(has_text=letter)
    already_listed = (root.locator(_selector(_NUMBER)).count()
                      and _visible(root, rf"^{subject}(?:$|\s+|[-:：–—])").count())
    if links.count() and not already_listed:
        _click(_one(links), _LETTER, subject[0])
        root = _ready(page, _TOGGLE)
        _check_page(root)
    elif not already_listed:
        selected = root.locator(_selector(_LETTER, "span")).filter(has_text=letter)
        _field_id(_one(selected, "navigate"), _LETTER)
        if _read(selected).upper() != subject[0]:
            raise CatalogError("mismatch")
    _check_pager(root)
    toggle, opened, expanded = _subject(root, subject)
    if not opened:
        _click(toggle, _TOGGLE)
        root = _ready(page, _NUMBER)
        _check_page(root)
        _, opened, expanded = _subject(root, subject)
    if not opened:
        raise CatalogError("partial")
    _check_pager(root)
    # A bare number is only unambiguous with one expanded subject.
    pattern = re.compile(rf"^\s*(?:{subject}\s*)?{number}\s*$", re.I)
    grid = root.locator(_selector(_NUMBER))
    if not grid.count():
        raise CatalogError("partial")
    numbers = grid.filter(has_text=pattern)
    match = _one(numbers, "empty")
    _field_id(match, _NUMBER)
    visible_number = _read(match)
    if not pattern.fullmatch(visible_number):
        raise CatalogError("mismatch")
    if expanded != 1 and visible_number.upper() == number:
        raise CatalogError("partial")
    row = _one(match.locator("xpath=ancestor::tr[1]"))
    _one(row.locator(_selector(_NUMBER)))
    title_nodes = row.locator(_selector(_TITLE))
    title_node = _one(row.locator(_selector(_TITLE, "a")) if title_nodes.count() == 2 else title_nodes)
    title_key = _field_id(title_node, _TITLE)
    number_key = _field_id(match, _NUMBER)
    if "$span$" in number_key:
        index = number_key.rsplit("$", 1)[1]
        if (title_key != _TITLE + "$" + index
                or title_nodes.count() != 2
                or _read(title_nodes.first) != _read(title_node)):
            raise CatalogError("mismatch")
    elif title_nodes.count() > 1:
        raise CatalogError("partial")
    title = _read(title_node)
    if not title:
        raise CatalogError("partial")
    anchor = row.locator(_selector(_NUMBER, "a")).filter(has_text=pattern)
    if anchor.count():
        _click(_one(anchor), _NUMBER, visible_number)
    else:
        if re.search(r"^(?:enroll|apply|register|download|add to cart)\b|"
                     r"^(?:注册|申请|加入购物车|下载大纲)", title, re.I):
            raise CatalogError("schema")
        _click(_one(row.locator(_selector(_TITLE, "a"))), _TITLE, title)
    return _ready(page, _DETAIL), title


_VERSION = r"Course Version|Version|课程版本|版本号|版本"
_VALUE_CELL = ("xpath=ancestor-or-self::td[1]/following-sibling::td[1] | "
               "ancestor-or-self::th[1]/following-sibling::td[1] | "
               "ancestor-or-self::dt[1]/following-sibling::dd[1]")
_OUTLINE_NOTICE = {
    "unavailable": r"(?:(?:there is )?(?:currently )?no (?:course )?outline(?: is)?"
                   r"(?: (?:currently )?available)?|(?:course )?outline (?:is )?(?:not available|unavailable)|"
                   r"(?:当前|目前)?(?:暂时)?(?:无|暂无|没有)(?:可用的?)?(?:课程|教学)?大纲)",
    "restricted": r"(?:(?:you are )?not authori[sz]ed to (?:view|download) (?:the )?(?:course )?outline|"
                  r"(?:course )?outline (?:access )?(?:is )?restricted|"
                  r"(?:无权|没有权限)(?:查看|下载)(?:课程|教学)?大纲|(?:课程|教学)?大纲(?:访问)?受限)",
    "available": r"(?:(?:view|download) (?:course )?outline|(?:course )?outline (?:is )?available|"
                 r"(?:查看|下载)(?:课程|教学)?大纲|(?:课程|教学)?大纲可用)",
}


def _labels(root, names):
    return _visible(root, rf"^(?:{names})\s*(?:[:：].*)?$")


def _value(root, names, *, required=False):
    """Accept a visible labeled value or its adjacent value cell, never whole rows."""
    labels = _labels(root, names)
    if not labels.count():
        if required:
            raise CatalogError("partial")
        return ""
    label = _one(labels)
    inline = re.split("[:：]", _read(label), maxsplit=1)
    if len(inline) == 2 and inline[1].strip():
        return inline[1].strip()
    cell = _one(label.locator(_VALUE_CELL).filter(visible=True))
    if cell.locator("input:visible, textarea:visible, select:visible, form:visible").count():
        raise CatalogError("schema")
    value = _read(cell)
    if required and not value:
        raise CatalogError("partial")
    return value


def _course_field(root, field, labels, required=False):
    nodes = root.locator(_selector(field, "span"))
    if not nodes.count():
        return _value(root, labels, required=required)
    node = _one(nodes)
    _field_id(node, field)
    text = _read(node)
    if required and not text:
        raise CatalogError("partial")
    return text


def _outline(root):
    status = {key for key, pattern in _OUTLINE_NOTICE.items()
              if _visible(root, "^" + pattern + r"[。.!]?$").count()}
    outcome = root.locator(_selector(_OUTCOME))
    if outcome.count():
        if outcome.count() == 2:
            node = _one(root.locator(_selector(_OUTCOME, "a")))
            if (outcome.first.get_attribute("id", timeout=_TIMEOUT) != _OUTCOME + "$span"
                    or _read(outcome.first) != _read(node)):
                raise CatalogError("partial")
        else:
            node = _one(outcome)
        _field_id(node, _OUTCOME)
        text = _read(node).casefold()
        if text in _OUTLINES:
            status.add(text)
        # A counter alone establishes neither the version's term nor access.
        counter = re.fullmatch(r"(\d+)\s*(?:/|of)\s*(\d+)", text)
        if counter and counter.groups() != ("1", "1"):
            raise CatalogError("partial")
    if len(status) > 1:
        raise CatalogError("partial")
    return next(iter(status), "unknown")


def _details(root, code, title):
    heading = _one(root.locator(_selector(_DETAIL)))
    _field_id(heading, _DETAIL)
    header = " ".join(_read(heading).split())
    match = re.fullmatch(r"([A-Za-z]{2,10}\s*[0-9]{3,6}[A-Za-z]{0,3})"
                         r"(?:\s*[-–—:：]\s*|\s+)(.+)", header)
    if (not match or "".join(_parts(match[1])) != code
            or match[2].casefold() != " ".join(title.split()).casefold()):
        raise CatalogError("mismatch")

    labels = _labels(root, _VERSION)
    count = labels.count()
    _check_pager(root, count or 1)
    if count > 100:
        raise CatalogError("limit")
    # Only associate multiple versions if each visible row independently carries
    # its own fields. Never follow version, outline, attachment or pager links.
    records = []
    seen = set()
    checked = now()
    for i in range(count or 1):
        scope = root if count <= 1 else _one(labels.nth(i).locator("xpath=ancestor::tr[1]"))
        version = _value(scope, _VERSION, required=bool(count))
        effective = _value(scope, r"Effective Date|Effective From|生效日期|有效日期")
        if (version, effective) in seen:
            raise CatalogError("partial")
        seen.add((version, effective))
        records.append(_entry(dict(
            code=code, title=title, checked_at=checked, version=version,
            effective=effective.replace("/", "-"), outline=_outline(scope),
            units=_course_field(scope, "DERIVED_CRSECAT_UNITS_RANGE",
                                r"Units|Credits|学分", required=True),
            description=_course_field(scope, "SSR_CRSE_OFF_VW_DESCRLONG",
                                      r"Course Description|Description|课程描述|课程简介|描述", required=True),
            requirements=_course_field(scope, "DERIVED_CRSECAT_DESCR254A",
                                       r"Enrollment Requirements?|Enrolment Requirements?|"
                                       r"选课要求|选课条件|注册要求|修读要求"))))
    return records


def read_catalog(page, code: str) -> list[dict]:
    """Read exactly one course on an already authorized sync Playwright page."""
    try:
        subject, number = _parts(code)
        root, title = _select_course(page, subject, number)
        records = _details(root, subject + number, title)
        _root(page)
        return records
    except CatalogError:
        raise
    except Exception as exc:
        # Playwright diagnostics can include page text and private browser details.
        timed_out = isinstance(exc, TimeoutError) or type(exc).__name__ == "TimeoutError"
        raise CatalogError("timeout" if timed_out else "schema") from None
