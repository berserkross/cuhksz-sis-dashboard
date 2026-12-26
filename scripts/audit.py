"""Read-only Git privacy check. Run from the repository or use --repo.

The default scope is the complete index, including unchanged tracked files.
--history adds commit messages and every snapshot reachable from local refs.
Exit codes: 0 clean, 1 findings, 2 incomplete audit. Reports contain no paths,
matched text, Git diagnostics or author metadata. File IDs are SHA-256 prefixes
of the repository-relative path bytes as returned by Git.
"""

import argparse
import hashlib
import io
import os
import re
import subprocess
import sys
from pathlib import PurePosixPath
from urllib.parse import unquote


MAX_SIZE = 8 * 1024 * 1024
OID = re.compile(rb"(?:[a-f0-9]{40}|[a-f0-9]{64})")
SENSITIVE_SUFFIXES = {
    ".har", ".log", ".db", ".sqlite", ".sqlite3", ".pem", ".key", ".p12",
    ".pfx", ".jks", ".kdbx", ".pcap", ".pcapng", ".bak", ".zip", ".gz",
    ".7z", ".rar", ".tar", ".xlsx", ".xls", ".pdf", ".docx", ".pyc",
    ".pkl", ".pickle", ".sql", ".dump", ".crt", ".der", ".ovpn",
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".heic", ".dmp",
}
LOCAL_DIRS = {
    ".venv", "node_modules", "__pycache__", ".idea", ".ssh", ".aws",
    ".playwright", "tmp", "private", "raw", "local", "local-data",
    "captures", "exports", "snapshots", "screenshots", "browser-profile",
    "local_data", "raw_data", "raw-data", ".local", "profiles", "logs",
}
EXAMPLE = re.compile(r"(?:^|[._/-])(?:examples?|samples?|synthetic|demo|mock|fake|fixtures?)(?:[._/-]|$)")
PRIVATE_NAME = re.compile(
    r"(?:^|[._-])(?:cookies?|credentials?|secrets?|tokens?|storage[-_]?state|"
    r"auth[-_]?state|sessions?|passwords?|id_rsa|id_ed25519|id_ecdsa|"
    r"login data|web data|\.?netrc|\.?npmrc)(?:[._-]|$)"
)
EXPORT_NAME = re.compile(
    r"(?:^|[._-])(?:sis|raw|export|dump|response|capture|profile|student|"
    r"grades?|transcript|schedule|timetable|enrollments?)(?:[._-]|$)"
)


def sensitive_path(path):
    path = path.lower().replace("\\", "/")
    file = PurePosixPath(path)
    name = file.name
    if file.suffix in SENSITIVE_SUFFIXES or LOCAL_DIRS.intersection(file.parts[:-1]):
        return True
    if name == ".env" or name.startswith(".env.") or name.endswith(".env"):
        return name not in {".env.example", ".env.sample", ".env.template"}
    if PRIVATE_NAME.search(name) and file.suffix not in {".md", ".py", ".js", ".ts"}:
        return True
    if EXAMPLE.search(path):
        return False
    if file.suffix in {".csv", ".tsv", ".jsonl", ".ndjson", ".mhtml", ".ics"}:
        return True
    return file.suffix in {".html", ".htm", ".json", ".xml", ".txt", ".yaml", ".yml"} and (
        "data" in file.parts[:-1] or bool(EXPORT_NAME.search(name))
    )


