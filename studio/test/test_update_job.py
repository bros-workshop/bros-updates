#!/usr/bin/env python3
"""Exercise the detached handoff and state readback with a disposable updater."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import contextlib
import io
import json
import os
import runpy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import update_job as job
import update

OWNER = """#!/usr/bin/python3 -IB
import json, os, sys
from pathlib import Path
work = Path(__file__).parent
status = work / "facts"
if sys.argv[1:] == ["update", "status", "--json"]:
    print(status.read_text())
    sys.exit()
if sys.argv[1:] == ["update", "undo", "--confirm"]:
    mode = (work / "mode").read_text()
    if mode == "cancel":
        sys.exit("bro update: Undo canceled.")
    print("Going back to v2026.12.4. This takes about 2 minutes.", flush=True)
    if mode == "fail":
        sys.exit("bro update: BrOS couldn't go back to v2026.12.4 and kept you on v2026.12.5.")
    print("Putting the previous system back…", flush=True)
    data = json.loads(status.read_text())
    data["update"]["version"] = "v2026.12.4"
    status.write_text(json.dumps(data))
    print("Rolled back. You're on v2026.12.4 again. Restart to finish.")
    sys.exit()
assert sys.argv[1:] == ["update"]
assert not sys.stdin.isatty() and sys.stdin.read() == ""
assert "SUDO_ASKPASS" not in os.environ
with (work / "calls").open("a") as log:
    print("install", file=log)
mode = (work / "mode").read_text()
if mode == "cancel":
    (Path(os.environ["BROS_STUDIO_DIALOG"]) / "canceled").touch()
    sys.exit("bro update: Administrator authorization failed.")
if mode == "fail":
    sys.exit("bro update: Downloading the release failed. Check your connection.")
if mode == "generation":
    (work / "releases.json").write_text('{"pending":{"generation_request":{"tag":"v2026.12.1"}}}')
print("Saved Snapper root snapshot #14.", flush=True)
if mode == "packages":
    print("Sign out and back in to load the updated system packages.")
if mode != "unchanged":
    data = json.loads(status.read_text())
    data["update"]["version"] = data.pop("tag")
    data.update(available=False, checked_at=None)
    status.write_text(json.dumps(data))
