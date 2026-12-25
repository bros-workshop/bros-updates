"""The owner keeps the previous Boot setting when authorization is declined."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import settings


class SettingsTest(unittest.TestCase):
    def test_retired_handover_migrates_only_the_local_hold_once(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {
            "HYPRBRO_CONFIG": temp, "DROPIN_SETTINGS_FILE": str(Path(temp) / "dropin.json"),
            "HYPRBRO_NO_LIVE": "1",
        }), patch("settings.subprocess.run") as run:
            config = Path(temp) / "dropin.json"
            migrate = lambda: settings.edit({}, apply_boot=False, migrate=True)
            self.assertFalse(migrate())
            self.assertFalse(config.exists())
            before = {"plymouth": "verbose", "rotation": ["verbose", "torus"],
                      "handover": "retain", "entrance_duration": 2.3, "extra": {"other": True}}
            config.write_text(json.dumps(before))
            self.assertEqual(settings.load_deck()["dropin"]["handover"], "plain")
            self.assertTrue(migrate())
            self.assertEqual(json.loads(config.read_text()), before | {"handover": "plain"})
            inode = config.stat().st_ino
            self.assertFalse(migrate())
            self.assertEqual(config.stat().st_ino, inode)
            for value in ("finish", "future", "plain"):
                config.write_text(json.dumps(before | {"handover": value}))
                original = config.read_bytes()
                self.assertFalse(migrate())
                self.assertEqual(config.read_bytes(), original)
            config.write_text("{")
            with self.assertRaises(ValueError):
                migrate()
            self.assertEqual(config.read_text(), "{")
            config.unlink()
            target = Path(temp) / "personal.json"
            target.write_text(json.dumps(before))
            config.symlink_to(target)
            self.assertFalse(migrate())
            self.assertTrue(config.is_symlink())
            self.assertEqual(json.loads(target.read_text()), before)
            run.assert_not_called()

    def test_legacy_deck_never_reenables_a_splash_hold(self):
        with tempfile.TemporaryDirectory() as temp:
            deck = Path(temp) / "deck.json"
            for value, expected in (("retain", "plain"), ("plain", "plain"), ("finish", "finish"),
                                    ("other", "plain"), (None, "plain")):
                deck.write_text(json.dumps({"dropin": {"handover": value}}))
                self.assertEqual(settings.load_deck(deck, include_local=False)["dropin"]["handover"], expected)
            self.assertEqual(settings.validate("handover", "retain"), "plain")
            self.assertEqual(settings.validate("handover", "finish"), "finish")
            with self.assertRaises(ValueError):
                settings.validate("handover", "other")

    def test_apply_cancellation_never_publishes_staged_settings(self):
        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp) / "dropin.json"
            before = '{"limine": {"style": "neon"}}'
            config.write_text(before)

            def decline(command, *, env):
                self.assertEqual(command[1:], ["apply", "--dry-run"])
                staged = Path(env["DROPIN_APPLY_SETTINGS"])
                self.assertEqual(json.loads(staged.read_text()), {"limine": {"style": "minimal"}})
                self.assertEqual(config.read_text(), before)
                return subprocess.CompletedProcess(command, 1)

            with patch.dict(os.environ, {"HYPRBRO_CONFIG": temp, "HYPRBRO_NO_LIVE": "1"}):
                with patch("settings.subprocess.run", side_effect=decline):
                    with self.assertRaisesRegex(ValueError, "not saved"):
                        settings.edit({"limine.style": "minimal"}, apply_boot=True)
            self.assertEqual(config.read_text(), before)
            self.assertEqual(sorted(Path(temp).iterdir()), [config])

    def test_resetting_the_whole_page_asks_once_and_keeps_the_rest(self):
        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp) / "dropin.json"
            config.write_text(json.dumps({"limine": {"style": "minimal", "timeout": 4}, "greeter": False,
                                          "entrance_duration": 3, "extra": True}))
            with patch.dict(os.environ, {"HYPRBRO_CONFIG": temp, "HYPRBRO_NO_LIVE": "1",
                                         "HYPRBRO_DECK": str(Path(temp) / "deck.json")}):
                done = subprocess.CompletedProcess([], 0)
                with patch("settings.subprocess.run", return_value=done) as run, patch("builtins.print"):
                    settings.main("unset", "all")
                    settings.main("unset", "all")
            self.assertEqual(json.loads(config.read_text()), {"extra": True})
            self.assertEqual([call.args[0][1:] for call in run.call_args_list], [["apply", "--dry-run"], [
                str(Path(temp) / "deck.json")]])
            page = json.loads((settings.COMPONENT / "customize/boot.json").read_text())
            self.assertEqual(page["reset"], ["bro", "boot", "unset", "all"])

    def test_rejects_boot_config_line_injection_and_empty_rotation(self):
        for key, value in (("limine.branding", "BrOS\ntimeout: 0"), ("rotation", [])):
            with self.assertRaises(ValueError):
                settings.validate(key, value)

    def test_startup_menu_choices(self):
        for asked, saved in (("system", None), ("skip", None), (None, None), ("always", 0), (0, 0), ("wait", -1),
                             (-1, -1), ("7", 7)):
            self.assertEqual(settings.validate("limine.timeout", asked), saved)
        for bad in ("never", True, 1000, [], "4\nskip_menu: no"):
            with self.assertRaises(ValueError):
                settings.validate("limine.timeout", bad)

    def test_splash_edit_applies_only_plymouth_and_off_applies_handover(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {
            "HYPRBRO_CONFIG": temp, "HYPRBRO_DECK": str(Path(temp) / "absent"),
            "HYPRBRO_NO_LIVE": "1", "DROPIN_SETTINGS_FILE": str(Path(temp) / "dropin.json"),
        }), patch("settings.subprocess.run") as run:
            run.return_value.returncode = 0
            for change, stages in (
                ({"plymouth": "verbose"}, ["--only", "plymouth"]),
                ({"rotation": ["torus", "verbose"]}, ["--only", "plymouth"]),
                ({"plymouth": "off"}, []),
                ({"plymouth": "torus"}, []),
            ):
                run.reset_mock()
                settings.edit(change, apply_boot=True)
                self.assertEqual(run.call_args_list[0].args[0][1:], ["apply", *stages, "--dry-run"])
                saved = json.loads((Path(temp) / "dropin.json").read_text())
                for key, value in change.items():
                    self.assertEqual(saved[key], value)


if __name__ == "__main__":
    unittest.main()
