"""Offline integrity checks and non-overwriting SQLite recovery."""
import argparse
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

LOCAL = Path(__file__).resolve().parents[1] / "local"
ACTIVE = LOCAL / "dashboard.sqlite3"


def check(db):
    db.execute("PRAGMA trusted_schema=OFF")
    if db.execute("PRAGMA user_version").fetchone()[0] != 1:
        raise ValueError("Unsupported database version")
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("Database integrity check failed")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Broken references")
    count = 0
    sections = 0
    known = set()
    for sid, term, total, courses in db.execute("SELECT id,term,total,courses FROM snapshot"):
        codes = set()
        seen = 0
        for number, body in db.execute("SELECT number,body FROM section WHERE snapshot_id=?", (sid,)):
            r = json.loads(body)
            if r["number"] != number:
                raise ValueError("Section number mismatch")
            codes.add(r["code"])
            known.add((term, r["code"] + "/" + number))
            seen += 1
        if seen != total or len(codes) != courses:
            raise ValueError("Snapshot totals mismatch")
        count += 1
        sections += seen
    plans = 0
    for term, name, rev, body in db.execute("SELECT term,name,revision,body FROM plan"):
        items = json.loads(body)
        if (name not in ("A", "B", "C") or rev < 1 or not isinstance(items, list)
                or len(set(items)) != len(items) or any((term, k) not in known for k in items)):
            raise ValueError("Invalid saved plan")
        plans += 1
    return count, sections, plans


def verify(path, destination=None):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        source.execute("BEGIN")
        summary = check(source)
        if destination is not None:
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("xb"):
                pass
            with closing(sqlite3.connect(destination)) as target:
                source.backup(target)
                if check(target) != summary:
                    raise ValueError("Backup mismatch")
        return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "backup", "restore"])
    parser.add_argument("filename", nargs="?")
    args = parser.parse_args()
    source, target = ACTIVE, None
    if args.action == "restore":
        if not re.fullmatch(r"backup-[0-9]{8}-[0-9]{6}\.sqlite3", args.filename or ""):
            parser.error("Provide the backup file name only")
        source, target = LOCAL / "backups" / args.filename, ACTIVE
        if source.is_symlink() or any(LOCAL.glob("dashboard.sqlite3*")):
            parser.error("Close the service and move the active database and sidecars to safety first")
    elif args.filename:
        parser.error("Only restore takes a filename")
    elif args.action == "backup":
        name = datetime.now(timezone.utc).strftime("backup-%Y%m%d-%H%M%S.sqlite3")
        target = LOCAL / "backups" / name
    try:
        summary = verify(source, target)
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
        parser.exit(1, "Check failed. Preserve the source. Do not use a partial destination.\n")
    print("Verified snapshots=%d sections=%d plans=%d" % summary)
    if target:
        print("Created", target.name)


if __name__ == "__main__":
    main()
