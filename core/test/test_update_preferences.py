"""Release preferences use synthetic storage and never update a desktop."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import update


class Preferences(unittest.TestCase):
    def test_package_display_keeps_signed_names(self):
        for name, label in (("cachyos-fish-config", "fish config"), ("linux-cachyos", "Linux kernel"),
                            ("linux-cachyos-lts", "Linux kernel (long-term)"), ("some-app", "some-app")):
            entry = {"name": name, "version": "1.0"}
            self.assertEqual(update.package_label(entry), label + " 1.0")
            self.assertEqual(entry["name"], name)

    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = home / "config/config.json"
        state = home / "state"
        self.enterContext(patch.multiple(update, HOME=home, CONFIG=self.settings.parent, STATE=state,
                                         RECORD=state / "releases.json", STATUS=state / "status.json",
                                         TRUST=home / "trust", SHIPPED_TRUST=home / "missing", RELEASE=home / "lib"))
        self.source = "https://source.invalid/release.git"
        self.enterContext(patch.object(update, "installed_origin", return_value=self.source))
        self.enterContext(patch.object(update, "run", side_effect=AssertionError("unexpected external operation")))
        self.enterContext(patch.dict(os.environ, {"HYPRBRO_NO_LIVE": "1"}))
        self.marker = {"nearby": True}
        update.save(self.settings, self.marker)

    def cli(self, *args):
        with patch.object(sys, "argv", ["bro update", *args]), redirect_stdout(StringIO()) as output:
            update.main()
        return output.getvalue()

    def test_defaults_and_personal_matches(self):
        for key, value, reset in (("auto", "off", "default"), ("channel", "stable", "default"),
                                  ("source", self.source, "inherit")):
            with self.subTest(key=key):
                status = json.loads(self.cli("status", "--json"))
                self.assertFalse(status["_overrides"]["update." + key])
                self.cli(key, value)
                status = json.loads(self.cli("status", "--json"))
                self.assertTrue(status["_overrides"]["update." + key])
                self.assertEqual(status["update"][key], value)
                self.cli(key, reset)
                self.assertEqual(update.saved_settings(), self.marker)

    def test_restore_migration_retains_owner(self):
        owner = "a" * 40
        saved = self.marker | {"source": self.source, "source_managed_by": owner}
        update.save(self.settings, saved)
        update.save(update.RECORD, {"current": {"source_migration": {"release": {"commit": owner}}}})
        prior = json.loads(self.cli("status", "--json"))
        self.cli("source", self.source)
        self.assertTrue(update.saved_settings()["source_override"])
        self.cli("source", "--restore", json.dumps(prior["_source_record"]))
        self.assertEqual(update.saved_settings(), saved)
        with self.assertRaises(update.UpdateError):
            self.cli("source", "--restore", json.dumps({"source": self.source, "source_managed_by": "b" * 40}))
        self.assertEqual(update.saved_settings(), saved)

    def test_rejected_timer_write_restores_prior_schedule(self):
        with (patch.object(update, "run") as calls, patch.dict(os.environ, {"HYPRBRO_NO_LIVE": "0"}),
              patch.object(update, "save", side_effect=OSError("full"))):
            calls.return_value.returncode = 1
            with self.assertRaises(OSError):
                self.cli("auto", "on")
        self.assertEqual(calls.call_args.args, ("systemctl", "--user", "disable", "--now", "hyprbro-update.timer"))
        self.assertEqual(update.saved_settings(), self.marker)

    def test_offline_source_allows_timer_shutdown_but_not_enrollment(self):
        gone = str(update.HOME / "absent")
        update.save(self.settings, self.marker | {"auto": True, "source": gone})
        self.assertTrue(json.loads(self.cli("status", "--json"))["auto"])
        self.cli("auto", "off")
        self.assertEqual(update.saved_settings(), self.marker | {"auto": False, "source": gone})
        with self.assertRaisesRegex(update.UpdateError, "does not exist"):
            self.cli("source", gone)
        with patch.dict(os.environ, {"HYPRBRO_NO_LIVE": "0"}), self.assertRaises(update.UpdateError):
            update.saved_settings()

    def test_timer_setup_failure_leaves_choice_unchanged(self):
        for failure in (OSError("bad path"), update.subprocess.CalledProcessError(1, ["a/private/path"])):
            with self.subTest(failure=failure), patch.object(update, "run", side_effect=failure) as calls:
                with self.assertRaisesRegex(update.UpdateError, "^Could not prepare automatic checks") as raised:
                    self.cli("auto", "on")
                self.assertNotIn("path", str(raised.exception))
                self.assertEqual(calls.call_count, 1)
                self.assertEqual(update.saved_settings(), self.marker)

    def test_reading_a_source_never_enrolls_trust(self):
        update.SHIPPED_TRUST.write_text("synthetic baseline")
        with self.assertRaisesRegex(update.UpdateError, "No BrOS release signing key"):
            update.verify_origin_tag("a" * 40, "v2026.12.2", "b" * 40, enroll=False)
        self.assertFalse(update.TRUST.exists())
        update.require_trust()
        self.assertEqual(update.TRUST.read_text(), "synthetic baseline")

    def test_status_and_studio_source_use_read_only_origin(self):
        with patch.object(update, "installed_origin", return_value=self.source) as origin:
            self.cli("status", "--json")
            origin.assert_called_once_with(archive=False)
            origin.reset_mock()
            self.cli("source", "--preference", "default")
            origin.assert_called_once_with(archive=False)
            self.assertFalse(update.TRUST.exists())

    def test_bad_settings_never_look_automatic(self):
        for damaged in ({"auto": "false"}, {"channel": 1}, {"source": "bad"}, []):
            update.save(self.settings, damaged)
            for operation in (("status", "--json"), ("auto", "off")):
                with self.assertRaises(update.UpdateError):
                    self.cli(*operation)
            self.assertEqual(update.read(self.settings, {}), damaged)


if __name__ == "__main__":
    unittest.main()
