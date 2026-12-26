"""Exercise one administrator authorization with the real helper pipe."""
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import update
import boot_identity


OLD = "a" * 40
NEW = "b" * 40
TAG = "v2026.12.2"
CANDIDATE = {"commit": NEW, "tag": TAG, "tag_object": "c" * 40, "packages": None}
CHECKPOINT = "55"
NOTES = "Verified generation notes"
FINISH = "The finish line."
UID = 1000

# Start the actual signed apply entry point on an ordinary Python pipe. All
# root-side system operations and UID/ownership checks use fixture adapters.
HELPER = """
from pathlib import Path
import os
import pwd
import runpy
import signal
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

_, entry, private, tag, commit, previous, uid, receipt, outcome = sys.argv
def log(message):
    with Path(receipt).open("a") as stream:
        stream.write(message + "\\n")

def prepare(work, selected_tag, candidate, predecessor, caller):
    assert (work, selected_tag, candidate, predecessor, caller) == (
        Path(private), tag, commit, previous, int(uid))
    if outcome == "changed":
        print('BROS_STARTUP ["Use /dev/vda5?", "' + 'a' * 64 + '"]', flush=True)
        assert sys.stdin.readline(80) == "a" * 64 + "\\n"
    if outcome == "refused":
        raise ValueError("Fixture release refused")
    if outcome == "stopped":
        raise KeyboardInterrupt
    log("system-prepared")
    if outcome == "early-signal":
        os.kill(os.getpid(), signal.SIGTERM)
    return "55"

def recover(number, caller, *, predecessor, transition):
    assert (number, caller, predecessor, transition) == ("55", int(uid), previous, (commit, tag))
    log("system-restore")
    return outcome != "restore-fails"

class Input:
    def readline(self, limit):
        line = input_pipe.readline(limit)
        log("verdict:" + (line.strip() or "eof"))
        if outcome == "late-error":
            raise RuntimeError("Fixture late helper error")
        if outcome == "late-signal":
            os.kill(os.getpid(), signal.SIGTERM)
        return line

def read_desktop(*args, **kwargs):
    assert args[0][0] == "/usr/bin/head"
    return b'{"pending":true}'

def owned_fixture(path):
    return SimpleNamespace(st_uid=0, st_mode=real_lstat(path).st_mode)

input_pipe = sys.stdin
real_lstat = Path.lstat
sys.argv = [entry, "--apply-generation", private, tag, commit, previous]
apply_fixture = SimpleNamespace(apply=None, authorize_desktop=None, prepare_successor=prepare)
recovery_fixture = SimpleNamespace(STATE=Path(private), recover=recover, read=lambda _: {
    "phase": "active", "authorization": {"tag": "v2026.12.1", "commit": previous},
})
with (patch.dict(sys.modules, {"fixed_release_apply": apply_fixture, "fixed_release_recovery": recovery_fixture}),
      patch.dict(os.environ, {"SUDO_UID": uid}),
      patch.object(os, "geteuid", return_value=0),
      patch.object(Path, "lstat", owned_fixture),
      patch.object(pwd, "getpwuid", return_value=SimpleNamespace(pw_dir=private, pw_gid=0)),
      patch.object(subprocess, "check_output", side_effect=read_desktop),
      patch.object(sys, "stdin", Input())):
    runpy.run_path(entry, run_name="__main__")
"""


