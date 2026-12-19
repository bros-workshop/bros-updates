"""tools/testguard run python3 -IB bigbro/test/t_screen.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import copy
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
import screen
import words as w


def status(active=False):
    return dict(state="warming" if active else "off", warmth=42, softness=7, softness_matched=True,
                shown={"warmth": .42 if active else 0, "light": .93 if active else 1},
                outputs=[{"name": "eDP-1", "ok": True}] if active else [],
                override=dict(mode="none", until=0), next_change=int(time.time()) + 9600 if active else 0,
                every_evening=active, schedule="evening", evening="20:00", morning="07:00",
                place=dict(source="none", name=""), held_by="", warm_end="soft", fading=False)


class Screen(SessionCase):
    """Simulate only the IPC replies. Exercise real Lingo, session policy, receipts and checks."""

    def setUp(self):
        super().setUp()
        self.initial = status()
        self.now = copy.deepcopy(self.initial)
        self.actions = []
        self.respond = lambda st: None
        mock = patch.object(screen.afterglow, "request", self.service)
        mock.start()
        self.addCleanup(mock.stop)

    def service(self, arg, *args):
        if arg != "afterglow-status":
            self.actions.append((arg, *args))
            if arg == "afterglow-resume":
                self.now = copy.deepcopy(self.initial)
            else:
                self.assertIn(arg, ("afterglow-on", "afterglow-pause"))
                mode = "on" if arg == "afterglow-on" else "off"
                until = int(time.time()) + int(args[0]) * 60
                self.now.update(state="warming" if mode == "on" else "paused", next_change=until,
                                override=dict(mode=mode, until=until), shown={"warmth": .42 if mode == "on" else 0},
                                outputs=[dict(name="eDP-1", ok=True)] if mode == "on" else [])
                reply = copy.deepcopy(self.now)
                self.respond(self.now)
                return reply
        return copy.deepcopy(self.now)

    def test_choose_a_duration_then_use_or_restore_the_timer(self):
        menu = self.ask("Turn the screen warmer")
        self.assertEqual([item["text"] for item in menu["choices"]], ["30 minutes", "1 hour", "2 hours"])
        self.assertFalse(self.actions)
        result = self.ask("second")
        self.assertEqual(result["title"], w.GLOW_WARM.format(value=42))
        self.assertEqual(result["command"], "bro afterglow on 60")
        self.assertEqual(result["deadline"], self.now["override"]["until"])
        self.assertEqual(result["kind"], "result")
        self.assertEqual(self.actions, [("afterglow-on", "60")])
        self.assertIn(w.PUT_BACK, result["written"])
        why = self.ask("Why does my screen look orange?")
        self.assertEqual(why["title"], result["title"])
        self.assertIn("timer", why["body"])
        answer = self.ask("Put it back")
        self.assertEqual(answer["title"], w.GLOW_BACK)
        self.assertEqual(self.now, self.initial)
        self.assertEqual(self.actions[-1], ("afterglow-resume",))
        self.assertIsNone(self.s.screen.undo)

    def test_schedule_pause_preserves_saved_settings(self):
        self.initial = status(active=True)
        self.now = copy.deepcopy(self.initial)
        self.assertIn("evening schedule", self.ask("My display looks yellow")["body"])
        info = self.ask("My screen isn't bright enough")
        self.assertIn(w.GLOW_BRIGHTNESS, info["written"])
        self.assertFalse(self.actions)
        result = self.ask("Can I see the real colors for the next hour?")
        self.assertEqual(result.get("kind"), "result", result)
        self.assertEqual(result["title"], w.GLOW_PAUSED)
        self.assertEqual(self.actions, [("afterglow-pause", "60")])
        self.assertEqual(self.now["evening"], self.initial["evening"])
        self.assertEqual(result["command"], "bro afterglow pause 60")
        self.assertEqual(self.pick(result, w.PUT_BACK)["title"], w.GLOW_BACK)
        self.assertEqual(self.now, self.initial)

    def panel(self, *, path="class/backlight/panel", **attributes):
        root = Path.home() / "sys"
        target = root / path
        target.mkdir(parents=True)
        for name, value in attributes.items():
            (target / name).write_text(str(value) + "\n")
        return target

    def backlight(self):
        reader = screen.backlight
        return patch.object(screen, "backlight", lambda: reader(Path.home() / "sys"))

    def test_dimmer_than_requested_without_color_service_then_recheck(self):
        panel = self.panel(max_brightness=200, actual_brightness=60, brightness=154)
        self.panel(path="class/leds/kbd_backlight", max_brightness=1, brightness=0)
        with self.backlight(), patch.object(screen.afterglow, "request", side_effect=screen.afterglow.Stop("")):
            info = self.ask("My screen isn't bright enough")
            self.assertEqual(info["ability"], "screen.brightness")
            self.assertIn("30%", info["title"])
            self.assertIn("77%", info["body"])
            self.assertIn(w.OPEN_HARDWARE, info["written"])
            self.assertNotIn("command", info)
            self.assertEqual(self.pick(self.ask("Device checks"), w.BRIGHTNESS)["title"], info["title"])
            (panel / "actual_brightness").write_text("154")
            retry = self.ask("Check again")
            self.assertIn("77%", retry["title"])
            self.assertNotIn("30%", retry["written"])
            self.assertEqual(self.pick(retry, w.RETRY)["title"], retry["title"])
        self.assertFalse(self.actions)

    def test_warmth_and_dimming_are_independent_and_pausing_is_deliberate(self):
        self.initial = status(active=True)
        self.now = copy.deepcopy(self.initial)
        self.panel(max_brightness=10, brightness=4)
        with self.backlight():
            info = self.ask("Why is my display so dark?")
            self.assertEqual(info["title"], w.BRIGHT_SET.format(label=w.BRIGHT_DRIVER, value=40))
            durations = self.pick(info, w.GLOW_PAUSE)
            self.assertFalse(self.actions)
            self.assertEqual(self.pick(durations, "30 minutes")["title"], w.GLOW_PAUSED)
            self.assertEqual(self.ask("Put it back")["title"], w.GLOW_BACK)
            self.now["shown"]["light"] = 1
            self.assertNotIn(w.GLOW_DIM, self.ask("My display is too bright")["written"])
            self.now["shown"]["light"] = .93
            self.now["override"] = dict(mode="on", until=int(time.time()) + 300)
            answer = self.ask("My laptop keeps dimming the screen")
            self.assertIn(w.GLOW_DIM, answer["body"])
            self.assertNotIn(w.GLOW_PAUSE, answer["written"])
        self.assertEqual(self.actions, [("afterglow-pause", "30"), ("afterglow-resume",)])

    def test_external_display_unreadable_driver_and_ambiguous_backlights(self):
        self.assertEqual(self.ask("Why is this monitor so dim?")["title"], w.BRIGHT_UNKNOWN)
        root = Path.home() / "sys"
        bad = self.panel(max_brightness=0, brightness=40, actual_brightness=41)
        outside = Path.home() / "outside"
        outside.mkdir()
        (outside / "max_brightness").write_text("50")
        (bad.parent / "escaped").symlink_to(outside)
        with self.backlight():
            for malformed in ("0", "-20", "x", "5", "1" * 200):
                (bad / "max_brightness").write_text(malformed)
                self.assertEqual(self.ask("Brightness")["title"], w.BRIGHT_UNKNOWN)
            self.panel(path="class/backlight/other", max_brightness=20, brightness=17)
            self.assertEqual(self.ask("Screen brightness")["title"], w.BRIGHT_MULTIPLE)
            built_in = self.panel(path="devices/gpu/card0-eDP-1/panel", max_brightness=100, actual_brightness=27)
            (root / "class/backlight/inner").symlink_to(built_in)
            reading = self.ask("What is my display brightness?")
            self.assertEqual(reading["title"], w.BRIGHT_READ.format(label=w.BRIGHT_PANEL, value=27))
            self.assertIn("external", reading["body"])
            self.assertEqual(self.ask("Don't dim the screen")["title"], w.LEAVE)
        self.assertFalse(self.actions)

    def test_a_manual_timer_or_an_always_on_preference_wins(self):
        for mode, until in (("none", 0), ("on", 0), ("off", int(time.time()) + 3600)):
            self.now = status(active=True)
            self.now.update(override=dict(mode=mode, until=until), next_change=until)
            self.assertNotIn("review", self.ask("Pause Afterglow for 20 minutes"))
            self.assertNotIn("review", self.ask("Resume Afterglow"))
            self.assertFalse(self.actions)

    def test_explicit_review_is_current_and_stale_timer_is_left_alone(self):
        card = self.review("Warm my screen for 30 minutes")
        self.assertIn("review", card, card)
        self.assertFalse(self.actions)
        self.now["warmth"] = 70
        self.assertEqual(self.approve(card)["title"], w.SETTING_STALE)
        self.assertFalse(self.actions)
        self.now = status()
        result = self.ask("bro afterglow on 30")
        self.now["override"]["until"] += 300
        self.assertEqual(self.pick(result, w.PUT_BACK)["title"], w.SETTING_STALE)
        self.assertEqual(self.actions, [("afterglow-on", "30")])

    def test_complaints_teaching_unsupported_and_partial_requests_are_read_only(self):
        for text in ("My screen looks orange", "It’s too yellow on this display", "The display is too cold",
                     "My screen isn't bright enough", "Is Afterglow on?", "Don't warm my screen for an hour",
                     "Warm the screen for 1 hour and hide the battery", "How would Afterglow on for 1 hour look?",
                     "Warm the screen for 45 seconds", "Warm my screen for 400 hours",
                     "Warm my screen for 2 hours if the sun is down"):
            with self.subTest(text=text):
                self.assertNotIn("review", self.ask(text))
                self.assertFalse(self.actions)
        question = self.ask("What's the command to warm my screen for 2 hours?")
        self.assertEqual(question["code"], "bro afterglow on 120")
        self.assertIsNone(self.s.screen.review)
        for state in ("refused", "unsupported", "held", "no_place"):
            self.now["state"] = state
            self.assertNotIn("review", self.ask("Warm my screen for an hour"))
        self.assertFalse(self.actions)

    def test_failed_check_cancels_only_the_same_timer(self):
        def refuse(st):
            st["outputs"].append({"name": "HDMI-1", "ok": False})
        self.respond = refuse
        result = self.ask("Warm the screen for 2 hours")
        self.assertEqual(result["title"], w.SETTING_FAILED)
        self.assertEqual(result["body"], w.GLOW_BACK)
        self.assertEqual(self.now, self.initial)
        self.assertEqual(self.actions[-1], ("afterglow-resume",))
        self.respond = lambda st: st["override"].update(until=st["override"]["until"] + 1)
        changed = self.ask("Warm the screen for 2 hours")
        self.assertEqual(changed["title"], w.SETTING_FAILED)
        self.assertEqual(changed["body"], w.SETTING_LEFT)
        self.assertEqual(self.actions[-1], ("afterglow-on", "120"))

    def test_empty_or_stalled_owner_never_claims_success(self):
        with patch.object(screen.afterglow, "request", return_value={}):
            result = self.ask("Warm my screen for one hour")
        self.assertEqual(result["title"], w.SETTING_UNAVAILABLE)
        self.assertFalse(self.actions)
        with patch.object(screen.afterglow, "request", side_effect=screen.afterglow.Stop("")):
            self.assertNotIn("review", self.ask("My display looks yellow"))
        self.assertFalse(self.actions)

    def test_inconsistent_owner_state_cannot_authorize_a_timer(self):
        for patch_state in (dict(state="other"), dict(shown={"warmth": 1.1}), dict(shown={"warmth": .42}),
                            dict(fading="false"), dict(override=dict(mode="none", until=99))):
            self.now = {**status(), **patch_state}
            result = self.ask("Warm my screen for an hour")
            self.assertNotIn("review", result)
            self.assertNotEqual(result.get("kind"), "result")
            self.assertFalse(self.actions)

    def test_afterglow_timer_belongs_to_the_shell(self):
        result = self.ask("Warm the screen for a minute")
        self.assertEqual(result.get("kind"), "result", result)
        self.assertEqual(self.actions, [("afterglow-on", "1")])
        self.send("fold")
        self.send("open")
        self.assertIsNone(self.s.screen.undo)
        self.assertEqual(self.now["override"]["mode"], "on")
        self.assertNotIn("review", self.ask("resume afterglow"))
        self.assertEqual(self.actions, [("afterglow-on", "1")])

    def test_restore_clarifies_between_a_preference_and_the_timer(self):
        self.assertEqual(self.ask("Set notices duration 150").get("kind"), "result")
        self.assertEqual(self.ask("Warm the screen for an hour").get("kind"), "result")
        choices = self.ask("put it back")
        self.assertEqual(choices["title"], w.WHICH_RETURN)
        self.assertEqual(len(choices["choices"]), 2)
        self.assertEqual(self.pick(choices, w.GLOW)["title"], w.GLOW_BACK)
        self.assertEqual(self.ask("put it back")["kind"], "result")


if __name__ == "__main__":
    unittest.main()
