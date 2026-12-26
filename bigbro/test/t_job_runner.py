"""tools/testguard run python3 -IB bigbro/test/t_job_runner.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / name) for name in ("bigbro", "lingo/lib")]
import job_power
import job_runner
import job_store
import private_json


def until(check):
    # Starting Python takes seconds while other suites run. Only a real hang pays for the patience.
    end = time.monotonic() + 45
    while time.monotonic() < end:
        if result := check():
            return result
        time.sleep(.01)
    raise AssertionError("worker timed out")


class Runner(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=Path.home())
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        environment = patch.dict(os.environ, HYPRBRO_STATE=str(self.home / "state"),
                                 XDG_RUNTIME_DIR=str(self.home / "run"))
        environment.start()
        self.addCleanup(environment.stop)
        self.store = job_store.Store()
        self.store.open()
        self.addCleanup(self.store.close)
        command = patch.object(job_runner, "COMMAND", [sys.executable, "-IB", __file__, "worker"])
        command.start()
        self.addCleanup(command.stop)
        self.pids = {}
        self.addCleanup(self.finish)

    def finish(self):
        for ident in list(self.pids):
            self.store.stop(ident)
            self.wait(ident)

    def wait(self, ident):
        self.assertEqual(self.pids.pop(ident).wait(timeout=5), 0)
        return self.store.read(ident)

    def start(self, *resources):
        row, lease = self.store.create("example", "Work", resources, {})
        self.pids[row["id"]] = job_runner.start(row, lease, {})
        return row["id"]

    def running(self, ident):
        return until(lambda: self.store.read(ident).get("progress"))

    def test_only_competing_work_waits_and_stop_releases_all_locks(self):
        first = self.start("drive", "setting")
        self.assertGreaterEqual(self.running(first)["priority"], 12)
        second = self.start("setting", "drive")
        third = self.start("printer")
        self.running(third)
        self.assertEqual(self.store.read(second)["state"], "waiting")
        self.assertTrue(self.store.stop(first))
        self.assertEqual(self.wait(first)["state"], "stopped")
        self.running(second)
        (self.home / second).touch()
        self.assertEqual(self.wait(second)["state"], "done")
        self.assertFalse(self.store.stop(second))
        self.assertFalse((self.home / ("notice-" + second)).exists())

    def test_stop_while_waiting_never_enters_the_action(self):
        first = self.start("drive")
        self.running(first)
        second = self.start("drive")
        self.assertTrue(self.store.stop(second))
        self.assertEqual(self.wait(second)["state"], "stopped")
        self.assertTrue(self.store.read(first).get("progress"))

    def test_detaches_and_rejoins_only_for_the_window_and_reports_once(self):
        first = self.start("drive")
        self.running(first)
        self.store.close()
        again = job_store.Store()
        self.assertFalse(again.visible())
        again.open()
        try:
            self.assertEqual(again.read(first)["state"], "running")
            self.assertTrue(again.visible())
        finally:
            again.close()
        (self.home / first).touch()
        row = self.wait(first)
        self.assertEqual((self.home / ("notice-" + first)).read_text(), "done")
        self.assertTrue(again.unread(row))
        again.seen(row)
        self.assertFalse(self.store.unread(row))
        self.assertEqual({p.stat().st_mode & 0o777 for p in again.path.iterdir()}, {0o600})

    def test_crash_is_stopped_even_after_the_runtime_directory_is_gone(self):
        ident = self.start("drive")
        self.running(ident)
        process = self.pids.pop(ident)
        process.kill()
        process.wait(timeout=5)
        self.store.close()
        self.store.run.rename(self.home / "last-session")
        again = job_store.Store()
        again.prepare()
        row = again.read(ident)
        self.assertEqual((row["state"], row["reason"]), ("stopped", "lost"))
        self.assertEqual(again.rows(), [row])
        self.assertFalse(again.stop(ident))

    def test_forged_metadata_never_names_another_record_or_a_command(self):
        row, lease = self.store.create("example", "Work", (), {})
        os.close(lease)
        path = self.store.path / (row["id"] + ".json")
        foreign = self.home / "foreign"
        foreign.write_text("intact")
        path.write_text(json.dumps(dict(row, id="../foreign")))
        self.assertFalse(self.store.rows())
        self.assertIsNone(self.store.read("../foreign"))
        self.assertFalse(self.store.stop("../foreign"))
        path.unlink()
        path.symlink_to(foreign)
        self.assertFalse(self.store.rows())
        self.assertEqual(foreign.read_text(), "intact")

    def test_receipt_replaced_between_open_and_check_stays_visible(self):
        row, lease = self.store.create("example", "Work", (), {})
        self.addCleanup(os.close, lease)
        path = self.store.path / (row["id"] + ".json")
        replacement = path.with_suffix(".next")
        private_json.write(replacement, dict(row, state="done"))
        original, fstat = path.stat().st_ino, os.fstat

        def publish(fd):
            if fstat(fd).st_ino == original:
                replacement.replace(path)
            return fstat(fd)

        with patch.object(os, "fstat", publish):
            self.assertEqual([item["state"] for item in self.store.rows()], ["done"])
        # Btrfs shows no link at all while the swap is under way, for as long as the worker is paused there.
        with patch.object(os, "fstat", lambda fd: os.stat_result([*fstat(fd)[:3], 0, *fstat(fd)[4:]])):
            self.assertEqual([item["state"] for item in self.store.rows()], ["done"])
        # A real second link is still refused.
        replacement.hardlink_to(path)
        self.assertIsNone(self.store.read(row["id"]))

    def test_trim_only_retires_older_receipts_and_preserves_live_work(self):
        first = self.start("drive")
        self.running(first)
        for i in range(job_store.KEEP + 3):
            row, lease = self.store.create("example", str(i), (), {})
            self.store.save(dict(row, state="done"))
            self.store.seen(row)
            os.close(lease)
        self.assertEqual(len(self.store.rows()), job_store.KEEP + 1)
        self.assertEqual(len(list(self.store.path.glob("*.seen"))), job_store.KEEP)
        self.assertEqual(self.store.read(first)["state"], "running")

    def test_inhibitor_lifetime_on_a_private_bus(self):
        fake = self.home / "logind"
        subprocess.run(["cc", str(ROOT / "bouncer/test/fakelogind.c"), "-lsystemd", "-o", str(fake)], check=True)

        def line(proc):
            self.assertTrue(select.select([proc.stdout], [], [], 4)[0])
            value = proc.stdout.readline().strip()
            self.assertTrue(value)
            return value

        def close(proc):
            if proc.poll() is None:
                proc.terminate()
            proc.communicate()

        with_path = tempfile.TemporaryDirectory(dir=os.environ["HYPRBRO_TEST_RUNTIME"])
        self.addCleanup(with_path.cleanup)
        bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address=1",
                                f"--address=unix:path={with_path.name}/bus"],
                               stdout=subprocess.PIPE, text=True)
        self.addCleanup(close, bus)
        address = line(bus)
        service = subprocess.Popen([str(fake), address], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(close, service)
        self.assertEqual(line(service), "ready")
        with patch.dict(os.environ, DBUS_SYSTEM_BUS_ADDRESS=address):
            with job_power.hold("Backing up Documents"):
                self.assertEqual(line(service), "inhibit sleep:shutdown block Big Bro")
                service.stdin.write("sleep\n")
                service.stdin.flush()
                self.assertFalse(select.select([service.stdout], [], [], .1)[0])
            self.assertTrue(line(service).startswith("released "))


def example():
    home = Path(os.environ["HYPRBRO_STATE"]).parent

    def task(worker, approval):
        while not (home / worker.ident).exists():
            worker.progress("active", priority=os.getpriority(os.PRIO_PROCESS, 0))
            time.sleep(.01)
        return dict(state="done")

    def notify(row):
        (home / ("notice-" + row["id"])).write_text(row["state"])

    job_runner.serve({"example": (task, notify)})


if __name__ == "__main__" and sys.argv[1:] == ["worker"]:
    example()
elif __name__ == "__main__":
    unittest.main()
