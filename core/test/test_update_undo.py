"""Reversible desktop staging with a real older schema and a simulated package helper."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from contextlib import ExitStack, nullcontext, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core/lib"))
sys.path.insert(0, str(ROOT / "longboard/lib"))
import built_programs
import update
import update_undo
import fixed_release_recovery as recovery

OLD, NEW = "a" * 40, "b" * 40
TAG = "v2026.12.2"
STABLE = {"channel": "stable"}
SUDO_TICKET = update.sudo_ticket
INSTALL = update.install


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
        self.finishes = []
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
            "installed_display_name": lambda *args: "", "run": self.unexpected, "print_finish": self.finish,
        }.items():
            stack.enter_context(patch.object(update, key, value))
        for name in ("refresh", "check_tree", "flush_desktop", "require_ready_services"):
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

    def finish(self, old, new, *, desktop_only=False, restored=False, quiet=False):
        if not quiet:  # A desktop that could not reload says it in its own error instead.
            self.assertEqual(self.output.getvalue().splitlines()[-1], "Rolled back. You're on v2026.12.0 again.")
        self.finishes.append((new, desktop_only, restored, quiet))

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

    def install(self, ident, components, *, user_only, capture, undo_system=None):
        self.assertTrue(user_only and capture)
        self.assertEqual(undo_system, ("42", OLD, NEW, TAG) if ident == OLD else None)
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
            raise subprocess.CalledProcessError(1, ["bro", "install"], output="pacer: build failed")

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
        with patch.object(update_undo, "seconds", return_value=61):
            update.apply(STABLE, "undo")
        self.assertEqual(self.output.getvalue().splitlines()[:3], [
            "Going back to v2026.12.0. This takes about 2 minutes.", "Putting the previous system back…",
            "Rolled back. You're on v2026.12.0 again."])
        self.assertEqual(self.finishes, [(OLD, False, True, False)])
        self.assertEqual((self.system, self.head, update.active_id()), (OLD, OLD, OLD))
        self.assertEqual(update.read(update.RECORD, {})["undone"], OLD)
        self.assertEqual(update.read(self.paths["parked"], {})["deck"], "gamergirl")
        self.ride("current")
        self.assertEqual(update_undo.choice(update_undo.capture(update.HOME, self.paths)), ("gamergirl", "crosstalk"))
        self.assertEqual(update.read(self.paths["overrides"], {})["decks"]["golden-era"]["motif"], "blossom")
        self.assertFalse(self.paths["parked"].exists())

    def test_a_visit_to_the_older_system_sets_newer_settings_aside(self):
        for _ in range(2):  # the second time after a power cut
            update.set_newer_settings_aside({"id": OLD}, {"id": NEW})
            self.assertEqual(self.paths["current"].read_text(), "golden-era\n")
            self.assertEqual(update.read(self.paths["parked"], {})["deck"], "gamergirl")
            self.assertEqual(update.read(self.paths["overrides"], {})["all"], {"cursor": {"lean": 7}})
        self.ride("current")
        self.assertEqual(update_undo.choice(update_undo.capture(update.HOME, self.paths)), ("gamergirl", "crosstalk"))
        self.assertEqual(update.read(self.paths["overrides"], {})["decks"]["golden-era"]["motif"], "blossom")

    def test_frozen_hooks_get_checkpoint_usr_before_system_restore(self):
        # The running Halfpipe has no headers. Even when there are no saved
        # builds the old hook must see stock, with the live pointer unchanged.
        run = subprocess.run
        def stage(command, **options):
            if command[:2] != ["sudo", "-n"]:
                return run(command, **options)
            self.assertEqual(command[2:8], [update.FIXED_RECOVERY, "stage-desktop", OLD, NEW, TAG, "42"])
            args, env = json.loads(options["input"])
            self.assertEqual(args[0], str(update.RELEASE / OLD / "bin/bro"))
            self.assertNotIn("HYPRBRO_UPDATE_SUDO", env)
            self.assertIn("--no-root", args)
            self.assertEqual(env["HYPRBRO_ROOT"], str(update.RELEASE / OLD))
            self.install(OLD, args[-1].split(","), user_only=True, capture=True, undo_system=("42", OLD, NEW, TAG))
            return subprocess.CompletedProcess(command, 0)

        update.save(update.STATE / "undo-failure.json", {"detail": "an earlier attempt"})
        with patch.object(update, "install", INSTALL), patch.object(subprocess, "run", stage):
            update.apply(STABLE, "undo")
        self.assertEqual(self.system, OLD)
        self.assertFalse((update.STATE / "undo-failure.json").exists())

    def test_undo_leaves_no_copy_or_service_of_the_newer_release(self):
        folder = Path(os.environ["XDG_CONFIG_HOME"]) / "systemd/user"
        update.write(folder / "hyprbro-sendd.service", "newer send")
        update.write(folder / "hyprbro-sendd.service.bak-hyprbro-1", "older send")
        update.write(folder / "hyprbro-fit-ready.service", "newer fit")
        update.write(folder / "hyprbro-mine.service.bak-hyprbro-1", "my own edit")
        update.write(folder / "hyprbro-mine.service", "newer")
        install = self.install

        def older(ident, components, **options):
            install(ident, components, **options)
            (folder / "hyprbro-sendd.service").rename(folder / "hyprbro-sendd.service.bak-hyprbro-2")
            update.write(folder / "hyprbro-sendd.service", "older send")

        with patch.object(update, "install", older):
            update.apply(STABLE, "undo")
        self.assertEqual({path.name for path in folder.iterdir()},
                         {"hyprbro-sendd.service", "hyprbro-mine.service", "hyprbro-mine.service.bak-hyprbro-1"})
        self.assertEqual((folder / "hyprbro-sendd.service").read_text(), "older send")

    def saved_module(self, lib, component, commit=OLD):
        stem = update_undo.MODULES[component]
        data = f"module for {commit}".encode()
        name = f"hypr-{stem}-{update.hashlib.sha256(data).hexdigest()[:12]}.so"
        folder = lib / component
        folder.mkdir(parents=True)
        (folder / name).write_bytes(data)
        update.write(folder / "current", name + "\n")
        update.write(folder / "builds", f"{name}\t{commit}\n")
        return folder / name

    def test_saved_module_must_match_file_and_compositor(self):
        lib = self.state / "lib"
        module = self.saved_module(lib, "pacer")
        self.assertEqual(update_undo.stock_build(lib / "pacer", "pacer", OLD), module)
        self.assertIsNone(update_undo.stock_build(lib / "pacer", "pacer", NEW))
        self.assertIsNone(update_undo.stock_build(lib / "pacer", "pacer", None))
        module.write_bytes(module.read_bytes() + b"changed")
        self.assertIsNone(update_undo.stock_build(lib / "pacer", "pacer", OLD))
        module.unlink()
        self.assertIsNone(update_undo.stock_build(lib / "pacer", "pacer", OLD))

    def test_only_the_previous_releases_own_builds_are_reused(self):
        lib, tree = self.state / "lib", self.state / "old"
        for component in ("outline", "notices"):
            update.write(tree / component / "Makefile", "source-hash:\n\t@echo previous-sources\n")
        modules = {name: self.saved_module(lib, name) for name in ("outline", "notices", "bruddy", "kickflip")}
        update.write(lib / "outline/source", "previous-sources\n")
        update.write(lib / "notices/source", "newer-sources\n")
        # The published Pacer hook would trust this record without its file.
        self.saved_module(lib, "pacer").unlink()
        names = ["core", *update_undo.MODULES]

        def found(**options):
            return update_undo.reusable_modules(tree, lib, names, OLD, dict(os.environ), **options)

        self.assertEqual(found(packaged_now=True), {"outline": modules["outline"], "bruddy": modules["bruddy"]})
        self.assertFalse((lib / "pacer/current").exists())
        self.assertTrue((lib / "kickflip/current").exists())
        self.assertEqual(found(packaged_now=False), {"outline": modules["outline"]})
        self.assertEqual(update_undo.reusable_modules(tree, lib, names, NEW, dict(os.environ), packaged_now=True), {})
        self.assertFalse((lib / "kickflip/current").exists())

    def test_reused_module_replaces_the_compile_in_published_makefiles(self):
        tree, build = self.state / "old", self.state / "build"
        update.write(tree / "outline/Makefile", "SO := $(BUILD)/hypr-outline.so\n$(SO):\n\t@echo compiling; exit 1\n"
                     "install: $(SO)\n\t@cp \"$(SO)\" \"$(PREFIX)\"\n")
        module = self.saved_module(self.state / "lib", "outline")
        env = os.environ | {"HYPRBRO_COMPONENT": "outline", "HYPRBRO_ROOT": str(tree)}
        command = [ROOT / "core/lib/undo-build/make", "-s", "-C", tree / "outline", f"BUILD={build}",
                   f"PREFIX={self.state / 'installed.so'}", "install"]
        self.assertEqual(subprocess.run(command, env=env, capture_output=True).returncode, 2)
        subprocess.run(command, env=env | {"BROS_UNDO_outline": str(module)}, check=True, capture_output=True)
        self.assertEqual((self.state / "installed.so").read_bytes(), module.read_bytes())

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
        self.assertEqual(str(caught.exception), "BrOS couldn't go back to v2026.12.0 and kept you on v2026.12.2.")
        self.assertIn("pacer: build failed", update.read(update.STATE / "undo-failure.json", {})["detail"])
        self.assertNotIn("restore", self.calls)
        self.verify_source()

    def test_failed_final_system_switch_restores_source(self):
        self.failure = "root"
        with self.assertRaisesRegex(update.UpdateError, "kept you on v2026.12.2"):
            update.apply(STABLE, "undo")
        self.assertIn("root switch refused", update.read(update.STATE / "undo-failure.json", {})["detail"])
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
            with self.assertRaisesRegex(update.UpdateError, "Restart to finish"):
                update.apply(STABLE, "undo")
        self.assertEqual(self.finishes, [(OLD, False, True, True)])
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



class SavedPrograms(unittest.TestCase):
    """The first update from a published release, and what going back then copies."""

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.lib, self.data, self.state = (self.home / name for name in ("lib", "data", "state"))
        self.old, self.new = (self.lib / "release" / name for name in (OLD, NEW))
        for tree in (self.old, self.new):
            tree.mkdir(parents=True)
        (self.lib / "release/current").symlink_to(OLD)
        update.save(self.state / "updates/releases.json", {
            "current": {"id": OLD}, "pending": {"old": {"id": OLD}, "generation_request": {"commit": NEW}}})
        self.installed = [
            self.data / "hyprbro/drip" / built_programs.ELSEWHERE[name] if name in built_programs.ELSEWHERE
            else self.lib / name for names in built_programs.PROGRAMS.values() for name in names]
        for path in self.installed:
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy("/usr/bin/true", path)
        self.modules = {}
        for name in built_programs.MODULES:
            self.modules[name] = self.lib / name / f"hypr-{name}-0123456789ab.so"
            self.modules[name].write_bytes(name.encode())
            update.write(self.lib / name / "current", self.modules[name].name + "\n")
        self.save()
        for path in self.installed:
            path.write_text("the newer release's program")

    def save(self):
        subprocess.run([sys.executable, "-IB", ROOT / "core/lib/built_programs.py", "save", self.new, self.state,
                        self.lib, self.data], check=True)

    def usable(self, **options):
        return built_programs.usable(self.old, [*built_programs.PROGRAMS, "core"], env=dict(os.environ),
                                     **({"packaged": False, "modules": self.modules} | options))

    def saved(self, name):
        return self.old / built_programs.FOLDER / name

    def test_the_release_before_is_saved_as_it_was(self):
        self.assertEqual(self.usable(), sorted(built_programs.PROGRAMS))
        compiled = update_undo.seconds(self.new, ["arcade"])
        self.assertLess(update_undo.seconds(self.old, ["arcade", "core"]), compiled)
        for names in built_programs.PROGRAMS.values():
            for name in names:
                self.assertEqual(self.saved(name).read_bytes(), Path("/usr/bin/true").read_bytes())
                self.assertTrue(os.access(self.saved(name), os.X_OK))
        # Nothing is saved again once the newer release runs, or by the installer that goes back.
        (self.lib / "release/current").unlink()
        (self.lib / "release/current").symlink_to(NEW)
        self.save()
        self.assertEqual(self.usable(), sorted(built_programs.PROGRAMS))
        self.assertFalse((self.new / built_programs.FOLDER).exists())

    def test_anything_missing_or_changed_is_compiled(self):
        self.saved("arcade/hyprbro-arcade").write_text("altered")
        self.saved("fluid/fxbook").unlink()
        self.saved("zone/hyprbro-zone").unlink()
        self.saved("zone/hyprbro-zone").symlink_to("/usr/bin/true")
        self.modules["bruddy"].write_text("another build")
        left = set(built_programs.PROGRAMS) - {"arcade", "fluid", "zone", "bruddy"}
        self.assertEqual(self.usable(), sorted(left))
        # A compositor with its own modules needs no saved one.
        self.assertEqual(self.usable(packaged=True, modules={}), sorted(left | {"bruddy"}))
        self.saved(built_programs.RECORD).write_text("{")
        self.assertEqual(self.usable(), [])
        shutil.rmtree(self.old / built_programs.FOLDER)
        self.assertEqual(self.usable(), [])

    def test_a_program_without_its_library_is_compiled(self):
        source = self.home / "part.c"
        source.write_text("int part(void) { return 0; }\nint main(void) { return part(); }\n")
        library, program = self.home / "libpart.so", self.lib / "rain/rain"
        subprocess.run(["cc", "-shared", "-fPIC", source, "-o", library], check=True)
        program.unlink()
        subprocess.run(["cc", source, "-Wl,--no-as-needed", library, "-o", program], check=True)
        self.save()
        self.assertIn("rain", self.usable())
        library.unlink()
        self.assertNotIn("rain", self.usable())

    def test_an_edited_program_is_not_saved(self):
        manifest = self.state / "manifest/arcade.tsv"
        update.write(manifest, f"{'0' * 64}\tfile\t{self.lib / 'arcade/hyprbro-arcade'}\n")
        self.save()
        self.assertEqual(self.usable(), sorted(built_programs.PROGRAMS.keys() - {"arcade"}))

    def test_published_installers_hand_the_programs_to_their_hooks(self):
        # Every published installer clears the setting for itself first.
        hook = self.old / "hook"
        update.write(hook, '#!/usr/bin/env bash\necho "$HYPRBRO_COMPONENT ${BROS_DESKTOP_CACHE:-compiles}"\n')
        hook.chmod(0o755)
        installer = self.old / "bin/bro"
        update.write(installer, "#!/usr/bin/env bash\nunset BROS_DESKTOP_CACHE\n"
                     f"for name in arcade fluid fit; do HYPRBRO_COMPONENT=$name '{hook}'; done\n")
        installer.chmod(0o755)
        self.saved("fluid/fxbook").unlink()
        env = os.environ | {"HYPRBRO_ROOT": str(self.old), "HYPRBRO_LIB": str(self.lib)}
        command = [str(installer), "install", "--only", "arcade,fluid,fit"]
        result = subprocess.run([sys.executable, "-IB", ROOT / "core/lib/update_undo.py", "--install"],
                                input=json.dumps([command, env]), text=True, capture_output=True, check=True)
        self.assertEqual(result.stdout.splitlines(),
                         [f"arcade {self.old / built_programs.FOLDER}", "fluid compiles", "fit compiles"])

    def test_the_older_releases_pointers_are_drawn_after_the_rest(self):
        # 12.4's fit.sh and hook, with a pointer builder that writes down what it was asked for.
        icons, later, make = self.home / "icons", self.home / "later", self.home / "fit/cursors/make.py"
        said = self.home / "said"
        update.write(make, f"import sys\nprint(*sys.argv[1:], file=open('{said}', 'a'))\n")
        hook = self.home / "hook"
        update.write(hook, f"""set -euo pipefail
