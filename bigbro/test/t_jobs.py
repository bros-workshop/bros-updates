"""tools/testguard run python3 -IB bigbro/test/t_jobs.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from contextlib import contextmanager
import os
from pathlib import Path
import threading
import time
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_backup import BackupCase
from t_job_runner import until
import backup_drive as drive
import job_notice
import job_power
import job_runner
import job_worker
import session
from controls import notices
import words as w


class Background(BackupCase):
    """Use a real separate copier. A gate holds one block so the test can interact at a known time."""

    def setUp(self):
        super().setUp()
        self.release = self.home / "let-write"
        self.writing = self.home / "writing"
        self.held = self.home / "inhibit"
        self.notice = self.home / "notice"
        command = patch.object(job_runner, "COMMAND", [sys.executable, "-IB", __file__, "worker"])
        command.start()
        self.addCleanup(command.stop)
        self.original = self.s
        self.addCleanup(self.finish_jobs)

    def finish_jobs(self):
        for row in self.original.jobs.live():
            self.original.jobs.store.stop(row["id"])
        self.release.touch()
        until(lambda: not self.original.jobs.snapshot()["poll"])
        self.s.jobs.clear()

    def start(self):
        proposal = self.review_copy()
        self.assertFalse(self.s.jobs.rows())
        view = self.approve(proposal)
        self.assertIn("jobId", view, view)
        until(self.writing.exists)
        self.assertEqual(self.held.read_text(), "Backing up Documents")
        self.assertEqual(self.approve(proposal)["title"], w.EXPIRED)
        self.assertEqual(len(self.s.jobs.live()), 1)
        return view["jobId"]

    def done(self, ident):
        self.release.touch()
        until(lambda: not self.s.jobs.live())
        until(lambda: not self.original.jobs.snapshot()["poll"])
        self.assertFalse(self.held.exists())
        return self.s.jobs.find(ident)

    def second(self):
        (self.home / "Music").mkdir()
        (self.home / "Music/song").write_text("music")
        card = self.finish(self.ask("Back up Music"))
        self.assertIn("review", card)
        self.assertEqual(len(self.s.jobs.live()), 1)
        view = self.approve(card)
        self.assertIn("After the Documents backup", view["written"])
        return view["jobId"]

    def test_foreground_setting_question_status_and_one_click_undo(self):
        self.s.push = lambda _: None  # use the real sampling branch of Session.apply
        ident = self.start()
        changed = self.ask("Turn off Check every file")
        self.assertEqual(changed["changed"], "copies.check-every-file")
        self.assertEqual(self.ask("put it back")["kind"], "result")
        self.assertFalse(self.s.jobs.store.stopped(ident))
        self.assertIn("title", self.ask("Why is it slow?"))
        status = self.ask("How’s the backup going?")
        self.assertEqual(status["jobId"], ident)
        self.assertEqual(self.ask("is my backup done?")["jobId"], ident)
        self.assertEqual(self.done(ident)["state"], "done")
        final = self.s.receive(dict(type="jobs", job=ident))
        self.assertEqual(final["view"]["title"], "All 3 files match.")
        self.assertIn("Documents", final["jobs"]["news"]["spoken"])
        self.assertFalse(self.notice.exists())
        self.assertIsNone(self.s.receive(dict(type="jobs", seen=ident))["jobs"]["news"])

    def test_follow_up_survives_poll_and_leaves_backup_running(self):
        ident = self.start()
        self.ask("list bar battery skin")
        self.assertEqual(self.ask("stop")["kind"], "list")
        self.ask("Make notices stay longer")
        self.ask("first")
        self.assertNotIn("view", self.s.receive(dict(type="jobs", job=ident)))
        self.assertIn("7.5 seconds", self.ask("Why?")["written"])
        change = self.ask("Undo that and try the second one")
        self.assertIn("150%", change["target"])
        self.assertEqual(notices.explicit("duration"), 125)
        self.assertNotIn("view", self.s.receive(dict(type="jobs", job=ident)))
        self.approve(change)
        self.assertEqual(notices.explicit("duration"), 150)
        with patch.object(self.s.plans, "find", return_value=None) as finder:
            self.ask("Something feels off since yesterday")
            finder.assert_called_once()
            self.assertEqual(self.ask("How’s the backup going?")["jobId"], ident)
            finder.assert_called_once()
        self.assertFalse(self.s.jobs.store.stopped(ident))
        self.assertEqual(self.done(ident)["state"], "done")

    def test_completing_or_stopping_on_strip_preserves_foreground_review(self):
        ident = self.start()
        card = self.review("set notices duration 150")
        self.assertIn("review", card)
        before = self.s.receive(dict(type="jobs", stop="not-present"))
        self.assertNotIn("view", before)
        self.assertFalse(self.s.jobs.store.stopped(ident))
        self.assertEqual(before["jobs"]["items"][0]["id"], ident)
        self.assertNotIn("view", self.s.receive(dict(type="jobs", stop=ident)))
        self.assertEqual(self.done(ident)["state"], "stopped")
        self.left()
        self.assertNotIn("view", self.s.receive(dict(type="jobs", job=ident)))
        self.assertEqual(self.approve(card)["kind"], "result")
        self.assertEqual(notices.explicit("duration"), 150)

    def test_close_reopen_quiet_receipt_and_notice_click_recheck_folder(self):
        ident = self.start()
        self.send("fold")
        self.s = session.Session()
        reopened = self.s.receive(dict(type="open"))
        self.assertEqual(reopened["jobs"]["items"][0]["id"], ident)
        self.send("fold")
        self.assertEqual(self.done(ident)["state"], "done")
        card = job_notice.model.friendly(job_notice.model.Event.load(self.notice.read_bytes()))
        self.assertEqual((card.source, card.job, card.step), ("Big Bro", ident, w.JOB_SEE))
        reopened = self.s.receive(dict(type="open"))
        self.assertEqual(reopened["jobs"]["news"]["id"], ident)
        target, = self.usb.iterdir()
        with patch.object(drive.home, "show_uri", return_value=True) as show:
            self.assertTrue(job_notice.open_job(self.s.jobs.store, ident))
            show.assert_called_once_with(target.as_uri())
            self.assertIsNone(self.s.jobs.snapshot()["news"])
            target.rename(self.base / "moved")
            target.mkdir()
            with patch("subprocess.Popen") as launch:
                self.assertTrue(job_notice.open_job(self.s.jobs.store, ident))
                self.assertEqual(launch.call_args.args[0][1:], ["bigbro"])
            self.assertEqual(show.call_count, 1)

    def test_questions_negations_teaching_and_multiple_clauses_never_stop(self):
        ident = self.start()
        for text in ("Don't stop my backup", "What would stop the backup look like?",
                     "Does stopping the backup delete my files?", "Stop the backup and turn on dark mode",
                     "I can't stop the backup", "What's the command to stop the backup?", "stop the backup; date"):
            self.ask(text)
            self.assertFalse(self.s.jobs.store.stopped(ident), text)
        view = self.s.plan("jobs.stop", job=ident)
        self.assertIn("review", view)
        self.assertFalse(self.s.jobs.store.stopped(ident))
        self.ask("Stop the backup")
        self.assertTrue(self.s.jobs.store.stopped(ident))
        self.assertEqual(self.done(ident)["state"], "stopped")
        self.left()

    def test_stop_defaults_to_one_job_only_when_the_foreground_is_clear(self):
        ident = self.start()
        self.review("hide the battery")
        self.ask("Stop")
        self.assertFalse(self.s.jobs.store.stopped(ident))
        self.ask("Stop")
        self.assertTrue(self.s.jobs.store.stopped(ident))
        self.assertEqual(self.done(ident)["state"], "stopped")
        card = self.finish(self.s.plan("jobs.retry", job=ident))
        self.assertIn("review", card)
        self.assertFalse(self.s.jobs.live())
        self.left()

    def test_two_copies_wait_and_ambiguous_stop_asks_which_one(self):
        first = self.start()
        second = self.second()
        self.assertEqual(self.s.jobs.find(second)["state"], "waiting")
        self.left()
        self.ask("overview")
        for text in ("Stop", "Stop the backup", "undo", "put it back"):
            view = self.ask(text)
            self.assertEqual(len(view["choices"]), 2, text)
            self.assertFalse(self.s.jobs.store.stopped(first))
            self.assertFalse(self.s.jobs.store.stopped(second))
        self.pick(view, "Music")
        self.assertTrue(self.s.jobs.store.stopped(second))
        self.assertFalse(self.s.jobs.store.stopped(first))
        self.assertEqual(self.done(first)["state"], "done")
        self.assertEqual(self.s.jobs.find(second)["state"], "stopped")
        self.assertEqual(len(list(self.usb.iterdir())), 1)

    def test_rechecks_queued_folder_and_never_reuses_previous_approval(self):
        first = self.start()
        second = self.second()
        (self.home / "Music/song").write_text("changed")
        self.assertEqual(self.done(first)["state"], "done")
        self.assertEqual(self.s.jobs.find(second)["reason"], "changed")
        self.assertEqual(len(list(self.usb.iterdir())), 1)

    def test_queue_renews_in_place_and_a_late_stop_stays_with_its_job(self):
        first = self.start()
        second = self.second()
        self.assertEqual(self.ask("Show my jobs")["title"], "Your backups")
        menu = self.ask("Stop the backup")
        self.assertEqual(menu["title"], w.JOB_WHICH_STOP)
        self.assertIn("Waiting", menu["written"])
        self.assertNotIn("view", self.s.receive(dict(type="jobs", job="list")))
        self.s.jobs.store.stop(second)
        until(lambda: self.s.jobs.find(second)["state"] == "stopped")
        update = self.send("jobs", job="list")
        self.assertIn("Music backup · Stopped", update["written"])
        self.assertEqual([c["id"] for c in update["choices"]], [c["id"] for c in menu["choices"]])
        self.assertEqual(self.pick(menu, "Music")["title"], w.BACKUP_STOPPED)
        self.assertFalse(self.s.jobs.store.stopped(first))
        self.assertEqual(self.done(first)["state"], "done")

    def test_named_stop_reaches_the_copy_during_another_folder_check(self):
        first = self.start()
        (self.home / "Music").mkdir()
        (self.home / "Music/song").write_text("music")
        self.assertTrue(self.ask("Back up Music")["scan"])
        self.ask("Stop")
        self.assertFalse(self.s.jobs.store.stopped(first))
        self.assertTrue(self.ask("Back up Music")["scan"])
        self.ask("Stop the backup")
        self.assertTrue(self.s.jobs.store.stopped(first))
        self.assertEqual(self.done(first)["state"], "stopped")

    def test_bad_progress_does_not_hide_a_running_copy(self):
        ident = self.start()
        for progress in (dict(phase="lost"), dict(phase="verify", count=True), dict(phase=[]),
                         dict(phase="write", done=0, count=0, left="lots")):
            self.s.jobs.store.progress(ident, progress)
            self.assertEqual(self.ask("How is my copy going?")["jobId"], ident)
            self.assertIsNone(self.s.jobs.snapshot()["items"][0]["fraction"])
        self.assertEqual(self.done(ident)["state"], "done")

    def test_two_copies_run_in_order_and_each_announcement_keeps_its_identity(self):
        first = self.start()
        second = self.second()
        self.assertEqual(self.ask("Show my jobs")["title"], w.JOB_BACKUPS)
        self.assertEqual(self.done(first)["state"], "done")
        final = self.send("jobs", job="list")
        self.assertEqual(final["title"], w.JOB_BACKUPS)
        self.assertNotIn("In progress", final["written"])
        self.assertEqual(final["written"].count("Done"), 2)
        self.assertEqual(self.s.jobs.find(second)["state"], "done")
        self.assertEqual(self.s.jobs.snapshot()["news"]["id"], first)
        self.assertEqual(self.s.jobs.snapshot(seen=first)["news"]["id"], second)
        with patch.object(drive.home, "show_uri", return_value=True) as show:
            answer = self.send("job", id=second, next=True)
            self.assertTrue(answer["handoff"])
            self.assertIn("Music", show.call_args.args[0])
            self.assertFalse(self.s.jobs.snapshot()["news"])
        self.assertEqual(len(list(self.usb.iterdir())), 2)

    def test_unknown_ids_cannot_stop_or_open_and_do_not_make_a_notice_action(self):
        first = self.start()
        with patch.object(drive.home, "show_uri", side_effect=AssertionError):
            for key in ("../Documents", first + "1", "0" * 24, None, []):
                self.assertFalse(job_notice.open_job(self.s.jobs.store, key))
                self.assertNotIn("view", self.s.receive(dict(type="jobs", stop=key)))
        self.assertFalse(self.s.jobs.store.stopped(first))
        for key in ("../Documents", first + "1", "a;date"):
            event = job_notice.model.Event("bigbro." + key, "good", "Copied\nOpen")
            self.assertFalse(job_notice.model.friendly(event).job)
        self.assertEqual(self.done(first)["state"], "done")

    def test_bad_drive_blocks_second_copy_and_notice_only_reopens_review(self):
        (self.home / "damage").touch()
        first = self.start()
        second = self.second()
        self.send("fold")
        self.assertEqual(self.done(first)["reason"], "verify")
        self.assertEqual(self.s.jobs.find(second)["reason"], "unreliable")
        card = job_notice.model.friendly(job_notice.model.Event.load(self.notice.read_bytes()))
        self.assertEqual((card.severity, card.step), ("warn", w.JOB_RETRY))
        with patch("subprocess.Popen") as launch:
            self.assertTrue(job_notice.open_job(self.s.jobs.store, first))
            self.assertEqual(launch.call_args.args[0][1:], ["bigbro", "backup", "documents"])
        self.left()
        self.assertFalse(self.s.jobs.live())

    def test_killed_worker_and_reopen_reports_stopped_and_never_restarts(self):
        ident = self.start()
        process, = self.s.jobs.children
        process.kill()
        until(lambda: not self.s.jobs.snapshot()["poll"])
        self.send("fold")
        reply = self.s.receive(dict(type="open"))
        self.assertEqual(reply["jobs"]["news"]["state"], "stopped")
        self.assertIn("Incomplete", self.send("job", id=ident)["written"])
        self.assertFalse(self.s.jobs.children)
        self.left()

    def test_inhibitor_failure_prevents_writes(self):
        (self.home / "no-login").touch()
        ident = self.approve(self.review_copy())["jobId"]
        self.assertEqual(self.done(ident)["reason"], "sleep")
        self.assertFalse(list(self.usb.iterdir()))


    def test_approval_works_while_the_finder_has_a_live_thread(self):
        timer = threading.Timer(30, lambda: None)
        timer.start()
        try:
            with patch.object(self.s.plans, "find", side_effect=AssertionError("explicit job sent to finder")):
                ident = self.start()
                self.assertEqual(self.ask("How’s the backup going?")["jobId"], ident)
                self.ask("Stop the backup")
                self.assertEqual(self.done(ident)["state"], "stopped")
        finally:
            timer.cancel()
            timer.join()


def disposable_drive(*, desktop=False):
    """Use the same mount boundary for the tests and a guarded private desktop recording."""
    home = Path.home()
    usb = home / ("test-usb/Traveler" if desktop else "media/Vacation")
    if desktop:
        assert home.name == "test-home" and os.environ["HYPRLAND_INSTANCE_SIGNATURE"] == "jobs-test"
        assert os.environ["DBUS_SYSTEM_BUS_ADDRESS"].startswith("unix:path=/tmp/hbt-")
    with drive.directory(usb) as fd:
        mount = drive.mount_id(fd)
    mounts = drive.home.mounts()
    mounts[usb] = "vfat"
    write = os.pwrite
    read = os.preadv

    def pace():
        rate = home / "seconds"
        return float(rate.read_text()) if rate.exists() else .58

    def block(fd, data, offset):
        if desktop:
            time.sleep(pace())
        else:
            (home / "writing").touch()
            until((home / "let-write").exists)
        return write(fd, data, offset)

    def readback(fd, buffers, offset):
        n = read(fd, buffers, offset)
        bad = "Incomplete - Videos" in os.readlink(f"/proc/self/fd/{fd}") if desktop else (home / "damage").exists()
        if n and bad:
            buffers[0][0] ^= 1
        if desktop:
            time.sleep(.15 if bad else .72 * pace())
        return n

    @contextmanager
    def inhibit(reason):
        if (home / "no-login").exists():
            raise OSError("logind")
        mark = home / "inhibit"
        mark.write_text(reason)
        try:
            yield
        finally:
            mark.unlink()

    def record(event):
        (home / "notice").write_bytes(event.packet())

    drive.media_root = lambda: usb.parent
    drive.media.mounts = lambda: iter([(mount, usb)])
    drive.home.mounts = lambda: mounts
    drive.separate = lambda fd, target: True
    drive.SLICE = 0
    if not desktop:
        job_power.hold = inhibit
        job_notice.send.deliver = record
    os.pwrite, os.preadv = block, readback
    job_worker.main()


if __name__ == "__main__" and sys.argv[1:] == ["worker"]:
    disposable_drive()
elif __name__ == "__main__" and sys.argv[1:] == ["desktop"]:
    disposable_drive(desktop=True)
elif __name__ == "__main__":
    unittest.main()
