"""In-memory Git protocol fixtures only. No repository or network required."""

import io
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import audit


class GitFixture:
    """Emulate exact Git plumbing output, including raw paths and blob framing."""

    def __init__(self):
        self.index = b""
        self.trees = {}
        self.commits = []
        self.objects = {}
        self.reads = []
        self.shallow = False

    def put(self, data, kind=b"blob"):
        oid = ("%040x" % (len(self.objects) + 1)).encode()
        self.objects[oid] = (kind, data)
        return oid

    def stage(self, name, data, mode=b"100644", stage=b"0"):
        oid = self.put(data)
        self.index += mode + b" " + oid + b" " + stage + b"\t" + name + b"\0"
        return oid

    def snapshot(self, name, oid, message=b"Update docs"):
        tree = self.put(b"", b"tree")
        self.trees[tree.decode()] = b"100644 blob " + oid + b"\t" + name + b"\0"
        self.commits.append(self.put(b"tree " + tree + b"\n\n" + message, b"commit"))

    def run(self, command, *, input, stdout, stderr, check, env):
        assert command[:3] == ["git", "-C", "."]
        assert stdout == subprocess.PIPE and stderr == subprocess.DEVNULL and check
        assert env["GIT_NO_REPLACE_OBJECTS"] == "1"
        args = command[3:]
        if args == ["ls-files", "--stage", "--full-name", "-z", "--", ":/"]:
            out = self.index
        elif args == ["rev-parse", "--is-shallow-repository"]:
            out = b"true\n" if self.shallow else b"false\n"
        elif args == ["rev-list", "--all"]:
            out = b"".join(c + b"\n" for c in self.commits)
        elif args[:-1] == ["ls-tree", "-r", "-z", "--full-tree"]:
            out = self.trees[args[-1]]
        elif args in (["cat-file", "--batch-check"], ["cat-file", "--batch"]):
            out = b""
            for oid in input.splitlines():
                kind, body = self.objects[oid]
                out += b"%s %s %d\n" % (oid, kind, len(body))
                if args[-1] == "--batch":
                    self.reads.append(oid)
                    out += body + b"\n"
        else:
            raise AssertionError("Unexpected Git operation")
        return subprocess.CompletedProcess(command, 0, out)


