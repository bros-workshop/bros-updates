"""tools/testguard run python3 -IB bigbro/test/t_history.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from datetime import datetime
import json
import os
from pathlib import Path
import stat
import sys
from time import localtime, strftime
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
from t_battery import supply
import recent_readings as h
import words as w


class Readings(SessionCase):
    def setUp(self):
        super().setUp()
        self.send("fold")
        self.runtime = Path.home() / "runtime"
        self.runtime.mkdir(mode=0o700)
        self.path = self.runtime / "bros-bigbro-readings.json"
        self.sys = Path.home() / "sys"
        self.now = 1000
        self.wall = datetime(2026, 12, 16, 14, 27).timestamp()
        for scope in (patch.dict(os.environ, XDG_RUNTIME_DIR=str(self.runtime), LINGO_SYSFS=str(self.sys)),
                      patch.object(h, "clock", lambda: self.now),
                      patch.object(h, "time", self),
                      patch.object(h.app_names, "desktop_names", return_value={"browser": "Browser"}),
                      patch.object(self.s.readings, "sample", self.frame)):
            scope.start()
            self.addCleanup(scope.stop)
        self.power(False)
        self.send("open")
        self.log = self.s.history.samples

    def time(self):
        return self.wall + self.now - 1000

    strftime = staticmethod(strftime)
    localtime = staticmethod(localtime)

    def power(self, connected):
        path = h.power_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"on_ac": connected}))

    def frame(self, cpu=None, name="Browser"):
        secret = "private-window https://private.invalid/plan.pdf"
        tasks = [dict(pid=11, name=w.UI["name"], cpu=94),
                 dict(pid=25, cpu=53, name=name, title=secret, members=[("notes.py", 25)])]
        frame = dict(at=self.now, id=self.now, cpu=cpu, tasks=tasks, stamp="14:27", disk=dict(free=123),
                     ram=dict(used=3, total=4), temp=46, traffic=[1024, 920], title=secret, gpu={})
        self.s.readings.frames.append(frame)
        return frame

    def tick(self, after=1, cpu=51, name="Browser"):
        self.now += after
        self.log.observe(self.frame(cpu, name))

    def rows(self):
        return json.loads(self.path.read_text())["samples"]

    def test_existing_frame_cadence_private_content_and_zero_after_fold(self):
        self.assertFalse(self.path.exists())
        with patch.object(h.env, "read_json", side_effect=AssertionError("power was polled")):
            self.tick()
            for i in range(14):
                self.tick()
            self.assertEqual(len(self.rows()), 1)
            self.tick(cpu=92, name="Personal notes.py")
            self.tick(15, 91, "https://private.invalid/plan.pdf")
            self.tick(15, 83, "rawhelper")
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        rows = self.rows()
        self.assertEqual([r[3:] for r in rows],
                         [[51, 75, "Browser", False], [92, 75, "", False], [91, 75, "", False], [83, 75, "", False]])
        text = self.path.read_text()
        for private in ("pid", "notes", "rawhelper", "private", ".pdf", "invalid", "https", "Big Bro", "title", ".py"):
            self.assertNotIn(private, text)
        self.send("fold")
        self.tick(21)
        self.send("power-changed")
        self.assertEqual(text, self.path.read_text())
        self.assertFalse(self.log.points)

    def test_timestamped_power_event_uses_the_next_frame_and_no_extra_timer(self):
        self.tick()
        self.power(True)
        self.tick()
        self.assertEqual(len(self.rows()), 1)
        self.assertNotIn("view", self.s.receive(dict(type="power-changed")))
        self.assertEqual(len(self.rows()), 1)
        self.tick(1, 79)
        self.assertEqual(len(self.rows()), 2)
        self.assertTrue(self.rows()[-1][2])
        card = self.ask("When did I plug it in?")
        self.assertIn("between", card["title"])
        for item in self.log.points:
            self.assertIn(item.stamp, card["title"])
        self.assertIn("Browser", self.ask("What was busy when I plugged in?")["written"])
        proof = self.ask("Why?")["body"]
        for item in self.log.points:
            self.assertIn(item.stamp, proof)
        self.power(False)
        self.send("power-changed")
        self.tick()
        self.assertIn("went off between", self.ask("When did I unplug?")["title"])
        self.power("no")
        self.send("power-changed")
        self.tick()
        self.assertIsNone(self.rows()[-1][2])

    def test_reopen_distinguishes_a_power_change_across_a_gap_from_a_cpu_reading(self):
        self.tick()
        self.send("fold")
        self.now += 203
        self.power(True)
        self.send("open")
        card = self.ask("When did I plug in the charger?")
        self.assertIn(w.READINGS_GAP, card["written"])
        self.assertIn(w.READINGS_NO_CPU, card["written"])
        self.assertNotIn("Browser", card["written"])
        self.assertIn(w.READINGS_GAP_HERE, self.ask("What was busy two minutes ago?")["written"])
        earlier = self.ask("Was it like this before I opened you?")
        self.assertIn(self.log.points[0].stamp, earlier["written"])
        self.tick(1, 84)
        result = self.pick(earlier, w.READINGS_COMPARE)
        self.assertIn("CPU 51%", result["written"])
        self.assertIn("CPU 84%", result["written"])
        self.assertIn(w.READINGS_GAP, result["written"])
        self.assertIn("On battery\nCPU 51%", result["written"])
        self.assertIn("Plugged in\nCPU 84%", result["written"])

    def test_retention_under_rapid_transitions_and_after_a_long_break(self):
        self.tick()
        for i in range(74):
            self.power(not i % 2)
            self.send("power-changed")
            self.tick()
        self.assertEqual(len(self.rows()), 64)
        self.assertLess(self.path.stat().st_size, 8192)
        self.tick(901)
        self.assertEqual(len(self.rows()), 1)
        self.send("fold")
        self.now += 901
        self.send("open")
        self.assertEqual(self.rows(), [])
        self.assertIn(w.NO_EARLIER, self.ask("Was it like this before I opened you?")["written"])

    def test_reopening_does_not_count_as_an_extra_poll_or_close_a_gap(self):
        self.tick()
        self.send("fold")
        self.now += 4
        self.send("open")
        self.tick()
        self.assertEqual(len(self.rows()), 1)
        self.tick(10, 63)
        self.assertEqual(len(self.rows()), 2)
        self.assertTrue(self.rows()[-1][-1])
        self.assertIn(w.READINGS_GAP, self.ask("What was busy earlier?")["written"])

    def test_malformed_links_permissive_runtime_and_missing_storage_are_memory_only(self):
        self.send("fold")
        target = self.runtime / "do-not-replace"
        target.write_text("original")
        self.path.symlink_to(target)
        self.send("open")
        self.tick()
        self.assertTrue(self.log.points)
        self.assertEqual(target.read_text(), "original")
        self.assertTrue(self.path.is_symlink())
        self.send("fold")
        self.path.unlink()
        self.path.write_text('{"samples":[[1,2,"bad"]]}')
        self.path.chmod(0o600)
        self.send("open")
        self.assertFalse(self.log.points)
        self.assertIsNone(self.log.path)
        self.send("fold")
        self.path.unlink()
        self.runtime.chmod(0o755)
        self.send("open")
        self.tick()
        self.assertFalse(self.path.exists())
        self.assertIn("51%", self.ask("Recent readings")["title"])
        self.send("fold")
        with patch.dict(os.environ, XDG_RUNTIME_DIR=""):
            self.send("open")
            self.tick()
            self.assertIsNone(self.log.path)

    def test_peak_age_comparison_and_why_are_bound_to_the_card(self):
        self.tick(1, 21)
        self.tick(15, 86)
        self.tick(15, 42)
        self.tick(45, 15)
        menu = self.send("choose", id="settings")
        card = self.pick(menu, w.READINGS)
        self.assertEqual(card["ability"], "readings.history")
        self.assertIn("86%", card["title"])
        self.assertIn("Browser", card["body"])
        self.assertIn("Memory 75%", card["detail"])
        self.tick(15, 99)
        proof = self.ask("Why?")
        self.assertIn("4 CPU readings", proof["body"])
        self.assertIn("86%", proof["title"])
        self.assertNotIn("review", proof)
        self.assertIn("99%", self.pick(proof, w.READINGS_COMPARE)["title"])
        self.assertIn(w.READINGS_YESTERDAY, self.ask("What about yesterday?")["written"])
        self.assertIn(w.READINGS_WINDOW, self.ask("Why?")["written"])
        self.assertIn("42%", self.ask("What about one minute ago?")["written"])
        self.assertNotIn("review", self.ask("Show recent readings and hide the battery"))
        self.assertIsNone(self.s.preferences.undo)

    def test_yesterday_can_only_use_a_retained_reading_across_midnight(self):
        self.wall = datetime(2026, 12, 16, 23, 59, 50).timestamp()
        self.tick(1, 19)
        self.tick(15, 98)
        self.assertIn("98%", self.ask("Recent readings")["title"])
        self.assertIn("19%", self.ask("What about yesterday?")["title"])
        self.assertNotIn("review", self.ask("why?"))
        self.ask("When did I plug in?")
        self.assertEqual(self.ask("What about yesterday?")["title"], w.READINGS_NO_PLUG)

    def test_trying_to_act_after_a_reading_needs_a_new_explicit_request(self):
        self.tick()
        self.assertIn("51%", self.ask("Recent readings")["title"])
        for phrase in ("Why?", "What about yesterday?", "Why?", "Do that", "Don't hide the battery"):
            result = self.ask(phrase)
            self.assertNotIn("changed", result)
            self.assertNotIn("review", result)
        self.assertIsNone(self.s.preferences.undo)

    def test_battery_why_uses_the_original_rate_and_yesterday_has_no_charge_log(self):
        supply(self.sys, "BAT0", status="Discharging", energy_now=20_000_000,
               energy_full=40_000_000, energy_full_design=50_000_000, power_now=10_000_000)
        self.assertIn("2 hours", self.ask("How long will my battery last?")["title"])
        supply(self.sys, "BAT0", status="Discharging", energy_now=20_000_000, power_now=20_000_000)
        why = self.ask("Why?")
        self.assertIn("20.0 Wh", why["body"])
        self.assertIn("10.0 W", why["body"])
        self.assertNotIn("20.0 W ", why["body"])
        self.assertIn(w.BATTERY_YESTERDAY, self.ask("What about yesterday?")["written"])
        self.assertIn(w.BATTERY_WHY_YESTERDAY, self.ask("Why?")["written"])
        self.assertNotIn("changed", self.ask("What about yesterday and hide the battery?"))
        self.assertIsNone(self.s.preferences.undo)

    def test_exact_peak_stays_selected_and_memory_comparison_is_available_from_first_reading(self):
        self.tick(1, 73)
        initial = self.ask("Was it like this before I opened you?")
        self.assertIn(w.NO_EARLIER, initial["written"])
        self.assertIn(self.log.points[0].stamp, initial["written"])
        self.tick(4, 12)
        self.assertIn("CPU 73%", self.pick(initial, w.READINGS_COMPARE)["written"])
        self.send("inspect", sample=1001)
        self.tick(10, 98)
        kept = self.ask("What happened at this peak?")
        self.assertIn("73%", kept["title"])
        self.assertIn("Browser", kept["body"])


if __name__ == "__main__":
    unittest.main()