SYSTEM_PATH = re.compile(
    r"(?i)(?:\b[a-z]:[\\/]+|\\\\[\w.-]+\\|"
    r"(?<![\w.])/(?:users|home|root|mnt|volumes|private|var|etc|opt|tmp|usr)/)"
)
STUDENT = re.compile(
    r"(?i)(?<!\d)(?:[1-9]\d{8}|115\d{7})(?!\d)|"
    r"(?:student[ _-]?(?:id|no|number)|stu_?id|emplid|sid\b|学号)"
    r"""["'\s:=：#-]*[a-z]?[1-9]\d{5,11}(?!\d)"""
)
EMAIL = re.compile(r"(?i)[\w.+-]{1,64}@([\w.-]+\.[a-z]{2,})\b")
KEY = re.compile(
    r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|"
    r"(?:AKIA|ASIA)[A-Z0-9]{16}|(?:gh[pousr]_|github_pat_|sk-(?:proj-)?|"
    r"glpat-|xox[baprs]-|AIza)[\w-]{16,}|eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]+|"
    r"\b[a-zA-Z][\w+.-]{0,31}://[^/\s:@]+:[^/\s@]+@"
)
ASSIGNMENT = re.compile(
    r"(?i)(?<![a-z0-9])(?P<field>(?:set-)?cookies?|(?:proxy-)?authorization|"
    r"(?:[\w-]{1,64}[_-])?(?:api[_-]?key|access[_-]?key|secret(?:[_-]?key)?|"
    r"(?:access|refresh|id|auth|csrf)?[_-]?token|password|passwd|pwd)|"
    r"session[_-]?id|jsessionid|phpsessid|ps_token|castgc|ticket|"
    r"student[_ -]?name|real[_ -]?name|姓名|身份证号|手机号|密码|密钥)"
    r"""["']?\s*[:=：]\s*["'\x60]?(?:(?:bearer|basic)\s+)?(?P<value>[^\s"'&,;\x60\]}]+)"""
)
BEARER = re.compile(r"(?i)\bbearer\s+([\w+/-][\w.+/=-]*)")
COOKIE_PAIR = re.compile(r""";\s*[\w.-]+\s*=\s*["']?([^\s"';,]+)""")
PLACEHOLDER = re.compile(
    r"(?i)(?:(?:example|sample|demo|dummy|synthetic|mock|fake|test|redacted|"
    r"placeholder|replace[_-]?me|change[_-]?me|your)(?:[-_.][\w.-]+)?|"
    r"x{3,}|\*{3,}|0{3,}|\.{3}|<[^>]+>|\$\{?[\w.]+\}?|none|null|true|false|"
    r"str|string|os\.(?:environ|getenv)[\[(]|process\.env\.\w+|"
    r"已脱敏|示例|占位符)"
)
RAW = re.compile(
    r"""(?i)(?:["'](?:requestId|startedDateTime|responseText|ICSID|ICStateNum)["']\s*:|"""
    r"""name\s*=\s*["'](?:ICSID|ICStateNum|ICAction)["']|"""
    r"""^# Netscape HTTP Cookie File|^version https://git-lfs\.github\.com/spec/v1)"""
)


def private_assignment(match):
    value = match["value"]
    line = match.string
    if value in ("[", "{") and line[match.end():].lstrip().startswith(("]", "}")):
        return False
    if "cookie" in match["field"].lower():
        # Check each pair, even when the first one is a synthetic example.
        # Set-Cookie has one pair followed by attributes such as Path and Max-Age.
        if match["field"].lower() != "set-cookie":
            for pair in COOKIE_PAIR.finditer(line, match.end()):
                if not PLACEHOLDER.fullmatch(pair[1]):
                    return True
        _, sep, payload = value.partition("=")
        if sep and payload:
            value = payload
    return not PLACEHOLDER.fullmatch(value)


def text_findings(text):
    """Yield one finding per category per line. Never return the matched value."""
    for number, line in enumerate(text.splitlines(), 1):
        line = unquote(line).replace(r"\/", "/")
        if SYSTEM_PATH.search(line):
            yield number, "system-path"
        if STUDENT.search(line):
            yield number, "student-id"
        if KEY.search(line):
            yield number, "secret"
        if RAW.search(line):
            yield number, "raw-data"
        if "@" in line and any(
            m[1].lower() not in {"example.org", "example.net", "example.com"}
            and not m[1].lower().endswith((".test", ".invalid"))
            for m in EMAIL.finditer(line)
        ):
            yield number, "email"
        if any(m[1].lower() != "token" and not PLACEHOLDER.fullmatch(m[1])
               for m in BEARER.finditer(line)):
            yield number, "secret"
        if any(private_assignment(m) for m in ASSIGNMENT.finditer(line)):
            yield number, "private-value"


class AuditError(Exception):
    """Git failed or returned an unexpected/incomplete result."""


