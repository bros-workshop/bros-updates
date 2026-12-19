"""tools/testguard run python3 -IB bigbro/test/t_backlight.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import os
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
import backlight
from lingo import grammar
import session
import words as w


class Backlight(SessionCase):
    """One built-in panel. Cross the actual parser, policy, session and Top Shelf message boundary."""

    def setUp(self):
        super().setUp()
        self.panel = dict(maximum=937, minimum=188, raw=573, previous=0, until=0, ticket=0, revision=8)
        self.writes = []
        self.fail = ""
        self.after = None
        self.available = True
        for mock in (patch.dict(os.environ, HYPRBRO_NOCTALIA="test-only"),
                     patch.object(backlight.afterglow, "msg", self.service)):
            mock.start()
            self.addCleanup(mock.stop)

    def manual(self, raw):
        self.panel.update(raw=raw, previous=0, ticket=0, until=0, revision=self.panel["revision"] + 1)

    def service(self, name, *args, timeout=6):
        if name != "brightness-panel" or not self.available:
            return False, "", "unknown command"
        op, *values = args
        if op == "status":
            if self.after:
                callback, self.after = self.after, None
                if callback() is False:
                    return False, "", "timeout"
            return True, json.dumps(self.panel), ""
        self.writes.append(args)
        if op == "restore":
            if int(values[0]) != self.panel["ticket"]:
                return False, "", "stale"
            self.manual(self.panel["previous"])
        else:
            self.assertEqual(op, "set")
            target, expected, until, revision, ticket = map(int, values)
            self.assertEqual((expected, revision), (self.panel["raw"], self.panel["revision"]))
            self.assertTrue(self.panel["minimum"] <= target <= self.panel["maximum"])
            self.assertFalse(self.panel["until"])
            self.panel.update(raw=target, previous=expected, until=until, ticket=ticket, revision=revision + 1)
            if self.fail == "check":
                self.after = lambda: False
            if self.fail == "manual":
                self.after = lambda: self.manual(target)
            if self.fail == "lost":
                return False, "", "timeout"
        return True, json.dumps(self.panel), ""

    def test_exact_raw_roundtrip_and_earlier_key_wins(self):
        result = self.ask("Dim just the laptop screen for 20 minutes.")
        self.assertEqual(result["kind"], "result", result)
        self.assertEqual(result["ability"], "screen.backlight")
        self.assertIn("61%", result["spoken"])
        self.assertIn("51%", result["spoken"])
        self.assertEqual(result["command"], "bro set screen brightness to 51 percent for 20 minutes")
        self.assertEqual(self.panel["raw"], 478)
        self.assertAlmostEqual(result["deadline"], time.time() + 1200, delta=3)
        self.panel["revision"] += 10  # The shell restarted. The ticket survived.
        self.assertIn("61%", self.pick(result, w.PUT_BACK)["title"])
        self.assertEqual(self.panel["raw"], 573)
        self.assertEqual(self.panel["ticket"], 0)
        self.ask("Make my screen brighter")
        self.manual(613)
        self.assertEqual(self.ask("Put it back")["title"], w.LIGHT_GONE)
        self.assertEqual(self.panel["raw"], 613)
        self.assertEqual(len(self.writes), 3)

    def test_timing_from_device_checks_and_reopen(self):
        card = self.pick(self.ask("Device checks"), w.BRIGHTNESS)
        self.assertFalse(self.writes)
        self.assertIn("61%", card["title"])
        times = self.pick(card, "for a while")
        self.assertFalse(self.writes)
        result = self.pick(times, "30 minutes")
        self.assertAlmostEqual(result["deadline"], time.time() + 1800, delta=3)
        self.send("fold")
        self.send("open")
        hold = self.ask("Turn up the brightness")
        self.assertEqual(hold["deadline"], result["deadline"])
        self.assertEqual(len(self.writes), 1)
        self.pick(hold, w.PUT_BACK)
        self.assertEqual(self.panel["raw"], 573)

    def test_typed_time_choices_and_single_undo(self):
        times = self.ask("Make my laptop screen brighter for a while")
        self.assertFalse(self.writes)
        result = self.pick(times, "1 hour")
        self.assertIn("71%", result["title"])
        self.assertTrue(self.panel["until"])
        self.ask("Put the brightness back")
        self.assertEqual(self.panel["raw"], 573)
        self.assertEqual([w[0] for w in self.writes], ["set", "restore"])

    def test_floor_exact_and_stale_review(self):
        low = self.ask("Set brightness to 5 percent")
        self.assertIn("20%", low["written"])
        self.assertFalse(self.writes)
        card = self.review("Set screen brightness to 20% for the next hour")
        self.assertIn("1 hour", card["target"])
        self.assertEqual(card["source"], "61%")
        self.manual(565)
        self.assertEqual(self.approve(card)["title"], w.LIGHT_GONE)
        self.assertFalse(self.writes)
        self.ask("Set screen brightness to 20%")
        self.assertEqual(self.panel["raw"], 188)
        self.ask("Dim the screen")
        self.assertEqual(len(self.writes), 1)

    def test_percent_or_relative_request_has_to_be_unambiguous(self):
        for text in ("Dim my screen to 75 percent", "Brighten the screen to 30%",
                     "Dim the screen 10 percent", "Set the display to 60"):
            self.ask(text)
            self.assertFalse(self.writes, text)
        result = self.ask("Dim the laptop screen to forty percent for half an hour")
        self.assertIn("40%", result["title"])
        self.assertAlmostEqual(result["deadline"], time.time() + 1800, delta=3)
        self.send("fold")
        self.send("open")
        self.ask("How bright is my screen?")
        self.ask("Put it back")
        self.assertEqual(self.panel["raw"], 573)

    def test_warmth_and_dark_mode_have_no_backlight_route(self):
        self.assertIsNone(backlight.intent("turn the screen warmer"))
        self.assertIsNone(backlight.intent("make the screen warm"))
        self.assertIsNone(backlight.intent("turn on dark mode"))
        self.assertEqual(backlight.intent("dim just the laptop screen"),
                         ("screen.backlight", dict(level="dimmer", minutes=0)))

    def test_bad_check_restores_only_our_step(self):
        self.fail = "check"
        result = self.ask("Set the brightness to 65 percent")
        self.assertEqual(result["title"], w.SETTING_FAILED)
        self.assertIn("61%", result["body"])
        self.assertEqual(self.panel["raw"], 573)
        self.assertEqual([w[0] for w in self.writes], ["set", "restore"])
        self.fail = "manual"
        self.assertEqual(self.ask("Set the brightness to 65 percent")["title"], w.LIGHT_GONE)
        self.assertEqual(self.panel["raw"], 609)
        self.assertEqual(len(self.writes), 3)
        self.fail = "lost"
        self.assertEqual(self.ask("Turn up the brightness")["kind"], "result")

    def test_older_shell_is_the_same_reading_including_the_hardware_link(self):
        self.available = False
        before = self.ask("How bright is my screen?")
        for text in ["Make my screen brighter", "Set the brightness to 55%",
                     "Dim just the laptop screen for 20 minutes", "My display isn't bright enough"]:
            actual = self.ask(text)
            self.assertEqual(actual["written"], before["written"], text)
            self.assertIn(w.OPEN_HARDWARE, actual["written"])
            self.assertNotIn("update", actual["written"].lower())
            self.assertNotIn("review", actual)
            self.assertNotIn("command", actual)
        self.assertFalse(self.writes)

    def test_near_misses_and_teaching_never_touch_the_panel(self):
        for text in ("Don't dim my screen", "what if I dim the screen", "what would dim my screen look like",
                     "The screen isn't bright enough", "the monitor is too dark", "brighten the external display",
                     "Dim the screen and mute my mic", "lower the brightness once my game starts",
                     "Set brightness to 10.5%", "set brightness to 20% for zero minutes",
                     "Set brightness to 50% for 25 hours", "make my screen brighter for 1s",
                     "Set the screen to 200%", "set the screen to -50", "set the brightness to 50 and reboot",
                     "set brightness to 50% ; touch x", "dim only my keyboard", "brighten the screen tomorrow"):
            self.ask(text)
            self.assertFalse(self.writes, text)
        result = self.ask("What's the command to set screen brightness to 60% for 30 minutes?")
        self.assertEqual(result["code"], "bro set screen brightness to 60 percent for 30 minutes")
        self.assertIsNone(self.s.reviewer())
        self.assertFalse(self.writes)
        for sentence, args in [(result["code"], ["60", "30m"]), (w.LIGHT_UNDO, ["restore"]),
                               (w.LIGHT_STATUS, []), ("bro set screen brightness to 60 percent", ["60"])]:
            matches, status = grammar.resolve(sentence[4:], cat=session.sentences(), fuzzy=False)
            self.assertEqual(status, "ok", sentence)
            self.assertEqual(list(matches[0].argv), ["bigbro", "brightness", *args])

    def test_typed_planning_is_a_proposal_and_malformed_status_is_read_only(self):
        self.assertIn("review", self.s.plan("screen.backlight", level=50, minutes=20))
        self.assertFalse(self.writes)
        for field, value in [("raw", True), ("minimum", 0), ("until", 555), ("maximum", "100"), ("revision", -1)]:
            with patch.dict(self.panel, {field: value}):
                self.assertNotIn("review", self.s.plan("screen.backlight", level=50, minutes=0))
        self.assertFalse(self.writes)


if __name__ == "__main__":
    unittest.main()