fit_cursor_target() {{ echo "HyprBro-Rainbow 48 $1"; }}
FIT_ICONS={icons}
[[ $(nice -n 10 echo icons) == icons ]]
nice -n 10 python3 "{make}" ensure --mode sync --level "$HYPRBRO_SEND" || exit 1
""")
        with patch.dict(os.environ, BROS_POINTERS_LATER=str(later), HYPRBRO_SEND="full-send"):
            env = os.environ | update_undo.recovery_builds(self.old, [])

            def drawn(component):
                later.unlink(missing_ok=True)
                update.write(said, "")
                subprocess.run(["bash", hook], env=env | {"HYPRBRO_COMPONENT": component}, check=True)
                return said.read_text().splitlines()

            everything = ["ensure --mode sync --level full-send"]
            self.assertEqual(drawn("core"), everything)
            self.assertFalse(later.exists())
            # Without a pointer to stay on screen, the one in use is drawn at once.
            self.assertEqual(drawn("fit"), ["ensure --mode target --level full-send"])
            update.write(icons / "HyprBro-Rainbow/manifest.hl", "whole")
            self.assertEqual(drawn("fit"), [])
            import promotion_login
            promotion_login.draw_pointers(later, env)
            self.assertEqual(said.read_text().splitlines(), everything)
            self.assertFalse(later.exists())
        self.assertNotIn("BASH_ENV", update_undo.recovery_builds(self.old, []))

    def test_every_program_a_hook_can_copy_is_saved(self):
        named = set()
        for hook in ROOT.glob("*/hooks/install"):
            for folder, names in re.findall(r"BROS_DESKTOP_CACHE\"?/([a-z]+)/(\{[^}]+\}|[\w.-]+)", hook.read_text()):
                if folder not in ("outline", "showoff"):
                    named |= {f"{folder}/{name}" for name in names.strip("{}").split(",")}
        self.assertEqual(named, {name for names in built_programs.PROGRAMS.values() for name in names}
                         | set(built_programs.MODULES.values()))


if __name__ == "__main__":
    unittest.main()