def git(repo, *args, data=b""):
    env = dict(os.environ, GIT_NO_REPLACE_OBJECTS="1", GIT_OPTIONAL_LOCKS="0",
               GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")
    return subprocess.run(
        ["git", "-C", repo, *args], input=data, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, check=True, env=env,
    ).stdout


def entries(records, history=False):
    # ls-files --stage and ls-tree share a NUL-delimited, three-field header.
    if records and not records.endswith(b"\0"):
        raise AuditError
    for record in records.split(b"\0")[:-1]:
        header, sep, path = record.partition(b"\t")
        if not sep or not path:
            raise AuditError
        mode, middle, last = header.split()
        oid = last if history else middle
        if not OID.fullmatch(oid) or (not history and last != b"0"):
            raise AuditError
        yield path, mode, oid


def objects(repo, ids, kind):
    """Preflight sizes so that a large staged object cannot exhaust memory."""
    ids = list(ids)
    for start in range(0, len(ids), 256):
        group = ids[start:start + 256]
        if not all(OID.fullmatch(oid) for oid in group):
            raise AuditError
        info = git(repo, "cat-file", "--batch-check", data=b"\n".join(group) + b"\n").splitlines()
        if len(info) != len(group):
            raise AuditError
        pending = []
        total = 0
        for oid, header in zip(group, info):
            actual, obj_type, size = header.split()
            size = int(size)
            if actual != oid or obj_type != kind or size < 0:
                raise AuditError
            if size > MAX_SIZE:
                yield oid, None
                continue
            if total + size > MAX_SIZE:
                yield from read_batch(repo, pending)
                pending, total = [], 0
            pending.append((oid, header, size))
            total += size
        if pending:
            yield from read_batch(repo, pending)


def read_batch(repo, pending):
    request = b"".join(oid + b"\n" for oid, _, _ in pending)
    stream = io.BytesIO(git(repo, "cat-file", "--batch", data=request))
    for oid, header, size in pending:
        if stream.readline() != header + b"\n":
            raise AuditError
        body = stream.read(size)
        if len(body) != size or stream.read(1) != b"\n":
            raise AuditError
        yield oid, body
    if stream.read(1):
        raise AuditError


def inspect(body):
    if body is None:
        return [(0, "oversize")]
    try:
        if b"\0" not in body:
            return list(text_findings(body.decode("utf-8-sig")))
    except UnicodeDecodeError:
        pass
    return [(0, "binary-or-unknown-encoding")]


def audit(repo=".", history=False):
    results = set()
    blobs = {}

    def collect(records, scope):
        for path, mode, oid in entries(records, scope != "index"):
            label = scope + "/file-" + hashlib.sha256(path).hexdigest()[:12]
            name = path.decode("utf-8", errors="replace")
            if sensitive_path(name) or any(text_findings(name)):
                results.add(label + " sensitive-path")
            if mode not in (b"100644", b"100755"):
                results.add(label + " unsupported-mode")
            else:
                blobs.setdefault(oid, label)

    collect(git(repo, "ls-files", "--stage", "--full-name", "-z", "--", ":/"), "index")
    if history:
        if git(repo, "rev-parse", "--is-shallow-repository").strip() != b"false":
            raise AuditError
        trees = set()
        commits = git(repo, "rev-list", "--all").splitlines()
        for oid, body in objects(repo, commits, b"commit"):
            if body is None:
                raise AuditError
            headers, sep, message = body.partition(b"\n\n")
            tree = headers.split(b"\n", 1)[0][5:]
            if not sep or not headers.startswith(b"tree ") or not OID.fullmatch(tree):
                raise AuditError
            scope = "commit-" + oid[:12].decode("ascii")
            for line, reason in inspect(message):
                results.add(f"{scope}/message:{line} {reason}")
            if tree not in trees:
                trees.add(tree)
                collect(git(repo, "ls-tree", "-r", "-z", "--full-tree", tree.decode("ascii")), scope)
    for oid, body in objects(repo, blobs, b"blob"):
        for line, reason in inspect(body):
            results.add(f"{blobs[oid]}:{line} {reason}")
    return sorted(results)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".", help="Git working tree (default: current directory)")
    parser.add_argument("--staged", action="store_true", help="check entire index (default)")
    parser.add_argument("--history", "--all-history", action="store_true",
                        help="also check all reachable commits")
    args = parser.parse_args(argv)
    try:
        findings = audit(args.repo, args.history)
    except (AuditError, ValueError, OSError, subprocess.SubprocessError):
        print("ERROR: incomplete Git audit; check repository, index and history.", file=sys.stderr)
        return 2
    for finding in findings:
        print(finding)
    print(f"BLOCKED: {len(findings)} findings" if findings else "OK: no findings")
    return int(bool(findings))


if __name__ == "__main__":
    sys.exit(main())
