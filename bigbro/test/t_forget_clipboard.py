"""tools/testguard run python3 -IB bigbro/test/t_forget_clipboard.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase, lookup
import bro_privacy as privacy


class ForgetClipboard(SessionCase):
    def test_spoken_sentences_switch_it_and_put_it_back(self):
        self.assertEqual(lookup("privacy", "forget").title, "Forget the clipboard when I restart")
        self.assertIsNone(lookup("privacy", "weather"))
        for words, on in (("forget my clipboard when I restart", True), ("keep my clipboard history", False),
                          ("turn on forget the clipboard when I restart", True), ("remember my clipboard after a restart", False),
                          ("clear the clipboard history every time I restart", True), ("stop forgetting my clipboard history", False)):
            view = self.ask(words)
            self.assertEqual(view.get("kind"), "result", (words, view))
            self.assertIs(privacy.explicit(), on, words)
        self.ask("put it back")
        self.assertIs(privacy.explicit(), True)
        for words in ("is forget the clipboard on?", "don't forget my clipboard", "forget my clipboard when I restart and lock the screen"):
            self.ask(words)
            self.assertIs(privacy.explicit(), True, words)


if __name__ == "__main__":
    unittest.main()
