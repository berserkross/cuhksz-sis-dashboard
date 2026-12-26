"""Versioned section snapshots. No connection to university services."""
import csv
import hashlib
import io
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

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
                or any(len(v) > 4096 or "\0" in v for v in r.values())
                or any(r[k] and not re.fullmatch("[0-9]{1,6}", r[k]) for k in ("capacity", "enrolled"))
                or (r["units"] and not re.fullmatch(r"[0-9]{1,2}(?:\.[0-9]+)?", r["units"]))
                or r["number"] in rows):
            raise ValueError(f"第 {line} 行字段无效或班号重复")
        rows[r["number"]] = r
    if not rows:
        raise ValueError("空快照")
    return rows


class Store:
    def __init__(self, path):
        self.path = path
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS snapshot(
                    id INTEGER PRIMARY KEY, term TEXT NOT NULL, digest TEXT NOT NULL,
                    created TEXT NOT NULL, total INTEGER NOT NULL, courses INTEGER NOT NULL,
                    UNIQUE(term,digest));
                CREATE TABLE IF NOT EXISTS section(
                    snapshot_id INTEGER REFERENCES snapshot, number TEXT, body TEXT,
                    PRIMARY KEY(snapshot_id, number));
                CREATE TABLE IF NOT EXISTS plan(
                    term TEXT, name TEXT, revision INTEGER, body TEXT, PRIMARY KEY(term,name));
                PRAGMA user_version=1;
            """)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=5)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    def ingest(self, term, raw):
        if not re.fullmatch(r"[A-Za-z0-9一-龥 _-]{1,32}", term) or not term.strip():
            raise ValueError("学期名称无效")
        term = term.strip()
        rows = parse_csv(raw)
        digest = hashlib.sha256(raw).hexdigest()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT id FROM snapshot WHERE term=? AND digest=?", (term, digest)).fetchone()
            if old:
                return old[0]
            sid = db.execute("INSERT INTO snapshot VALUES(NULL,?,?,?,?,?)", (
                term, digest, datetime.now(timezone.utc).isoformat(timespec="seconds"),
                len(rows), len({r["code"] for r in rows.values()}))).lastrowid
            db.executemany("INSERT INTO section VALUES(?,?,?)",
                           ((sid, n, json.dumps(row, ensure_ascii=False)) for n, row in rows.items()))
            return sid

    def list(self):
        with self.db() as db:
            db.row_factory = sqlite3.Row
            return [dict(r) for r in db.execute("SELECT * FROM snapshot ORDER BY id DESC")]

    def read(self, sid):
        with self.db() as db:
            db.execute("BEGIN")
            meta = db.execute("SELECT term FROM snapshot WHERE id=?", (sid,)).fetchone()
            if not meta:
                raise ValueError("快照不存在")
            term = meta[0]
            rows = [json.loads(r[0]) for r in db.execute(
                "SELECT body FROM section WHERE snapshot_id=? ORDER BY rowid", (sid,))]
            plans = {n: dict(revision=v, items=json.loads(data)) for n, v, data in db.execute(
                "SELECT name,revision,body FROM plan WHERE term=?", (term,))}
            return dict(term=term, rows=rows, plans=plans)

    def save(self, sid, name, revision, items):
        if (name not in ("A", "B", "C") or type(revision) is not int or not isinstance(items, list)
                or len(items) > 150 or not all(isinstance(n, str) for n in items)
                or len(items) != len(set(items))):
            raise ValueError("方案无效")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            record = db.execute("SELECT term FROM snapshot WHERE id=?", (sid,)).fetchone()
            if not record:
                raise ValueError("快照不存在")
            term = record[0]
            old = db.execute("SELECT revision,body FROM plan WHERE term=? AND name=?", (term, name)).fetchone()
            if revision != (old[0] if old else 0):
                raise RuntimeError("其他窗口已修改方案，请刷新")
            # Pin both code and number so a reassigned number cannot silently change a plan.
            allowed = set(json.loads(old[1])) if old else set()
            for n, body in db.execute("SELECT number,body FROM section WHERE snapshot_id=?", (sid,)):
                allowed.add(json.loads(body)["code"] + "/" + n)
            if set(items) - allowed:
                raise ValueError("方案含未知班号")
            db.execute("INSERT OR REPLACE INTO plan VALUES(?,?,?,?)",
                       (term, name, revision + 1, json.dumps(items)))
            return revision + 1
