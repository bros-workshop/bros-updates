"""Guarded disposable filesystem fixtures. No hardware enumeration."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from dataclasses import replace
import fcntl
import os
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import MagicMock, patch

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

    def test_a_folder_with_too_many_files_does_not_stop_the_rest(self):
        for i in range(30):
            (self.school / f"note {i}").write_text("x")
        with patch.object(usb, "MAX_ENTRIES", 25):
            plan = b.review(self.pack, self.group)
            self.assertEqual((plan.large, plan.skipped), (["School"], ["School"]))
            self.assertFalse(plan.select(["School"]))
            self.assertTrue(plan.select(["Documents"]))
            saved = b.save(plan, self.group, True, 10000000)[0]
            self.assertEqual(set(saved.files), set(plan.files))
            self.assertEqual(b.choices(), self.group)            # the folder comes back once it fits
        # Each folder fits and both together don't: the page opens, and only that backup is refused.
        both = b.review(self.pack, self.group)
        self.assertFalse(both.large)
        with patch.object(usb, "MAX_ENTRIES", len(both.files) - 1), self.assertRaisesRegex(b.Refused, "limit"):
            b.save(both, self.group, True, 10000000)

    def test_a_linked_folder_is_left_out_by_name(self):
        import backpack_screen as screen
        big = self.home / "big disk/Pictures"
        big.mkdir(parents=True)
        (big / "Cat").write_text("Cat")
        (self.home / "Pictures").symlink_to(big)
        groups = [*self.group, "Pictures"]
        plan = b.review(self.pack, groups)
        # School/link leads to Documents, which is in the backup itself.
        self.assertEqual(plan.linked(groups), {"Pictures": big})
        self.assertEqual(plan.linked(self.group), {})
        self.assertEqual(plan.linked(["School"]), {"School/link": self.docs})
        self.assertNotIn("Pictures/Cat", plan.files)
        said = screen.left_out(plan.linked(groups))
        self.assertIn(f"Pictures is a link to {big}", said)
        many = screen.left_out(dict.fromkeys(["A", "B", "C", "D", "E"], big))
        self.assertIn("A, B, C and 2 more are links", many)
        self.assertIn("A and B are links", screen.left_out(dict.fromkeys(["A", "B"], big)))

    def test_names_from_a_mac_and_emoji_are_kept(self):
        names = ["Screenshot at 3.45.12\u202fPM", "Prix\u00a0: 10", "Family \U0001f468\u200d\U0001f469\u200d\U0001f467", "New \U0001fbff"]
        for name in names:
            (self.school / name).write_text(name)
        odd = ["Two\nlines", "Bell\a", os.fsdecode(b"Old \xff")]
        for name in odd:
            (self.school / name).write_text("odd")
        snap = self.backup()
        for name in names:
            self.assertIn("School/" + name, snap.files)
        self.assertFalse([p for p in snap.files if p.removeprefix("School/") in odd])
        self.assertEqual(self.versions(), [snap])
        (self.school / names[0]).unlink()
        copy, = b.restore(self.pack, self.vault, snap, ["School/" + names[0]], True, original={"School/" + names[0]})
        self.assertEqual(copy.read_text(), names[0])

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
                            ("when was my last backup", ["status"]), ("set up a backup drive", []),
                            ("change my backpack drive", []), ("undelete a file", ["restore"]),
                            ("show my backups", ["restore"]), ("is my backup ok", ["status"])):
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

    def test_one_close_is_enough_while_backpack_works(self):
        import backpack_screen as screen
        for ends in ("found", b.Refused("stop")):
            window = MagicMock(active=False, leaving=False)
            window.stop.is_set.return_value = False

            def work():
                self.assertTrue(screen.Window.close_request(window), "a copy ends safely first")
                window.stop.set.assert_called_once_with()
                if isinstance(ends, Exception):
                    raise ends
                return ends

            with patch.object(screen, "button"), patch.object(screen.threading, "Thread", 
                    side_effect=lambda target, daemon: MagicMock(start=target)), \
                    patch.object(screen.GLib, "idle_add", side_effect=lambda call, *args: call(*args)):
                screen.Window.job(window, "Looking for your drive", work, window.next_page)
            window.destroy.assert_called_once_with()
            window.next_page.assert_not_called()
            window.failed.assert_not_called()

    def test_a_drive_it_cannot_use_says_why_and_what_to_do(self):
        from hardware.lib import drives
        self.assertEqual(d.others([self.pack]), [])
        for fs, why in (("fuseblk", "eject it once in Windows"), ("ntfs", "exFAT"), ("hfsplus", "this format (hfsplus)")):
            self.table[self.usb] = fs
            self.assertEqual(list(d.available()), [])
            (name, said), = d.others([])
            self.assertEqual(name, "Vacation")
            self.assertIn(why, said)
        self.table[self.usb] = "ntfs3"
        pack, = d.available()
        self.assertEqual(d.others([pack]), [], "the usual Windows driver is accepted")
        with patch.object(d, "identity", side_effect=b.Refused("drive")):
            self.assertEqual(list(d.available()), [])
            self.assertIn("no serial number", d.others([])[0][1])
        self.mounts.clear()
        volume = drives.Volume("v", "Photos", (), format="ntfs")
        closed = drives.Drive("d", "Photos", "", frozenset(), frozenset(), (volume,), True, True)
        with patch.object(drives, "connect", return_value=MagicMock()), patch.object(drives, "read", return_value=[closed]):
            self.assertEqual(d.others([]), [("Photos", d.CLOSED_WINDOWS)])

    def test_connecting_the_drive_it_asked_for_is_enough(self):
        import backpack_screen as screen
        parts = {name: MagicMock() for name in ("Gtk", "GLib", "button", "col", "box", "header", "scroll", "text")}
        with patch.multiple(screen, **parts):
            parts["GLib"].idle_add.side_effect = lambda call, *args: call(*args)
            for packs, asks in (([], 1), ([self.pack], 0)):
                parts["GLib"].io_add_watch.reset_mock()
                window = MagicMock(mount_watch=None)
                for name in ("stop_watch", "watch_mounts"):
                    setattr(window, name, getattr(screen.Window, name).__get__(window))
                screen.Window.choose_drive(window, packs, [("Old stick", "Why")], "restore")
                self.assertEqual(parts["GLib"].io_add_watch.call_count, asks)
                if asks:
                    mounted = parts["GLib"].io_add_watch.call_args.args[-1]
                    mounted()
                    mounted()                               # one drive can change the list twice
                    window.open.assert_called_once_with("restore")
                    self.assertIsNone(window.mount_watch)

    def test_adding_a_folder_keeps_the_other_choices(self):
        import backpack_screen as screen
        (Path.home() / "Zines").mkdir(exist_ok=True)

        class Choice:
            def __init__(self, value):
                self.value = value
                self.get_active = self.get_value = lambda: self.value
                self.set_active = self.set_value = lambda new: setattr(self, "value", new)
                self.update = lambda: None

        class Page:
            """Starts like the real one: checks on, a tenth of the drive for older versions."""
            def __init__(self, plan, groups, *_):
                self.options, self.groups = dict.fromkeys(groups), lambda: list(groups)
                self.check, self.limit = Choice(True), Choice(12.0)

        with patch.multiple(screen, Gtk=MagicMock(), Backup=Page):
            screen.Gtk.Dialog.return_value.run.return_value = screen.Gtk.ResponseType.OK
            screen.Gtk.ComboBoxText.return_value.get_active_text.return_value = "Zines"
            window = MagicMock(review=Page(None, ["Documents"]))
            window.review.check.value, window.review.limit.value = False, 60.0
            window.job.side_effect = lambda title, work, shown, **_: shown(MagicMock())
            window.plan = screen.Window.plan.__get__(window)
            screen.Window.add_folder(window, self.pack, None)
        self.assertEqual(window.review.groups(), ["Documents", "Zines"])
        self.assertEqual((window.review.check.value, window.review.limit.value), (False, 60.0),
                         "older versions would go early")

    def test_asking_again_brings_the_open_window_forward(self):
        import subprocess
        run = self.home / "run"
        stub = self.home / "stub"
        run.mkdir()
        stub.mkdir()
        log = self.home / "asked"
        (stub / "hyprctl").write_text("#!/usr/bin/bash\ncase $* in *clients*) echo '[{\"pid\":1,\"address\":\"0x1\"},"
                                      "{\"pid\":4321,\"address\":\"0xabc\"}]';; *) echo \"$*\" >> %s;; esac\n" % log)
        (stub / "python3").write_text("#!/usr/bin/bash\ncase $* in *backpack_screen.py*) echo opened >> %s;; "
                                      "*) exec /usr/bin/python3 \"$@\";; esac\n" % log)
        for tool in stub.iterdir():
            tool.chmod(0o755)
        lock = run / "bros-backpack.lock"
        env = dict(os.environ, HYPRBRO_NO_LIVE="0", HYPRBRO_ROOT=str(Path(b.__file__).resolve().parents[1]),
                   XDG_RUNTIME_DIR=str(run), PATH=f"{stub}:{os.environ['PATH']}", HYPRLAND_INSTANCE_SIGNATURE="test")
        script = Path(b.__file__).with_name("bin") / "bro-backpack"

        def ask(word):
            subprocess.run([str(script), word], env=env, check=True, timeout=20)
            text = log.read_text() if log.exists() else ""
            log.unlink(missing_ok=True)
            return text

        with lock.open("w") as held:
            held.write("4321\n")
            held.flush()
            fcntl.flock(held, fcntl.LOCK_EX)
            self.assertIn('hl.dsp.focus({ window = "address:0xabc" })', ask("backup"))
            self.assertEqual(ask("offer"), "", "an open Backpack does not offer itself again")
        self.assertEqual(ask("offer"), "opened\n")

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

    def test_what_its_page_says(self):
        said = d.page()
        self.assertEqual((said["title"], said["warn"], said["lamps"]), ("No backup yet", False, [1, 1]))
        self.assertRegex(said["detail"], r"^[0-9.]+ [GT]B USB drive, plugged in$")
        self.assertEqual(said["hide"], [])
        self.backup()
        said = d.page()
        self.assertEqual((said["title"], said["hide"]), ("Last backup today", []))
        day = 86400 * 10 ** 9
        for age, words in ((1, "yesterday"), (3, "3 days ago")):
            self.assertEqual(d.ago(time.time_ns() - age * day), words)
        self.changed.write_text("again")
        self.backup(check=False)
        said = d.page()
        self.assertTrue(said["warn"])
        self.assertIn("wasn’t checked", said["title"])
        with patch.object(d, "available", return_value=iter(())):
            said = d.page()
        self.assertEqual((said["detail"], said["lamps"]), ("Plug in your Backpack drive to back up", [1, 0]))
        d.stop()
        said = d.page()
        self.assertEqual((said["title"], said["warn"], said["hide"]), ("No Backpack in use", False, ["stop"]))
        self.assertRegex(said["detail"], r"plugged in\. It holds earlier backups$")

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

    def test_a_full_backpack_still_speaks_up(self):
        full = replace(self.pack, disk=replace(self.pack.disk, free=0))
        with patch.object(d.subprocess, "run") as notice, patch.object(d, "available", return_value=[full]):
            d.offer()
        self.assertEqual(notice.call_count, 1, "backups would stop without a word")


if __name__ == "__main__":
    unittest.main()
