"""tools/testguard run python3 -IB bigbro/test/t_mouse_choices.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
from controls import env, lookup, INHERIT
from mouse_choices import mouse
import words as w


class MouseCase(SessionCase):
    def setUp(self):
        super().setUp()
        self.effect = lookup("mouse", "effect")
        self.assertIsNotNone(self.effect)
        self.installed = env.state_dir() / "installed/fluid"
        self.installed.parent.mkdir()
        self.installed.touch()
        slot = patch.object(mouse, "build_has_effects", return_value=True)
        slot.start()
        self.addCleanup(slot.stop)
        self.assertFalse(mouse.plasma.live_allowed())


class Effects(MouseCase):
    def test_unavailable_renderer_and_held_effects_cannot_be_offered(self):
        with patch.object(mouse, "build_has_effects", return_value=False):
            self.assertNotIn("review", self.review("set mouse effect hackerman"))
        for path in (env.state_dir() / "bailed", env.state_dir() / "hold/fluid"):
            path.parent.mkdir(exist_ok=True)
            path.touch()
            self.assertNotIn("review", self.review("set mouse effect hackerman"))
            path.unlink()
        self.assertFalse(mouse.state_file().exists())

    def test_real_effect_store_and_deck_inheritance(self):
        self.assertIs(self.effect.read().stored, INHERIT)
        self.assertEqual(self.effect.read().value, "plasma")
        self.assertEqual(set(self.effect.choices()), set(mouse.catalog()))
        for value in self.effect.choices():
            self.assertIn("image", self.effect.preview(value))
        self.assertFalse(mouse.state_file().exists())
        self.assertFalse(mouse.state_file().with_name("mouse.lock").exists())
        result = self.ask("Turn off the trail behind the pointer.")
        self.assertEqual(result.get("kind"), "result", result)
        self.assertEqual(self.effect.read().stored, "none")
        self.assertIn("effect = none", mouse.conf_path().read_text())
        self.assertEqual(self.ask("put it back")["kind"], "result")
        self.assertIs(self.effect.read().stored, INHERIT)
        self.assertFalse(mouse.conf_path().exists())

    def test_revision_check_and_other_effect_parameters_survive(self):
        mouse.state_file().parent.mkdir(parents=True, exist_ok=True)
        mouse.state_file().write_text(json.dumps(dict(effect="hackerman", params={"dryice": {"density": .5}})))
        card = self.review("set mouse effect sakura")
        self.assertIn("review", card)
        self.owner("bro mouse set effect dryice")
        self.owner("bro mouse set effect hackerman")
        self.assertEqual(self.approve(card)["title"], w.SETTING_STALE)
        self.assertEqual(self.effect.read().stored, "hackerman")
        result = self.ask("Set mouse effect sakura")
        self.assertEqual(result.get("kind"), "result", result)
        self.assertEqual(self.ask("Put it back")["kind"], "result")
        self.assertEqual(mouse.load_state()["params"]["dryice"]["density"], .5)
        self.assertEqual(self.effect.read().stored, "hackerman")


if __name__ == "__main__":
    unittest.main()
