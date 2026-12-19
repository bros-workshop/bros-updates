"""tools/testguard run python3 -IB bigbro/test/t_backup.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import os
from contextlib import nullcontext
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_preferences import SessionCase
from fixed_release_trust import directory
from lingo import grammar
import backups
import backup_drive as c
import copy_checks
import backup_job
import job_power
import job_runner
import session
import words as w


class BackupCase(SessionCase):
    """Only mount discovery is simulated. Use real I/O on the disposable testguard volume."""
    def setUp(self):
        super().setUp()
        self.home = Path.home()
        self.base = self.home / "media"
        self.usb = self.base / "Vacation"
        self.usb.mkdir(parents=True)
        self.docs = self.home / "Documents"
        (self.docs / "Family").mkdir(parents=True)
        (self.docs / "Empty").mkdir()
        self.file = self.docs / "Family" / "Birthday"
        self.file.write_bytes(b"BrOS" * (c.CHUNK // 4) + b"tail")
        (self.docs / ".notes").write_text("Small")
        (self.docs / "empty").touch()
        self.table = c.home.mounts()
        self.table[self.usb] = "vfat"
        with directory(self.usb) as fd:
            self.mount = c.mount_id(fd)
        self.mounts = [(self.mount, self.usb)]
        for hook in (patch.object(c, "media_root", return_value=self.base),
                     patch.object(c.media, "mounts", side_effect=lambda: iter(self.mounts)),
                     patch.object(c.home, "mounts", return_value=self.table),
                     patch.object(c, "separate", return_value=True)):
            hook.start()
            self.addCleanup(hook.stop)
        self.addCleanup(self.s.backup.clear)

    def finish(self, view):
        for _ in range(2000):
            if not view.get("scan"):
                return view
            view = self.send("scan")
        self.fail("copy did not stop")

    def review_copy(self):
        card = self.finish(self.ask("Back up my documents"))
        self.assertIn("review", card, card)
        self.assertEqual((card["source"], card["target"]), ("Documents", "Vacation"))
        self.assertIn("3 files", card["title"])
        self.assertEqual(card["command"], "bro bigbro backup documents")
        self.assertFalse(list(self.usb.iterdir()))
        return card

    def left(self):
        partial, = self.usb.iterdir()
        self.assertTrue(partial.name.startswith("Incomplete - Documents"))
        return partial


class Backups(BackupCase):
    """Drive the real copy a block at a time to interrupt it at a precise boundary."""

    def setUp(self):
        super().setUp()
        self.pending = None
        self.lease = None
        self.s.jobs.start = self.start
        inhibit = patch.object(job_power, "hold", side_effect=lambda _: nullcontext())
        inhibit.start()
        self.addCleanup(inhibit.stop)
        self.addCleanup(self.release)

    def release(self):
        if self.pending:
            self.pending.close()
            self.pending = None
        if self.lease is not None:
            os.close(self.lease)
            self.lease = None

    def start(self, work):
        self.assertIsNone(self.pending)
        store = self.s.jobs.store
        self.row, self.lease = store.create(work.kind, work.label, work.needs, work.details)
        self.row["state"] = "running"
        store.save(self.row)
        self.job = work.job
        self.worker = job_runner.Worker(store, self.row)
        self.pending = work.steps(self.worker)
        return self.s.jobs.detail(self.row)

    def step(self):
        self.worker.next_at = 0
        try:
            next(self.pending)
        except StopIteration as result:
            self.row.update(result.value)
            self.s.jobs.store.save(self.row)
            self.release()
        return self.send("jobs", job=self.row["id"]) or self.s.jobs.plan("jobs.status", job=self.row["id"])

    def finish(self, view):
        if not self.pending:
            return super().finish(view)
        for _ in range(2000):
            view = self.step()
            if not self.pending:
                return view
        self.fail("copy did not stop")

    def test_review_then_direct_readback_and_files(self):
        view = self.send("choose", id="space")
        view = self.pick(view, w.CHOICES["backup"][0])
        self.assertIn("Vacation", view["written"])
        first = self.finish(self.pick(view, "Documents"))
        self.assertIn("review", first)
        self.assertIn("bro bigbro backup documents", self.send("command")["written"])
        self.assertEqual(self.approve(first)["title"], w.EXPIRED)
        card = self.review_copy()
        real = os.preadv
        reads = []

        def direct(fd, buffers, at):
            import fcntl
            self.assertTrue(fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_DIRECT)
            reads.append(at)
            return real(fd, buffers, at)

        with patch.object(os, "preadv", side_effect=direct):
            done = self.finish(self.approve(card))
        self.assertIn(c.CHUNK, reads)
        self.assertEqual(done["eyebrow"], w.VERIFIED, done)
        self.assertEqual(self.approve(card)["title"], w.EXPIRED)
        result, = self.usb.iterdir()
        self.assertTrue(result.name.startswith("Documents - "))
        self.assertTrue((result / "Empty").is_dir())
        for name in ("Family/Birthday", "empty", ".notes"):
            self.assertEqual((result / name).read_bytes(), (self.docs / name).read_bytes())
        with patch.object(c.home, "show_uri", return_value=True) as show:
            view = self.ask("Show my backup")
            self.assertTrue(self.pick(view, w.BACKUP_SHOW)["handoff"])
            show.assert_called_once_with(result.as_uri())
            self.mounts.clear()
            lost = self.pick(self.ask("Show my backup"), w.BACKUP_SHOW)
            self.assertEqual(lost["title"], w.BACKUP_MISSING)
            self.assertEqual(show.call_count, 1)

    def test_checking_off_does_not_read_back_or_say_files_match(self):
        self.ask("Turn off Check every file")
        card = self.review_copy()
        self.assertIn(w.BACKUP_OFF, card["written"])
        with patch.object(os, "preadv", side_effect=AssertionError), patch.object(os, "fsync", wraps=os.fsync) as flush:
            view = self.finish(self.approve(card))
        self.assertGreaterEqual(flush.call_count, 3)
        self.assertEqual(view["title"], "Copied 3 files.")
        self.assertNotIn("match", view["written"].lower())
        self.assertNotIn("match", view["spoken"].lower())
        self.assertIn(w.BACKUP_OFF_DONE, view["written"])
        self.assertFalse(backup_job.receipt(self.row).checked)

    def test_review_is_bound_to_the_saved_check_mode_even_when_default_is_on(self):
        card = self.review_copy()
        copy_checks.save(copy_checks.KEY, True)
        self.assertIn(w.BACKUP_ERRORS["preference"], self.finish(self.approve(card))["written"])
        card = self.review_copy()
        copy_checks.save(copy_checks.KEY, False)
        self.assertIn(w.BACKUP_ERRORS["preference"], self.finish(self.approve(card))["written"])
        self.assertFalse(list(self.usb.iterdir()))

    def test_a_change_after_copying_starts_affects_only_future_copies(self):
        card = self.review_copy()
        with patch.object(c, "SLICE", 0):
            view = self.approve(card)
            while self.job.step != "write":
                view = self.step()
            copy_checks.save(copy_checks.KEY, False)
        result = self.finish(view)
        self.assertIn("match", result["title"])
        self.assertTrue(backup_job.receipt(self.row).checked)
        self.assertIn(w.BACKUP_OFF, self.finish(self.ask("Back up my documents"))["written"])

    def test_review_uses_only_this_volumes_rate_and_measures_live_checks(self):
        with patch.object(copy_checks, "drive_key", return_value="a" * 64):
            self.assertIn(w.BACKUP_FIRST, self.review_copy()["written"])
            copy_checks.remember_rate("b" * 64, 12)
            self.assertIn(w.BACKUP_FIRST, self.review_copy()["written"])
            copy_checks.remember_rate("a" * 64, (c.CHUNK + 9) / 120)
            card = self.review_copy()
            self.assertIn("about 2 minutes", card["written"])
            with patch.object(c, "SLICE", 0):
                view = self.approve(card)
                job = self.job
                while job.step != "write" or not job.done:
                    view = self.step()
                self.assertIn("Checking adds", view["written"])
                with patch.object(c.time, "monotonic", return_value=job.phase_started + 2):
                    extra, left = job.estimate()
                    self.assertAlmostEqual(extra, job.plan.size * 2 / job.done)
                    self.assertGreaterEqual(left, extra)
                while job.step != "verify" or not job.done:
                    view = self.step()
                with patch.object(c.time, "monotonic", return_value=job.phase_started + 7):
                    extra, left = job.estimate()
                    self.assertAlmostEqual(extra, job.plan.size * 7 / job.done)
                    self.assertAlmostEqual(left, extra - 7)
            self.finish(view)
            self.assertNotEqual(copy_checks.last_rate("a" * 64), (c.CHUNK + 9) / 120)
            self.assertEqual(copy_checks.last_rate("b" * 64), 12)
            self.assertNotIn(w.BACKUP_FIRST, self.finish(self.ask("Back up my documents"))["written"])

    def test_one_bad_block_is_repaired_and_checked_before_finishing(self):
        card = self.review_copy()
        real = os.preadv
        damaged = False

        def corrupt_once(fd, buffers, at):
            nonlocal damaged
            n = real(fd, buffers, at)
            if at == c.CHUNK and not damaged:
                buffers[0][0] ^= 1
                damaged = True
            return n

        with patch.object(os, "preadv", side_effect=corrupt_once):
            result = self.finish(self.approve(card))
        self.assertEqual(result["eyebrow"], w.VERIFIED)
        self.assertIn(w.BACKUP_REPAIRED, result["written"])
        self.assertEqual(backup_job.receipt(self.row).repairs, 1)
        self.assertFalse(backup_job.unreliable(self.s.jobs.rows(), self.job.drive))
        completed, = self.usb.iterdir()
        self.assertEqual((completed / "Family/Birthday").read_bytes(), self.file.read_bytes())

    def test_corrupt_read_after_all_writes_never_finishes_or_offers_bad_drive(self):
        card = self.review_copy()
        real = os.preadv

        def corrupt(fd, buffers, at):
            n = real(fd, buffers, at)
            if n:
                buffers[0][0] ^= 1
            return n

        with patch.object(os, "preadv", side_effect=corrupt):
            result = self.finish(self.approve(card))
        self.assertEqual(result["title"], w.BACKUP_FAILED)
        self.assertIn(w.BACKUP_ERRORS["verify"], result["written"])
        self.assertIn("Vacation", result["detail"])
        self.left()
        self.assertEqual(self.row["state"], "failed")
        self.send("fold")
        self.send("open")
        self.assertIn("couldn’t verify", self.ask("Is my backup drive ready?")["written"])
        self.assertNotIn("review", self.finish(self.ask("back up my documents")))

    def test_no_buffered_fallback_for_short_or_unsupported_reads(self):
        for target, kwargs in (("One", {"return_value": 0}), ("Two", {"side_effect": OSError})):
            self.usb = self.base / target
            self.usb.mkdir()
            self.table[self.usb] = "vfat"
            self.mounts[:] = [(self.mount, self.usb)]
            card = self.finish(self.ask("back up my documents"))
            with patch.object(os, "preadv", **kwargs):
                result = self.finish(self.approve(card))
            self.assertEqual(result["title"], w.BACKUP_FAILED)
            self.left()

    def test_fat_limit_and_bad_names_are_listed_before_any_write(self):
        (self.docs / "Trip:2026.jpg").touch()
        (self.docs / "Why?.txt").touch()
        with (self.docs / "Summer.mkv").open("wb") as sparse:
            sparse.truncate(4 << 30)
        result = self.finish(self.ask("back up my documents"))
        for part in ("Summer.mkv", "Trip:2026.jpg", "Why?.txt", "FAT32"):
            self.assertIn(part, result["written"])
        self.assertNotIn("review", result)
        self.assertFalse(list(self.usb.iterdir()))
        self.assertFalse(c.incompatible("OK", (4 << 30) - 1, "vfat"))
        self.assertFalse(c.incompatible("OK", 4 << 30, "exfat"))

    def test_stale_source_and_replacement_mount_before_approval(self):
        card = self.review_copy()
        self.file.write_bytes(b"x" * self.file.stat().st_size)
        self.assertIn(w.BACKUP_ERRORS["changed"], self.finish(self.approve(card))["written"])
        card = self.review_copy()
        self.usb.rename(self.base / "unplugged")
        self.usb.mkdir()
        self.assertIn(w.BACKUP_ERRORS["drive"], self.finish(self.approve(card))["written"])
        self.assertFalse(list(self.usb.iterdir()))

    def test_no_existing_file_or_empty_directory_is_ever_replaced(self):
        card = self.review_copy()
        incomplete = self.approve(card)
        first = self.usb / self.job.name
        first.mkdir()
        second = first.with_name(first.name + " (2)")
        second.write_bytes(b"Keep this")
        result = self.finish(incomplete)
        self.assertEqual(result["detail"], first.name + " (3)")
        self.assertEqual(second.read_bytes(), b"Keep this")
        self.assertFalse(list(first.iterdir()))

    def test_no_drive_opens_files_only_on_click_and_remembers_chosen_folder(self):
        self.mounts.clear()
        with patch.object(c.home, "show_uri", return_value=True) as show:
            prompt = self.ask("Back up my documents")
            self.assertIn(w.BACKUP_OPEN, prompt["written"])
            show.assert_not_called()
            self.assertTrue(self.pick(prompt, w.BACKUP_OPEN)["handoff"])
            show.assert_called_once_with(self.home.as_uri())
        prompt = self.ask("back up my documents")
        self.mounts.append((self.mount, self.usb))
        self.assertIn("review", self.finish(self.pick(prompt, w.RETRY)))
        self.assertFalse(list(self.usb.iterdir()))

    def test_drive_sequence_changes_and_too_little_room_at_the_end(self):
        card = self.review_copy()
        with patch.object(c, "disk_sequence", return_value=123):
            self.assertIn(w.BACKUP_ERRORS["drive"], self.finish(self.approve(card))["written"])
        card = self.review_copy()
        space = os.statvfs(self.usb)
        with patch.object(c, "SLICE", 0):
            view = self.approve(card)
            while self.job.step != "final":
                view = self.step()
        low = types.SimpleNamespace(f_blocks=space.f_blocks, f_frsize=space.f_frsize, f_flag=0, f_bavail=3)
        with patch.object(os, "fstatvfs", return_value=low):
            self.assertIn(w.BACKUP_ERRORS["full"], self.finish(view)["written"])
        self.left()

    def test_two_drives_require_a_choice_and_reject_a_swap(self):
        second = self.base / "Second"
        second.mkdir()
        self.table[second] = "ext4"
        self.mounts.append((self.mount + 100, second))
        real = c.mount_id

        def volume(fd):
            path = Path(os.readlink(f"/proc/self/fd/{fd}"))
            return self.mount + 100 if path.is_relative_to(second) else real(fd)

        with patch.object(c, "mount_id", side_effect=volume):
            choices = self.ask("back up my documents")
            self.assertIn("Second", choices["written"])
            self.assertIn("Vacation", choices["written"])
            self.assertNotIn("review", choices)
            self.mounts.pop()
            self.assertIn(w.BACKUP_ERRORS["drive"], self.pick(choices, "Second")["body"])
            self.assertFalse(list(self.usb.iterdir()))
            self.assertFalse(list(second.iterdir()))

    def test_late_source_change_and_drive_removal_leave_only_an_incomplete_copy(self):
        card = self.review_copy()
        with patch.object(c, "SLICE", 0):
            view = self.approve(card)
            while self.job.step != "verify":
                view = self.step()
            (self.docs / "Another").write_bytes(b"hi")
        self.assertIn(w.BACKUP_ERRORS["changed"], self.finish(view)["written"])
        self.left()
        self.usb.rename(self.base / "one")
        self.usb.mkdir()
        card = self.finish(self.ask("back up my documents"))
        with patch.object(c, "SLICE", 0):
            view = self.approve(card)
            while self.job.step != "verify":
                view = self.step()
            self.mounts.clear()
        self.assertIn(w.BACKUP_ERRORS["drive"], self.finish(view)["written"])
        self.left()

    def test_stop_and_duplicate_approval_close_descriptors(self):
        for event in ("choose", "ask"):
            card = self.review_copy()
            before = len(os.listdir("/proc/self/fd"))
            with patch.object(c, "SLICE", 0):
                view = self.approve(card)
                while self.job.step != "write" or not self.job.done:
                    view = self.step()
                self.assertEqual(self.approve(card)["title"], w.EXPIRED)
                view = self.ask("How's the backup going?")
                if event == "choose":
                    self.pick(view, w.BACKUP_STOP)
                else:
                    self.ask("Stop the copy")
                self.assertIn("Incomplete", self.finish(view)["detail"])
            self.assertFalse(self.s.jobs.live())
            self.assertFalse(self.send("scan"))
            self.assertLessEqual(len(os.listdir("/proc/self/fd")), before)
            self.left().rename(self.home / event)
            self.assertTrue(self.file.is_file())

    def test_nearly_full_or_read_only_is_never_ready_and_free_space_is_rechecked(self):
        card = self.review_copy()
        space = types.SimpleNamespace(f_blocks=1 << 20, f_frsize=4096, f_flag=0, f_bavail=3)
        with patch.object(os, "fstatvfs", return_value=space):
            self.assertIn("nearly full", self.ask("check my backup drive")["written"])
            self.assertNotIn("review", self.finish(self.ask("back up my documents")))
            space.f_flag = os.ST_RDONLY
            self.assertIn("read-only", self.ask("check my backup drive")["written"])
        self.assertEqual(self.approve(card)["title"], w.EXPIRED)
        card = self.review_copy()
        space.f_flag = 0
        with patch.object(os, "fstatvfs", return_value=space):
            self.assertNotEqual(self.finish(self.approve(card)).get("eyebrow"), w.VERIFIED)
        self.assertFalse(list(self.usb.iterdir()))

    def test_same_volume_nested_mount_fifo_symlink_and_paths(self):
        with patch.object(c, "separate", return_value=False):
            self.assertNotIn("review", self.finish(self.ask("Back up my documents")))
        self.table[self.docs / "Family"] = "nfs"
        self.assertIn(w.BACKUP_ERRORS["link"], self.finish(self.ask("Back up my documents"))["written"])
        del self.table[self.docs / "Family"]
        link = self.docs / "shortcut"
        link.symlink_to(self.home)
        self.assertIn(w.BACKUP_ERRORS["link"], self.finish(self.ask("Back up my documents"))["written"])
        link.rename(self.home / "link")
        os.mkfifo(self.docs / "special")
        self.assertIn(w.BACKUP_ERRORS["link"], self.finish(self.ask("Back up my documents"))["written"])
        for folder in ("../Documents", "", ".config", "/home"):
            with self.assertRaises(ValueError):
                self.s.plan("backup.run", folder=folder, drive=str(self.mount))
        self.assertFalse(list(self.usb.iterdir()))

    def test_question_teaching_refusal_and_cli_never_start_copy(self):
        for question in ("Don't back up my documents", "back up my documents and put them back",
                         "what would back up my documents look like", "back up /etc", "copy Documents; ls",
                         "back up my documents to the cloud"):
            self.assertNotIn("review", self.finish(self.ask(question)))
        code = self.ask("What’s the command to back up my documents?")
        self.assertEqual(code["code"], "bro bigbro backup documents")
        self.assertIsNone(self.s.backup.job)
        with patch.dict(os.environ, HYPRBRO_BIGBRO_BACKUP="documents"):
            self.s = session.Session()
            self.addCleanup(self.s.jobs.clear)
            self.assertIn("review", self.finish(self.send("open")))
        self.assertIsNone(backups.launch("../Documents"))
        self.assertFalse(list(self.usb.iterdir()))
        for phrase, arg in (("back up my documents", "documents"), ("back up my photos", "pictures"),
                            ("check my backup drive", "status"), ("make a backup", "")):
            matches, state = grammar.resolve(phrase, cat=session.sentences(), fuzzy=False)
            self.assertEqual(state, "ok", phrase)
            self.assertEqual(list(matches[0].argv), ["bigbro", "backup"] + ([arg] if arg else []))


if __name__ == "__main__":
    unittest.main()
