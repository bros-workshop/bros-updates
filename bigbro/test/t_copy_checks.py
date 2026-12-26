"""tools/testguard run python3 -IB bigbro/test/t_copy_checks.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import subprocess
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase, ROOT, lookup
import copy_checks as checks
import words as w


class SharedChecks(SessionCase):
    def test_default_and_cli_sentences_share_the_studio_control(self):
        control = lookup("copies", "check-every-file")
        self.assertIs(control.option["default"], True)
        self.assertEqual(control.title, "Check every file")
        self.assertEqual(control.option["set"], ["bro", "bigbro", "set", checks.KEY, "{json}"])
        self.assertTrue(checks.enabled())
        self.assertIsNone(checks.explicit())
        self.assertEqual(self.owner(w.COPY_COMMAND["get"]).strip(), "true")
        command = subprocess.run([ROOT / "bin/bro", "turn", "off", "Check", "every", "file"],
                                 text=True, capture_output=True, check=True, timeout=15)
        self.assertIn(w.COPY_COMMAND[False], command.stderr + command.stdout)
        self.assertNotIn("copies check", command.stderr + command.stdout)
        self.assertFalse(checks.enabled())
        self.assertIs(control.read().value, False)
        self.assertEqual(checks.config_file().stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(self.owner("bro bigbro get")), {"t3_aloud": False, "hey_bro": False, "do_it": True, checks.KEY: False, "voice": False, "wake_phrase": "Hey Bro"})
        self.owner(" ".join(control.option["set"][:-1] + ["true"]))
        self.assertTrue(checks.enabled())
        self.assertIs(control.read().stored, True)
        self.owner(w.COPY_COMMAND["reset"])
        self.assertIsNone(checks.explicit())
        self.assertTrue((ROOT / "bigbro/customize/checks.svg").is_file())

    def test_voice_and_file_checks_survive_each_others_keyed_resets(self):
        self.owner("bro set bigbro voice on")
        self.owner(w.COPY_COMMAND[False])
        self.assertEqual(json.loads(self.owner("bro bigbro get")), {"t3_aloud": False, "hey_bro": False, "do_it": True, "voice": True, checks.KEY: False, "wake_phrase": "Hey Bro"})
        self.owner("bro reset bigbro voice")
        self.assertIs(checks.explicit(), False)
        self.owner("bro set bigbro voice on")
        self.owner(w.COPY_COMMAND["reset"])
        self.assertIsNone(checks.explicit())
        self.assertEqual(json.loads(self.owner("bro bigbro get")), {"t3_aloud": False, "hey_bro": False, "do_it": True, "voice": True, checks.KEY: True, "wake_phrase": "Hey Bro"})

    def test_same_owner_in_big_bro_undo_inheritance_and_explicit_on(self):
        for initial in (None, True):
            if initial:
                checks.save(checks.KEY, initial)
            view = self.ask("Turn off Check every file")
            self.assertEqual(view["kind"], "result", view)
            self.assertEqual(view["command"], w.COPY_COMMAND[False])
            self.assertIn("sizes only", view["written"])
            self.assertFalse(checks.enabled())
            self.assertEqual(self.ask("What's the command for that?")["code"], w.COPY_COMMAND[False])
            self.assertIn(w.OFF, self.ask("is Check every file on?")["title"])
            restored = self.ask("put it back")
            self.assertEqual(restored["command"], w.COPY_COMMAND["reset" if initial is None else True])
            self.assertIs(checks.explicit(), initial)
            self.assertTrue(checks.enabled())

    def test_help_negation_questions_and_a_second_preference_change_cannot_save(self):
        for request in ("Don't turn off Check every file", "turn off Check every file and hide the battery",
                        "turn off check every file; something else", "what would turning off Check every file do?",
                        "Check every file"):
            self.ask(request)
            self.assertIsNone(checks.explicit(), request)
        help_card = self.ask("What's the command to turn off check every file?")
        self.assertEqual(help_card["code"], w.COPY_COMMAND[False])
        self.assertIsNone(checks.explicit())
        card = self.review("turn off Check every file")
        checks.save(checks.KEY, True)
        self.assertEqual(self.approve(card)["title"], w.SETTING_STALE)
        self.assertIs(checks.explicit(), True)
        with self.assertRaises(checks.Conflict):
            checks.save(checks.KEY, False, expected=None)
        self.assertTrue(checks.enabled())

    def test_type_guard_and_failed_readback_restore(self):
        for value in (0, 1, "false", [], None):
            with self.assertRaises(ValueError):
                checks.save(checks.KEY, value)
        with patch.object(checks, "save", return_value=None):
            view = self.ask("Turn off Check every file")
        self.assertEqual(view["title"], w.SETTING_FAILED)
        self.assertTrue(checks.enabled())
        checks.config_file().write_text('{"check_every_file":0}')
        with self.assertRaises(ValueError):
            checks.enabled()
        self.assertNotIn("changed", self.ask("Turn off Check every file"))

    def test_rates_are_private_and_bounded_and_do_not_touch_the_preference(self):
        key = "1234" * 16
        self.assertIsNone(checks.last_rate(None))
        checks.remember_rate(key, 12000)
        self.assertEqual(checks.last_rate(key), 12000)
        self.assertIsNone(checks.last_rate("2" * 64))
        self.assertEqual(checks._rates().stat().st_mode & 0o777, 0o600)
        for bad in (-1, 0, None, True, "1", float("nan"), float("inf")):
            checks.remember_rate(key, bad)
        self.assertEqual(checks.last_rate(key), 12000)
        for k in range(35):
            checks.remember_rate(f"{k:064x}", k + 1)
        self.assertEqual(len(json.loads(checks._rates().read_text())), 32)
        self.assertIsNone(checks.last_rate(key))
        self.assertFalse(checks.config_file().exists())
        checks._rates().write_text("unreadable")
        self.assertIsNone(checks.last_rate(key))


if __name__ == "__main__":
    unittest.main()
