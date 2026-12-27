"""Data contracts for immutable snapshots, guarded promotion and additive updates."""
import csv
import hashlib
import io
import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone

from .importers import _BAD, _load, convert_document
from .provenance import source_time


FIELDS = "code title number section type status enrolled capacity teachers rooms time dates units seen requirements".split()
LIMIT = 12 * 1024 * 1024


def parse_csv(raw):
    if len(raw) > LIMIT:
        raise ValueError("文件过大")
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    header = reader.fieldnames or []
    if set(header) != set(FIELDS) or len(header) != len(FIELDS):
        raise ValueError("请使用教学班索引 CSV 模板")
    rows = {}
    for line, item in enumerate(reader, 2):
        if None in item or None in item.values() or line > 20001:
            raise ValueError(f"第 {line} 行列数或数据量异常")
        r = {k: v.strip() for k, v in item.items()}
        r["code"] = r["code"].upper().replace(" ", "")
        r["status"] = r["status"].lower() or "unknown"
        if (not re.fullmatch("[A-Z]{2,10}[0-9]{3,6}[A-Z]{0,3}", r["code"])
                or not re.fullmatch("[0-9]{1,7}", r["number"])
                or not all(r[k] for k in ("title", "section", "type"))
                or any(len(v) > 4096 or _BAD.search(v) for v in r.values())
                or any(r[k] and not re.fullmatch("[0-9]{1,6}", r[k]) for k in ("capacity", "enrolled"))
                or (r["units"] and not re.fullmatch(r"[0-9]{1,2}(?:\.[0-9]+)?", r["units"]))
                or r["number"] in rows):
            raise ValueError(f"第 {line} 行字段无效或班号重复")
        rows[r["number"]] = r
    if not rows:
        raise ValueError("空快照")
    return rows


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def pack(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _stamp(value):
    try:
        date = datetime.fromisoformat(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if date.tzinfo is None:
        date = date.replace(tzinfo=timezone(timedelta(hours=8)))
    return date


def _subjects(rows):
    return sorted({re.match("[A-Z]+", row["code"])[0] for row in rows})


def _courses(rows):
    result = {}
    for row in rows:
        code = row["code"]
        result.setdefault(code, dict(display_code=code, title=row.get("title", ""),
                                     units=row.get("units", "")))
    return result


def _check_coverage(doc, rows):
    if (doc.get("complete", True) is not True or doc.get("partial", False) is not False
            or doc.get("has_more", False) is not False or doc.get("truncated", False) is not False
            or doc.get("error") or doc.get("errors") or doc.get("failed_subjects")
            or doc.get("status") not in (None, "ok", "success", "complete")
            or doc.get("success", True) is not True):
        raise ValueError("数据源显示读取不完整或失败，未更改快照")
    declared = {s.strip().upper() for s in doc.get("subjects", [])}
    codes = set()
    totals, counts = Counter(), Counter()
    for row in rows:
        code = row["code"]
        subject = re.match("[A-Z]+", code)[0]
        totals[subject] += 1
        if code not in codes:
            counts[subject] += 1
            codes.add(code)
    if declared and not declared.issuperset(totals):
        raise ValueError("实际开课与声明的学科范围不符")
    summary = doc.get("per_subject", {})
    if not isinstance(summary, dict):
        raise ValueError("学科汇总格式错误")
    if summary:
        actual = {s.strip().upper() for s in summary}
        if not actual.issuperset(totals) or (declared and actual != declared) or len(actual) != len(summary):
            raise ValueError("学科汇总缺失或重复")
    for name, rec in summary.items():
        name = name.strip().upper()
        if (not isinstance(rec, dict) or rec.get("error") or rec.get("complete", True) is not True
                or rec.get("partial") or rec.get("failed") or rec.get("truncated")):
            raise ValueError("部分学科读取失败，已停止导入")
        for key, expected in (("courses", counts[name]), ("sections", totals[name])):
            if key in rec and (type(rec[key]) is not int or rec[key] != expected):
                raise ValueError("学科汇总与实际课程或班次不符")


def _csv_snapshot(raw, term):
    if (not isinstance(term, str) or not re.fullmatch(r"[A-Za-z0-9一-龥 _-]{1,32}", term)
            or not term.strip()):
        raise ValueError("请填写 CSV 学期标识，最多 32 位")
    try:
        rows = list(parse_csv(raw).values())
    except (UnicodeError, csv.Error):
        raise ValueError("请使用 UTF-8 编码的教学班索引 CSV") from None
    term = term.strip()
    latest = max((r["seen"] for r in rows if _stamp(r["seen"])), default="", key=_stamp)
    demo = term == "演示" or any(r["code"].startswith("DEMO") for r in rows)
    return dict(term=term, label=term, source="本地 CSV", format="csv", rows=rows, synthetic=demo,
                observed=latest, subjects=_subjects(rows), courses=_courses(rows),
                warnings=["CSV 不含完整的讲辅配对证据，配对关系需另行核对。"])


def prepare(raw, term=None, *, kind="auto", live_code=None, career=""):
    """Validate before acquiring a write lock. Only a trusted caller may label a live read."""
    if not isinstance(raw, bytes) or not raw.strip() or len(raw) > LIMIT:
        raise ValueError("需要非空且不超过 12 MiB 的文件")
    if kind not in ("auto", "csv", "json"):
        raise ValueError("不支持的文件类型")
    if kind == "auto":
        kind = "json" if raw.removeprefix(b"\xef\xbb\xbf").lstrip()[:1] in (b"{", b"[") else "csv"
    if kind == "csv":
        snap = _csv_snapshot(raw, term)
        doc = {}
    else:
        doc = _load(raw)
        snap = convert_document(doc, term)
        _check_coverage(doc, snap["rows"])
    term = snap["term"]
    scope = doc.get("scope", "file")
    if scope not in ("file", "term", "course", "subject", "partial"):
        raise ValueError("不识别数据覆盖范围，请核对来源")
    if scope == "partial":
        raise ValueError("不能导入未完成的查询")
    synthetic = snap["synthetic"]
    if synthetic and (kind == "json" or term.isdigit()):
        snap.update(term="演示 " + term, label="演示 · " + snap["label"])
    elif not synthetic and term.startswith("演示 "):
        raise ValueError("演示学期保留给合成数据")
    if live_code is not None:
        if (snap["format"] != "v3" or synthetic or set(snap["courses"]) != {live_code}
                or not doc.get("collected_at") or not re.fullmatch("[A-Z0-9]{0,10}", career)):
            raise ValueError("实时查询与预期课程或层次不一致")
        scope = "course"
    filters = {"course": live_code, "career": career, "open_only": False} if live_code else {}
    if not live_code and doc.get("filters"):
        # Retain the comparison boundary without copying unknown/private filter fields.
        filters = {"scope_digest": hashlib.sha256(pack(doc["filters"]).encode()).hexdigest()}
        scope = "subject"
    snap.update(digest=hashlib.sha256(raw).hexdigest(), scope=scope, complete=scope in ("file", "term"),
                identity="demo" if synthetic else "browser" if live_code else "file",
                parser="2", filters=filters, parent_id=None)
    return snap


def _index(rows):
    # Only compare observation times with known provenance, never the import clock.
    return {row["number"]: row for row in rows}


def _older(incoming, previous):
    old = _stamp(previous.get("seen"))
    new = _stamp(incoming.get("seen"))
    return old is not None and (new is None or new < old)


def _differs(a, b):
    return any(a.get(key) != b.get(key) for key in (a.keys() | b.keys()) - {"seen"})


def preview(db, snap):
    term = snap["term"]
    active = db.execute("SELECT snapshot_id FROM active_snapshot WHERE term=?", (term,)).fetchone()
    base = active[0] if active else 0
    existing = db.execute("SELECT id FROM snapshot WHERE term=? AND digest=?",
                          (term, snap["digest"])).fetchone()
    previous = _index(read_rows(db, base)) if base else {}
    current = _index(snap["rows"])
    shared = previous.keys() & current.keys()
    missing = len(previous.keys() - current.keys())
    changed = sum(_differs(current[n], previous[n]) for n in shared)
    stale = any(_older(current[n], previous[n]) for n in shared)
    reassigned = any(current[n]["code"] != previous[n]["code"] for n in shared)
    if base:
        identity = db.execute("SELECT identity FROM snapshot_meta WHERE snapshot_id=?", (base,)).fetchone()[0]
        if identity != "legacy" and (identity == "demo") != snap["synthetic"]:
            raise ValueError("演示数据与真实学期必须分开")
    warnings = list(snap["warnings"])
    if stale:
        warnings.append("存在更早或无时间佐证的记录，仅能另存版本。")
    if missing:
        warnings.append("部分原班号本次未见，不会自动替换当前版本。")
    if reassigned:
        warnings.append("发现班号对应不同课程，禁止直接合并或自动切换。")
    return dict(term=term, label=snap["label"], source=snap["source"], format=snap["format"],
                observed=snap["observed"], scope=snap["scope"], synthetic=snap["synthetic"],
                courses=len(snap["courses"]), total=len(current), subjects=len(snap["subjects"]),
                warnings=warnings, baseline=base, duplicate=existing[0] if existing else None,
                added=len(current.keys() - previous.keys()), changed=changed, missing=missing,
                stale=stale, reassigned=reassigned, complete=snap["complete"],
                can_merge=bool(base and not (stale or reassigned)),
                auto_activate=bool(snap["complete"] and not (stale or missing or reassigned or existing)))


def read_rows(db, sid):
    return [json.loads(r[0]) for r in db.execute(
        "SELECT body FROM section WHERE snapshot_id=? ORDER BY rowid", (sid,))]


def _merge(db, snap, base):
    # Keep records absent from this particular observation. Never fabricate withdrawals.
    previous = _index(read_rows(db, base))
    incoming = _index(snap["rows"])
    if all(previous.get(number) == row for number, row in incoming.items()):
        return None
    previous.update(incoming)
    if len(previous) > 20000:
        raise ValueError("合并后的班次超出单学期容量")
    courses = {c: json.loads(b) for c, b in db.execute(
        "SELECT code,body FROM offering WHERE snapshot_id=?", (base,))}
    for code, info in snap["courses"].items():
        old = courses.get(code, {})
        courses[code] = dict(old, **{k: v for k, v in info.items() if v not in ("", None, []) or k not in old})
    rows = list(previous.values())
    for row in rows:
        rule = row.get("pairing") or {}
        for number in rule.get("class_numbers", []):
            target = previous.get(number)
            if (not target or target["code"] != row["code"] or target["type"].upper()
                    not in ("TUT", "TUTORIAL", "辅导", "辅导课", "辅导班")):
                raise ValueError("合并后讲辅关系失效，请另存并核对")
    digest = hashlib.sha256(f'merge:{base}:{snap["digest"]}'.encode()).hexdigest()
    return {**snap, "digest": digest, "parent_id": base, "scope": "merged", "complete": False,
            "subjects": _subjects(rows), "courses": courses, "rows": rows,
            "warnings": [*snap["warnings"], "增量只更新所见班次，其余沿用此前版本，请核对各班采集时间。"]}


def _insert_details(db, sid, snap):
    db.execute("""INSERT INTO snapshot_meta(
                snapshot_id,format,source,label,observed,scope,complete,parser,identity,
                subjects,filters,parent_id,warnings)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               (sid, snap["format"], snap["source"], snap["label"], snap["observed"], snap["scope"],
                int(snap["complete"]), snap["parser"], snap["identity"], pack(snap["subjects"]),
                pack(snap["filters"]), snap["parent_id"], pack(snap["warnings"])))
    db.executemany("INSERT OR IGNORE INTO course(code) VALUES(?)", ((c,) for c in snap["courses"]))
    db.executemany("INSERT INTO offering(snapshot_id,code,body) VALUES(?,?,?)",
                   ((sid, c, pack(i)) for c, i in snap["courses"].items()))
    db.executemany("INSERT INTO meeting VALUES(?,?,?,?)",
                   ((sid, row["number"], pos, pack(item)) for row in snap["rows"]
                    for pos, item in enumerate(row.get("meetings", []))))
    db.executemany("INSERT INTO pairing VALUES(?,?,?)",
                   ((sid, row["number"], pack(row["pairing"])) for row in snap["rows"]
                    if row.get("pairing") is not None))


def _switch(db, term, dest, old, reason):
    db.execute("""INSERT INTO active_snapshot VALUES(?,?) ON CONFLICT(term)
               DO UPDATE SET snapshot_id=excluded.snapshot_id""", (term, dest))
    db.execute("INSERT INTO activation(term,previous_id,snapshot_id,reason,created) VALUES(?,?,?,?,?)",
               (term, old or None, dest, reason, now()))


def migrate(db):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == 2:
        return
    if version not in (0, 1):
        raise ValueError("不支持该数据库版本，请保留原文件")
    if not version and db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
        raise ValueError("无法识别旧数据库，请检查备份")
    # One transaction also covers the v1 backfill. A crash leaves the old schema intact.
    db.executescript("""
        BEGIN IMMEDIATE;
        CREATE TABLE IF NOT EXISTS snapshot(
            id INTEGER PRIMARY KEY, term TEXT NOT NULL, digest TEXT NOT NULL,
            created TEXT NOT NULL, total INTEGER NOT NULL, courses INTEGER NOT NULL,
            UNIQUE(term,digest));
        CREATE TABLE IF NOT EXISTS section(
            snapshot_id INTEGER REFERENCES snapshot, number TEXT, body TEXT,
            PRIMARY KEY(snapshot_id, number));
        CREATE TABLE IF NOT EXISTS plan(
            term TEXT, name TEXT, revision INTEGER, body TEXT, PRIMARY KEY(term,name));
        CREATE TABLE IF NOT EXISTS snapshot_meta(
            snapshot_id INTEGER PRIMARY KEY REFERENCES snapshot, format TEXT, source TEXT,
            label TEXT, observed TEXT, scope TEXT, complete INTEGER, parser TEXT, identity TEXT,
            subjects TEXT, filters TEXT, parent_id INTEGER REFERENCES snapshot, warnings TEXT);
        CREATE TABLE IF NOT EXISTS active_snapshot(
            term TEXT PRIMARY KEY, snapshot_id INTEGER NOT NULL REFERENCES snapshot);
        CREATE TABLE IF NOT EXISTS activation(
            id INTEGER PRIMARY KEY, term TEXT, previous_id INTEGER REFERENCES snapshot,
            snapshot_id INTEGER REFERENCES snapshot, reason TEXT, created TEXT);
        CREATE TABLE IF NOT EXISTS course(code TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS offering(
            snapshot_id INTEGER REFERENCES snapshot, code TEXT REFERENCES course, body TEXT,
            PRIMARY KEY(snapshot_id,code));
        CREATE TABLE IF NOT EXISTS meeting(
            snapshot_id INTEGER, number TEXT, position INTEGER, body TEXT,
            PRIMARY KEY(snapshot_id,number,position),
            FOREIGN KEY(snapshot_id,number) REFERENCES section(snapshot_id,number));
        CREATE TABLE IF NOT EXISTS pairing(
            snapshot_id INTEGER, number TEXT, body TEXT, PRIMARY KEY(snapshot_id,number),
            FOREIGN KEY(snapshot_id,number) REFERENCES section(snapshot_id,number));
    """)
    if db.execute("PRAGMA user_version").fetchone()[0] == 2:
        return
    latest = {}
    for sid, term, total, count in db.execute("SELECT id,term,total,courses FROM snapshot ORDER BY id"):
        rows = read_rows(db, sid)
        courses = _courses(rows)
        if not rows or len(rows) != total or len(courses) != count:
            raise ValueError("迁移前快照计数异常，已撤回升级")
        latest[term] = sid
        _insert_details(db, sid, dict(
            format="csv", source="历史 CSV", label=term, scope="legacy", complete=False, parser="1",
            identity="demo" if term == "演示" else "legacy", subjects=_subjects(rows), filters={},
            parent_id=None, warnings=["旧版导入未记录筛选范围。"], rows=rows, courses=courses,
            observed=max((r["seen"] for r in rows if _stamp(r.get("seen"))), default="", key=_stamp)))
    for term, sid in sorted(latest.items(), key=lambda pair: pair[1]):
        _switch(db, term, sid, 0, "migration")
    db.execute("PRAGMA user_version=2")


def install(db, snap, mode, expected):
    if mode not in ("version", "merge", "archive", "first_read"):
        raise ValueError("请选择新增版本、仅存档或增量合并")
    db.execute("BEGIN IMMEDIATE")
    view = preview(db, snap)
    base = view["baseline"]
    if expected is not None and (type(expected) is not int or base != expected):
        raise RuntimeError("当前版本已变化，请重新预览")
    if mode == "merge":
        if not view["can_merge"]:
            raise ValueError("没有可合并的基线，或所选记录过旧、班号已被复用")
        merged = _merge(db, snap, base)
        if merged is None:
            return dict(id=base, term=snap["term"], active=True, duplicate=True)
        snap = merged
    elif mode == "first_read":
        if base or snap["identity"] != "browser" or snap["scope"] != "course":
            raise ValueError("仅可为尚无版本的学期保存首次单课查询")
        snap = dict(snap, warnings=[*snap["warnings"], "此学期仅收录已查询课程，覆盖不完整。"])
    elif not snap["complete"]:
        raise ValueError("局部查询只可用于增量合并，不能替换完整快照")
    term = snap["term"]
    existing = db.execute("SELECT id FROM snapshot WHERE term=? AND digest=?",
                          (term, snap["digest"])).fetchone()
    if existing:
        return dict(id=existing[0], term=term, active=existing[0] == base, duplicate=True)
    if mode == "archive" and not base:
        raise ValueError("新学期请先导入一个可用版本")
    sid = db.execute("INSERT INTO snapshot VALUES(NULL,?,?,?,?,?)", (
        term, snap["digest"], now(), len(snap["rows"]), len(snap["courses"]))).lastrowid
    db.executemany("INSERT INTO section VALUES(?,?,?)",
                   ((sid, row["number"], pack(row)) for row in snap["rows"]))
    _insert_details(db, sid, snap)
    verified_rows(db, sid, len(snap["rows"]), len(snap["courses"]))
    active = mode in ("merge", "first_read") or (mode == "version" and view["auto_activate"])
    if active:
        _switch(db, term, sid, base, mode)
    return dict(id=sid, term=term, active=active, duplicate=False)


def verified_rows(db, sid, total, courses, *, detailed=True):
    """Check stored row identities and the separate copies used for scheduling."""
    error = "快照校验未通过，已保留当前版本"
    rows = []
    codes = set()
    meetings, pairings = {}, {}
    try:
        for number, raw in db.execute("SELECT number,body FROM section WHERE snapshot_id=?", (sid,)):
            row = json.loads(raw)
            if (not isinstance(row, dict) or row.get("number") != number
                    or not re.fullmatch("[0-9]{1,7}", number)
                    or not re.fullmatch("[A-Z]{2,10}[0-9]{3,6}[A-Z]{0,3}", row["code"])):
                raise ValueError(error)
            slots = row.get("meetings", [])
            if not isinstance(slots, list) or any(not isinstance(m, dict) for m in slots):
                raise ValueError(error)
            for i, slot in enumerate(slots):
                meetings[number, i] = pack(slot)
            if row.get("pairing") is not None:
                pairings[number] = pack(row["pairing"])
            rows.append(row)
            codes.add(row["code"])
        if not rows or len(rows) != total or len(codes) != courses:
            raise ValueError(error)
        if not detailed:
            return rows

        meta = db.execute("""SELECT subjects,filters,warnings,scope,parent_id FROM snapshot_meta
                             WHERE snapshot_id=?""", (sid,)).fetchone()
        if (not meta or not isinstance(json.loads(meta[0]), list)
                or not isinstance(json.loads(meta[1]), dict) or not isinstance(json.loads(meta[2]), list)
                or (meta[3] == "merged") != (meta[4] is not None)):
            raise ValueError(error)
        if meta[4] is not None and (meta[4] >= sid or not db.execute(
                "SELECT 1 FROM snapshot a JOIN snapshot b ON a.term=b.term WHERE a.id=? AND b.id=?",
                (sid, meta[4])).fetchone()):
            raise ValueError(error)
        offered = set()
        for code, raw in db.execute("SELECT code,body FROM offering WHERE snapshot_id=?", (sid,)):
            info = json.loads(raw)
            if (not isinstance(info, dict) or not isinstance(info.get("display_code"), str)
                    or "".join(info["display_code"].upper().split()) != code):
                raise ValueError(error)
            offered.add(code)
        if codes != offered or pairings != dict(db.execute(
                "SELECT number,body FROM pairing WHERE snapshot_id=?", (sid,))):
            raise ValueError(error)
        for number, pos, raw in db.execute(
                "SELECT number,position,body FROM meeting WHERE snapshot_id=?", (sid,)):
            if meetings.pop((number, pos)) != raw:
                raise ValueError(error)
        if meetings:
            raise ValueError(error)
    except (KeyError, ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError(error) from None
    return rows


def activate(db, sid, expected):
    db.execute("BEGIN IMMEDIATE")
    row = db.execute("""SELECT s.term,s.total,s.courses,a.snapshot_id
                      FROM snapshot s JOIN active_snapshot a ON a.term=s.term
                      JOIN snapshot_meta m ON m.snapshot_id=s.id WHERE s.id=?""", (sid,)).fetchone()
    if row is None:
        raise ValueError("快照不存在")
    term, count, courses, old = row
    if type(expected) is not int or expected != old:
        raise RuntimeError("当前版本已变化，请刷新后重试")
    verified_rows(db, sid, count, courses)
    if sid != old:
        _switch(db, term, sid, old, "restore")
    return dict(id=sid, term=term, previous=old)


def listing(db):
    cursor = db.execute("""
        SELECT s.*,m.format,m.label,m.observed,m.source,m.scope,m.complete,m.parser,m.identity,
               m.parent_id,m.filters,m.subjects,m.warnings,a.snapshot_id=s.id AS active,
               (SELECT max(id) FROM activation l WHERE l.snapshot_id=s.id) AS activated
        FROM snapshot s JOIN snapshot_meta m ON s.id=m.snapshot_id
        JOIN active_snapshot a ON a.term=s.term ORDER BY s.id DESC""")
    fields = [d[0] for d in cursor.description]
    records = []
    for row in cursor:
        item = dict(zip(fields, row))
        for key in ("filters", "subjects", "warnings"):
            item[key] = json.loads(item[key])
        item["observed"] = source_time(item["observed"], item["warnings"])
        item.update(active=bool(item["active"]), complete=bool(item["complete"]),
                    synthetic=item["identity"] == "demo")
        records.append(item)
    return records