class PolicyTests(unittest.TestCase):
    def test_documentation_and_synthetic_examples(self):
        for text in (
            "Cookie, Set-Cookie, passwords, API_KEY, Authorization and 学号 are private.",
            "Never publish .env, credentials.json or raw SIS exports.",
            "https://example.com/docs/users/help",
            "Cookie: sid=REDACTED",
            "Cookie: sid=REDACTED; other=DEMO",
            "Set-Cookie: sid=REDACTED; Path=/; HttpOnly",
            "Store the bearer token locally.",
            "Authorization: Bearer <TOKEN>",
            "API_KEY=your_api_key_here",
            "API_KEY = os.getenv('API_KEY')",
            "token: string",
            "cookies = []",
            "cookies: {}",
            "password=***",
            '{"studentId":"000000000","studentName":"Synthetic","email":"demo@example.org"}',
            "const headers = {cookie: null}",
            "token = ''",
        ):
            with self.subTest(text=text):
                self.assertEqual(audit.inspect(text.encode()), [])

    def test_values_not_keywords(self):
        digits = "12" + "4567890"
        opaque = "Z8p" + "y7klf0m"
        for text in (
            digits, "115" + "6765432", "学号：" + digits, "emplid=" + "584" + "1769",
            "Cookie: " + "sid=" + opaque, "Set-Cookie: " + "ticket=" + opaque + "; HttpOnly",
            "Cookie: sid=REDACTED; other=" + opaque, "cookie=" + opaque + "=",
            '{"cookie": "' + opaque + '"}', "JSESSIONID=" + opaque,
            "Authorization: " + "Bearer " + opaque, "apiKey=" + opaque,
            "DB_PASSWORD=" + opaque, "access_token=" + opaque,
            "-----BEGIN " + "RSA PRIVATE KEY-----",
            "ghp_" + "a" * 32, "sk-" + "z" * 30, "AKIA" + "B" * 16,
            "user" + "@campus.edu", "studentName=" + opaque,
            "https://user" + ":" + opaque + "@example.org",
            '<input name=' + '"ICSID" value="hidden">',
            "D" + ":" + chr(92) + "Work\\hidden", "C" + ":" + chr(92) * 2 + "Users",
            "/" + "home/someone", "/" + "Users/someone", "\\\\" + "host\\share",
            "file:///" + "C" + "%3A%5CUsers%5Csomeone",
        ):
            with self.subTest(text=text):
                self.assertTrue(audit.inspect(text.encode()))

    def test_filenames(self):
        for name in (".env", "a/.env.production", "Cookies", "state/storageState.json",
                     "keys/id_rsa", "secret.pem", "private/notes.md", "raw/request.txt",
                     "DATA/student.JSON", "sis-response.html", "export.csv", "dump.HAR",
                     "db.sqlite3", "screen.png", "session.log", "archive.zip"):
            with self.subTest(name=name):
                self.assertTrue(audit.sensitive_path(name))
        for name in (".env.example", "examples/schedule.json", "synthetic.csv",
                     "README.md", "scripts/audit.py", "docs/cookies.md", "index.html"):
            with self.subTest(name=name):
                self.assertFalse(audit.sensitive_path(name))

    def test_auditor_and_its_tests_do_not_need_an_exemption(self):
        for name in ("scripts/audit.py", "tests/test_audit.py"):
            with self.subTest(name=name):
                self.assertEqual(audit.inspect((ROOT / name).read_bytes()), [])


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.git = GitFixture()
        mock = patch.object(audit.subprocess, "run", self.git.run)
        mock.start()
        self.addCleanup(mock.stop)

    def cli(self, *args):
        report = io.StringIO()
        with redirect_stdout(report), redirect_stderr(report):
            status = audit.main(args)
        return status, report.getvalue()

    def test_reads_index_even_if_worktree_is_clean(self):
        marked = b"opaqueForRedaction"
        oid = self.git.stage(b"scripts/audit.py", b"safe\nCookie: sid=" + marked)
        with patch("builtins.open", side_effect=AssertionError("worktree read")):
            status, report = self.cli("--staged")
        self.assertEqual(status, 1)
        self.assertEqual(self.git.reads, [oid])
        self.assertIn(":2 private-value", report)
        self.assertNotIn(marked.decode(), report)
        self.assertNotIn("audit.py", report)

    def test_clean_index_and_empty_history(self):
        self.assertEqual(self.cli("--history")[0], 0)
        self.git.stage(b"README.md", b"Cookie and token policy")
        self.git.stage(b"examples/schedule.json", b'{"courses":[]}\n')
        self.assertEqual(self.cli()[0], 0)

    def test_example_path_cannot_exempt_content(self):
        self.git.stage(b"sample.json", b'{"api_key":"' + b"realisticValue" + b'"}')
        self.assertEqual(self.cli()[0], 1)

    def test_nul_framing_and_path_redaction(self):
        self.git.stage(b"hidden\tname\n\x1b[31m.har", b"")
        self.git.stage(b"notes-" + b"12" + b"4567890.md", b"")
        status, report = self.cli()
        self.assertEqual(status, 1)
        self.assertEqual(report.count("sensitive-path"), 2)
        for part in ("hidden", "notes", "4567890", "\x1b"):
            self.assertNotIn(part, report)

    def test_history_finds_deleted_content_and_messages(self):
        oid = self.git.put(b"password=" + b"hiddenValue")
        self.git.snapshot(b"gone.txt", oid, b"Cookie: " + b"s=" + b"otherHiddenValue")
        self.assertEqual(self.cli()[0], 0)
        status, report = self.cli("--all-history")
        self.assertEqual(status, 1)
        self.assertIn("/message:1", report)
        self.assertIn("/file-", report)
        self.assertNotIn("hidden", report.lower())

    def test_same_blob_different_historical_filename(self):
        oid = self.git.stage(b"README.md", b"OK")
        self.git.snapshot(b".env", oid)
        self.assertEqual(self.cli("--history")[0], 1)
        self.assertEqual(self.git.reads.count(oid), 1)

    def test_unsupported_content_fails_closed(self):
        self.git.stage(b"a", b"\0binary")
        self.git.stage(b"b", b"\xff")
        self.git.stage(b"c", b"target", mode=b"120000")
        large = self.git.stage(b"d", b"x" * 19)
        with patch.object(audit, "MAX_SIZE", 10):
            status, report = self.cli()
        self.assertEqual(status, 1)
        self.assertEqual(report.count("binary-or-unknown-encoding"), 2)
        self.assertIn("unsupported-mode", report)
        self.assertIn("oversize", report)
        self.assertNotIn(large, self.git.reads)

    def test_shallow_and_unmerged_are_incomplete(self):
        self.git.shallow = True
        self.assertEqual(self.cli("--history")[0], 2)
        self.git.stage(b"conflict", b"text", stage=b"2")
        self.assertEqual(self.cli()[0], 2)

    def test_missing_or_truncated_objects(self):
        self.git.stage(b"a", b"ok")
        for response in (b"", b"wrong missing\n"):
            with patch.object(audit, "git", side_effect=[self.git.index, response]):
                self.assertEqual(self.cli()[0], 2)
        with patch.object(audit, "git", return_value=b"truncated"):
            with self.assertRaises(audit.AuditError):
                list(audit.read_batch(".", [(b"a", b"a blob 1", 1)]))

    def test_git_errors_do_not_leak(self):
        error = subprocess.CalledProcessError(128, ["git", "hidden"], stderr=b"hidden")
        with patch.object(audit, "git", side_effect=error):
            status, report = self.cli()
        self.assertEqual(status, 2)
        self.assertNotIn("hidden", report)


if __name__ == "__main__":
    unittest.main()
