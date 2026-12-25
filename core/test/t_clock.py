"""Setting the clock: the words people use, and the steps on a PC that keeps Windows' local time. The system's own
clock is never touched: its service is a list of calls here."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import bro_clock as clock

NOW = datetime(2026, 12, 23, 15, 40, 12)


class Calls(list):
    refuse = ()

    def __getattr__(self, step):
        def call(*given):
            self.append((step, *given))
            if step in self.refuse:
                raise clock.Refused("", "")
        return call


class Clock(unittest.TestCase):
    def test_words(self):
        for words, want in (("3:15 PM", "2026-12-23 15:15"), ("to 3:15", "2026-12-23 15:15"), ("7", "2026-12-23 19:00"),
                            ("noon", "2026-12-23 12:00"), ("12:05 am", "2026-12-23 00:05"),
                            ("December 24", "2026-12-24 15:40"), ("January 5", "2027-01-05 15:40"),
                            ("2027-02-03 08:09", "2027-02-03 08:09"), ("tomorrow at 9 am", "2026-12-24 09:00"),
                            ("9 am on christmas", None), ("February 30", None), ("25:00", None), ("soon", None), ("", None)):
            got = clock.moment_of(words.split(), NOW)
            self.assertEqual(got and got.strftime("%Y-%m-%d %H:%M"), want, words)

    def test_places(self):
        for words, want in (("Denver", "America/Denver"), ("central time", "America/Chicago"), ("tokyo", "Asia/Tokyo"),
                            ("America/New_York", "America/New_York"), ("nowhere", None)):
            self.assertEqual(clock.zone_named(words.split()), want, words)

    def change(self, facts, step, refuse=()):
        calls = Calls()
        calls.refuse = refuse
        with tempfile.TemporaryDirectory() as folder, patch.object(clock, "facts", lambda *what: facts), \
                patch.object(clock, "system", lambda: calls), patch.object(clock, "online", lambda: True), \
                patch.object(clock, "no_live", lambda: False), patch.object(clock, "SYNCED", Path(folder)), \
                patch.object(clock, "server", lambda: clock.SERVER):
            try:
                step()
            except clock.Refused:
                calls.append(("refused",))
        return [call[:2] if call[0] == "ntp" else call[:1] for call in calls]

    def test_steps(self):
        off, on = {"NTP": "no", "LocalRTC": "no"}, {"NTP": "yes", "LocalRTC": "no"}
        windows = {"NTP": "no", "LocalRTC": "yes"}
        by_hand, internet = (lambda: clock.set_moment(["3:15", "PM"])), (lambda: clock.set_internet(True))
        self.assertEqual(self.change(off, by_hand), [("moment",)])
        self.assertEqual(self.change(on, by_hand), [("approve",), ("ntp", False), ("moment",)])
        self.assertEqual(self.change(off, internet), [("ntp", True)])
        self.assertEqual(self.change(on, internet), [])
        # Windows reads the hardware clock, so the internet's answer has to reach it, and the setting ends on.
        written = [("approve",), ("ntp", True), ("ntp", False), ("hardware_clock",), ("ntp", True)]
        self.assertEqual(self.change(windows, internet), written)
        self.assertEqual(self.change(windows, internet, ("hardware_clock",)), written + [("refused",)])
        # Without the password nothing changes.
        self.assertEqual(self.change(on, by_hand, ("approve",)), [("approve",), ("refused",)])
        self.assertEqual(self.change(windows, internet, ("approve",)), [("approve",), ("refused",)])


if __name__ == "__main__":
    unittest.main()
