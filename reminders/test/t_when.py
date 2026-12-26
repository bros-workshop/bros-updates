"""tools/testguard run python3 -IB reminders/test/t_when.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from datetime import datetime, timedelta
import os
from pathlib import Path
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "reminders/lib"))
import when

NOW = datetime(2026, 12, 24, 15, 0)


def zone(name):
    os.environ["TZ"] = name
    time.tzset()


class Said(unittest.TestCase):
    def setUp(self):
        zone("America/Los_Angeles")

    def test_after_midnight(self):
        now = datetime(2026, 12, 25, 0, 30)
        for text, want in (("remind me at 6 to call Oz", ["2026-12-25 06:00", "2026-12-25 18:00"]),
                           ("remind me tomorrow at 9 am to call Oz", ["2026-12-25 09:00", "2026-12-26 09:00"]),
                           ("wake me tomorrow at 7", ["2026-12-25 07:00", "2026-12-26 07:00"]),
                           ("remind me tomorrow morning to call Oz", ["2026-12-25 09:00", "2026-12-26 09:00"]),
                           ("wake me at 7", ["2026-12-25 07:00"]), ("remind me on Saturday at 9 am to rest", ["2026-12-26 09:00"]),
                           ("remind me at 6 pm to call Oz", ["2026-12-25 18:00"]), ("remind me tonight at 8 to call Oz", ["2026-12-25 20:00"])):
            ask = when.read(text, now)
            self.assertEqual([f"{t:%Y-%m-%d %H:%M}" for t in ([c.at for c in ask.choices] or [ask.at])], want, text)
        self.assertEqual(when.read("remind me at 6 to eat", now.replace(hour=4)).at.hour, 6)

    def test_sentences(self):
        rows = [line.split("\t") for line in (ROOT / "reminders/test/sentences.tsv").read_text().splitlines()
                if line and line[0] != "#"]
        self.assertGreaterEqual(len(rows), 50)
        for row in rows:
            said, kind, what, at, how = (*row, "", "", "")[:5]
            with self.subTest(said):
                if kind == "-":
                    self.assertRaises(when.NotThis, when.read, said, NOW)
                    continue
                ask = when.read(said, NOW)
                self.assertEqual((ask.kind, ask.what), (kind, what), ask)
                if how.startswith("?"):
                    self.assertEqual((ask.why, ask.at), (how[2:], None), ask)
                    continue
                self.assertEqual((ask.choices, ask.why), ((), ""), ask)
                self.assertEqual(ask.loud, how == "loud" or kind == "alarm", ask)
                self.assertEqual(ask.on or ask.every, "" if how == "loud" else how, ask)
                expected = (when.moment(NOW, int(at[1:])) if at.startswith("+") else
                            datetime.fromisoformat(at) if at else None)
                self.assertEqual(ask.at, expected, ask)


if __name__ == "__main__":
    unittest.main()
