"""The owner keeps the previous Boot setting when authorization is declined."""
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


if __name__ == "__main__":
    unittest.main()