"""


class StudioInstall(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        bro = self.work / "bro"
        bro.write_text(OWNER)
        bro.chmod(0o700)
        self.enterContext(patch.multiple(job, BRO=bro, STATE=self.work, JOB=self.work / "studio.json"))
        self.real_service = job.service
        self.launch = self.enterContext(patch.object(job, "service"))
        self.meter = self.enterContext(patch.object(update, "metered", return_value=False))
        self.enterContext(patch.object(job, "require_live"))
        self.enterContext(patch.dict(os.environ, {"SUDO_ASKPASS": "unexpected"}))
        self.facts = dict(tag="v2026.12.1", checked_at=1234, available=True, download_bytes=220000000,
                          update=dict(channel="stable", version="v2026.12.0", source="https://example.test"))
        self.save()

    def save(self):
        (self.work / "facts").write_text(json.dumps(self.facts))
        self.key = job.offer(self.facts)

    def run_job(self, mode, confirmed=False):
        (self.work / "mode").write_text(mode)
        job.start(self.key, confirmed)
        job.worker(self.launch.call_args.args[0])
        return job.view(job.status())["job"]

    def test_only_checked_stable_release(self):
        for change in (dict(tag=None), dict(available=False), dict(error="bad"), dict(tag="--help"),
                       dict(update=self.facts["update"] | dict(channel="edge"))):
            self.assertFalse(job.offer(self.facts | change))
        job.start("obsolete")
        self.launch.assert_not_called()

    def test_service_command(self):
        with patch.object(subprocess, "run") as run, patch.dict(os.environ, {"WAYLAND_DISPLAY": "sandbox"}):
            self.real_service("token")
        args = run.call_args.args[0]
        self.assertEqual(args[:2], ["systemd-run", "--user"])
        self.assertIn("--setenv=WAYLAND_DISPLAY", args)
        self.assertIn("--unit=bros-studio-update.service", args)
        self.assertFalse({"--scope", "--pipe", "--pty"}.intersection(args))
        self.assertEqual(args[-1], "token")

    def test_second_press_and_worker_replay(self):
        job.start(self.key)
        job.start(self.key)
        self.launch.assert_called_once()
        self.assertEqual(job.view(job.status())["job"]["state"], "starting")
        (self.work / "mode").write_text("desktop")
        token = self.launch.call_args.args[0]
        job.worker(token)
        job.worker(token)
        job.start(self.key)
        self.assertEqual((self.work / "calls").read_text(), "install\n")
        self.assertEqual(job.view(job.status())["job"]["state"], "done")

    def test_metered_confirmation_is_for_one_check(self):
        self.meter.return_value = True
        first = self.run_job("desktop", True)
        self.assertEqual(first["state"], "metered")
        self.assertIn("220 MB", first["message"])
        self.facts["download_bytes"] = 0
        self.save()
        self.assertIn("already downloaded", self.run_job("desktop", True)["message"])
        self.facts.pop("download_bytes")
        self.save()
        self.assertIn("Size unknown", self.run_job("desktop", True)["message"])
        self.assertFalse((self.work / "calls").exists())
        self.assertEqual(self.run_job("desktop", True)["state"], "done")

    def test_source_changed_before_service_ran(self):
        job.start(self.key)
        self.facts["update"]["source"] += "/other"
        self.save()
        job.worker(self.launch.call_args.args[0])
        self.assertFalse((self.work / "calls").exists())

    def test_password_canceled_and_retry(self):
        result = self.run_job("cancel")
        self.assertEqual(result["state"], "canceled")
        self.assertEqual(job.status(), self.facts)
        self.assertEqual(self.run_job("desktop")["state"], "done")

    def test_failure_and_retry(self):
        result = self.run_job("fail")
        self.assertEqual(result["state"], "failed")
        self.assertIn("connection", result["message"])
        self.assertEqual(self.run_job("unchanged")["state"], "failed")
        self.assertEqual(self.run_job("desktop")["state"], "done")

    def test_after_packages_restart_until_next_boot(self):
        self.assertEqual(self.run_job("packages")["state"], "restart")
        with patch.object(job, "BOOT") as boot:
            boot.read_text.return_value = "new-boot"
            self.assertFalse(job.view(job.status())["job"])
        self.assertFalse(job.view(self.facts)["job"])  # undo

    def test_system_generation(self):
        self.assertEqual(self.run_job("generation")["state"], "restart")

    def test_reopen_during_install_and_duplicate_press(self):
        job.start(self.key)
        token = self.launch.call_args.args[0]

        def observe(record, facts, folder):
            (folder / "open").touch()
            self.assertEqual(job.view(job.status())["job"]["message"], "Waiting for your password…")
            job.start(self.key)
            self.launch.assert_called_once()
            (folder / "open").unlink()
            (self.work / "fetch-stub").mkdir()
            self.assertIn("Downloading", job.view(job.status())["job"]["message"])

        with patch.object(job, "install", side_effect=observe):
            job.worker(token)

    def test_close_and_cancel_password_dialog(self):
        folder = self.work / "updates/dialog-test"
        folder.mkdir(parents=True)
        gtk = Mock()
        gtk.init_check.return_value = (True, [])
        self.enterContext(patch.dict(sys.modules, {"gi": Mock(), "gi.repository": Mock(Gtk=gtk)}))
        self.enterContext(patch.dict(os.environ, {"BROS_STUDIO_DIALOG": str(folder)}))
        for result in (gtk.ResponseType.DELETE_EVENT, gtk.ResponseType.CANCEL):
            gtk.Dialog.return_value.run.return_value = result
            with contextlib.redirect_stdout(io.StringIO()) as stdout, self.assertRaises(SystemExit) as exit:
                runpy.run_path(str(job.ROOT / "core/update/askpass"))
            self.assertEqual(exit.exception.code, 1)
            self.assertFalse(stdout.getvalue())
            self.assertFalse((folder / "open").exists())
            self.assertEqual((folder / "canceled").read_bytes(), b"")
            (folder / "canceled").unlink()
        gtk.Entry.return_value.get_text.assert_not_called()

    def run_undo(self, mode):
        (self.work / "mode").write_text(mode)
        self.assertTrue(job.start_undo()["job_started"])
        shown = []
        save = job.save

        def record(entry, state, message="", **extra):
            shown.append(message)
            save(entry, state, message, **extra)

        with patch.object(job, "save", record):
            job.worker(self.launch.call_args.args[0])
        return shown, job.view(job.status())["job"]

    def test_undo_shows_the_updaters_own_lines(self):
        shown, result = self.run_undo("undo")
        self.assertEqual(shown, ["Checking the saved release…",
                                 "Going back to v2026.12.4. This takes about 2 minutes.",
                                 "Putting the previous system back…",
                                 "You're on v2026.12.4 again. Restart to finish."])
        self.assertEqual((result["state"], result["message"]), ("restart", shown[-1]))
        with patch.object(job, "BOOT") as boot:
            boot.read_text.return_value = "new-boot"
            self.assertFalse(job.view(job.status())["job"])

    def test_undo_canceled_or_failed(self):
        self.assertEqual(self.run_undo("cancel")[1]["state"], "canceled")
        result = self.run_undo("fail")[1]
        self.assertEqual(result["state"], "failed")
        self.assertIn("kept you on v2026.12.5", result["message"])

    def test_start_failure(self):
        self.launch.side_effect = OSError()
        job.start(self.key)
        self.assertEqual(job.view(job.status())["job"]["state"], "failed")
        self.assertFalse((self.work / "calls").exists())


if __name__ == "__main__":
    unittest.main()
