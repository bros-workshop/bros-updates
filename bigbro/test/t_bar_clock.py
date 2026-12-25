"""tools/testguard run python3 -IB bigbro/test/t_bar_clock.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
import bar_clock
import words as w

DECK = "%H:%M %A %m/%d/%y"


class BarClock(SessionCase):
    def setUp(self):
        super().setUp()
        self.mine = None

        def shelf(what, key="", form=""):
            if what == "clock":
                return json.dumps({"form": self.mine or DECK, "own": bool(self.mine)})
            self.mine = form or None
            return ""
        self.enterContext(patch.object(bar_clock, "shelf", shelf))

    def test_an_example_is_shown_then_kept_then_put_back(self):
        for asked, form in (("Show the clock as WED DEC 12 3:45 PM", "%^a %^b %-d %-I:%M %p"),
                            ("Can you make the clock look like 10:37 23 DEC?", "%H:%M %-d %^b"),
                            ("show the clock as Wednesday, December 12, 3:45 p.m.", "%~A, %~B %-d, %-I:%M %.P"),
                            ("show the clock as wednesday december 12 3 45 pm", "%~A %~B %-d %-I:%M %p")):
            self.mine = None
            card = self.send("ask", text=asked, dictated=asked.islower())
            self.assertEqual((self.mine, card["confirm"]), (None, w.BAR_CLOCK_PUT), card)
            done = self.approve(card)
            self.assertEqual((self.mine, done["title"]), (form, w.BAR_CLOCK_DONE))
            back = self.ask("put it back")
            self.approve(back)
            self.assertIsNone(self.mine)
        self.assertEqual(self.ask("show the clock as a banana")["title"], w.BAR_CLOCK_ASK)


if __name__ == "__main__":
    unittest.main()
