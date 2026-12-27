"""Exercise abrupt exits and restore on a fresh synthetic SQLite database only."""
import argparse
import multiprocessing
import os
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dashboard import versions
from dashboard.store import Store
from scripts import maintenance
from scripts.check_support import check, fresh_directory


def interrupt_write(path, new, old):
    # Exit with real changes in an uncommitted transaction and without connection cleanup.
    with Store(path).db() as db:
        db.execute("PRAGMA cache_size=1")
        versions.activate(db, old, new)
        db.execute("UPDATE plan SET revision=revision+1,body='[]'")
        db.execute("DELETE FROM plan_options")
        check(db.in_transaction, "Expected an open transaction")
        check(db.execute("SELECT snapshot_id FROM active_snapshot").fetchone() == (old,),
              "Switch was not visible in the interrupted transaction")
        os._exit(81)


def interrupt_publish(source, destination):
    # Fail after backup and integrity checks, immediately before publication.
    with patch.object(maintenance, "_publish", side_effect=lambda *_: os._exit(82)):
        maintenance.verify(source, destination)


def crash(target, expected, *args):
    child = multiprocessing.get_context("spawn").Process(target=target, args=args)
    child.start()
    child.join(timeout=20)
    if child.is_alive():
        child.terminate()
        child.join(timeout=5)
        raise AssertionError("Synthetic recovery process timed out")
    check(child.exitcode == expected, f"Expected interruption {expected}, got {child.exitcode}")
    child.close()


def unchanged(store, original, old, new):
    check([row["id"] for row in store.list() if row["active"]] == [new], "Active version changed")
    check((store.history(), store.read(old), store.read(new)) == original,
          "History, snapshot, plan or settings changed")


def reject_existing(source, dest, sentinel):
    original = sentinel.read_bytes()
    try:
        maintenance.verify(source, dest)
    except FileExistsError:
        pass
    else:
        raise AssertionError("Refused to protect an existing destination")
    check(sentinel.read_bytes() == original, "Destination or sidecar overwritten")


def exercise(work):
    path = work / "source.sqlite3"
    store = Store(path)
    ids = []
    for kind in ("static", "v3"):
        snapshot = versions.prepare((ROOT / "fixtures" / f"synthetic-{kind}.json").read_bytes())
        check(snapshot["synthetic"], "Expected synthetic input")
        ids.append(store.install(snapshot)["id"])
    old, new = ids
    items = ["PAP1001H/0001", "PAP1001H/0002"]
    options = dict(candidates=["PAP1001H"], locks=items[:1],
                   preferences=dict(early=605, gap=15, freeDays=5))
    store.save(new, "B", 0, items, options=options)
    original = store.history(), store.read(old), store.read(new)
    expected = maintenance.verify(path)
    check(expected[0] == 2 and expected[2] == 1, "Synthetic database incomplete")

    crash(interrupt_write, 81, path, new, old)
    unchanged(Store(path), original, old, new)
    check(maintenance.verify(path) == expected, "Failed to recover interrupted transaction")

    backup = work / "backups" / "backup-20300101-000000.sqlite3"
    check(maintenance.verify(path, backup) == expected, "Backup did not match source")
    immutable = backup.read_bytes()
    dest = work / "dashboard.sqlite3"
    crash(interrupt_publish, 82, backup, dest)
    check(not dest.exists() and len(list(work.glob(".dashboard.sqlite3.*.partial"))) == 1,
          "Interrupted restore claimed the active name")

    # Run the same command handler as a user, redirected only to this test directory.
    with (patch.object(maintenance, "LOCAL", work), patch.object(maintenance, "ACTIVE", dest),
          patch.object(sys, "argv", ["maintenance.py", "restore", backup.name])):
        maintenance.main()
    restored = Store(dest)
    unchanged(restored, original, old, new)
    check(maintenance.verify(dest) == expected, "Restored database failed integrity checks")
    reject_existing(backup, dest, dest)
    blocked = work / "blocked.sqlite3"
    for suffix in ("-wal", "-journal", "-shm"):
        candidate = blocked.with_name(suffix[1:] + blocked.name)
        sentinel = Path(str(candidate) + suffix)
        with sentinel.open("xb") as file:
            file.write(b"synthetic")
        reject_existing(backup, candidate, sentinel)
        check(not candidate.exists(), "Published beside a stale SQLite sidecar")
    check(backup.read_bytes() == immutable, "Backup was modified")
    restored.activate(old, expected=new)
    restored.activate(new, expected=old)
    check(restored.read(new) == original[2], "Lost user choices after restored switches")
    check(maintenance.verify(dest) == expected, "Activation log failed")
    print("PASS: abrupt write and restore, protected destinations, rollback, plan and settings intact")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    try:
        work = fresh_directory(parser.parse_args().output)
    except (OSError, ValueError):
        parser.error("Choose a fresh directory under project tmp/")
    exercise(work)


if __name__ == "__main__":
    main()
