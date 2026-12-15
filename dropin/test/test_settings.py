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

    def test_rejects_boot_config_line_injection_and_empty_rotation(self):
        for key, value in (("limine.branding", "BrOS\ntimeout: 0"), ("rotation", [])):
            with self.assertRaises(ValueError):
                settings.validate(key, value)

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
