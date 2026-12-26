"""Letting a Backpack drive go, using it again, and deleting its backups. Disposable folders only."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from dataclasses import replace
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t_backup import BackupCase
import backpack as b
import backpack_drive as d
import backpack_screen as screen
import backup_drive as usb


class Stop(BackupCase):
    def setUp(self):
        super().setUp()
        for hook in (patch.object(usb, "disk_sequence", return_value=41),
                     patch.object(d, "identity", return_value="test-volume")):
            hook.start()
            self.addCleanup(hook.stop)
        self.pack, = d.available()
        self.essay = self.home / "School/Essay"
        self.essay.parent.mkdir()
        self.essay.write_text("First draft")
        self.mine = self.usb / "my own file"
        self.mine.write_text("mine")
        b.pair(self.pack)
        self.vault, self.key = b.account(self.pack)
        self.root = self.usb / self.vault

    def backup(self, groups=("Documents", "School")):
        return b.save(b.review(self.pack, groups), groups, True, 10000000)[0]

    def test_it_stops_offering_and_the_backups_stay(self):
        self.backup()
        before = sorted(p.name for p in self.root.iterdir())
        d.stop()
        with patch.object(d.subprocess, "run") as notice:
            d.offer()
        notice.assert_not_called()
        self.assertEqual(d.status(), "No Backpack in use")
        self.assertNotIn("key", d.saved())
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), before)
        self.essay.unlink()
        snap, = b.indexes(self.pack, self.vault, b.auth(self.pack, self.vault))
        self.assertEqual(b.auth(self.pack, self.vault), self.key, "its backups are still trusted")
        b.restore(self.pack, self.vault, snap, ["School/Essay"], True, original={"School/Essay"})
        self.assertEqual(self.essay.read_text(), "First draft")

    def test_used_again_it_goes_on_where_it_stopped(self):
        self.backup()
        settings = {k: v for k, v in d.saved().items() if k != "past"}
        d.stop()
        self.assertTrue(b.again(self.pack))
        self.assertEqual(d.saved(), {**settings, "past": {}})
        plan = b.review(self.pack, ["Documents", "School"])
        self.assertEqual(plan.changes(plan.files), {}, "nothing is copied twice")

    def test_a_new_drive_keeps_the_old_one_good(self):
        self.backup()
        d.use("second-drive", vault="BrOS Backups " + "a" * 16, auth="00", label="Second")
        self.assertEqual(d.saved()["key"], "second-drive")
        self.assertEqual(b.auth(self.pack, self.vault), self.key)
        self.assertTrue(b.again(self.pack))
        self.assertEqual((d.saved()["key"], list(d.saved()["past"])), (self.pack.key, ["second-drive"]))
        for n in range(9):
            d.use(f"drive-{n}", vault="x", auth="00")
        self.assertEqual(len(d.saved()["past"]), 5)

    def test_a_drive_without_its_backups_starts_new(self):
        d.stop()
        self.root.rename(self.usb / "moved")
        self.assertFalse(b.again(self.pack))
        self.assertIsNone(b.kept(self.pack))
        self.assertIsNone(d.earlier(self.pack.key))

    def test_a_drive_in_use_can_not_be_cleared(self):
        self.backup()
        for _ in range(2):
            with self.assertRaises(b.Refused):
                b.erase(self.pack)
            d.saved()
        self.assertEqual(len(b.indexes(self.pack, self.vault, self.key)), 1)

    def test_deleting_counts_first_and_takes_only_its_own(self):
        self.backup()
        self.essay.write_text("Second draft")
        self.backup()
        self.essay.unlink()
        d.stop()
        kept = b.kept(self.pack)
        self.assertEqual((len(kept.dates), kept.only), (2, 1))
        self.assertGreater(kept.size, len("First draft" + "Second draft"))
        self.assertTrue(self.root.is_dir(), "looking deletes nothing")
        stranger = self.root / "notes.txt"
        stranger.write_text("not from BrOS")
        said = []
        self.assertEqual(b.erase(self.pack, lambda *event: said.append(event)), 1)
        self.assertEqual([p.name for p in self.root.iterdir()], ["notes.txt"])
        self.assertEqual([e[1][:2] for e in said if e[0] == "date"], [(1, 2), (2, 2)])
        self.assertIsNone(d.earlier(self.pack.key))

    def test_the_whole_folder_goes_and_nothing_else(self):
        self.backup()
        d.stop()
        self.assertEqual(b.erase(self.pack), 0)
        self.assertFalse(self.root.exists())
        self.assertEqual(self.mine.read_text(), "mine")
        self.assertEqual(self.essay.read_text(), "First draft")

    def test_a_stop_leaves_the_newer_backups_whole(self):
        for draft in ("One", "Two", "Three"):
            self.essay.write_text(draft)
            self.backup()
        d.stop()

        def stop(phase, event):
            if phase == "date" and event[0] == 2:
                raise b.Refused("stop")

        with self.assertRaises(b.Refused):
            b.erase(self.pack, stop)
        snaps = b.indexes(self.pack, self.vault, self.key)
        self.assertEqual(len(snaps), 2)
        self.essay.unlink()
        for snap, draft in zip(snaps, ("Three", "Two"), strict=True):
            path, = b.restore(self.pack, self.vault, snap, ["School/Essay"], True)
            self.assertEqual(path.read_text(), draft)
        self.assertEqual(b.erase(self.pack), 0)
        self.assertFalse(self.root.exists())

    def test_an_unfinished_backup_goes_too(self):
        with self.assertRaises(b.Refused):
            def cut(phase, event):
                if phase == "file":
                    raise b.Refused("stop")
            b.save(b.review(self.pack, ["Documents", "School"]), ["Documents", "School"], True, 10000000, cut)
        self.assertTrue(list(self.root.iterdir()))
        d.stop()
        self.assertEqual(b.kept(self.pack).dates, ())
        self.assertEqual(b.erase(self.pack), 0)
        self.assertFalse(self.root.exists())

    def test_the_pages_ask_twice_and_say_what_is_lost(self):
        self.backup()
        self.essay.unlink()
        window, pressed, shown = MagicMock(), {}, []
        window.stop.is_set.return_value = False
        window.job = lambda title, work, done, **_: done(work())
        window.panel = lambda title, note, *buttons, **_: shown.append((title, note, [x[0] for x in buttons])) or pressed.update(dict(buttons))
        for name in ("stopping", "stopped", "with_earlier", "use_again", "look_before_deleting", "delete"):
            setattr(window, name, getattr(screen.Window, name).__get__(window))
        with patch.object(screen, "button", side_effect=lambda text, style="", action=None: (text, action)), \
             patch.object(screen, "GLib"):
            screen.Window.open(window, "stop")
            self.assertTrue(d.saved().get("key"), "asking changes nothing")
            pressed["Stop using it"]()
            self.assertNotIn("key", d.saved())
            self.assertTrue(self.root.is_dir())
            pressed["Delete the backups"]()
            self.assertTrue(self.root.is_dir(), "the second page asks again")
            title, note, buttons = shown[-1]
            self.assertIn("1 file in them is no longer on this computer", note)
            self.assertEqual(buttons, ["Delete the backups", "Restore files", "Keep them"])
            with patch.object(d, "available", return_value=[]):
                window.look_before_deleting(self.pack.key)
            self.assertIn("Connect ", shown[-1][0])
            window.watch_mounts.assert_called_once()
            window.look_before_deleting(self.pack.key)
            pressed["Delete the backups"]()
            self.assertEqual(shown[-1][0], "The backups are deleted")
            self.assertFalse(self.root.exists())
            screen.Window.open(window, "stop")
            self.assertEqual(shown[-1][0], "You aren’t using a Backpack")


if __name__ == "__main__":
    unittest.main()
