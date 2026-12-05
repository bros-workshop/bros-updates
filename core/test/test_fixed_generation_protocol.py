"""Exercise one administrator authorization with the real helper pipe."""
from contextlib import ExitStack, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import update


OLD = "a" * 40
NEW = "b" * 40
TAG = "v2026.12.2"
CANDIDATE = {"commit": NEW, "tag": TAG, "tag_object": "c" * 40, "packages": None}
CHECKPOINT = "55"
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
    if outcome == "refused":
        raise ValueError("Fixture release refused")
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
                log("start-helper")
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

            def unexpected(*args, **kwargs):
                self.fail("Generation requested another administrator authorization")

            with ExitStack() as patches:
                for key, value in {
                    "HOME": base, "STATE": base, "RELEASE": base / "release", "RECORD": record,
                    "STATUS": base / "status", "LEGACY_COMPONENTS": base / "legacy-components",
                    "FIXED_VERIFIER": install_helper, "run": root_call, "git": git, "pack_desktop_tag": pack,
                    "ready": lambda: (OLD, OLD), "fixed_runtime_present": lambda: True,
                    "available": lambda *a, **kw: CANDIDATE, "pending_packages": lambda _: [],
                    "installed_components": lambda: ["core"], "check_tree": lambda *a, **kw: None,
                    "stage": lambda *a, **kw: NEW, "managed_paths": lambda _: [],
                    "checkout": lambda _: None, "flip": lambda *a, **kw: log("desktop-flip"),
                    "install": install, "refresh": lambda **kw: log("desktop-refresh"),
                    "component_plan": lambda *a, **kw: {},
                    "staged_outputs": staged_outputs, "recover": recover,
                    "fixed_recovery": unexpected, "sudo_ticket": unexpected,
                }.items():
                    patches.enter_context(patch.object(update, key, value))
                patches.enter_context(patch.object(update.subprocess, "Popen", side_effect=start))
                patches.enter_context(patch.object(update.sys, "stdin", StringIO()))
                patches.enter_context(patch.dict(update.os.environ, {"HYPRBRO_NO_LIVE": "1", "SUDO_ASKPASS": ""}))
                patches.enter_context(redirect_stdout(StringIO()))
                if outcome == "ok":
                    update.apply({"channel": "stable"}, TAG)
                else:
                    pattern = {"desktop-fails": "Restored the previous BrOS release",
                               "refused": "Fixture release refused"}.get(outcome, "Run bro update undo to retry")
                    with self.assertRaisesRegex(update.UpdateError, pattern):
                        update.apply({"channel": "stable"}, TAG)
                status = {"restore-fails": 6, "late-error": 6, "refused": 4,
                          "early-signal": -15, "late-signal": -15}.get(outcome, 0)
                self.assertEqual([process.returncode for process in processes], [status])
                return receipt.read_text().splitlines(), update.read(record, {})

    def test_success_commits_after_desktop_work_using_one_helper(self):
        events, record = self.run_update()
        self.assertEqual(events, ["clear-ticket", "start-helper", "system-prepared", "capture",
                                  "desktop-install", "desktop-flip", "desktop-refresh", "seal", "verdict:commit"])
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
        self.assertEqual(events[-2:], ["seal", "verdict:commit"])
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
        events, record = self.run_update("refused")
        self.assertEqual(events, ["clear-ticket", "start-helper"])
        self.assertNotIn("pending", record)
        self.assertEqual(record["current"]["commit"], OLD)


if __name__ == "__main__":
    unittest.main()
