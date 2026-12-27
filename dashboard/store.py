"""Local snapshot store and term-isolated plans."""
import json
import sqlite3
from contextlib import contextmanager

from . import plan_service, versions
from .catalog import ensure_catalog
from .versions import FIELDS, LIMIT, parse_csv, prepare


class Store:
    def __init__(self, path):
        self.path = path
        with self.db() as db:
            versions.migrate(db)
            ensure_catalog(db)
            plan_service.ensure(db)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=5)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            with db:
                yield db
        finally:
            db.close()

    def ingest(self, term, raw):
        return self.install(prepare(raw, term))["id"]

    def preview(self, snapshot):
        with self.db() as db:
            db.execute("BEGIN")
            return versions.preview(db, snapshot)

    def install(self, snapshot, *, mode="version", expected=None):
        with self.db() as db:
            return versions.install(db, snapshot, mode, expected)

    def activate(self, sid, *, expected):
        with self.db() as db:
            return versions.activate(db, sid, expected)

    def list(self):
        with self.db() as db:
            return versions.listing(db)

    def history(self):
        with self.db() as db:
            cursor = db.execute("SELECT * FROM activation ORDER BY id DESC LIMIT 100")
            return [dict(zip([f[0] for f in cursor.description], row)) for row in cursor]

    def read(self, sid):
        with self.db() as db:
            db.execute("BEGIN")
            meta = db.execute("SELECT term FROM snapshot WHERE id=?", (sid,)).fetchone()
            if not meta:
                raise ValueError("快照不存在")
            term = meta[0]
            rows = versions.read_rows(db, sid)
            plans = {n: dict(revision=v, items=json.loads(data)) for n, v, data in db.execute(
                "SELECT name,revision,body FROM plan WHERE term=?", (term,))}
            for n, options in db.execute("SELECT name,body FROM plan_options WHERE term=?", (term,)):
                plans[n]["options"] = json.loads(options)
            descriptions = {}
            for code, body in db.execute("SELECT code,body FROM offering WHERE snapshot_id=?", (sid,)):
                course = json.loads(body)
                descriptions[code] = {"description": course.get("description", ""),
                                      "components": course.get("components", []),
                                      "sample": course.get("sample_section", "")}
            return dict(term=term, rows=rows, plans=plans, courses=descriptions)

    def save(self, sid, name, revision, items, *, options=None):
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
            prior = db.execute("SELECT body FROM plan_options WHERE term=? AND name=?", (term, name)).fetchone()
            db.execute("""INSERT INTO plan VALUES(?,?,?,?) ON CONFLICT(term,name)
                          DO UPDATE SET revision=excluded.revision,body=excluded.body""",
                       (term, name, revision + 1, json.dumps(items)))
            available = {c for c, in db.execute("SELECT code FROM offering WHERE snapshot_id=?", (sid,))}
            plan_service.update(db, term, name, items, options, prior, available)
            return revision + 1
