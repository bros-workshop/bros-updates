"""Guarded disposable filesystem fixtures. No hardware enumeration."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_backup import BackupCase
import backpack as b
import backpack_drive as d
import backup_drive as usb


class TestPack(BackupCase):
    def setUp(self):
        super().setUp()
        for hook in (patch.object(usb, "disk_sequence", return_value=41),
                     patch.object(d, "identity", return_value="test-volume")):
            hook.start()
            self.addCleanup(hook.stop)
        self.pack, = d.available()
        self.group = ["Documents", "School", "BrOS settings"]
        self.school = self.home / "School"
        (self.school / ".git").mkdir(parents=True)
        (self.school / ".git/HEAD").write_text("local work")
        (self.school / "steamapps").mkdir()
        (self.school / "steamapps/game").write_text("payload")
        (self.school / "link").symlink_to(self.docs)
        self.changed = self.school / "Essay"
        self.changed.write_text("First draft")
        self.other = self.usb / "unrelated"
        self.other.write_bytes(b"original")
        b.pair(self.pack)
        self.vault, self.key = b.account(self.pack)
        self.root = self.usb / self.vault

    def backup(self, check=True, limit=10000000, progress=lambda *_: None):
        return b.save(b.review(self.pack, self.group), self.group, check, limit, progress)[0]

    def versions(self):
        return b.indexes(self.pack, self.vault, self.key)

    def test_versions_restore_elsewhere_and_keep_current(self):
        one = self.backup()
        self.assertIn("School/.git/HEAD", one.files)
        self.assertIn(".local/state/hyprbro/deck.json", one.files)
        self.assertNotIn("School/steamapps/game", one.files)
        self.assertNotIn("School/link", one.files)
        self.changed.write_text("Second draft")
        plan = b.review(self.pack, self.group)
        self.assertEqual(list(plan.changes(plan.files)), ["School/Essay"])
        two = b.save(plan, self.group, True, 10000000)[0]
        self.assertEqual(one.files["Documents/empty"], two.files["Documents/empty"])
        self.changed.unlink()
        self.backup()
        self.changed.write_text("Even newer")
        fresh = self.home / "elsewhere"
        fresh.mkdir()
        with patch.dict(os.environ, HOME=str(fresh), HYPRBRO_STATE=str(fresh / "state")):
            self.assertEqual(b.vaults(self.pack), [self.vault])
            rows = b.indexes(self.pack, self.vault)
            for snap, value in zip(rows[1:], ["Second draft", "First draft"], strict=True):
                restored = b.restore(self.pack, self.vault, snap, list(snap.files), True)
                saved = fresh if snap == rows[1] else fresh / (b.destination(snap) + " (2)")
                self.assertEqual((saved / "School/Essay").read_text(), value)
                self.assertTrue(any(p.name == "HEAD" and p.read_text() == "local work" for p in restored))
        self.assertEqual(self.changed.read_text(), "Even newer")

    def test_a_file_the_drive_cannot_take_does_not_stop_the_rest(self):
        (self.school / "game.mkv").write_bytes(b"x" * 5000)
        locked = self.school / "locked"
        locked.write_text("not yours")
        locked.chmod(0)
        with patch.object(usb, "incompatible", lambda _name, size, _fs: "size" if size == 5000 else ""):
            plan = b.review(self.pack, self.group)
            self.assertLessEqual({"School/game.mkv", "School/locked"}, set(plan.skipped))
            saved = b.save(plan, self.group, True, 10000000)[0]
        self.assertIn("School/Essay", saved.files)
        self.assertNotIn("School/game.mkv", saved.files)

    def test_history_budget_and_size_only(self):
        first = self.backup(False)
        self.assertFalse(first.checked)
        self.assertIsNone(d.saved()["good"])
        self.changed.write_text("second")
        second = self.backup()
        self.assertEqual(d.saved()["good"], second.date)
        self.changed.write_text("third")
        third = self.backup(limit=1)
        self.assertEqual(self.versions(), [third])
        self.assertFalse((self.root / first.files["School/Essay"]["id"]).exists())
        self.assertTrue((self.root / first.files["Documents/empty"]["id"]).exists())
        self.assertEqual(self.other.read_bytes(), b"original")

    def test_changed_selection_and_wrong_disk(self):
        plan = b.review(self.pack, self.group)
        self.changed.write_text("different")
        snap, _ = b.save(plan, self.group, True, 500)
        self.assertEqual((self.root / snap.files["School/Essay"]["id"]).read_text(), "different")
        with patch.object(d, "identity", return_value="other"):
            with self.assertRaises(b.Refused):
                b.review(self.pack, self.group)
        self.mounts.clear()
        with self.assertRaises(b.Refused):
            b.review(self.pack, self.group)
        self.assertTrue((self.root / snap.name).is_file())

    def test_edit_during_copy_reopens_replaced_file_and_defers_new_paths(self):
        writes = []
        def edit(path, event):
            if path == "School/Essay" and event.phase == "write":
                writes.append(event.done)
                if len(writes) == 1:
                    (self.school / "new").write_text("Revised essay")
                    (self.school / "new").replace(self.changed)
                    (self.school / "late").touch()

        snap = self.backup(progress=edit)
        row = snap.files["School/Essay"]
        self.assertEqual(len(writes), 2)
        self.assertEqual(row["stamp"], list(b.stamp(self.changed.stat())))
        self.assertNotIn("School/late", snap.files)
        self.changed.unlink()
        b.restore(self.pack, self.vault, snap, ["School/Essay"], True)
        self.assertEqual(self.changed.read_text(), "Revised essay")

    def test_busy_files_use_prior_bytes_or_wait_for_next_date(self):
        first = self.backup(False)
        fresh = self.school / "New"
        self.changed.write_text("second")
        fresh.write_text("new")
        writes = []
        def edit(path, event):
            if path in ("School/Essay", "School/New") and event.phase == "write":
                writes.append(path)
                with (self.home / path).open("a") as handle:
                    handle.write("!")

        snap = self.backup(progress=edit)
        self.assertEqual(snap.busy, ["School/Essay", "School/New"])
        self.assertEqual(len(writes), 6)
        self.assertEqual(snap.files["School/Essay"], first.files["School/Essay"])
        self.assertNotIn("School/New", snap.files)
        copy, = b.restore(self.pack, self.vault, snap, ["School/Essay"], True)
        self.assertEqual(copy.read_text(), "First draft")
        plan = b.review(self.pack, ["School"])
        self.assertEqual(set(plan.changes(plan.files)), set(snap.busy))

    def test_deleted_during_and_after_copy_is_omitted(self):
        first = self.backup()
        self.changed.write_text("in progress")
        def remove(path, event):
            if path == "School/Essay" and event.phase == "write":
                self.changed.unlink()
                self.file.unlink()
        snap = self.backup(progress=remove)
        self.assertNotIn("School/Essay", snap.files)
        self.assertNotIn("Documents/Family/Birthday", snap.files)
        self.assertEqual(self.versions(), [snap, first])
        self.assertTrue(self.other.exists())

    def test_cold_retry_after_nine_tenths_only_writes_last_file(self):
        folder = self.home / "Projects"
        folder.mkdir()
        groups = ["Projects"]
        for i in range(10):
            (folder / str(i)).write_bytes(bytes([i]) * usb.CHUNK)
        plan = b.review(self.pack, groups)
        def stop(path, event):
            if path == "Projects/9" and event.phase == "write":
                raise InterruptedError
        with self.assertRaises(InterruptedError):
            b.save(plan, groups, False, 10**7, stop)
        self.assertEqual(self.versions(), [])
        del plan
        again = b.review(self.pack, groups)
        self.assertEqual(list(again.changes(again.files)), ["Projects/9"])
        self.assertLess(again.required(again.files), 2 * usb.CHUNK)
        self.assertEqual(len(list(self.root.glob("?" * 32))), 9)
        writes, verified = [], []
        write = b.copier._write
        def count(fd, offset, data):
            if len(Path(os.readlink(f"/proc/self/fd/{fd}")).name) == 32:
                writes.append(len(data))
            write(fd, offset, data)
        def check(path, event):
            if isinstance(event, b.copier.Progress) and event.phase == "verify":
                verified.append(path)
        with patch.object(b.copier, "_write", side_effect=count):
            snap, _ = b.save(again, groups, True, 10**7, check)
        self.assertEqual(sum(writes), usb.CHUNK)
        self.assertEqual(set(verified), set(again.files))
        self.assertEqual(len(list(self.root.iterdir())), 11)
        self.assertEqual(self.versions(), [snap])

    def test_resume_refreshes_edited_inputs_and_keeps_approved_paths(self):
        plan = b.review(self.pack, self.group)
        def stop(path, event):
            if path == "flush":
                raise InterruptedError
        with self.assertRaises(InterruptedError):
            b.save(plan, self.group, True, 10**7, stop)
        self.changed.write_text("after unplug")
        self.file.unlink()
        (self.school / "new").touch()
        with patch.object(b, "scan", side_effect=AssertionError("walked unapproved paths")):
            snap, _ = b.resume(plan, self.group, True, 10**7, lambda *_: None)
        self.assertEqual(snap.copied, 1)
        self.assertEqual((self.root / snap.files["School/Essay"]["id"]).read_text(), "after unplug")
        self.assertNotIn("Documents/Family/Birthday", snap.files)
        self.assertNotIn("School/new", snap.files)
        with self.assertRaisesRegex(b.Refused, "index"):
            b.resume(plan, self.group, True, 10**7, lambda *_: None)

    def test_stop_preserves_mixed_batch_and_rechecks_checkpoint_bytes(self):
        folder = self.home / "Projects"
        folder.mkdir()
        groups = ["Projects"]
        for i in range(15):
            (folder / f"{i:02}").write_text(f"file {i}")
        def stop(path, event):
            if path == "file" and event == "Projects/13":
                raise b.Refused("stop")
        with self.assertRaisesRegex(b.Refused, "stop"):
            b.save(b.review(self.pack, groups), groups, False, 10**7, stop)
        (folder / "11").write_text("edited since stop")
        again = b.review(self.pack, groups)
        self.assertEqual(len(again.ready), 13)
        self.assertEqual(list(again.changes(again.files)), ["Projects/11", "Projects/14"])
        obj = self.root / again.ready["Projects/12"]["id"]
        obj.write_text("bad! 12")
        snap, _ = b.save(again, groups, True, 10**7)
        self.assertEqual(snap.copied, 3)
        self.assertFalse(obj.exists())
        copy, = b.restore(self.pack, self.vault, snap, ["Projects/12"], True)
        self.assertEqual(copy.read_text(), "file 12")

    def test_only_busy_file_does_not_publish_empty_date_or_retire_history(self):
        first = self.backup()
        folder = self.home / "Projects"
        folder.mkdir()
        item = folder / "Sketch"
        item.write_text("rough")
        def edit(path, event):
            if path == "Projects/Sketch" and event.phase == "write":
                item.write_text(item.read_text() + "!")
        snap, _ = b.save(b.review(self.pack, ["Projects"]), ["Projects"], True, 0, edit)
        self.assertFalse(snap.name)
        self.assertEqual(snap.busy, ["Projects/Sketch"])
        self.assertEqual(self.versions(), [first])

    def test_vault_and_latest_index_must_still_match(self):
        first = self.backup()
        plan = b.review(self.pack, self.group)
        def replace_index(path, event):
            if path == "flush":
                (self.root / first.name).rename(self.root / "other")
        with self.assertRaisesRegex(b.Refused, "index"):
            b.save(plan, self.group, True, 10**7, replace_index)
        (self.root / "other").rename(self.root / first.name)
        self.root.rename(self.usb / "real")
        self.root.mkdir()
        with self.assertRaisesRegex(b.Refused, "drive"):
            b.save(plan, self.group, True, 10**7)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_executable_script_restores_owner_mode_without_special_bits(self):
        hook = self.school / ".git/pre-commit"
        hook.write_text("#!/bin/sh\nexit 0\n")
        hook.chmod(0o7755)
        snap = self.backup()
        hook.unlink()
        result, = b.restore(self.pack, self.vault, snap, ["School/.git/pre-commit"], True)
        self.assertEqual(result, hook)
        self.assertEqual(result.stat().st_mode & 0o7777, 0o700)
        self.assertEqual(result.read_text(), "#!/bin/sh\nexit 0\n")

    def test_cancel_after_flush_and_corrupt_restore(self):
        first = self.backup()
        self.changed.write_text("second")
        def stop(step, value):
            if step == "flush":
                raise InterruptedError
        with self.assertRaises(InterruptedError):
            self.backup(progress=stop)
        self.assertTrue(d.saved()["incomplete"])
        self.assertEqual(self.versions(), [first])
        (self.root / first.files["School/Essay"]["id"]).write_bytes(b"Xirst draft")
        with self.assertRaisesRegex(b.Refused, "corrupt"):
            b.restore(self.pack, self.vault, first, ["School/Essay"], True)
        self.assertFalse((self.home / b.destination(first) / "School/Essay").exists())

    def test_sentences(self):
        from lingo import grammar
        import session
        for phrase, arg in (("back up my files", []), ("get back a file I deleted", ["restore"]),
                            ("when was my last backup", ["status"])):
            matches, state = grammar.resolve(phrase.lower(), cat=session.sentences(), fuzzy=False)
            self.assertEqual(state, "ok", phrase)
            self.assertEqual(list(matches[0].argv), ["backpack", *arg])
            view = self.ask(phrase)
            self.assertEqual(view.get("ability"), "backup.personal", view)
            self.assertEqual(view["command"], "bro backpack " + (arg or ["backup"])[0])

    def test_full_and_interrupted_restore(self):
        first = self.backup()
        self.changed.unlink()
        result = b.restore(self.pack, self.vault, first, ["School/Essay"], True)
        self.assertEqual(result, [self.changed])
        self.assertEqual(self.changed.read_text(), "First draft")
        self.changed.write_text("race at restore")
        other = b.restore(self.pack, self.vault, first, ["School/Essay"], True, original={"School/Essay"})
        self.assertEqual(other[0].read_text(), "First draft")
        self.assertEqual(self.changed.read_text(), "race at restore")
        plan = b.review(self.pack, self.group)
        with patch.object(usb.Drive, "room", side_effect=b.Refused("full")):
            with self.assertRaisesRegex(b.Refused, "full"):
                b.save(plan, self.group, True, 1000)
        self.assertEqual(self.versions(), [first])

    def test_retention_preserves_deleted_until_its_turn(self):
        first = self.backup()
        self.changed.unlink()
        second = self.backup()
        self.assertNotIn("School/Essay", second.files)
        self.assertEqual(self.versions(), [second, first])
        self.assertTrue((self.root / first.files["School/Essay"]["id"]).exists())
        third = self.backup(limit=1)
        self.assertEqual(self.versions(), [third])
        self.assertFalse((self.root / first.files["School/Essay"]["id"]).exists())

    def test_guest_unplug_eio_keeps_both_dates_then_resumes(self):
        import errno
        first = self.backup()
        self.changed.write_text("second")
        second = self.backup()
        self.changed.write_text("third")
        plan = b.review(self.pack, self.group)
        real = b.copier._write

        def unplug(fd, at, data):
            if data == b"third":
                raise OSError(errno.EIO, "USB disconnected")
            return real(fd, at, data)

        with patch.object(b.copier, "_write", side_effect=unplug):
            with self.assertRaises(OSError) as raised:
                b.save(plan, self.group, True, 10**7)
        self.assertTrue(b.interrupted(raised.exception))
        self.assertIn("drive came out", b.PAUSED)
        self.assertIn("continue when it’s back", b.PAUSED)
        self.assertEqual(self.versions(), [second, first])
        for snap, expected in ((first, "First draft"), (second, "second")):
            copy, = b.restore(self.pack, self.vault, snap, ["School/Essay"], True)
            self.assertEqual(copy.read_text(), expected)
        self.assertEqual(self.changed.read_text(), "third")
        with patch.object(d, "identity", return_value="other"):
            with self.assertRaisesRegex(b.Refused, "drive"):
                b.resume(plan, self.group, True, 10**7, lambda *_: None)
        with patch.object(usb, "disk_sequence", return_value=55):
            latest, _ = b.resume(plan, self.group, True, 10**7, lambda *_: None)
        self.assertEqual(self.versions(), [latest, second, first])
        self.assertFalse(d.saved()["incomplete"])

    def test_existing_file_appears_during_publication(self):
        first = self.backup()
        self.changed.unlink()
        publish = b.copier.publish

        def arrived(parent, temp, name):
            self.changed.write_text("saved while restoring")
            return publish(parent, temp, name)

        with patch.object(b.copier, "publish", side_effect=arrived):
            with self.assertRaises(FileExistsError):
                b.restore(self.pack, self.vault, first, ["School/Essay"], True)
        self.assertEqual(self.changed.read_text(), "saved while restoring")

    def test_symlink_on_either_side_never_escapes(self):
        first = self.backup()
        outside = self.home.parent / ("outside-" + self.home.name)
        outside.mkdir()
        self.addCleanup(outside.rmdir)
        self.school.rename(self.home / "before")
        self.school.symlink_to(outside, target_is_directory=True)
        result, = b.restore(self.pack, self.vault, first, ["School/Essay"], True)
        self.assertTrue(result.is_relative_to(self.home / b.destination(first)))
        self.root.rename(self.usb / "original")
        self.root.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(OSError):
            b.restore(self.pack, self.vault, first, ["School/Essay"], True)
        self.assertEqual(list(outside.iterdir()), [])

    def test_occupied_drive_untouched_even_during_pruning(self):
        old = self.usb / "Older project"
        old.mkdir()
        other = old / "only copy.txt"
        other.write_text("sentinel")
        before = b.stamp(other.stat())
        self.backup()
        self.changed.write_text("another version")
        with patch.object(d.subprocess, "run", side_effect=AssertionError("no device tools")):
            self.backup(limit=1)
        self.assertEqual(b.stamp(other.stat()), before)
        self.assertEqual(other.read_text(), "sentinel")
        self.assertEqual(self.other.read_bytes(), b"original")

    def test_unreadable_scsi_serial_never_falls_back_to_hub(self):
        import errno
        node = self.home / "bus/hub/device/slot/block"
        node.mkdir(parents=True)
        for parent in (node.parent.parent, node.parent.parent.parent):
            for attr in ("idVendor", "idProduct", "serial"):
                (parent / attr).write_text(parent.name)
        slot = node.parent / "serial"
        slot.touch()
        read = Path.read_text

        def read_attr(path, *args, **kwargs):
            if path == slot:
                raise OSError(errno.ENXIO, "SCSI slot")
            return read(path, *args, **kwargs)

        with patch.object(Path, "read_text", read_attr):
            self.assertEqual(d.serial_for(node), "device")
            (node.parent.parent / "serial").unlink()
            with self.assertRaises(OSError):
                d.serial_for(node)

    def test_offer_once_per_insertion_and_no_silent_copy(self):
        with patch.object(d.subprocess, "run") as notice:
            d.offer()
            d.offer()
            self.assertEqual(notice.call_count, 1)
            with patch.object(usb, "disk_sequence", return_value=42):
                d.offer()
                self.assertEqual(notice.call_count, 2)
            with patch.object(d, "identity", return_value="different"):
                d.offer()
                self.assertEqual(notice.call_count, 2)
        self.assertEqual(list(self.root.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
