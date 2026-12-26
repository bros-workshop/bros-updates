"""tools/testguard run python3 -IB bigbro/test/t_finish_update.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
import finish_update


class Finish(SessionCase):
    def test_he_gives_the_updaters_answer_and_the_sentence_that_does_it(self):
        for level, title, code in (("none", "Nothing is waiting for a restart.", None),
                                   ("soft", "Soft Reset to finish (about 20 seconds).", "bro soft reset"),
                                   ("full", "Restart to finish.", "bro restart")):
            with self.subTest(level), patch.object(finish_update, "waiting", return_value=level):
                for text in ("Do I need to restart?", "Do I need to restart to finish updating?"):
                    view = self.ask(text)
                    self.assertEqual((view["title"], view.get("code")), (title, code))


if __name__ == "__main__":
    unittest.main()
