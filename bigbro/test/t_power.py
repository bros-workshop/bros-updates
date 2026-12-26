"""tools/testguard run python3 -IB bigbro/test/t_power.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase, ROOT
from send import choice, state
import power
import words as w


class Power(SessionCase):
    """Real Send with isolated power supplies, a private event socket and no desktop hooks."""

    def setUp(self):
        super().setUp()
        self.root = Path.home() / "fake-components"
        self.root.mkdir()
        (Path(os.environ["HYPRBRO_CONFIG"]) / "send.toml").write_text("[timing]\nac_debounce_s = 0.15\nmin_dwell_s = 0.1\n")
        self.ac = Path.home() / "supplies" / "AC"
        self.ac.mkdir(parents=True)
        (self.ac / "type").write_text("Mains")
        (self.ac / "online").write_text("1")
        self.runtime = Path(os.environ["HYPRBRO_TEST_RUNTIME"]) / Path.home().name
        self.runtime.mkdir()
        os.environ.update(XDG_RUNTIME_DIR=str(self.runtime), HYPRBRO_SEND_SYSFS=str(self.ac.parent),
                          HYPRBRO_SEND_UEVENT=str(self.runtime / "uevent"), HYPRBRO_SEND_DBUS="0",
                          HYPRBRO_SEND_THERMAL=str(self.root / "sensor"), HYPRBRO_NO_SYSTEMCTL="1")
        self.start()

    def start(self):
        self.watcher = subprocess.Popen([str(ROOT / "send/bin/bro-sendd")],
                                        env=dict(os.environ, HYPRBRO_ROOT=str(self.root)),
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self.addCleanup(self.stop)
        self.wait_for(lambda: choice.ready(choice.current()))

    def stop(self):
        if self.watcher.poll() is None:
            self.watcher.terminate()
            self.watcher.wait(timeout=5)
        self.watcher.stderr.close()

    def wait_for(self, condition, seconds=45):  # only a real hang pays for it
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if self.watcher.poll() is not None:
                self.fail(self.watcher.stderr.read().decode())
            if condition():
                return
            time.sleep(.04)
        self.fail((choice.current(), state.read_json()))

    def unplug(self):
        (self.ac / "online").write_text("0")
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as events:
            events.sendto(b"SUBSYSTEM=power_supply\0", os.environ["HYPRBRO_SEND_UEVENT"])
        self.wait_for(lambda: state.read_json()["inputs"]["on_ac"] is False and choice.ready(choice.current()))

    def test_power_reason_and_follow_up_explain_the_actual_rule(self):
        view = self.ask("Which power mode am I in, and why?")
        self.assertEqual(view.get("ability"), "power.level", view)
        self.assertIn("Full Send", view["title"])
        page = next(row for row in view["choices"] if row["text"] == w.POWER_PAGE)
        page_id = json.loads((ROOT / "send/customize/saving.json").read_text())["id"]
        self.assertEqual(self.s.preferences.options[page["id"]], ("studio", page_id))
        self.assertIn(w.POWER_CHARGER, self.ask("Why?")["body"])
        self.unplug()
        view = self.ask("Why am I in Chill?")
        self.assertIn("Chill", view["title"])
        self.assertIn(w.POWER_BATTERY, view["body"])
        self.assertIn("Power level", self.pick(self.ask("Battery"), w.POWER)["eyebrow"])
        self.assertIsNone(choice.current().pin)

    def test_direct_pin_and_hand_back_and_exact_command(self):
        view = self.ask("Switch to Chill")
        self.assertEqual(view["kind"], "result", view)
        self.assertEqual(choice.current().pin, "chill")
        self.assertEqual(self.ask("What’s the command for that?")["code"], "bro send chill")
        self.ask("Let BrOS decide")
        self.assertIsNone(choice.current().pin)
        self.assertEqual(state.read_level(), "full-send")
        self.assertEqual(self.ask("Put it back")["kind"], "result")
        self.assertEqual(choice.current().pin, "chill")

    def test_timed_level_keeps_a_saved_pin_and_can_end_early(self):
        self.ask("Use Chill")
        old = state.pin_file().stat().st_ino
        card = self.ask("Use Full Send for an hour")
        self.assertIn("until", card["title"], card)
        self.assertIn("Chill", card["body"])
        self.assertEqual(card["command"], "bro send hold full-send 60")
        self.assertEqual(state.pin_file().stat().st_ino, old)
        self.assertLess(abs(card["deadline"] - time.time() - 3600), 3)
        self.pick(card, w.PUT_BACK)
        self.assertEqual(state.read_level(), "chill")
        self.assertFalse(choice.current().held)
        self.assertEqual(state.pin_file().stat().st_ino, old)

    def test_level_picker_and_lock_warning_apply_only_on_approval(self):
        levels = self.ask("What are the power levels?")
        menu = self.pick(levels, "Locked In")
        self.assertIsNone(choice.current().held)
        review = self.pick(menu, "30")
        self.assertIn("automatic screen locking", review["written"])
        self.assertIsNone(choice.current().held)
        result = self.approve(review)
        self.assertEqual(choice.current().held, "locked-in")
        self.assertEqual(result["kind"], "result")
        self.pick(result, w.PUT_BACK)
        self.assertIsNone(choice.current().held)
        self.assertIn("review", self.ask("Switch to Locked In"))

    def test_timer_survives_the_watcher_and_returns_to_a_new_source(self):
        self.ask("Use Chill for 25 minutes")
        held = choice.current()
        self.assertEqual(held.held, "chill")
        self.stop()
        self.start()
        self.assertEqual(choice.current(), held)
        self.assertTrue(choice.ready(held))
        self.unplug()
        self.ask("End the power timer")
        self.assertIsNone(choice.current().held)
        self.assertIsNone(choice.current().pin)
        self.assertEqual(state.read_level(), "chill")

    def test_no_timer_without_send_and_no_changes_from_a_guess(self):
        start = choice.current()
        for phrase in ("Don’t switch to Chill", "What would use Full Send do?", "Use Chill if the fan gets loud",
                       "Chill for a while, then lock the screen", "Use Chill for 0 minutes",
                       "Use Chill for 60 days", "Use Chill and mute", "Switch to Chill and why?",
                       "Why isn't my laptop on Chill?", "Use Chill; lock", "What’s the command for use Chill?"):
            self.ask(phrase)
            self.assertEqual(choice.current(), start, phrase)
        self.stop()
        view = self.ask("Use Chill for 20 minutes")
        self.assertEqual(view["body"], w.POWER_OFFLINE)
        self.assertEqual(choice.current(), start)

    def test_manual_choice_beats_pending_card_and_put_back(self):
        card = self.review("Use Chill for 30 minutes")
        state.write_pin("full-send")
        self.watcher.send_signal(signal.SIGHUP)
        self.wait_for(lambda: choice.ready(choice.current()))
        self.assertEqual(self.approve(card)["title"], w.POWER_CHANGED)
        card = self.ask("Use Chill for 30 minutes")
        state.write_pin("chill")
        self.watcher.send_signal(signal.SIGHUP)
        self.wait_for(lambda: choice.ready(choice.current()))
        self.assertEqual(self.pick(card, w.PUT_BACK)["title"], w.POWER_CHANGED)
        self.assertEqual(choice.current().pin, "chill")

    def test_lingo_holds_and_big_bro_resumes_the_very_same_timer(self):
        self.owner("bro use chill for 30 minutes")
        self.assertEqual(choice.current().held, "chill")
        self.assertIn("until", self.ask("What power mode am I in?")["title"])
        self.ask("Resume my usual power mode")
        self.assertFalse(choice.current().held)
        self.assertEqual(state.read_level(), "full-send")

    def test_put_back_follows_current_power_and_recovers_a_failed_confirmation(self):
        card = self.ask("Use Chill for an hour")
        self.unplug()
        self.assertEqual(self.pick(card, w.PUT_BACK)["kind"], "result")
        self.assertIsNone(choice.current().held)
        self.assertEqual(state.read_level(), "chill")
        pending = self.review("Use Full Send")
        with patch.object(power, "read", side_effect=[power.read(), None]):
            restored = self.approve(pending)
        self.assertEqual(restored["title"], w.SETTING_FAILED)
        self.assertEqual(restored["body"], w.POWER_RESTORED)
        self.assertIsNone(choice.current().pin)
        self.assertEqual(state.read_level(), "chill")

    def test_bad_reading_never_authorizes_a_write(self):
        with patch.object(state, "read_json", return_value={"level": "chill", "inputs": {"games": [42]}}):
            self.assertEqual(self.ask("Switch to Chill")["title"], w.POWER_UNKNOWN)
        self.assertIsNone(choice.current().pin)


if __name__ == "__main__":
    unittest.main()
