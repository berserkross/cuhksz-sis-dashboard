"""Offline integrity checks and non-overwriting SQLite recovery."""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from dashboard.plan_service import validate as validate_options
from dashboard.versions import verified_rows

LOCAL = ROOT / "local"
ACTIVE = LOCAL / "dashboard.sqlite3"


def check(db):
    db.execute("PRAGMA trusted_schema=OFF")
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version not in (1, 2):
        raise ValueError("Unsupported database version")
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("Database integrity check failed")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Broken references")
    count = 0
    sections = 0
    known = set()
    terms = {}
    for sid, term, total, courses in db.execute("SELECT id,term,total,courses FROM snapshot"):
        terms[sid] = term
        rows = verified_rows(db, sid, total, courses, detailed=version == 2)
        known.update((term, row["code"] + "/" + row["number"]) for row in rows)
        count += 1
        sections += len(rows)
    if version == 2:
        active = dict(db.execute("SELECT term,snapshot_id FROM active_snapshot"))
        if set(active) != set(terms.values()) or any(terms.get(i) != t for t, i in active.items()):
            raise ValueError("Active snapshot mismatch")
        last = {}
        for term, previous, dest in db.execute(
                "SELECT term,previous_id,snapshot_id FROM activation ORDER BY id"):
            if terms.get(dest) != term or previous != last.get(term):
                raise ValueError("Broken activation chain")
            last[term] = dest
        if active != last:
            raise ValueError("Activation log mismatch")
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='catalog_entry'").fetchone():
        for demo, code, fingerprint, raw, checked, source in db.execute(
                "SELECT synthetic,code,fingerprint,body,checked_at,source FROM catalog_entry"):
            entry = json.loads(raw)
            if (not isinstance(entry, dict) or not isinstance(checked, str)
                    or entry.get("code") != code or entry.get("synthetic") is not bool(demo)
                    or source not in ("file", "sis") or (demo and source == "sis")
                    or hashlib.sha256(raw.encode()).hexdigest() != fingerprint):
                raise ValueError("Invalid catalog entry")
    plans = 0
    saved = {}
    courses_by_term = {(term, key.split("/")[0]) for term, key in known}
    for term, name, rev, body in db.execute("SELECT term,name,revision,body FROM plan"):
        items = json.loads(body)
        if (name not in ("A", "B", "C") or rev < 1 or not isinstance(items, list)
                or len(set(items)) != len(items) or any((term, k) not in known for k in items)):
            raise ValueError("Invalid saved plan")
        saved[term, name] = items
        plans += 1
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='plan_options'").fetchone():
        for term, name, raw in db.execute("SELECT term,name,body FROM plan_options"):
            if (term, name) not in saved:
                raise ValueError("Orphaned plan settings")
            options = json.loads(raw)
            validate_options(options, saved[term, name])
            if any((term, code) not in courses_by_term for code in options["candidates"]):
                raise ValueError("Unknown candidate in saved plan")
    return count, sections, plans


def _ensure_new(destination):
    for suffix in ("", "-wal", "-shm", "-journal"):
        if os.path.lexists(str(destination) + suffix):
            raise FileExistsError("Destination already exists or has SQLite sidecars")


def _publish(staging, destination):
    # Both operations fail atomically if another process created the final name.
    _ensure_new(destination)
    if os.name == "nt":
        staging.rename(destination)
    else:
        os.link(staging, destination)
        staging.unlink()


def verify(path, destination=None):
    if path.is_symlink() or path.resolve() != path.absolute():
        raise ValueError("Expected a regular database path")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        source.execute("BEGIN")
        summary = check(source)
        if destination is not None:
            if destination.resolve() != destination.absolute():
                raise ValueError("Unexpected destination path")
            destination.parent.mkdir(parents=True, exist_ok=True)
            _ensure_new(destination)
            # A crash can leave an isolated partial copy, never a half-written active file.
            staging = destination.with_name(f".{destination.name}.{uuid4().hex}.partial")
            with staging.open("xb"):
                pass
            with closing(sqlite3.connect(staging)) as target:
                source.backup(target)
                if check(target) != summary:
                    raise ValueError("Backup mismatch")
            _publish(staging, destination)
        return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "backup", "verify", "restore"])
    parser.add_argument("filename", nargs="?")
    args = parser.parse_args()
    source, target = ACTIVE, None
    if args.action in ("restore", "verify"):
        if not re.fullmatch(r"backup-[0-9]{8}-[0-9]{6}\.sqlite3", args.filename or ""):
            parser.error("Provide the backup file name only")
        source = LOCAL / "backups" / args.filename
        target = ACTIVE if args.action == "restore" else None
        if target is not None and any(LOCAL.glob("dashboard.sqlite3*")):
            parser.error("Close the service and move the active database and sidecars to safety first")
    elif args.filename:
        parser.error("Only restore and verify take a filename")
    elif args.action == "backup":
        name = datetime.now(timezone.utc).strftime("backup-%Y%m%d-%H%M%S.sqlite3")
        target = LOCAL / "backups" / name
    try:
        summary = verify(source, target)
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, RecursionError, OverflowError):
        parser.exit(1, "Check failed. Preserve the source. Do not use a partial destination.\n")
    print("Verified snapshots=%d sections=%d plans=%d" % summary)
    if target:
        print("Created", target.name)


if __name__ == "__main__":
    main()
