"""Interrupt promotion at durable boundaries and exercise checked recovery."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from configparser import ConfigParser
from contextlib import contextmanager, nullcontext, redirect_stderr
import io
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tarfile
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import fixed_release_recovery as system
import promotion_login as login
import promotion_recovery as boot
import update


OLD = "a" * 40
NEW = "b" * 40
TAG = "v2026.12.2"
TARGET = {"tag": TAG, "commit": NEW, "id": NEW, "tag_object": "c" * 40}
BASE = {"tag": "v2026.12.0", "commit": OLD, "id": OLD}


@contextmanager
def boot_account(home, stage, **parent):
    # Use the caller's actual child environment. The fence compares the
    # destination to the passwd home, not just HOME in the environment.
    account = SimpleNamespace(pw_dir=str(home), pw_uid=os.getuid(), pw_gid=os.getgid())
    with patch.dict(os.environ, parent, clear=True), patch.object(boot.subprocess, "run") as run:
        boot.account_command(account, "/usr/bin/python3", "-IB", stage / "core/lib/update.py", root=stage)
    env = run.call_args.kwargs["env"]
    with patch.dict(os.environ, env, clear=True), patch.object(boot.pwd, "getpwuid", return_value=account):
        yield


class PromotionRecovery(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="promotion-recovery-")))
        self.journal = self.root / "journal.json"
        self.record = self.root / "desktop.json"
        self.marker = self.root / "promotion.json"
        self.pointer = self.root / "current"
        self.head = self.root / "head"
        self.account = SimpleNamespace(pw_uid=1000, pw_dir=str(self.root))
        self.enterContext(patch.object(system, "read", side_effect=lambda path: json.loads(path.read_text())))
        self.root_calls = []
        self.messages = []
        self.starts = []
        self.desktop_calls = []
        self.login_requests = []

    def set_desktop(self, record, pointer, head):
        update.save(self.record, record)
        self.set_pointer(pointer)
        update.write(self.head, head)

    def set_pointer(self, value):
        staged = self.pointer.with_suffix(".new")
        staged.symlink_to(value)
        staged.replace(self.pointer)

    def root_generation(self, phase, commit):
        update.save(self.journal, {"phase": phase, "authorization": {"commit": commit, "tag": TAG, "predecessor": OLD},
                                   "active_evidence": {"fixture": True}})

    def state(self, account):
        return json.loads(self.record.read_text()), self.pointer.readlink().name, self.head.read_text()

    def simulate(self, completed_steps, *, undo):
        steps = ["intent", "root mutation", "root runtime", "desktop checkout", "desktop activation",
                 "desktop sync", "completion", "success"]
        marker = {"snapshot": "42", "predecessor": OLD, "commit": NEW, "tag": TAG, "uid": 1000, "undo": undo,
                  "system_before": OLD}
        pending = {"old": BASE, "snapshot": "42",
                   "fixed_undo" if undo else "generation_request": {"commit": NEW, "tag": TAG}}
        self.root_generation("active", NEW if undo else OLD)
        self.set_desktop({"current": TARGET if undo else BASE, "pending": pending},
                         NEW if undo else OLD, NEW if undo else OLD)

        def step(name):
            if name == "intent":
                update.save(self.marker, marker)
            elif name == "root mutation":
                self.root_generation("restoring" if undo else "packages-applied", NEW)
            elif name == "root runtime":
                self.root_generation("active", OLD if undo else NEW)
            elif name == "desktop checkout":
                update.write(self.head, OLD if undo else NEW)
            elif name == "desktop activation":
                self.set_pointer(OLD if undo else NEW)
            elif name == "desktop sync":
                update.flush(self.root)
            elif name == "completion":
                update.save(self.record, {"current": BASE if undo else TARGET, "previous": TARGET if undo else BASE})
            elif name == "success":
                with (patch.object(boot, "desktop_state", side_effect=self.state),
                      patch.object(boot.pwd, "getpwuid", return_value=self.account)):
                    boot.complete(self.root)

        child = os.fork()
        if child == 0:
            try:
                for name in steps[:completed_steps]:
                    step(name)
                os.kill(os.getpid(), signal.SIGKILL)
            finally:
                os._exit(1)
        _, status = os.waitpid(child, 0)
        self.assertEqual(os.waitstatus_to_exitcode(status), -signal.SIGKILL)
        return marker, len(steps)

    def root_restore(self, number, uid, *, predecessor, transition):
        self.assertEqual((number, uid, predecessor, transition), ("42", 1000, OLD, (NEW, TAG)))
        self.root_calls.append(transition)
        self.root_generation("active", OLD)
        return True

    def desktop_restore(self, state, account, stage, operation, *args, proof=None, resume=None):
        self.desktop_calls.append(operation)
        if resume is not None:
            with (patch.multiple(update, RECORD=self.record, HOME=self.root, local_head=lambda: NEW, active_id=lambda: NEW),
                  patch.object(update, "lock", return_value=nullcontext())):
                update.retry_halfpipe_desktop(*args, resume)
        elif proof:
            self.assertEqual(operation, "repair-promotion-pointer")
            self.set_pointer(NEW)
        else:
            self.assertEqual(operation, "prepare-promotion-desktop")
            self.assertEqual(args[0], "42")
            self.assertEqual(args[-3:], (OLD, NEW, TAG))
            record, _, _ = self.state(account)
            self.set_desktop(record, OLD, OLD)

    def publish_login(self, state, marker, *, ready):
        self.assertEqual(state, self.root)
        self.assertEqual(marker, json.loads(self.marker.read_text()))
        self.login_requests.append(ready)

    def boot(self, *, restore=None):
        with (patch.object(boot.pwd, "getpwuid", return_value=self.account),
              patch.object(boot, "desktop_state", side_effect=self.state),
              patch.object(boot, "desktop_recovery", side_effect=self.desktop_restore),
              patch.object(boot, "publish_login", side_effect=self.publish_login),
              patch.object(boot, "startup_screen", side_effect=lambda: self.messages.append(len(self.root_calls))),
              patch.object(boot, "start_missed", side_effect=lambda: self.starts.append(len(self.root_calls))),
              patch.object(boot, "UNITS", self.root),
              patch.object(system, "recover", side_effect=self.root_restore if restore is None else restore),
              patch.object(system, "active_evidence", return_value={"fixture": True})):
            boot.recover_boot(self.root)

    def test_killed_apply_and_undo_at_each_boundary_reconcile_before_login(self):
        for undo in (False, True):
            for step in range(1, 9):
                with self.subTest(undo=undo, step=step):
                    self.root_calls.clear()
                    self.desktop_calls.clear()
                    self.login_requests.clear()
                    _, count = self.simulate(step, undo=undo)
                    self.boot()
                    record, active, head = self.state(self.account)
                    target = NEW if not undo and step >= count - 1 else OLD
                    self.assertEqual((active, head), (target,) * 2)
                    self.assertEqual(boot.installed_commit(json.loads(self.journal.read_text())), target)
                    if step < count - 1:
                        self.assertEqual(self.desktop_calls, ["prepare-promotion-desktop"])
                        self.assertEqual(self.login_requests, [False, True])
                        self.assertEqual(record["pending"]["snapshot"], "42")
                        self.assertTrue(self.marker.exists())
                        # The separate logged-in phase consumes the pending record.
                        self.set_desktop({"current": BASE}, OLD, OLD)
                        self.boot()
                    else:
                        self.assertEqual(record["current"]["commit"], target)
                        self.assertFalse(self.desktop_calls or self.root_calls or self.login_requests)
                    self.assertFalse(self.marker.exists())
                    self.boot()  # Recovery may itself be retried.
                    if step < count - 1:
                        self.assertEqual(self.desktop_calls, ["prepare-promotion-desktop"])
                        self.assertEqual(self.login_requests, [False, True])

    def legacy_undo(self):
        # Mirrors desk121 ts-moment2: failed 12.2, restored 12.1, then
        # published 12.1 undoes to 12.0 without an intervening boot.
        before = "c" * 40
        prior = {"uid": 1000, "commit": NEW, "predecessor": before, "system_before": before,
                 "tag": TAG, "snapshot": "14", "undo": False}
        self.failed = self.root / f"restored-{NEW}.json"
        self.undone = self.root / f"restored-{before}.json"
        update.save(self.marker, prior)
        update.save(self.failed, {"uid": 1000, "tag": TAG, "predecessor": before, "active": before, "snapshot": "14"})
        update.save(self.undone, {"uid": 1000, "tag": "v2026.12.1", "predecessor": OLD, "active": OLD, "snapshot": "10"})
        update.save(self.journal, {"phase": "active", "authorization": {"channel": "stable", "commit": OLD,
                                                                       "tag": BASE["tag"]},
                                   "active_evidence": {"fixture": True}})
        for stamp, path in enumerate((self.marker, self.failed, self.undone, self.journal), 1):
            os.utime(path, (stamp, stamp))
        self.set_desktop({"current": BASE, "snapshots": {"fixed_release": "10"}}, OLD, OLD)
        return prior

    def test_halfpipe_waits_one_boot_then_uses_existing_recovery_without_login(self):
        self.simulate(7, undo=False)
        marker = json.loads(self.marker.read_text())
        marker["session_trial"] = {"fork": "c" * 40, "resume": {"components": ["core", "pacer"],
                                   "branch": "main", "release_previous": ""}}
        update.save(self.marker, marker)
        self.set_desktop({"current": TARGET, "previous": BASE, "snapshots": {"successful": "42"}}, NEW, NEW)
        with (patch.object(boot, "public_directory", return_value=self.root),
              patch.object(boot, "desktop_state", side_effect=self.state),
              patch.object(boot.pwd, "getpwuid", return_value=self.account)):
            boot.complete(self.root)
            self.boot()
            self.boot()  # A service restart in the same boot is not another trial.
            self.assertEqual(self.root_calls, [])
            self.assertTrue((self.root / "halfpipe").read_text().startswith("c" * 40 + " "))
            self.assertEqual((self.root / boot.UNIT).read_text(), boot.BOOT)
            self.assertEqual(self.messages + self.starts, [])
        marker["session_trial"]["boot"] = "previous"
        update.save(self.marker, marker)
        with patch.object(boot, "account_command", return_value=SimpleNamespace(stdout=b"stale")):
            self.boot()
        self.assertEqual(self.messages, [0])  # said before anything is put back
        self.assertEqual(self.starts, [1])  # the sign-in screen may have been missing until now
        self.assertEqual(self.root_calls, [(NEW, TAG)])
        self.assertEqual(self.desktop_calls, ["retry-halfpipe-desktop", "prepare-promotion-desktop"])
        self.assertEqual(self.login_requests, [False, True])
        self.assertEqual(self.state(self.account)[1:], (OLD, OLD))

    def test_a_start_nobody_signed_in_to_does_not_undo_the_update(self):
        self.simulate(7, undo=False)
        marker = json.loads(self.marker.read_text())
        marker["session_trial"] = {"fork": "c" * 40, "boot": "1-2", "resume": {"components": ["core"],
                                   "branch": "main", "release_previous": ""}}
        update.save(self.marker, marker)
        self.set_desktop({"current": TARGET, "previous": BASE, "snapshots": {"successful": "42"}}, NEW, NEW)

        def journal(stopped, account):
            def run(command, **kwargs):
                self.assertEqual(command[1], "--boot=12")
                return SimpleNamespace(stdout=stopped if command[-1].startswith("MESSAGE_ID=") else account)
            return patch.object(boot.subprocess, "run", side_effect=run)

        for stopped, account, untried in ((b"Journal stopped", b"", True), (b"Journal stopped", b"line", False),
                                          (b"", b"", False)):
            with journal(stopped, account):
                self.assertEqual(boot.never_signed_in("1-2", self.account), untried)
        with (patch.object(boot, "public_directory", return_value=self.root), journal(b"Journal stopped", b"")):
            self.boot()
        self.assertEqual(self.root_calls, [])
        saved = json.loads(self.marker.read_text())
        self.assertEqual(saved["session_trial"]["untried"], "1-2")
        self.assertIn(saved["session_trial"]["boot"], (self.root / "halfpipe").read_text())
        # Only once: the sign-in screen itself could be what is broken.
        saved["session_trial"]["boot"] = "1-2"
        update.save(self.marker, saved)
        with patch.object(boot, "account_command", return_value=SimpleNamespace(stdout=b"")):
            self.boot()
        self.assertEqual(self.root_calls, [(NEW, TAG)])

    def test_confirmed_trial_keeps_halfpipe(self):
        self.simulate(7, undo=False)
        marker = json.loads(self.marker.read_text())
        marker["session_trial"] = {"fork": "c" * 40, "boot": "previous"}
        update.save(self.marker, marker)
        reply = SimpleNamespace(stdout=b"c" * 40 + b" previous")
        with patch.object(boot, "account_command", return_value=reply):
            self.boot()
        self.assertFalse(self.marker.exists())
        self.assertFalse(self.root_calls)
        self.assertEqual(self.state(self.account)[1:], (NEW, NEW))

    def test_missing_startup_drive_can_retry_on_next_boot(self):
        self.simulate(2, undo=False)
        notice = self.root / "1000/startup"
        notice.parent.mkdir()
        with patch.object(boot, "LOGIN_ROOT", self.root), self.assertRaises(system.boot_identity.Unavailable):
            self.boot(restore=system.boot_identity.Unavailable("Connect drive ABC1-DE23 and restart."))
        self.assertIn("ABC1-DE23", notice.read_text())
        self.assertTrue(self.marker.exists())
        self.boot()
        self.assertEqual(self.login_requests, [False, False, True])
        self.assertEqual(self.state(self.account)[1:], (OLD, OLD))

    def test_boot_retires_exact_legacy_chain_only_once(self):
        self.legacy_undo()
        self.boot()
        self.boot()
        self.assertFalse(self.marker.exists())
        self.assertFalse(self.root_calls or self.desktop_calls or self.login_requests)

    def test_new_signed_apply_can_replace_stale_marker_without_boot_unit(self):
        prior = self.legacy_undo()
        retry = prior | {"predecessor": OLD, "system_before": OLD, "snapshot": None}
        desktop = json.loads(self.record.read_text())
        pending = {"old": BASE, "generation_request": {"commit": NEW, "tag": TAG}, "snapshot": None}
        with (patch.object(boot.pwd, "getpwuid", return_value=self.account),
              patch.object(boot, "desktop_state", side_effect=self.state),
              patch.object(boot, "account_command"),
              patch.object(system, "active_evidence", return_value={"fixture": True})):
            for changed in ({"snapshot": "14"}, {"fixed_undo": TARGET}, {"user_only": True}):
                self.set_desktop(desktop | {"pending": pending | changed}, OLD, OLD)
                with self.assertRaises(ValueError):
                    boot.validate_request(self.root, retry)
            self.set_desktop(desktop | {"pending": pending}, OLD, OLD)
            with self.assertRaises(ValueError):
                boot.validate_request(self.root, retry | {"uid": 1001})
            boot.validate_request(self.root, retry)
            self.assertEqual(json.loads(self.marker.read_text()), prior)
            boot.arm(self.root, retry | {"snapshot": "15"})
            self.assertEqual(json.loads(self.marker.read_text()), retry | {"snapshot": "15"})
            self.set_desktop({"current": TARGET}, NEW, NEW)
            self.root_generation("active", NEW)
            boot.complete(self.root)
        self.boot()
        self.assertFalse(self.marker.exists())
        self.assertFalse(self.root_calls or self.desktop_calls or self.login_requests)

    def test_old_receipts_never_bypass_an_interrupted_promotion(self):
        for change in ("missing", "snapshot", "user", "stale", "swapped", "restoring", "evidence", "link", "pending"):
            with self.subTest(change=change):
                self.legacy_undo()
                if change == "missing":
                    self.failed.unlink()
                elif change == "stale":
                    os.utime(self.marker, (5, 5))
                elif change == "swapped":
                    os.utime(self.undone, (1, 1))
                elif change == "link":
                    self.set_pointer(NEW)
                elif change == "pending":
                    self.set_desktop({"current": BASE, "pending": {"old": BASE}, "snapshots": {"fixed_release": "10"}},
                                     OLD, OLD)
                else:
                    path, replacement = {"snapshot": (self.failed, {"snapshot": "7"}),
                                         "user": (self.undone, {"uid": 1001}),
                                         "restoring": (self.journal, {"phase": "restoring"}),
                                         "evidence": (self.journal, {"active_evidence": {}})}[change]
                    stamp = path.stat().st_mtime
                    update.save(path, json.loads(path.read_text()) | replacement)
                    os.utime(path, (stamp, stamp))
                with self.assertRaises(ValueError):
                    self.boot()
                self.assertTrue(self.marker.exists())
                self.assertFalse(self.root_calls or self.desktop_calls)

    def test_boot_repairs_committed_pointer_only_with_exact_root_and_desktop_state(self):
        self.simulate(7, undo=False)
        self.set_pointer(OLD)
        self.boot()
        self.assertEqual(self.desktop_calls, ["repair-promotion-pointer"])
        self.assertEqual(self.pointer.readlink().name, NEW)
        self.assertFalse(self.root_calls or self.login_requests)

    def test_boot_refuses_unknown_transition_without_changing_either_side(self):
        self.simulate(7, undo=False)
        self.set_pointer("c" * 40)
        with self.assertRaisesRegex(ValueError, "does not match its checkpoint"):
            self.boot()
        self.assertTrue(self.marker.exists())
        self.assertFalse(self.root_calls or self.desktop_calls)
        self.assertEqual(self.login_requests, [False])

    def test_failed_root_restore_never_authorizes_desktop_hooks_at_login(self):
        self.simulate(3, undo=False)
        with self.assertRaisesRegex(ValueError, "could not restore the system generation"):
            self.boot(restore=lambda *_args, **_kwargs: False)
        self.assertTrue(self.marker.exists())
        self.assertEqual(self.login_requests, [False])
        self.assertFalse(self.desktop_calls)

    def test_boot_orders_recovery_before_sign_in_without_requiring_its_success(self):
        unit = ConfigParser(interpolation=None)
        unit.optionxform = str
        unit.read_string(boot.BOOT)
        self.assertTrue({"display-manager.service", "plymouth-quit.service", boot.LEGACY_UNIT} <= set(unit["Unit"]["Before"].split()))
        self.assertIn("display-manager.service", unit["Install"]["WantedBy"].split())
        self.assertFalse({"Requires", "Requisite", "BindsTo", "OnFailure"} & unit["Unit"].keys())
        self.assertFalse({"RequiredBy", "Also"} & unit["Install"].keys())
        for key, limit in (("TimeoutStartSec", 120), ("TimeoutStopSec", 10)):
            value = unit["Service"][key]
            self.assertIsNotNone(re.fullmatch(r"[1-9][0-9]*s", value))
            self.assertLessEqual(int(value[:-1]), limit)
        self.assertEqual(boot.LEGACY_CONDITION.splitlines(), [
            "[Unit]", f"ConditionPathExists=!{boot.STATE}/promotion.json",
            f"ConditionPathExists={boot.STATE}/legacy-stage"])

    def test_upgrade_removes_the_old_required_link(self):
        units = self.root / "systemd"
        requires = units / "display-manager.service.requires"
        requires.mkdir(parents=True)
        link = requires / boot.UNIT
        other = requires / "unrelated.service"
        other.symlink_to("../unrelated.service")
        for target in (Path("..") / boot.UNIT, units / boot.UNIT):
            with self.subTest(target=target):
                link.symlink_to(target)
                boot.remove_legacy_requires(units)
                self.assertFalse(link.is_symlink())
                self.assertTrue(other.is_symlink())

    def test_old_system_can_retire_only_the_exact_completed_undo(self):
        marker = {"uid": 1000, "undo": True, "commit": NEW, "predecessor": OLD, "system_before": OLD,
                  "tag": TAG, "snapshot": "42"}
        receipt = {"uid": 1000, "predecessor": OLD, "snapshot": "42", "tag": TAG, "active": OLD}
        path = self.root / f"restored-{NEW}.json"
        update.save(self.marker, marker)
        self.set_desktop({"current": BASE, "undone": OLD, "snapshots": {"fixed_release": "42"}}, OLD, OLD)
        self.root_generation("active", OLD)
        with (patch("fixed_release_apply.exclusive", nullcontext),
              patch.object(boot.pwd, "getpwuid", return_value=self.account),
              patch.object(boot, "desktop_state", side_effect=self.state)):
            update.save(path, receipt | {"snapshot": "43"})
            with self.assertRaises(ValueError):
                boot.complete(self.root, undo_uid=1000)
            update.save(path, receipt)
            with self.assertRaises(ValueError):
                boot.complete(self.root, undo_uid=1001)
            self.root_generation("active", NEW)
            with self.assertRaises(ValueError):
                boot.complete(self.root, undo_uid=1000)
            self.assertTrue(self.marker.exists())
            self.root_generation("active", OLD)
            boot.complete(self.root, undo_uid=1000)
            self.assertFalse(self.marker.exists())

    def test_signed_generation_installs_notice_independent_of_old_system_boot_units(self):
        # Both historical verifiers unpack the successor's core/lib. Its login
        # helper must be self-contained when copied into the user unit directory.
        payload = io.BytesIO()
        helper = Path(login.__file__)
        with tarfile.open(fileobj=payload, mode="w") as archive:
            archive.add(helper, "core/lib/promotion_login.py")
        units = self.root / "etc/systemd"
        (units / "system").mkdir(parents=True)

        def sandbox_path(name):
            path = Path(name)
            if path.is_relative_to("/etc/systemd"):
                path = self.root / path.relative_to("/")
            self.assertTrue(path.is_relative_to(self.root))
            return path

        with (patch.object(boot, "Path", side_effect=sandbox_path),
              patch.object(boot, "git", return_value=payload.getvalue()) as fetch,
              patch.object(boot.subprocess, "run") as command,
              patch("fixed_release_apply.owned_tree", side_effect=sandbox_path)):
            boot.install_boot_runtime(self.root, NEW, self.root)
        fetch.assert_called_once_with(self.root, "archive", NEW, "core/lib")
        command.assert_any_call(["/usr/bin/systemctl", "--global", "enable", boot.LOGIN_TIMER],
                                env=boot.ENV, check=True)
        self.assertEqual((units / "user" / boot.LOGIN_SCRIPT).read_bytes(), helper.read_bytes())
        self.assertIn("updates/undo-source.json", (units / "user" / boot.LOGIN_SERVICE).read_text())
        self.assertIn("WantedBy=graphical-session.target", (units / "user" / boot.LOGIN_TIMER).read_text())

    def test_login_timer_does_not_hold_graphical_session_opening(self):
        timer, service = (ConfigParser(interpolation=None, strict=False) for _ in range(2))
        for unit, content in ((timer, boot.LOGIN_TIMER_TEXT), (service, boot.LOGIN_SERVICE_TEXT)):
            unit.optionxform = str
            unit.read_string(content)
        self.assertIn("graphical-session.target", timer["Install"]["WantedBy"].split())
        self.assertIn("graphical-session.target", service["Unit"]["After"].split())
        self.assertIn("ConditionPathExists=|%h/.local/state/hyprbro/updates/undo-source.json",
                      boot.LOGIN_SERVICE_TEXT)
        self.assertNotIn("etc/systemd/user", system.HOOK_ROOTS)
        blocked = {"Requires", "Requisite", "BindsTo", "OnFailure", "RequiredBy"}
        self.assertFalse(blocked & timer["Unit"].keys())
        self.assertFalse(blocked & timer["Install"].keys())
        self.assertFalse(blocked & service["Unit"].keys())


class SignedSnapshot(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="promotion-signed-tree-")))
        self.repo = self.root / "source"
        self.repo.mkdir()
        self.git("init", "-q")
        (self.repo / "VERSION").write_text("2026.12.2 Fixture\n")
        (self.repo / "start").write_text("signed content\n")
        (self.repo / "start").chmod(0o755)
        (self.repo / "link").symlink_to("start")
        self.git("add", "--", "VERSION", "start", "link")
        self.git("commit", "-qm", "fixture")
        self.commit = self.git("rev-parse", "HEAD").stdout.strip()
        self.stage = self.root / self.commit
        self.stage.mkdir()
        (self.stage / ".hyprbro-release").write_text(f"commit={self.commit}\n")
        (self.stage / "VERSION").write_text("2026.12.2 Fixture\n")
        (self.stage / "start").write_text("signed content\n")
        (self.stage / "start").chmod(0o755)
        (self.stage / "link").symlink_to("start")

    def git(self, *args):
        return subprocess.run(["git", "-C", self.repo, "-c", "user.name=Tester", "-c", "user.email=test@example.invalid",
                               *args], check=True, capture_output=True, text=True)

    def test_exact_snapshot_and_different_source_file(self):
        with patch.multiple(update, REPO=self.repo, RELEASE=self.root):
            update.verify_release_snapshot(self.commit)
            (self.stage / "start").write_text("different bytes\n")
            with self.assertRaisesRegex(update.UpdateError, "signed source at start"):
                update.verify_release_snapshot(self.commit)

    def test_ready_requires_matching_root_proof_and_updates_only_the_pointer(self):
        previous = "a" * 40
        oid = "b" * 40
        record = self.root / "desktop.json"
        trust = self.root / "allowed_signers"
        trust.touch()
        link = self.root / "current"
        link.symlink_to(previous)
        current = {"id": self.commit, "commit": self.commit, "tag": TAG, "tag_object": oid}
        update.save(record, {"current": current, "previous": {"id": previous, "commit": previous}})
        original_record = record.read_bytes()

        def git(*args, **_):
            if args == ("cat-file", "tag", oid):
                return SimpleNamespace(stdout=f"object {self.commit}\ntype commit\ntag {TAG}\n")
            if args[-2:] == ("verify-tag", oid):
                return SimpleNamespace(stdout="")
            return self.git(*args)

        def flip(ident, controller):
            self.assertEqual(ident, controller)
            link.unlink()
            link.symlink_to(ident)

        with (patch.multiple(update, REPO=self.repo, RELEASE=self.root, RECORD=record, TRUST=trust, git=git,
                             active_commit=lambda: link.readlink().name, flip=flip, sudo_ticket=nullcontext),
              patch.object(update, "flush_desktop"), patch.object(update, "fixed_recovery") as root):
            root.side_effect = update.UpdateError("The recorded system release differs.")
            with self.assertRaisesRegex(update.UpdateError, "share it with BrOS support"):
                update.ready()
            self.assertEqual(link.readlink().name, previous)
            root.side_effect = None
            root.return_value = True
            self.assertEqual(update.ready(), (self.commit, self.commit))
            root.assert_called_with("verify-active", previous, self.commit, TAG)
            self.assertEqual(link.readlink().name, self.commit)
            self.assertEqual(record.read_bytes(), original_record)

            # The boot path also writes release/previous under the account home.
            link.unlink()
            link.symlink_to(previous)
            proof = {"uid": os.getuid(), "predecessor": previous, "commit": self.commit, "tag": TAG}
            with boot_account(self.root, self.stage), patch.object(update, "flip") as activate:
                self.assertEqual(update.repair_release_pointer(previous, previous, proof=proof), self.commit)
                activate.assert_not_called()
            self.assertEqual(link.readlink().name, self.commit)
            self.assertEqual((self.root / "previous").read_text(), previous + "\n")
            self.assertEqual(record.read_bytes(), original_record)


class DeferredDesktopRecovery(unittest.TestCase):
    PUBLISHED = {
        "v2026.12.0": "94bdc6d6914da67c58e75acf4fd66968705b0bbf",
        "v2026.12.1": "f4f7f78f84c1035393c577761840dbab5fc71f47",
    }

    def test_boot_preserves_test_fence_for_account_home(self):
        with tempfile.TemporaryDirectory(prefix="promotion-fence-") as directory:
            home = Path(directory)
            record = home / ".local/state/hyprbro/updates/releases.json"
            update.save(record, {"current": BASE})
            for parent in ({"HYPRBRO_NO_LIVE": "1"}, {"HYPRBRO_TEST_SANDBOX": str(home / "sandbox")}):
                with self.subTest(parent=parent), boot_account(home, home / NEW, **parent):
                    with redirect_stderr(io.StringIO()), self.assertRaisesRegex(PermissionError, "test fence"):
                        update.save(record, {"current": TARGET})
                    self.assertEqual(update.read(record, {}), {"current": BASE})

    def test_boot_prepares_exact_predecessor_and_only_login_reinstalls(self):
        for version, before in self.PUBLISHED.items():
            for action in ("apply", "undo"):
                with self.subTest(version=version, action=action):
                    self.exercise_deferral(version, before, action)

    def exercise_deferral(self, version, before, action):
        with tempfile.TemporaryDirectory(prefix="promotion-login-") as directory:
            home = Path(directory)
            release = home / ".local/lib/hyprbro/release"
            predecessor = release / before
            predecessor.mkdir(parents=True)
            (predecessor / ".hyprbro-release").write_text(f"commit={before}\n")
            (predecessor / "VERSION").write_text(f"{version.removeprefix('v')} Fixture\n")
            (release / NEW).mkdir()
            current = release / "current"
            current.symlink_to(NEW)
            head = home / "head"
            head.write_text(NEW)
            record = home / ".local/state/hyprbro/updates/releases.json"
            old = {"commit": before, "id": before, "tag": version, "managed": []}
            pending = {"old": old, "branch": None, "components": ["bouncer"], "snapshot": None,
                       "fixed_undo" if action == "undo" else "generation_request": {"commit": NEW, "tag": TAG}}
            update.save(record, {"pending": pending, "current": TARGET})
            login = home / "run"
            account = login / str(os.getuid())
            account.mkdir(parents=True, mode=0o755)
            request = account / "request.json"
            proof = {"uid": os.getuid(), "snapshot": "42", "predecessor": before,
                     "commit": NEW, "tag": TAG, "undo": action == "undo", "ready": True}
            update.save(request, proof)
            lstat = Path.lstat

            def root_owned(path, *args, **kwargs):
                info = lstat(path, *args, **kwargs)
                if path in (login, account, request):
                    return SimpleNamespace(st_mode=info.st_mode, st_size=info.st_size, st_uid=0)
                return info

            def checkout(commit, branch=None):
                self.assertEqual(commit, before)
                self.assertIsNone(branch)
                head.write_text(commit)

            def install(restored, *, undo, system_restored, desktop_prepared):
                self.assertEqual(undo, action == "undo")
                self.assertTrue(system_restored)
                self.assertTrue(desktop_prepared)
                self.assertEqual(restored["pending"]["components"], ["bouncer"])
                self.assertEqual(restored["pending"]["snapshot"], "42")
                self.assertEqual(os.environ["XDG_RUNTIME_DIR"], str(home))
                self.assertEqual(os.environ["DBUS_SESSION_BUS_ADDRESS"], bus)
                self.assertEqual(current.readlink().name, before)
                self.assertEqual(head.read_text(), before)
                update.save(record, {"current": old})

            def active():
                return current.readlink().name

            bus = f"unix:path={home}/bus"
            in_session = {"XDG_RUNTIME_DIR": str(home), "DBUS_SESSION_BUS_ADDRESS": bus,
                          "WAYLAND_DISPLAY": "wayland-test"}
            with (patch.multiple(update, HOME=home, RECORD=record, RELEASE=release, active_commit=active,
                                 PROMOTION_LOGIN=login, checkout=checkout, local_head=head.read_text),
                  patch.object(Path, "lstat", root_owned),
                  patch.object(update, "verify_release_snapshot"), patch.object(update, "flush"),
                  patch.object(update, "install"), patch.object(update, "refresh"), patch.object(update, "flip"),
                  patch.object(update, "recover", side_effect=install) as finish):
                with boot_account(home, release / NEW, **in_session):
                    self.assertEqual(Path.home(), home)
                    self.assertNotIn("HYPRBRO_NO_LIVE", os.environ)
                    update.prepare_promotion_desktop("42", action, before, NEW, TAG)
                    self.assertEqual(os.environ["HYPRBRO_NO_SYSTEMCTL"], "1")
                    self.assertFalse(in_session.keys() & os.environ.keys())
                    self.assertEqual((current.readlink().name, head.read_text()), (before, before))
                    self.assertEqual(update.read(record, {})["pending"], pending | {"snapshot": "42"})
                    update.prepare_promotion_desktop("42", action, before, NEW, TAG)
                    with self.assertRaisesRegex(update.UpdateError, "Sign in to your BrOS desktop"):
                        update.recover_promotion_desktop("42", action, before, NEW, TAG)
                finish.assert_not_called()
                update.install.assert_not_called()
                update.refresh.assert_not_called()
                update.flip.assert_not_called()
                with patch.dict(os.environ, in_session, clear=True):
                    update.save(request, proof | {"ready": False})
                    with self.assertRaisesRegex(update.UpdateError, "cannot be verified"):
                        update.recover_promotion_desktop("42", action, before, NEW, TAG)
                    finish.assert_not_called()
                    update.save(request, proof)
                    update.recover_promotion_desktop("42", action, before, NEW, TAG)
                finish.assert_called_once()
                self.assertEqual(update.read(record, {}), {"current": old})


class GraphicalLoginRecovery(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="promotion-login-service-")))
        self.proofs = self.home / "run"
        account = self.proofs / "1000"
        account.mkdir(parents=True)
        self.request = account / "request.json"
        self.entry = account / "lib/update.py"
        self.entry.parent.mkdir()
        self.entry.touch()
        self.record = self.home / ".local/state/hyprbro/updates/releases.json"
        self.marker = {"snapshot": "42", "predecessor": OLD, "commit": NEW, "tag": TAG, "uid": 1000,
                       "undo": False, "system_before": OLD, "ready": True}
        update.save(self.record, {"current": BASE, "pending": {"old": BASE, "snapshot": "42",
                    "generation_request": {"commit": NEW, "tag": TAG}}})
        update.save(self.request, self.marker)
        self.bus = self.home / "bus"
        self.enterContext(patch.object(Path, "is_socket", lambda path: path == self.bus))
        self.enterContext(patch.object(login, "DIRECTORY", self.proofs))
        self.enterContext(patch.object(login.os, "getuid", return_value=1000))
        self.enterContext(patch.object(login.pwd, "getpwuid", return_value=SimpleNamespace(pw_dir=str(self.home))))
        self.enterContext(patch.object(login, "trusted", side_effect=lambda path, _kind: path.lstat()))
        self.enterContext(patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(self.home),
                                                "WAYLAND_DISPLAY": "wayland-test"}, clear=True))
        self.notice = self.enterContext(patch.object(login, "notify"))
        self.run = self.enterContext(patch.object(login.subprocess, "run"))

    def test_halfpipe_confirmation_requires_running_identity_and_monitor(self):
        challenge = self.request.parent / "halfpipe"
        challenge.write_text("c" * 40 + " " + "1" * 36)
        receipt = self.record.parent / "halfpipe-ready"
        with (patch.object(login.subprocess, "check_output") as query, patch.object(login.time, "sleep")):
            query.return_value = json.dumps({"commit": "a" * 40})
            login.confirm_halfpipe(self.request.parent, self.home)
            self.assertFalse(receipt.exists())
            query.side_effect = [json.dumps({"commit": "c" * 40}), "[]",
                                 json.dumps({"commit": "c" * 40}), "[{}]"]
            login.confirm_halfpipe(self.request.parent, self.home)
            self.assertEqual(receipt.read_bytes(), challenge.read_bytes())

    def test_first_graphical_login_finishes_once_and_ignores_retained_proof(self):
        def finish(command, *, env, check, timeout):
            self.assertEqual(command, ["/usr/bin/python3", "-IB", self.entry, "recover-promotion-desktop",
                                       "42", "apply", OLD, NEW, TAG])
            self.assertTrue(check)
            self.assertGreater(timeout, 0)
            self.assertEqual(env["DBUS_SESSION_BUS_ADDRESS"], f"unix:path={self.bus}")
            self.assertEqual(env["WAYLAND_DISPLAY"], "wayland-test")
            update.save(self.record, {"current": BASE})

        self.run.side_effect = finish
        self.assertEqual(login.recover_login(), 0)
        self.assertEqual(login.recover_login(), 0)
        self.run.assert_called_once()
        self.notice.assert_called_once()
        self.assertIn("restored the previous release", self.notice.call_args.args[0])

    def test_undo_without_a_boot_service_warns_at_each_login_without_restoring(self):
        self.request.unlink()
        for phase in ("staging", "prepared"):
            pending = {"old": BASE, "desktop_first": phase, "fixed_undo": {"commit": NEW, "tag": TAG}}
            update.save(self.record, {"pending": pending})
            self.notice.reset_mock()
            for _ in range(2):
                self.assertEqual(login.recover_login(), 0)
            self.assertEqual(self.notice.call_count, 2)
            self.notice.assert_called_with(login.undo_notice(pending), persistent=True)
            warning = self.notice.call_args.args[0]
            self.assertIn("Desktop files may be mixed. Run bro update to finish recovery.", warning)
            self.assertIn(TAG, warning)
            self.assertIn("unconfirmed" if phase == "prepared" else "before switching", warning)
            self.assertNotIn("restored", warning)
            self.run.assert_not_called()
        update.save(self.record, {"current": BASE})
        self.notice.reset_mock()
        self.assertEqual(login.recover_login(), 0)
        self.notice.assert_not_called()

    def test_failed_recovery_never_infers_success_from_a_missing_pending_record(self):
        def fail(*args, **kwargs):
            update.save(self.record, {"current": BASE})
            raise OSError("could not verify")

        self.run.side_effect = fail
        self.assertEqual(login.recover_login(), 1)
        self.assertNotIn("restored", self.notice.call_args.args[0])
        self.assertIn("bro update status", self.notice.call_args.args[0])

    def test_startup_notice_is_persistent_until_retry(self):
        update.save(self.request, self.marker | {"ready": False})
        message = "Connect the BrOS drive with startup partition ABC1-DE23 and restart."
        (self.request.parent / "startup").write_text(message)
        self.assertEqual(login.recover_login(), 1)
        self.run.assert_not_called()
        self.notice.assert_called_once_with(message, persistent=True)

    def test_incomplete_root_recovery_notifies_without_reinstalling(self):
        update.save(self.request, self.marker | {"ready": False})
        self.assertEqual(login.recover_login(), 1)
        self.run.assert_not_called()
        self.notice.assert_called_once_with(login.ROOT_FAILURE)


if __name__ == "__main__":
    unittest.main()
