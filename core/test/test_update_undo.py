"""Reversible desktop staging with a real older schema and a simulated package helper."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from contextlib import ExitStack, nullcontext, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core/lib"))
sys.path.insert(0, str(ROOT / "longboard/lib"))
import update
import update_undo
import fixed_release_recovery as recovery

OLD, NEW = "a" * 40, "b" * 40
TAG = "v2026.12.2"
STABLE = {"channel": "stable"}
SUDO_TICKET = update.sudo_ticket


def stage_older(tree):
    # No repository or network access. Keep the current resolver with the
    # target's stricter schema and only decks that the target could load.
    dest = tree / "longboard"
    shutil.copytree(ROOT / "longboard/lib", dest / "lib")
    schema = json.loads((ROOT / "longboard/schema/deck.schema.json").read_text())
    schema["properties"]["motif"]["enum"].remove("blossom")
    schema["properties"]["cursor"]["properties"]["look"]["enum"].remove("crosstalk")
    update.save(dest / "schema/deck.schema.json", schema)
    for name, saved in (("golden-era", "golden-era"), ("hackerman", "root-access")):
        deck = json.loads((ROOT / f"longboard/decks/{name}/deck.json").read_text())
        update.save(dest / f"decks/{saved}/deck.json", deck | {"name": saved})
    hook = dest / "hooks/install"
    update.write(hook, "#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)


class Undo(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        home = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        release = home / "release"
        self.state = home / "state"
        config = home / "config"
        self.paths = update_undo.files(self.state, config)
        self.head = self.system = NEW
        self.installs = []
        self.calls = []
        self.failure = ""
        self.output = stack.enter_context(redirect_stdout(StringIO()))
        stack.enter_context(patch.dict(os.environ, {
            "HOME": str(home), "HYPRBRO_STATE": str(self.state), "HYPRBRO_CONFIG": str(config),
            "HYPRBRO_ROOT": str(ROOT), "HYPRBRO_HYPR": str(home / "hypr"), "HYPRBRO_NO_LIVE": "1",
            "XDG_CONFIG_HOME": str(home / ".config"), "XDG_DATA_HOME": str(home / "data"),
        }))
        stage_older(release / OLD)
        (release / NEW).symlink_to(ROOT)
        (release / "current").symlink_to(NEW)
        update.write(release / "previous", OLD + "\n")
        for name in ["core", "longboard"]:
            update.write(self.state / "installed" / name, "installed\n")
        helper = home / "helper"
        helper.touch()
        for key, value in {
            "HOME": home, "STATE": self.state / "updates", "RELEASE": release,
            "CONFIG": config / "updates", "STATUS": self.state / "status",
            "RECORD": self.state / "updates/releases.json", "FIXED_RECOVERY": helper,
            "sudo_ticket": nullcontext, "ready": lambda: (NEW, NEW), "active_commit": update.active_id,
            "local_head": lambda: self.head, "checkout": lambda name: setattr(self, "head", name),
            "fixed_recovery": self.helper, "install": self.install,
            "installed_display_name": lambda *args: "", "run": self.unexpected,
        }.items():
            stack.enter_context(patch.object(update, key, value))
        for name in ("refresh", "check_tree", "flush_desktop", "require_ready_services", "reconcile_legacy_components"):
            stack.enter_context(patch.object(update, name))
        stack.enter_context(patch.object(update.snapshots, "finish"))
        self.record = {"current": {"commit": NEW, "id": NEW, "tag": TAG, "managed": []},
                       "previous": {"commit": OLD, "id": OLD, "tag": "v2026.12.0", "managed": []}}
        update.save(update.RECORD, self.record)
        update.save(self.paths["overrides"], {"version": 1, "all": {"cursor": {"look": "crosstalk", "lean": 7}},
                                              "decks": {"golden-era": {"motif": "blossom", "window": {"rounding": 20}}}})
        self.ride("gamergirl")
        self.setting = home / "data/hyprbro/customize/windows.json"
        update.write(self.setting, '  {"manual": 17}\n')
        self.before = update_undo.capture(home, self.paths)

    def unexpected(self, *args, **kwargs):
        if args == ("sudo", "-n", "/usr/bin/python3", "-IB",
                    "/var/lib/bros-fixed-release/promotion-runtime/core/lib/promotion_recovery.py", "complete-undo"):
            self.assertEqual(self.system, OLD)
            self.assertNotIn("pending", update.read(update.RECORD, {}))
            return subprocess.CompletedProcess(args, 0)
        self.fail(f"unexpected command: {args}")

    def ride(self, name):
        env = {key: os.environ[key] for key in ("HOME", "PATH", "HYPRBRO_STATE", "HYPRBRO_CONFIG",
                                                "HYPRBRO_ROOT", "HYPRBRO_NO_LIVE")}
        subprocess.run([ROOT / "bin/bro", "deck", "ride", name, "--no-hooks"], check=True,
                       env=env, capture_output=True, timeout=30)

    def helper(self, action, *args, optional=False):
        self.calls.append(action)
        proof = (OLD, NEW, TAG)
        if action == "discover":
            self.assertEqual(args, proof)
            return "42" if self.system == NEW else False
        if action == "verify-active":
            self.assertEqual(args, proof)
            self.assertEqual(self.system, NEW, "the pre-12.2 helper does not implement verify-active")
            return True
        self.assertEqual(action, "restore")
        self.assertEqual(args, ("42", *proof))
        self.assertEqual(self.installs, [OLD])
        self.assertEqual(self.head, OLD)
        self.assertEqual(update.active_id(), NEW)
        if self.failure == "interrupt-before-root":
            raise SystemExit("lost power")
        if self.failure == "root":
            raise update.UpdateError("root switch refused")
        self.system = OLD
        if self.failure == "interrupt-after-root":
            raise SystemExit("lost power")
        return True

    def install(self, ident, components, *, user_only, capture):
        self.assertTrue(user_only and capture)
        self.assertEqual(self.system, NEW)
        self.assertEqual(update.active_id(), NEW)
        self.installs.append(ident)
        if ident == NEW:
            self.ride("current")
            if self.failure == "wrong-look":
                update.save(self.paths["effective"], {"name": "gamergirl", "cursor": {"look": "neon"}})
            return
        self.assertEqual(self.paths["current"].read_text(), "golden-era\n")
        self.assertEqual(update.read(self.paths["overrides"], {})["all"], {"cursor": {"lean": 7}})
        self.assertEqual(update.read(self.paths["overrides"], {})["decks"], {"golden-era": {"window": {"rounding": 20}}})
        self.assertEqual(self.paths["parked"].stat().st_mode & 0o777, 0o600)
        update.save(self.paths["effective"], {"name": "golden-era", "cursor": {"look": "rainbow"}})
        update.save(self.setting, {"manual": 0})
        update.write(self.state / "installed/longboard", "older\n")
        if self.failure == "interrupt":
            raise SystemExit("lost power")
        if self.failure in ("hook", "wrong-look"):
            raise subprocess.CalledProcessError(1, ["bro", "install"])

    def verify_source(self):
        self.assertEqual((self.system, self.head, update.active_id()), (NEW, NEW, NEW))
        self.assertEqual(update.read(update.RECORD, {}), self.record)
        self.assertEqual(update_undo.capture(update.HOME, self.paths), self.before)
        self.assertEqual(self.installs, [OLD, NEW])
        self.assertEqual(self.setting.read_bytes(), b'  {"manual": 17}\n')
        self.assertEqual((self.state / "installed/longboard").read_text(), "installed\n")
        self.assertFalse(update.read(update.RECORD, {}).get("pending"))
        self.assertFalse((update.STATE / "undo-source.json").exists())

    def test_undo_then_reapply(self):
        update.apply(STABLE, "undo")
        self.assertEqual((self.system, self.head, update.active_id()), (OLD, OLD, OLD))
        self.assertEqual(update.read(update.RECORD, {})["undone"], OLD)
        self.assertEqual(update.read(self.paths["parked"], {})["deck"], "gamergirl")
        self.ride("current")
        self.assertEqual(update_undo.choice(update_undo.capture(update.HOME, self.paths)), ("gamergirl", "crosstalk"))
        self.assertEqual(update.read(self.paths["overrides"], {})["decks"]["golden-era"]["motif"], "blossom")
        self.assertFalse(self.paths["parked"].exists())

    def test_explicit_deck_choice_on_frozen_release_keeps_other_settings(self):
        update.apply(STABLE, "undo")
        parked = update.read(self.paths["parked"], {})
        self.assertEqual((parked["deck"], parked["fallback"]), ("gamergirl", "golden-era"))
        # The public 12.0 ride writes this id but cannot clear parked.json.
        update.write(self.paths["current"], "hellfire\n")
        self.ride("current")
        self.assertEqual(update_undo.choice(update_undo.capture(update.HOME, self.paths)), ("hellfire", "crosstalk"))
        self.assertEqual(update.read(self.paths["overrides"], {})["decks"]["golden-era"]["motif"], "blossom")
        self.assertFalse(self.paths["parked"].exists())

    def test_explicit_cursor_choice_survives_reapply(self):
        update.apply(STABLE, "undo")
        override = update.read(self.paths["overrides"], {})
        override["all"]["cursor"]["look"] = "neon"
        update.save(self.paths["overrides"], override)
        self.ride("current")
        self.assertEqual(update.read(self.paths["effective"], {})["cursor"]["look"], "neon")
        self.assertEqual(update.read(self.paths["parked"], {})["overrides"],
                         [{"layer": "all", "path": "cursor.look", "value": "crosstalk"}])

    def test_failed_undo_puts_both_shortcut_files_back(self):
        import shortcut_migrate
        keys = shortcut_migrate.Paths()
        update.write(keys.overrides, "newer")
        def legacy(paths):
            update.write(paths.overrides, "older")
            update.write(paths.return_map, "staged")
        self.failure = "interrupt-before-root"
        with patch.object(shortcut_migrate, "restore_legacy", side_effect=legacy):
            with self.assertRaises(SystemExit):
                update.apply(STABLE, "undo")
            self.assertEqual(keys.overrides.read_text(), "older")
            self.assertTrue(keys.return_map.is_file())
        update.apply(STABLE, "undo")
        self.verify_source()
        self.assertEqual(keys.overrides.read_text(), "newer")
        self.assertFalse(keys.return_map.exists())

    def test_failed_hook_restores_every_setting(self):
        self.failure = "hook"
        with self.assertRaises(update.UpdateError) as caught:
            update.apply(STABLE, "undo")
        self.assertEqual(str(caught.exception), "BrOS couldn't go back to v2026.12.0 and kept you on v2026.12.2. "
                                              "Nothing was changed.")
        self.assertNotIn("restore", self.calls)
        self.verify_source()

    def test_failed_final_system_switch_restores_source(self):
        self.failure = "root"
        with self.assertRaisesRegex(update.UpdateError, "Nothing was changed"):
            update.apply(STABLE, "undo")
        self.assertIn("restore", self.calls)
        self.verify_source()

    def test_source_look_unverified_never_claims_recovery(self):
        self.failure = "wrong-look"
        with self.assertRaisesRegex(update.UpdateError, "Run bro update to finish recovery") as caught:
            update.apply(STABLE, "undo")
        self.assertNotIn("Nothing was changed", str(caught.exception))
        self.assertIn("pending", update.read(update.RECORD, {}))
        self.failure = ""
        update.apply(STABLE, None)
        self.assertNotIn("pending", update.read(update.RECORD, {}))

    def check_warning(self, phase):
        update.save(update.STATUS, {"available": True, "tag": TAG, "summary": "stale cached release"})
        warnings = []
        for args in (["status"], ["status", "--json"], ["check"], ["daily"]):
            with (patch.object(sys, "argv", ["bro-update", *args]),
                  patch.object(update, "signer_fingerprint", return_value="fixture"),
                  redirect_stdout(StringIO()) as output):
                update.main()
            raw = output.getvalue().strip()
            self.assertNotIn("stale cached release", raw)
            if "--json" in args:
                view = json.loads(raw)
                self.assertFalse(view["available"])
                self.assertEqual(view["update"]["version"], "Undo interrupted")
                raw = view["update"]["result"]
            self.assertIn(phase, raw)
            self.assertIn("Run bro update to finish recovery.", raw)
            self.assertNotIn("restored", raw)
            warnings.append(raw)
        self.assertEqual(len(set(warnings)), 1)

    def test_interruption_restores_newer_without_retrying_old_hook(self):
        self.failure = "interrupt"
        with self.assertRaises(SystemExit):
            update.apply(STABLE, "undo")
        self.check_warning("before switching the v2026.12.2 system")
        update.apply(STABLE, None)
        self.verify_source()

    def test_interruption_with_prepared_desktop_recovers_original_settings(self):
        self.failure = "interrupt-before-root"
        with self.assertRaises(SystemExit):
            update.apply(STABLE, "undo")
        self.assertEqual(self.head, OLD)
        self.assertEqual(self.system, NEW)
        update.apply(STABLE, "undo")
        self.verify_source()

    def test_reload_failure_cannot_strand_older_controller_in_pending(self):
        with patch.object(update, "refresh", side_effect=OSError("reload")):
            with self.assertRaisesRegex(update.UpdateError, "Sign out"):
                update.apply(STABLE, "undo")
        self.assertNotIn("pending", update.read(update.RECORD, {}))
        self.assertEqual((self.system, self.head, update.active_id()), (OLD, OLD, OLD))

    def test_interruption_after_system_switch_checks_old_receipt(self):
        self.failure = "interrupt-after-root"
        with self.assertRaises(SystemExit):
            update.apply(STABLE, "undo")
        self.check_warning("system version is unconfirmed")
        self.failure = ""
        update.apply(STABLE, None)
        self.assertEqual(self.calls[-2:], ["discover", "restore"])
        self.assertNotIn("pending", update.read(update.RECORD, {}))
        self.assertFalse((update.STATE / "undo-source.json").exists())
        self.assertEqual(self.installs, [OLD])
        self.assertEqual((self.system, self.head, update.active_id()), (OLD, OLD, OLD))

    def test_pending_retry_asks_for_a_new_ticket_and_survives_declining_once(self):
        self.failure = "interrupt"
        with self.assertRaises(SystemExit):
            update.apply(STABLE, "undo")
        with (patch.object(update, "sudo_ticket", SUDO_TICKET),
              patch.object(sys.stdin, "isatty", return_value=True),
              patch.object(update, "run", side_effect=[subprocess.CompletedProcess([], 1),
                                                        subprocess.CompletedProcess([], 0)]) as command):
            with self.assertRaisesRegex(update.UpdateError, "authorization failed"):
                update.apply(STABLE, None)
            self.assertIn("pending", update.read(update.RECORD, {}))
            update.apply(STABLE, None)
            self.assertEqual([call.args for call in command.call_args_list], [("sudo", "-v"), ("sudo", "-v")])
        self.verify_source()

    def test_failed_pointer_switch_can_complete_without_another_install(self):
        with patch.object(update, "switch_promotion_pointer", side_effect=OSError("switch")):
            with self.assertRaisesRegex(update.UpdateError, "desktop switch did not finish"):
                update.apply(STABLE, "undo")
        self.assertEqual((self.system, update.active_id()), (OLD, NEW))
        update.apply(STABLE, None)
        self.assertEqual(update.active_id(), OLD)
        self.assertEqual(self.installs, [OLD])

    def test_saved_spelling_for_public_predecessor(self):
        update.write(self.paths["current"], "root-access\n")
        update.save(self.paths["overrides"], {"all": {}, "decks": {"root-access": {"motif": "blossom"}}})
        with patch("longboard.deck.saved_id", lambda name: "root-access" if name == "hackerman" else name, create=True):
            changes = update_undo.plan(update.RELEASE / OLD, ROOT)
        self.assertIsNone(changes["fallback"])
        self.assertEqual(changes["leaves"], [{"layer": "decks.hackerman", "path": "motif", "value": "blossom"}])

    def test_wrong_signed_authorization_or_evidence_is_rejected(self):
        auth = {"commit": "c" * 40, "tag": "v2026.12.0"}
        journal = {"phase": "active", "authorization": auth, "active_evidence": {"local": 1}}
        saved = {"database": {"local": 2}, "config": "before"}
        with patch.object(recovery, "active_evidence", return_value={"local": 2, "config": "before"}):
            recovery.verify_restored_generation(journal, journal, update.HOME, saved)
            for changed in ({"phase": "restoring"}, {"authorization": auth | {"commit": OLD}},
                            {"authorization": auth | {"tag": TAG}}):
                with self.assertRaises(ValueError):
                    recovery.verify_restored_generation(journal | changed, journal, update.HOME, saved)
            with self.assertRaises(ValueError):
                recovery.verify_restored_generation(journal, journal, update.HOME, saved | {"config": "after"})


if __name__ == "__main__":
    unittest.main()
