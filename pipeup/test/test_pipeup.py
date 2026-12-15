"""Pipe Up's caller side: the request it sends (deck look, limits) and the shell entry point, with the stand-in dialog.
Bro Signal's own flows, including the token's route, are in report/test/test_dialog.py."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import io
import json
import os
from pathlib import Path
import pty
import subprocess
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "lib"), str(HERE)]
import pipeup  # noqa: E402
from standin import Session  # noqa: E402

CLI = HERE.parent / "libexec" / "pipeup"


class PipeUpTest(unittest.TestCase):
    def setUp(self):
        self.session = Session()
        self.addCleanup(self.session.close)
        active = self.session.active()
        active.__enter__()
        self.addCleanup(active.__exit__, None, None, None)

    def cli(self, *argv, stdin="", stdout=subprocess.PIPE):
        return subprocess.run([str(CLI), *argv], input=stdin, stdout=stdout, stderr=subprocess.PIPE, text=True,
                              env=dict(os.environ), timeout=30, check=False)

    def test_request_carries_the_riding_decks_look(self):
        deck = self.session.root / "deck.json"
        deck.write_text(json.dumps({"palette": {"accent": "#00ff66", "rainbow": ["#00ff41", "#8bffb5"], "nope": 1},
                                    "fit": {"font_ui": "Chakra Petch 12"}, "_resolved": {"less_motion": True}}))
        os.environ["HYPRBRO_DECK"] = str(deck)
        self.session.plan("accept", "hi")
        self.assertEqual(pipeup.ask_line("Test", "Title", "Prompt"), "hi")
        request = self.session.recorded()["request"]
        self.assertEqual(request["palette"]["accent"], "#00ff66")
        self.assertEqual(request["palette"]["rainbow"], ["#00ff41", "#8bffb5"])
        self.assertEqual(request["palette"]["bg"], pipeup.DEFAULT_PALETTE["bg"])
        self.assertNotIn("nope", request["palette"])
        self.assertEqual(request["font"], "Chakra Petch")
        self.assertTrue(request["calm"])
        os.environ["HYPRBRO_MOTION"] = "full"
        self.assertEqual(pipeup.ask_line("Test", "Title", "Prompt"), "hi")
        self.assertFalse(self.session.recorded()["request"]["calm"])

    def test_without_a_deck_the_house_defaults(self):
        self.session.plan("accept", "")
        pipeup.show_text("Test", "Title", "body")
        request = self.session.recorded()["request"]
        self.assertEqual(request["palette"], pipeup.DEFAULT_PALETTE)
        self.assertEqual(request["font"], "Inter")

    def test_huge_text_is_cut_with_a_note(self):
        self.session.plan("accept", "")
        with patch.object(pipeup, "TEXT_LIMIT", 100):
            pipeup.show_text("Test", "Title", "x" * 500)
        text = self.session.recorded()["request"]["text"]
        self.assertTrue(text.startswith("x" * 100))
        self.assertIn("the rest was left out", text)

    def test_cli_line(self):
        self.session.plan("accept", "a line")
        result = self.cli("line", "Test", "Title", "Prompt")
        self.assertEqual((result.returncode, result.stdout), (0, "a line\n"))
        self.session.plan("cancel")
        self.assertEqual(self.cli("line", "Test", "Title", "Prompt").returncode, 1)
        self.session.plan("fail")
        result = self.cli("line", "Test", "Title", "Prompt")
        self.assertEqual(result.returncode, 3)
        self.assertIn("could not open", result.stderr)

    def test_cli_secret_goes_into_a_pipe_never_onto_a_terminal(self):
        self.session.plan("accept", "s3cret-value")
        result = self.cli("secret", "Test", "Title", "Prompt")
        self.assertEqual((result.returncode, result.stdout), (0, "s3cret-value\n"))
        leader, follower = pty.openpty()
        try:
            result = self.cli("secret", "Test", "Title", "Prompt", stdout=follower)
        finally:
            os.close(follower)
            os.close(leader)
        self.assertEqual(result.returncode, 2)
        self.assertIn("never onto a terminal", result.stderr)

    def test_cli_text_reads_stdin(self):
        self.session.plan("accept", "")
        result = self.cli("text", "Test", "Title", stdin="line one\nline two\n")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(self.session.recorded()["request"]["text"], "line one\nline two\n")

    def test_cli_usage(self):
        self.assertEqual(self.cli("line", "only").returncode, 2)
        self.assertEqual(self.cli("shout", "a", "b", "c").returncode, 2)

    def test_bad_arguments_are_a_programming_error(self):
        with self.assertRaises(TypeError):
            pipeup.ask_line("Test", None, "Prompt")


if __name__ == "__main__":
    unittest.main()
