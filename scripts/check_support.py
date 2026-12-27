"""Constrain synthetic test output to a fresh, non-linked directory in project tmp/."""
from pathlib import Path
import stat

ROOT = Path(__file__).resolve().parents[1]


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def fresh_directory(output):
    # Reject traversal before touching the filesystem, including UNC paths on Windows.
    work = Path.cwd() / output
    base = ROOT / "tmp"
    if work == base or not work.is_relative_to(base):
        raise ValueError("Choose a new directory under tmp/")
    parts = work.relative_to(ROOT).parts
    if any(":" in part or part.endswith((".", " ")) for part in parts):
        raise ValueError("Invalid output directory component")
    parent = ROOT
    for part in parts[:-1]:
        parent /= part
        try:
            info = parent.lstat()
        except FileNotFoundError:
            parent.mkdir()
            continue
        if (not stat.S_ISDIR(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError("Output parents must be plain directories")
    work.mkdir(mode=0o700)  # Never reuse a directory, even an empty one.
    return work