class GenerationProtocol(unittest.TestCase):
    def run_update(self, outcome="ok"):
        with tempfile.TemporaryDirectory(prefix="fixed-generation-protocol-") as temporary:
            base = Path(temporary)
            record = base / "releases.json"
            receipt = base / "receipt"
            install_helper = base / "installed"
            install_helper.touch()
            runtime = base / "private/runtime"
            (runtime / "core/lib").mkdir(parents=True)
            runtime.parent.chmod(0o700)
            entry = runtime / "apply.py"
            source = Path(__file__).resolve().parents[1] / "libexec/bro-fixed-release.py"
            shutil.copyfile(source, entry)
            old = {"commit": OLD, "id": OLD, "tag": "v2026.12.1", "tag_object": "d" * 40}
            update.save(record, {"current": old})
            real_popen = subprocess.Popen
            processes = []

            def log(message):
                with receipt.open("a") as stream:
                    stream.write(message + "\n")

            def pack(candidate, bundle):
                self.assertEqual(candidate, CANDIDATE)
                bundle.write_bytes(b"simulated verified bundle input")

            def root_call(*command, **kwargs):
                self.assertEqual(command, ("/usr/bin/sudo", "-k"))
                log("clear-ticket")
                return subprocess.CompletedProcess(command, 0)

            def start(command, **kwargs):
                self.assertEqual(command[:5], ("/usr/bin/sudo", "-k", "-n", install_helper, "--apply-generation"))
                self.assertEqual(command[6:], (TAG, NEW, OLD))
                self.assertEqual((Path(command[5]) / "release.bundle").read_bytes(), b"simulated verified bundle input")
                self.assertTrue((Path(command[5]) / "startup-review").is_file())
                log("start-helper")
                if outcome.startswith("sudo: "):
                    process = real_popen(["/bin/sh", "-c", 'printf "%s\\n" "$1" >&2; exit 1', "-", outcome], **kwargs)
                    processes.append(process)
                    return process
                process = real_popen([sys.executable, "-IB", "-c", HELPER, entry, runtime.parent,
                                      TAG, NEW, OLD, str(UID), receipt, outcome], **kwargs)
                processes.append(process)
                return process

            def git(*args, **kwargs):
                if args == ("show", f"{NEW}:core/update/fixed-release.json"):
                    return subprocess.CompletedProcess(args, 0, json.dumps({"minimum_base": 1}))
                self.assertIn(args[0], ("symbolic-ref", "update-ref"))
                return subprocess.CompletedProcess(args, 0, "")

            def install(ident, components, *, user_only):
                self.assertEqual((ident, components, user_only), (NEW, ["core"], True))
                self.assertEqual(update.read(record, {})["pending"]["snapshot"], CHECKPOINT)
                log("desktop-install")
                if outcome in ("desktop-fails", "restore-fails"):
                    raise OSError("simulated desktop install failure")

            def staged_outputs(action, *args):
                log(action)

            def recover(saved, *, system_restored):
                self.assertTrue(system_restored)
                self.assertEqual(saved["pending"]["snapshot"], CHECKPOINT)
                self.assertTrue(receipt.read_text().endswith("system-restore\n"))
                log("desktop-restore")
                update.save(record, {"current": old})

            def readiness(*, restart):
                if outcome == "service-fails":
                    self.assertTrue(restart)
                    self.assertNotIn("pending", update.read(record, {}))
                    self.assertEqual(processes[0].returncode, 0)
                    self.assertTrue(receipt.read_text().endswith("verdict:commit\n"))
                    log("service-readiness")
                    return True
                return False

            def finish(*args, **choices):
                self.assertEqual((args, choices), ((OLD, NEW), {"desktop_only": False, "quiet": False}))
                print(FINISH)

            def unexpected(*args, **kwargs):
                self.fail("Generation requested another administrator authorization")

            with ExitStack() as patches:
                for key, value in {
                    "HOME": base, "STATE": base, "RELEASE": base / "release", "RECORD": record,
                    "STATUS": base / "status", 
                    "FIXED_VERIFIER": install_helper, "run": root_call, "git": git, "pack_desktop_tag": pack,
                    "ready": lambda: (OLD, OLD), "fixed_runtime_present": lambda: True,
                    "available": lambda *a, **kw: CANDIDATE | {"release_notes": {TAG: NOTES}},
                    "pending_packages": lambda _: [],
                    "installed_components": lambda: ["core"], "check_tree": lambda *a, **kw: None,
                    "stage": lambda *a, **kw: NEW, "managed_paths": lambda _: [],
                    "checkout": lambda _: None, "flip": lambda *a, **kw: log("desktop-flip"),
                    "install": install, "refresh": lambda **kw: log("desktop-refresh"),
                    "component_plan": lambda *a, **kw: {},
                    "staged_outputs": staged_outputs, "recover": recover, "verify_services": readiness,
                    "flush_desktop": lambda: log("desktop-durable"), "print_finish": finish,
                    "fixed_recovery": unexpected, "sudo_ticket": unexpected,
                }.items():
                    patches.enter_context(patch.object(update, key, value))
                patches.enter_context(patch.object(update.subprocess, "Popen", side_effect=start))
                patches.enter_context(patch.object(update.sys, "stdin", StringIO()))
                patches.enter_context(patch.dict(update.os.environ, {"HYPRBRO_NO_LIVE": "1", "SUDO_ASKPASS": ""}))
                output = patches.enter_context(redirect_stdout(StringIO()))
                if outcome in ("ok", "changed"):
                    patches.enter_context(patch.object(boot_identity, "confirm", return_value=True))
                    update.apply({"channel": "stable"}, TAG)
                    self.assertLess(output.getvalue().index(NOTES), output.getvalue().index("Saved Snapper"))
                    self.assertEqual(output.getvalue().count(NOTES), 1)
                    self.assertEqual(output.getvalue().splitlines()[-1], FINISH)
                elif outcome == "service-fails":
                    with self.assertRaisesRegex(update.UpdateError, "The release is installed"):
                        update.apply({"channel": "stable"}, TAG)
                    self.assertNotIn("BrOS is now on", output.getvalue())
                else:
                    pattern = {"desktop-fails": "Restored the previous BrOS release",
                               "refused": "Fixture release refused", "stopped": "^Update stopped. BrOS is as it was before.$",
                               "sudo: a password is required": "^Administrator authorization failed.$"}.get(outcome, "Run bro update undo to retry")
                    with self.assertRaisesRegex(update.UpdateError, pattern):
                        update.apply({"channel": "stable"}, TAG)
                status = {"restore-fails": 6, "late-error": 6, "refused": 4, "stopped": 4,
                          "early-signal": -15, "late-signal": -15}.get(outcome, int(outcome.startswith("sudo: ")))
                self.assertEqual([process.returncode for process in processes], [status])
                return receipt.read_text().splitlines(), update.read(record, {})

    def test_success_commits_after_desktop_work_using_one_helper(self):
        events, record = self.run_update()
        self.assertEqual(events, ["clear-ticket", "start-helper", "system-prepared", "capture",
                                  "desktop-install", "desktop-flip", "desktop-refresh", "seal", "desktop-durable", "verdict:commit"])
        self.assertEqual(record["current"]["commit"], NEW)
        self.assertNotIn("pending", record)

    def test_repin_and_commit_use_the_same_authorization(self):
        events, record = self.run_update("changed")
        self.assertEqual(events.count("start-helper"), 1)
        self.assertIn("verdict:" + "a" * 64, events)
        self.assertEqual(events[-1], "verdict:commit")
        self.assertEqual(record["current"]["commit"], NEW)

    def test_service_failure_leaves_a_committed_generation(self):
        events, record = self.run_update("service-fails")
        self.assertEqual(events[-4:], ["seal", "desktop-durable", "verdict:commit", "service-readiness"])
        self.assertEqual(record["current"]["commit"], NEW)
        self.assertNotIn("pending", record)

    def test_desktop_failure_closes_pipe_and_one_helper_restores_system(self):
        events, record = self.run_update("desktop-fails")
        self.assertEqual(events, ["clear-ticket", "start-helper", "system-prepared", "capture",
                                  "desktop-install", "verdict:eof", "system-restore", "desktop-restore"])
        self.assertEqual(record["current"]["commit"], OLD)
        self.assertNotIn("pending", record)

    def test_status_six_retains_pending_request_without_claiming_restore(self):
        events, record = self.run_update("restore-fails")
        self.assertEqual(events, ["clear-ticket", "start-helper", "system-prepared", "capture",
                                  "desktop-install", "verdict:eof", "system-restore"])
        self.assertEqual(record["pending"]["generation_request"], {"tag": TAG, "commit": NEW})
        self.assertEqual(record["pending"]["snapshot"], CHECKPOINT)
        self.assertEqual(record["current"]["commit"], OLD)

    def test_late_status_six_reinstates_the_pending_request(self):
        events, record = self.run_update("late-error")
        self.assertEqual(events[-3:], ["seal", "desktop-durable", "verdict:commit"])
        self.assertEqual(record["pending"]["generation_request"], {"tag": TAG, "commit": NEW})
        self.assertEqual(record["pending"]["snapshot"], CHECKPOINT)
        self.assertEqual(record["current"]["commit"], OLD)

    def test_signal_preserves_recovery_before_and_after_checkpoint(self):
        for outcome, number in (("early-signal", None), ("late-signal", CHECKPOINT)):
            with self.subTest(outcome=outcome):
                events, record = self.run_update(outcome)
                self.assertNotIn("desktop-restore", events)
                self.assertEqual(record["pending"]["snapshot"], number)
                self.assertEqual(record["pending"]["generation_request"], {"tag": TAG, "commit": NEW})
                self.assertEqual(record["current"]["commit"], OLD)

    def test_confirmed_refusal_does_not_leave_a_pending_request(self):
        for outcome in ("refused", "stopped"):
            with self.subTest(outcome=outcome):
                events, record = self.run_update(outcome)
                self.assertEqual(events, ["clear-ticket", "start-helper"])
                self.assertNotIn("pending", record)
                self.assertEqual(record["current"]["commit"], OLD)

    def test_wrong_or_canceled_password_does_not_leave_a_pending_request(self):
        _, record = self.run_update("sudo: a password is required")
        self.assertEqual(record, {"current": record["current"]})
        # Sudo can also complain and still start the helper.
        _, record = self.run_update("sudo: unable to resolve host pc\nThe checkpoint is unconfirmed.")
        self.assertEqual(record["pending"]["generation_request"], {"tag": TAG, "commit": NEW})


