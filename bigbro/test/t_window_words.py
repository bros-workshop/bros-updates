"""tools/testguard run python3 -IB bigbro/test/t_window_words.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
import abilities
import window_words
import words


class WindowWords(SessionCase):
    def setUp(self):
        super().setUp()
        self.said = Path(os.environ["HOME"]) / "said"
        self.shell = self.said.with_name("shell")
        self.answer("ok")
        self.enterContext(patch.dict(os.environ, HYPRBRO_NOCTALIA=str(self.shell)))

    def answer(self, line):
        self.said.write_text("")
        self.shell.write_text(f'#!/bin/sh\necho "$*" >>"{self.said}"\necho "{line}"\n')
        self.shell.chmod(0o755)

    def test_he_reads_a_window_only_when_told(self):
        for told in ("copy the text in that window", "Can you copy the words in this window?", "copy that window's text"):
            self.answer("ok")
            view = self.ask(told)
            self.assertEqual((view.get("title"), view.get("handoff"), self.said.read_text()),
                             (window_words.READING, True, "msg screen-text window\n"), told)
        for not_told in ("don't copy the text in that window", "how do i copy the text in that window", "what does that window say"):
            self.answer("ok")
            self.ask(not_told)
            self.assertEqual(self.said.read_text(), "", not_told)

    def test_out_loud_it_waits_because_the_clipboard_changes(self):
        self.assertEqual(abilities.hold(window_words.Grab()), words.WAITS["clipboard"])

    def test_a_refusal_is_said(self):
        self.answer("error: the screen is locked")
        view = self.ask("copy the text in that window")
        self.assertEqual(view["title"], window_words.FAILED)
        self.assertIn("locked", view["body"])


if __name__ == "__main__":
    unittest.main()
