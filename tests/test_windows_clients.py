"""Offline checks. No external client, real snapshot or personal config needed."""
from pathlib import Path
import unittest
from unittest.mock import patch

from scripts import compare_abc
from scripts.check_clients import command
from scripts.windows_clients import FILES, ROOT, render


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.request = dict(term="Demo", snapshot_id=7, A=["0001"], B=["0002"], C=["0003"])

    def test_launchers_are_direct_and_checked(self):
        for client in FILES:
            with self.subTest(client=client):
                fragment = render(client)
                argv = command(client, fragment, ROOT)
                self.assertEqual(argv[-1], "mcp")
                self.assertTrue(Path(argv[0]).is_absolute())
                self.assertEqual(Path(argv[-2]), ROOT / "cli.py")
                with self.assertRaises(AssertionError):
                    command(client, fragment.replace("cli.py", "other.py"), ROOT)

    def test_missing_plans_and_extra_access_are_rejected(self):
        for bad in (dict(C=[]), dict(C=None), dict(path="other"), dict(saved="A"), dict(term="")):
            with self.subTest(bad=bad), patch.object(compare_abc, "execute") as execute:
                with self.assertRaises(ValueError):
                    compare_abc.compare(dict(self.request, **bad))
                execute.assert_not_called()

    def test_three_pairs_share_id_preferences_and_string_numbers(self):
        def run(db, name, args):
            self.assertEqual(name, "compare_plans")
            self.assertEqual(set(args), {"snapshot_id", "left", "right", "gap", "early", "freeDays"})
            self.assertEqual((args["snapshot_id"], args["gap"], args["early"], args["freeDays"]),
                             (7, 10, 540, 2))
            return dict(term="Demo", snapshot_id=7, left=args["left"], right=args["right"])

        with patch.object(compare_abc, "execute", side_effect=run) as execute:
            report = compare_abc.compare(self.request)
        self.assertEqual(report["plans"], {k: self.request[k] for k in "ABC"})
        self.assertEqual([(c.args[2]["left"][0], c.args[2]["right"][0])
                          for c in execute.call_args_list],
                         [("0001", "0002"), ("0001", "0003"), ("0002", "0003")])

    def test_inconsistent_answers_stop_comparison(self):
        response = dict(term="Demo", snapshot_id=7, left={}, right={})
        for bad in (dict(term="Other"), dict(snapshot_id=8), dict(left={"score": 50})):
            with self.subTest(bad=bad), patch.object(compare_abc, "execute",
                                                     side_effect=[response, dict(response, **bad)]):
                with self.assertRaises(ValueError):
                    compare_abc.compare(self.request)
