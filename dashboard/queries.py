"""Read-only snapshot and catalog queries shared by HTTP, CLI and stdio MCP.

Only the host chooses db_path. Call execute(path, name, arguments) with JSON
values. Bad arguments raise ArgumentError, other public failures ValueError.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from itertools import groupby
from pathlib import Path

from .provenance import source_time


class ArgumentError(ValueError):
    """Caller supplied an unknown operation or arguments outside its schema."""


_ID = {"type": "integer", "minimum": 1, "maximum": 2**63 - 1}
_TERM = {"type": "string", "minLength": 1, "maxLength": 32, "pattern": r"\S"}
_NUMBER = {"type": "string", "pattern": "^[0-9]{1,7}$", "maxLength": 7}
_TEXT = {"type": "string", "maxLength": 128}
_PLAN = {"type": "array", "maxItems": 32, "uniqueItems": True, "items": _NUMBER}
_PAGE = {
    "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
    "offset": {"type": "integer", "minimum": 0, "maximum": 1_000_000, "default": 0},
}
_SELECT = {"term": _TERM, "snapshot_id": _ID}
_DIFF_GROUPS = ["after_only", "before_only", "reassigned", "weekly", "repeats", "timing", "details"]
_SEARCH = {
    "q": _TEXT, "number": _NUMBER, "code": _TEXT, "title": _TEXT, "teacher": _TEXT,
    "subject": {"type": "string", "pattern": "^[A-Za-z]{2,10}$", "maxLength": 10},
    "time": _TEXT, "day": {"type": "integer", "minimum": 1, "maximum": 7},
    "start": {"type": "integer", "minimum": 0, "maximum": 1439},
    "end": {"type": "integer", "minimum": 1, "maximum": 1440},
}


def _schema(properties, *required, select=False):
    schema = {"type": "object", "additionalProperties": False,
              "properties": properties, "required": list(required)}
    if select:
        schema["properties"] = {**_SELECT, **properties}
        schema["oneOf"] = [{"required": [key]} for key in _SELECT]
    return schema


SCHEMAS = {
    "list_terms": _schema({"term": _TERM, **_PAGE}),
    "search_classes": _schema({**_SEARCH, **_PAGE}, select=True),
    "get_section": _schema({"number": _NUMBER, **_PAGE}, "number", select=True),
    "compare_plans": _schema({"left": _PLAN, "right": _PLAN,
                              "early": {"type": "integer", "minimum": 0, "maximum": 1439},
                              "gap": {"type": "integer", "minimum": 0, "maximum": 1440},
                              "freeDays": {"type": "integer", "minimum": 0, "maximum": 7}},
                             "left", "right", select=True),
    "diff_snapshots": _schema({"before": _ID, "after": _ID, "q": _TEXT,
                               "group": {"type": "string", "maxLength": 16, "enum": _DIFF_GROUPS},
                               **_PAGE}, "before", "after"),
    "get_course_catalog": _schema({
        "code": {"type": "string", "maxLength": 64,
                 "pattern": "^ *[A-Za-z]{2,10} *[0-9]{3,6}[A-Za-z]{0,3} *$"},
        "scope": {"type": "string", "maxLength": 5, "enum": ["local", "demo"]},
        "revision_id": {"type": "string", "maxLength": 64, "pattern": "^[0-9a-f]{64}$"},
        "offset": _PAGE["offset"],
        "limit": {"type": "integer", "minimum": 1, "maximum": 3, "default": 2},
    }, "code", "scope"),
}


def _valid(value, spec):
    if spec["type"] == "integer":
        return type(value) is int and spec["minimum"] <= value <= spec["maximum"]
    if spec["type"] == "array":
        return (type(value) is list and len(value) <= spec["maxItems"]
                and all(_valid(item, spec["items"]) for item in value)
                and len(set(value)) == len(value))
    return (type(value) is str and len(value) <= spec["maxLength"]
            and ("enum" not in spec or value in spec["enum"])
            and not re.search(r"[\x00-\x1f\x7f\ud800-\udfff]", value)
            and ("pattern" not in spec or re.search(spec["pattern"], value)))


def _validate(name, args):
    if type(name) is not str or name not in SCHEMAS:
        raise ArgumentError("未知查询")
    schema = SCHEMAS[name]
    props = schema["properties"]
    if (type(args) is not dict or len(args) > len(props)
            or not args.keys() <= props.keys() or not args.keys() >= set(schema["required"])):
        raise ArgumentError("查询参数缺失或不受支持")
    if "oneOf" in schema and len(args.keys() & _SELECT.keys()) != 1:
        raise ArgumentError("请指定 term 或 snapshot_id 其中一项")
    for key, value in args.items():
        if not _valid(value, props[key]):
            raise ArgumentError(f"{key} 参数无效")
    if args.get("start", 0) >= args.get("end", 1440):
        raise ArgumentError("起始分钟须早于结束分钟")


def _page(items, key, args):
    """Count all matches, retaining only one deterministic page in memory."""
    offset, limit = args.get("offset", 0), args.get("limit", 20)
    page, total = [], 0
    for item in items:
        if offset <= total < offset + limit:
            page.append(item)
        total += 1
    return {key: page, "total": total, "limit": limit, "offset": offset}


def _active(db, tables, term):
    if "active_snapshot" in tables:
        row = db.execute(
            "SELECT s.id FROM active_snapshot a JOIN snapshot s "
            "ON a.snapshot_id=s.id AND a.term=s.term WHERE a.term=?", (term,)
        ).fetchone()
        if row:
            return row[0]
    row = db.execute("SELECT max(id) FROM snapshot WHERE term=?", (term,)).fetchone()
    return row[0]


def _coverage(db, sid, has_warnings):
    # Uploaded source labels, filter values and user-supplied names stay local.
    warning_field = "warnings" if has_warnings else "'[]'"
    meta = db.execute(f"SELECT format,scope,complete,identity,observed,subjects,{warning_field} AS notices "
                      "FROM snapshot_meta WHERE snapshot_id=?", (sid,)).fetchone()
    if not meta:
        return None

    def known(key, choices):
        return meta[key] if meta[key] in choices else None

    try:
        stamp = source_time(meta["observed"], json.loads(meta["notices"])) or None
    except (TypeError, ValueError, RecursionError):
        stamp = None
    count = None
    try:
        subjects = json.loads(meta["subjects"])
        if isinstance(subjects, list) and all(isinstance(s, str) and s.strip() for s in subjects):
            count = len(set(subjects))
    except (ValueError, TypeError, RecursionError):
        pass
    return dict(format=known("format", ("csv", "v3", "static")),
                scope=known("scope", ("file", "term", "course", "subject", "merged", "legacy")),
                complete=meta["complete"] == 1, observed=stamp, subject_count=count,
                origin=known("identity", ("demo", "file", "browser", "legacy")))


def _list_terms(db, tables, args):
    where = " WHERE term=?" if "term" in args else ""
    values = (args["term"],) if where else ()
    total = db.execute("SELECT count(*) FROM snapshot" + where, values).fetchone()[0]
    limit, offset = args.get("limit", 20), args.get("offset", 0)
    rows = db.execute(
        "SELECT id,term,created,total,courses FROM snapshot" + where
        + " ORDER BY id DESC LIMIT ? OFFSET ?", (*values, limit, offset)
    )
    snapshots, active = [], {}
    has_warnings = any(c[1] == "warnings" for c in db.execute("PRAGMA table_info(snapshot_meta)"))
    for row in rows:
        term = row["term"]
        if term not in active:
            active[term] = _active(db, tables, term)
        coverage = _coverage(db, row["id"], has_warnings) if "snapshot_meta" in tables else None
        snapshots.append({**row, "active": row["id"] == active[term], "coverage": coverage})
    return dict(snapshots=snapshots, total=total, limit=limit, offset=offset)


def _snapshot(db, sid):
    row = db.execute("SELECT id,term FROM snapshot WHERE id=?", (sid,)).fetchone()
    if row is None:
        raise ValueError("快照不存在")
    return row


# Keep the old string representation for the planner, explicitly projecting
# both levels of structured fields. Never pass through arbitrary JSON keys.
_FIELDS = "code title section type status enrolled capacity teachers rooms time dates units seen requirements".split()
_MEETING = ("day", "start", "end", "from", "to", "room")
_UNKNOWN = {"", "unknown", "tba", "tbd", "n/a", "未知", "待定"}


def _text(value):
    if not isinstance(value, str) or value.strip().casefold() in _UNKNOWN:
        return ""
    if len(value) > 4096 or re.search(r"[\x00\ud800-\udfff]", value):
        raise ValueError("教学班字段无效")
    return value.strip()


def _pairing(rule):
    if isinstance(rule, dict) and rule.get("status") == "known":
        low, high, numbers = (rule.get(k) for k in ("min_select", "max_select", "class_numbers"))
        if (type(low) is int and type(high) is int and 0 <= low <= high
                and isinstance(numbers, list) and len(numbers) <= 512
                and all(_valid(n, _NUMBER) for n in numbers)):
            return dict(status="known", min_select=low, max_select=high, class_numbers=numbers)
    return {"status": "unknown"}


def _decode(number, body):
    try:
        data = json.loads(body)
    except (TypeError, ValueError, RecursionError):
        raise ValueError("教学班数据无效") from None
    if not isinstance(data, dict) or not _valid(number, _NUMBER):
        raise ValueError("教学班数据无效")
    row = {key: _text(data.get(key)) for key in _FIELDS}
    row["number"] = number
    row["code"] = "".join(row["code"].upper().split())
    row["pairing"] = _pairing(data.get("pairing"))
    if data.get("unknown_time") is True:
        row["unknown_time"] = True
    if "meetings" in data:
        meetings = data["meetings"]
        if not isinstance(meetings, list) or len(meetings) > 128:
            raise ValueError("上课时段数据无效")
        row["meetings"] = []
        for item in meetings:
            if not isinstance(item, dict):
                item = {}
            slot = {k: _text(item.get(k)) for k in _MEETING[3:]}
            for k in _MEETING[:3]:
                v = item.get(k)
                slot[k] = v if _valid(v, _SEARCH[k]) else None
            if slot["start"] is not None and slot["end"] is not None and slot["end"] <= slot["start"]:
                slot["start"] = slot["end"] = None
            row["meetings"].append(slot)
    return row


def _public(row):
    # Preserve actual zeros. A missing value never implies free seats or time.
    result = {key: value or None for key, value in row.items() if key != "meetings"}
    result["meetings"] = [{k: None if v == "" else v for k, v in m.items()}
                          for m in row["meetings"]] if "meetings" in row else None
    return result


def _one(db, sid, number):
    record = db.execute("SELECT body FROM section WHERE snapshot_id=? AND number=?",
                        (sid, number)).fetchone()
    return _decode(number, record[0]) if record else None


_DAYS = "一二三四五六日"
_DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_OLD_TIME = re.compile(
    r"(?:星期|周)?([一二三四五六日天])\s*([01]?[0-9]|2[0-3]):([0-5][0-9])"
    r"\s*[-–—]\s*([01]?[0-9]|2[0-3]):([0-5][0-9])"
)


def _slots(row):
    if "meetings" in row:
        for m in row["meetings"]:
            yield m["day"], m["start"], m["end"]
    else:
        for day, h1, m1, h2, m2 in _OLD_TIME.findall(row["time"]):
            start, end = int(h1) * 60 + int(m1), int(h2) * 60 + int(m2)
            if start < end:
                yield 7 if day == "天" else _DAYS.index(day) + 1, start, end


def _time_match(row, args, text):
    # A weekday and clock bounds must all match the same meeting. Bounds
    # describe a half-open window and a touching endpoint does not overlap.
    if not args.keys() & {"day", "start", "end"} and text in row["time"].casefold():
        return True
    for day, start, end in _slots(row):
        if "day" in args and day != args["day"]:
            continue
        if "start" in args or "end" in args:
            if (start is None or end is None or start >= args.get("end", 1440)
                    or end <= args.get("start", 0)):
                continue
        if not text:
            return True
        clock = ""
        if start is not None and end is not None:
            clock = f"{start // 60:02}:{start % 60:02}-{end // 60:02}:{end % 60:02}"
        if day:
            zh, en = _DAYS[day - 1], _DAY_NAMES[day - 1].lower()
            if any(text in f"{prefix} {clock}" for prefix in (zh, "周" + zh, "星期" + zh, en, en[:3])):
                return True
        elif text in clock:
            return True
    return False


def _matches(row, args, q, anchor):
    code = row["code"]
    if anchor and (code != anchor["code"] or (not code and row["number"] != anchor["number"])):
        return False
    if "subject" in args:
        subject = re.match("[A-Z]+", code)
        if not subject or subject[0] != args["subject"].upper():
            return False
    if "code" in args and code != "".join(args["code"].upper().split()):
        return False
    for key, field in (("title", "title"), ("teacher", "teachers")):
        if key in args and args[key].strip().casefold() not in row[field].casefold():
            return False
    if not _time_match(row, args, args.get("time", "").strip().casefold()):
        return False
    if not q:
        return True
    text = " ".join(row[k] for k in ("code", "title", "number", "section", "teachers", "rooms", "time")).casefold()
    return all(word in text or _time_match(row, {}, word) for word in q.split())


def _search(db, sid, args, detail):
    q = args.get("q", "").strip().casefold()
    number = args.get("number")
    if not number and _valid(q, _NUMBER):
        number = q
    anchor = _one(db, sid, number) if number else None
    if detail and anchor is None:
        raise ValueError("班号不存在")
    if anchor and q == number:
        q = ""

    # Match the GUI: prefer the exact code if present before applying any filters.
    # Fallback to a token search only when that code does not exist in this term.
    compact = "".join(q.upper().split())
    exact = re.fullmatch(r"[A-Z]+[0-9]+[A-Z]*", compact)
    found = False

    def matches(prefer_exact):
        nonlocal found
        if "number" in args and not anchor:
            return
        for number_key, body in db.execute(
            "SELECT number,body FROM section WHERE snapshot_id=? ORDER BY number", (sid,)
        ):
            row = _decode(number_key, body)
            if prefer_exact:
                if row["code"] != compact:
                    continue
                found = True
            if _matches(row, args, "" if prefer_exact else q, anchor):
                yield _public(row)

    result = _page(matches(exact), "rows", args)
    if exact and not found:
        result = _page(matches(False), "rows", args)
    if detail:
        result["section"] = _public(anchor)
    return result


def _compare_plans(db, sid, args):
    from .planning import analyse

    selected = {}
    for number in dict.fromkeys(args["left"] + args["right"]):
        row = _one(db, sid, number)
        if row is None:
            raise ValueError("方案中有班号不在该快照内")
        selected[number] = row
    keys = ("credits", "unknownCredits", "unknown", "unknownDates", "warnings",
            "status", "score", "freeDays", "early", "commutes")
    result = {}
    for side in ("left", "right"):
        prefs = {k: args[k] for k in ("gap", "early", "freeDays") if k in args}
        analysis = analyse([selected[n] for n in args[side]], prefs)
        result[side] = {key: analysis[key] for key in keys if key in analysis}
        result[side]["conflicts"] = [
            {key: item[key] for key in ("a", "b", "reason")} for item in analysis["conflicts"]
        ]
    return result


def _scope(db, sid):
    meta = db.execute(
        "SELECT scope,identity,source,filters,subjects,complete FROM snapshot_meta "
        "WHERE snapshot_id=?", (sid,)
    ).fetchone()
    if not meta or meta["complete"] != 1:
        return None
    origin = tuple(meta[k] for k in ("scope", "identity", "source"))
    if not all(isinstance(s, str) and s.strip().casefold() not in _UNKNOWN for s in origin):
        return None
    try:
        subjects = json.loads(meta["subjects"])
        filters = json.loads(meta["filters"])
        if (not isinstance(subjects, list) or not all(type(s) is str and s.strip() for s in subjects)
                or not isinstance(filters, (dict, list))):
            return None
        # Subject order and JSON object key order carry no scope information.
        return origin, frozenset(subjects), json.dumps(filters, sort_keys=True, allow_nan=False)
    except (ValueError, TypeError, RecursionError):
        return None


def _week_pattern(row):
    """Weekday and clocks only. Repeated slots may have different dates or rooms."""
    slots = list(_slots(row))
    known = Counter(slot for slot in slots if None not in slot)
    incomplete = bool(row.get("unknown_time")) or sum(known.values()) != len(slots)
    if "meetings" not in row and row["time"]:
        parts = row["time"].split("|")
        incomplete |= len(parts) != len(slots) or any(not _OLD_TIME.fullmatch(p.strip()) for p in parts)
    return known, incomplete


def _diff_group(old, new):
    left, partial_left = _week_pattern(old)
    right, partial_right = _week_pattern(new)
    if left == right and partial_left == partial_right:
        return "details"
    if partial_left or partial_right or not left or not right:
        return "timing"
    return "repeats" if left.keys() == right.keys() else "weekly"


def _diff(db, tables, args):
    before, after = args["before"], args["after"]
    left, right = _snapshot(db, before), _snapshot(db, after)
    comparable = False
    if "snapshot_meta" in tables and left["term"] == right["term"]:
        scope = _scope(db, before)
        comparable = scope is not None and scope == _scope(db, after)

    groups = dict.fromkeys(_DIFF_GROUPS, 0)
    focus = args.get("group")
    needle = "".join(args.get("q", "").upper().split())

    def changes():
        records = db.execute(
            "SELECT number,0 AS side,body FROM section WHERE snapshot_id=? "
            "UNION ALL SELECT number,1 AS side,body FROM section WHERE snapshot_id=? "
            "ORDER BY number,side", (before, after)
        )
        for number, group in groupby(records, key=lambda r: r[0]):
            rows = {side: _decode(number, body) for _, side, body in group}
            if len(rows) == 1 or left["term"] != right["term"]:
                # Section numbers can be reused in another term.
                kinds = ("removed", "added") if comparable else ("only_before", "only_after")
                for side, row in rows.items():
                    yield {"number": number, "kind": kinds[side], "group": ("before_only", "after_only")[side],
                           "code": row["code"], "title": row["title"] or None}
                continue
            a, b = _public(rows[0]), _public(rows[1])
            if a["code"] != b["code"]:
                yield {"number": number, "kind": "reassigned", "group": "reassigned",
                       "code": b["code"], "fields": ["code"],
                       "before": {"code": a["code"]}, "after": {"code": b["code"]}}
                continue
            fields = sorted(k for k in a.keys() | b.keys() if k != "seen" and a.get(k) != b.get(k))
            if fields:
                yield {"number": number, "kind": "changed", "code": b["code"], "fields": fields,
                       "group": _diff_group(rows[0], rows[1]),
                       "before": {k: a.get(k) for k in fields}, "after": {k: b.get(k) for k in fields}}

    def matches():
        for change in changes():
            if needle and change["number"] != needle:
                codes = [change["code"]]
                if change["kind"] == "reassigned":
                    codes.append(change["before"]["code"])
                if needle.isalpha():
                    codes = [re.split(r"[0-9]", code, maxsplit=1)[0] for code in codes]
                if needle not in codes:
                    continue
            group = change["group"]
            groups[group] += 1
            if not focus or focus == group:
                yield change

    page = _page(matches(), "changes", args)
    return {"before": before, "after": after, "comparable": comparable, "groups": groups, **page}


def _query(db, name, args):
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("BEGIN")
    if name == "get_course_catalog":
        from .catalog import lookup
        return lookup(db, args)
    tables = {r[0] for r in db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name IN ('snapshot','section','active_snapshot','snapshot_meta')"
    )}
    if not {"snapshot", "section"} <= tables:
        raise ValueError("快照数据库不可用")
    if name == "list_terms":
        return _list_terms(db, tables, args)
    if name == "diff_snapshots":
        return _diff(db, tables, args)
    sid = args["snapshot_id"] if "snapshot_id" in args else _active(db, tables, args["term"])
    snapshot = _snapshot(db, sid)
    if name == "compare_plans":
        data = _compare_plans(db, sid, args)
    else:
        data = _search(db, sid, args, name == "get_section")
    return {"snapshot_id": sid, "term": snapshot["term"], **data}


def on_connection(db, name, args):
    """Run the same read contract on a short-lived, host-selected connection."""
    _validate(name, args)
    factory = db.row_factory
    flag = db.execute("PRAGMA query_only").fetchone()[0]
    try:
        result = _query(db, name, args)
    finally:
        db.rollback()
        db.row_factory = factory
        if not flag:
            db.execute("PRAGMA query_only=OFF")
    return _bounded(result)


def _bounded(result):
    if len(json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")) > 1024 * 1024:
        raise ValueError("查询结果过大，请减小分页或方案规模")
    return result


def execute(db_path, name, args: dict) -> dict:
    """Read one consistent snapshot of the database without initializing it."""
    _validate(name, args)
    try:
        uri = Path(db_path).absolute().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
            result = _query(db, name, args)
    except (OSError, sqlite3.Error):
        raise ValueError("无法读取本地快照数据库") from None
    return _bounded(result)