class ComponentBookkeeping(unittest.TestCase):
    def test_component_deactivation_stops_only_owned_user_services(self):
        with tempfile.TemporaryDirectory(prefix="fixed-generation-service-") as temporary, ExitStack() as stack:
            home = Path(temporary)
            state = home / "state"
            units = home / ".config/systemd/user"
            wants = units / "graphical-session.target.wants"
            for path in (state / "manifest", state / "installed", wants):
                path.mkdir(parents=True)
            unit = units / "hyprbro-bruddy.service"
            shared = units / "shared.service"
            invalid = units / "invalid*.service"
            activation = wants / unit.name
            shared_activation = wants / shared.name
            external_activation = wants / "somebody-elses.service"
            for path in (unit, shared, invalid):
                path.write_text("[Service]\n")
            for path in (activation, shared_activation, external_activation):
                path.symlink_to(f"../{path.name}")
            checksum = update.hashlib.sha256(unit.read_bytes()).hexdigest()
            rows = [(checksum, "file", path) for path in (unit, shared, invalid)]
            rows += [(path.readlink(), "link", path) for path in (activation, shared_activation, external_activation)]
            (state / "manifest/bruddy.tsv").write_text("".join(f"{sha}\t{kind}\t{path}\n" for sha, kind, path in rows))
            (state / "manifest/retained.tsv").write_text(f"../{shared.name}\tlink\t{shared_activation}\n")
            registry = state / "installed/bruddy"
            registry.touch()
            (state / "installed/retained").touch()
            stack.enter_context(patch.multiple(update, HOME=home, STATE=state / "updates"))
            stack.enter_context(patch.dict(os.environ, {"XDG_CONFIG_HOME": str(home / ".config"),
                                                        "HYPRBRO_NO_LIVE": "0", "HYPRBRO_NO_SYSTEMCTL": "0",
                                                        "HYPRBRO_DRY_RUN": "0"}))

            calls = []
            interrupted = True

            def systemctl(*command, check, timeout):
                self.assertEqual(command[:3], ("systemctl", "--user", "--no-ask-password"))
                self.assertFalse(check)
                self.assertEqual(timeout, 5)
                calls.append(command[3:])
                if command[3] == "stop":
                    self.assertEqual(command[4:], ("--", unit.name))
                    self.assertEqual(unit.exists(), interrupted)
                    if not interrupted:
                        raise subprocess.TimeoutExpired(command, timeout)
                else:
                    self.assertEqual(command[3:], ("daemon-reload",))
                    self.assertFalse(unit.exists())
                    self.assertFalse(activation.is_symlink())
                    if interrupted:
                        raise KeyboardInterrupt
                return subprocess.CompletedProcess(command, 0)

            with patch.object(update, "run", side_effect=systemctl):
                with self.assertRaises(KeyboardInterrupt):
                    update.remove_components(["bruddy"])
                self.assertTrue(registry.exists())
                self.assertTrue(shared.exists())
                self.assertTrue(shared_activation.is_symlink())
                self.assertFalse(external_activation.is_symlink())
                for guard in ("HYPRBRO_NO_LIVE", "HYPRBRO_NO_SYSTEMCTL"):
                    with patch.dict(os.environ, {guard: "1"}):
                        update.remove_additions(["bruddy"], [str(shared_activation)], deactivate=True)
                interrupted = False
                update.remove_components(["bruddy"])
            self.assertFalse(registry.exists())
            self.assertEqual(calls, [("stop", "--", unit.name), ("daemon-reload",)] * 2)

    def test_undo_preserves_component_choices_and_edits_across_interruption(self):
        with tempfile.TemporaryDirectory(prefix="fixed-generation-components-") as temporary, ExitStack() as stack:
            home = Path(temporary)
            state = home / "state"
            release = home / "lib/release"
            tree, predecessor = release / NEW, release / OLD
            record = state / "updates/releases.json"
            helper = home / "fixed-recovery"
            helper.touch()
            for root, names in ((tree, ("core", "lingo", "pipeup", "returning", "supported", "removed", "lift")),
                                (predecessor, ("core", "lingo", "supported", "lift"))):
                (root / "core/lib").mkdir(parents=True)
                (root / "core/update").mkdir()
                (root / update.PROTOCOL).write_text("1\n")
                for library in ("hooks.sh", "release-path.sh"):
                    shutil.copyfile(Path(update.__file__).with_name(library), root / "core/lib" / library)
                for name in names:
                    component = root / name
                    (component / "hooks").mkdir(parents=True)
                    (component / "component.json").write_text('{"order": 50}\n')
                    hook = component / "hooks/install"
                    hook.touch()
                    hook.chmod(0o755)
            source = Path(update.__file__).resolve().parents[2]
            shutil.copy2(source / "pipeup/hooks/install", tree / "pipeup/hooks/install")
            shutil.copytree(source / "pipeup/hypr", tree / "pipeup/hypr")

            def registry(command, *, root=tree, **extra):
                update.run("/usr/bin/bash", "-ec", '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; ' + command,
                           extra={"HYPRBRO_ROOT": str(root)} | extra)

            def shell(root, command, *args, extra, no_new_privs):
                self.assertEqual(command, "install")
                self.assertTrue(no_new_privs)
                self.assertIn("--no-root", args)
                for name in args[-1].split(","):
                    self.assertTrue(os.access(root / name / "hooks/install", os.X_OK))
                    registry(f"bro_register {name} commit=refresh", root=root, HYPRBRO_STAGED_UPDATE="1", **(extra or {}))
                    if name == "pipeup":
                        update.run(root / name / "hooks/install",
                                   extra={"HYPRBRO_ROOT": str(root), "HYPRBRO_BATCH": "1"})
                    if name == "returning":
                        registry('export HYPRBRO_COMPONENT=returning; printf "%s\\n" "return {}" | bro_fragment 50 returning')

            root_calls = []

            def root_recovery(action, *args, **kwargs):
                root_calls.append(action)
                return CHECKPOINT

            def flip(ident, controller):
                (release / "current").unlink(missing_ok=True)
                (release / "current").symlink_to(ident)

            def ready():
                ident = (release / "current").readlink().name
                return ident, ident

            stack.enter_context(patch.dict(update.os.environ, {
                "HOME": str(home), "PATH": "/usr/bin:/bin", "HYPRBRO_STATE": str(state), "HYPRBRO_NO_LIVE": "1",
                "XDG_CONFIG_HOME": str(home / ".config"), "XDG_DATA_HOME": str(home / ".local/share"),
                "HYPRBRO_CONFIG": str(home / ".config/hyprbro"), "HYPRBRO_HYPR": str(home / ".config/hypr"),
                "HYPRBRO_STAGED_UPDATE": "", "HYPRBRO_INSTALL_LOCKED": "1",
            }, clear=True))
            for key, value in {
                "HOME": home, "STATE": record.parent, "RECORD": record, "RELEASE": release, "STATUS": record.parent / "status",
                "FIXED_RECOVERY": helper,
                "ready": ready, "media_candidate": lambda *a: None, "fixed_runtime_present": lambda: True, "sudo_ticket": nullcontext,
                "fixed_recovery": root_recovery, "shell": shell,
                "flip": flip, "checkout": lambda *a: None,
                "check_hyprland": lambda *a: None,
            }.items():
                stack.enter_context(patch.object(update, key, value))
            stack.enter_context(patch.object(update.snapshots, "finish"))
            refresh = stack.enter_context(patch.object(update, "refresh"))
            stack.enter_context(redirect_stdout(StringIO()))

            flip(NEW, NEW)
            registry("bro_register core; bro_register lingo; bro_record_removal lift; bro_registry_sync_holds")
            old = {"id": OLD, "commit": OLD, "tag": "v2026.12.0", "managed": []}
            current = {"id": NEW, "commit": NEW, "tag": TAG, "tag_object": "d" * 40}
            data_home = home / ".local/share"
            lingo_settings = data_home / "hyprbro/customize/lingo.json"
            lingo_settings.parent.mkdir(parents=True)
            lingo_settings.write_text("{}\n")
            checkpoint = update.Checkpoint(home, record.parent, release.parent, data_home,
                                           OLD, NEW, CHECKPOINT, ["core", "lingo"])
            checkpoint.capture()
            checkpoint.seal()
            waiting = update.missing_defaults(tree, update.installed_components())
            self.assertEqual(set(waiting), {"pipeup", "returning", "supported", "removed"})
            update.finish_components({"current": current, "previous": old}, NEW, waiting)
            instances = current["component_addition_instances"]
            self.assertEqual(set(instances), set(waiting))
            self.assertTrue(all(instances.values()))

            lingo_settings.unlink()
            registry("bro_record_removal lingo;"  # Simulate stopping before the registry row was cleared.
                     " bro_register pipeup commit=refreshed; bro_unregister removed; bro_record_removal removed;"
                     " for c in returning supported; do bro_unregister \"$c\"; bro_record_removal \"$c\";"
                     " bro_register \"$c\" commit=manual; done; bro_register lift commit=manual")
            self.assertEqual(update.component_instance("pipeup"), instances["pipeup"])
            returning_instance = update.component_instance("returning")
            self.assertNotEqual(returning_instance, instances["returning"])
            supported_row = (state / "installed/supported").read_bytes()
            self.assertEqual(update.missing_defaults(tree, update.installed_components()), {})
            legacy_selection = subprocess.CompletedProcess([], 0, str(tree / "removed") + "\n")
            with patch.object(update, "run", return_value=legacy_selection):
                self.assertEqual(update.missing_defaults(tree, update.installed_components()), {})
            (state / "installed/legacy").write_text("time=before-instances\n")
            registry("bro_register legacy commit=refreshed")
            self.assertEqual(update.matching_additions(["legacy", "returning", "removed"], {},
                                                       update.installed_components()), ["legacy"])
            (state / "installed/legacy").unlink()

            fragment = home / ".config/hypr/hyprbro/50-returning.lua"
            fragment.write_text("-- my changes\n")
            pipeup = fragment.with_name("24-pipeup.lua")
            pipeup.write_text("-- my Pipe Up changes\n")
            data = home / "my-returning-data"
            data.write_text("keep me\n")
            registry('export HYPRBRO_COMPONENT=pipeup; printf generated | bro_put_text "$HOME/edited"; '
                     'printf generated | bro_put_text "$HOME/untouched"')
            edited = home / "edited"
            edited.write_text("my edited file\n")
            lift = release.parent / "lift/lift-helper"
            lift.parent.mkdir()
            lift.write_text("the helper I reinstalled\n")
            lift_row = (state / "installed/lift").read_bytes()
            # An unsafe hook could remove this even though it has no manifest.
            (tree / "pipeup/hooks/install").write_text(
                '#!/bin/bash\nrm -f -- "$HOME/my-returning-data" "$HOME/edited" "$HYPRBRO_HYPR/hyprbro/24-pipeup.lua"\n')

            original = checkpoint.read()
            checkpoint.save(original | {"applied": original["applied"] | {str(lift): None}})
            with self.assertRaisesRegex(update.UpdateError, "does not match its applied files"):
                update.apply({"channel": "stable"}, "undo")
            self.assertEqual(root_calls, ["discover"])
            self.assertNotIn("pending", update.read(record, {}))
            self.assertTrue(pipeup.exists())
            checkpoint.save(original)

            refresh.side_effect = OSError("interrupted undo")
            with self.assertRaisesRegex(OSError, "interrupted undo"):
                update.apply({"channel": "stable"}, "undo")
            pending = update.read(record, {})["pending"]
            self.assertEqual(pending["components"], ["core"])
            self.assertEqual(pending["dormant_components"], ["returning"])
            self.assertEqual(pending["new_components"]["names"], ["pipeup"])
            refresh.side_effect = None
            update.apply({"channel": "stable"}, "undo")
            self.assertEqual(root_calls, ["discover", "discover", "restore", "restore"])
            for inactive, content in ((fragment, "-- my changes\n"), (pipeup, "-- my Pipe Up changes\n")):
                self.assertFalse(inactive.exists())
                backups = list(inactive.parent.glob(f"{inactive.name}.hyprbro-dormant-*"))
                self.assertEqual(len(backups), 1)
                self.assertEqual(backups[0].read_text(), content)
            self.assertEqual(data.read_text(), "keep me\n")
            self.assertEqual(edited.read_text(), "my edited file\n")
            self.assertFalse((home / "untouched").exists())
            self.assertEqual(lift.read_text(), "the helper I reinstalled\n")
            self.assertEqual((state / "installed/lift").read_bytes(), lift_row)
            self.assertEqual((state / "installed/supported").read_bytes(), supported_row)
            self.assertTrue((state / "removed/removed").exists())
            self.assertFalse(lingo_settings.exists())
            self.assertEqual(update.installed_components(), ["core", "lift", "supported"])
            after = checkpoint.read()
            for section in ("components", "before", "owners", "applied"):
                self.assertEqual(after[section], original[section])

            # The same Lift case can be planned with the older on-disk format.
            checkpoint.save({key: value for key, value in original.items() if key != "components"})
            legacy_checkpoint = update.undo_checkpoint(old, current, CHECKPOINT, update.installed_components())
            self.assertEqual(update.preserve_component_installs(legacy_checkpoint, update.installed_components()),
                             ["lift"])

            # A later supporting controller can resume without a release change.
            (predecessor / "returning").symlink_to(tree / "returning")
            (predecessor / "core/update/fixed-release.json").write_text("{}")
            with (patch.object(update, "available", return_value=old.copy()),
                  patch.object(update, "pending_packages", return_value=[]),
                  patch.object(update, "component_plan", return_value={})):
                refresh.side_effect = OSError("interrupted resumption")
                update.apply({"channel": "stable"}, None)
                self.assertFalse(fragment.exists())
                self.assertTrue((state / "dormant-components/returning").is_file())
                self.assertNotIn("component_activation", update.read(record, {}))
                refresh.side_effect = None
                update.apply({"channel": "stable"}, None)
                update.apply({"channel": "stable"}, None)
            self.assertEqual(update.installed_components(), ["core", "lift", "returning", "supported"])
            self.assertEqual(update.component_instance("returning"), returning_instance)
            self.assertFalse((state / "dormant-components/returning").exists())
            self.assertTrue(fragment.exists())
            self.assertEqual(data.read_text(), "keep me\n")


if __name__ == "__main__":
    unittest.main()
