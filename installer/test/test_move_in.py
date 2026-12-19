import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
"""Guarded worker checks. A separate KVM run exercises the actual NTFS driver."""
from dataclasses import replace
import errno
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "migrate"))
import move_in as m
import move_in_setup as setup


class Cut(BaseException):
    pass


def stop_at(name, action=None):
    def stop(step):
        if step == name:
            if action:
                action()
            else:
                raise Cut
    return stop


class Files(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.source = self.base / "Windows"
        self.home = self.base / "BrOS"
        self.home.mkdir()
        self.root = self.source / "Users/Sam"
        self.original = self.root / "Documents/Day 1.txt"
        self.original.parent.mkdir(parents=True)
        self.data = bytes(range(256)) * 4617 + b"tail"
        self.original.write_bytes(self.data)
        self.out = self.home / "Documents/Day 1.txt"
        self.identity = ["disk", "home"]
        self.flags = {}
        self.drives = m.Drives(self.source, self.home, "Sam", "Windows", "BrOS",
                               lambda: list(self.identity), lambda fd: self.flags.get(os.fstat(fd).st_ino, 0))

    def start(self, step=lambda *_: None, check=True):
        folders = [m.scan(self.drives, name) for name in m.DEFAULTS]
        return m.Move(self.drives, checkpoint=step).start(folders, check, list(self.identity))

    def test_every_checkpoint_and_multiple_restarts(self):
        second = self.root / "Pictures/Trip/photo.jpg"
        second.parent.mkdir(parents=True)
        samples = {self.original: self.data, second: b"Summer" * 1000}
        seen = []
        for n in range(1, 80):
            for path, data in samples.items():
                path.write_bytes(data)
            seen.clear()

            def cut(step):
                seen.append(step)
                if len(seen) == n:
                    raise Cut

            try:
                self.start(cut)
            except Cut:
                for path, data in samples.items():
                    target = self.home / path.relative_to(self.root)
                    self.assertTrue(path.exists() or target.exists())
                    for file in (path, target):
                        if file.exists():
                            self.assertEqual(file.read_bytes(), data)
                if self.original.exists():
                    self.assertFalse((self.home / second.relative_to(self.root)).exists())
                m.Move(self.drives).resume()
                m.Move(self.drives).resume()
            else:
                print("All", n - 1, "worker cuts recovered", flush=True)
                break
            self.assertEqual(len([p for p in self.home.rglob("*") if p.is_file()
                                  and not p.is_relative_to(self.drives.state)]), 2)
            for path, data in samples.items():
                target = self.home / path.relative_to(self.root)
                self.assertFalse(path.exists())
                self.assertEqual(target.read_bytes(), data)
                target.unlink()
        else:
            self.fail("cut sequence never completed")

    def test_open_reader_fails_then_recovers(self):
        with self.original.open("rb"), self.assertRaises(BlockingIOError):
            self.start()
        self.assertTrue(self.original.exists())
        self.assertFalse(self.out.exists())
        m.Move(self.drives).resume()
        self.assertEqual(self.out.read_bytes(), self.data)

    def test_changed_or_replaced_before_unlink(self):
        def replace_source():
            self.original.rename(self.root / "keep")
            self.original.write_bytes(b"another file")
        with self.assertRaises(ValueError):
            self.start(stop_at("published", replace_source))
        self.assertEqual(self.original.read_bytes(), b"another file")
        self.assertEqual((self.root / "keep").read_bytes(), self.data)

    def test_no_follow_and_no_custom_system_paths(self):
        for name in ("../Windows", "/", "AppData", "NTUSER.DAT", "Program Files", "Projects/Windows.",
                     "Projects/.config", "Pictures/SteamApps"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                m.scan(self.drives, name)
        docs = self.original.parent
        (docs / "cloud").touch()
        self.flags[(docs / "cloud").stat().st_ino] = 0x1000
        (docs / "shortcut").symlink_to(self.original)
        (docs / "Library").symlink_to(self.root)
        (docs / "desktop.ini").touch()
        (docs / "junction").mkdir()
        self.flags[(docs / "junction").stat().st_ino] = 0x400
        (docs / "junction/file").touch()
        (docs / "hard").touch()
        os.link(docs / "hard", self.root / "other")
        folder = m.scan(self.drives, "Documents")
        self.assertEqual(len(folder.left), 6)
        self.assertEqual(len(folder.files), 1)
        (self.home / "Documents").symlink_to(self.base)
        with self.assertRaises(OSError):
            self.start()
        self.assertTrue(self.original.exists())
        self.assertFalse((self.base / self.original.name).exists())

    def test_profile_never_all_users(self):
        for name in ("Public", "Default", "All Users", "..", "../Windows", "appData"):
            with self.assertRaises(ValueError):
                m.scan(replace(self.drives, profile=name), "Documents")

    def test_racing_destination_and_drive_loss(self):
        with self.assertRaises(FileExistsError):
            self.start(stop_at("intent", lambda: self.out.write_bytes(b"other")))
        self.assertEqual(self.out.read_bytes(), b"other")
        with self.assertRaises(ValueError):
            m.Move(self.drives).resume()
        self.assertEqual(self.original.read_bytes(), self.data)
        m.Move(self.drives).cancel()
        with self.assertRaises(ValueError):
            self.start(stop_at("published", lambda: self.identity.reverse()))
        self.assertTrue(self.original.exists())
        with self.assertRaises(ValueError):
            m.Move(self.drives).resume()
        self.identity.reverse()
        m.Move(self.drives).resume()
        self.assertFalse(self.original.exists())
        self.assertEqual((self.out.parent / "Day 1 (2).txt").read_bytes(), self.data)

    def test_recovery_does_not_repair_someone_elses_edits(self):
        with self.assertRaises(Cut):
            self.start(stop_at("linked"))
        times = self.out.stat()
        edited = b"x" * len(self.data)
        self.out.write_bytes(edited)
        os.utime(self.out, ns=(times.st_atime_ns, times.st_mtime_ns))
        with self.assertRaises(m.local_copy.Refused):
            m.Move(self.drives).resume()
        self.assertEqual(self.out.read_bytes(), edited)
        self.assertEqual(self.original.read_bytes(), self.data)

    def test_last_instant_edit_with_restored_mtime(self):
        def edit():
            times = self.out.stat()
            self.out.write_bytes(b"X" * len(self.data))
            os.utime(self.out, ns=(times.st_atime_ns, times.st_mtime_ns))

        with self.assertRaises(ValueError):
            self.start(stop_at("retire", edit))
        self.assertEqual(self.original.read_bytes(), self.data)

    def test_off_only_skips_readback(self):
        with patch("os.preadv", side_effect=AssertionError), patch("os.fsync", wraps=os.fsync) as flush:
            self.start(check=False)
            self.assertTrue(flush.called)
        self.assertEqual(self.out.read_bytes(), self.data)

    def test_enospc_and_repeated_damage(self):
        with patch("os.pwrite", side_effect=OSError(errno.ENOSPC, "")), self.assertRaises(OSError):
            self.start()
        self.assertFalse(self.out.exists())
        with patch("os.preadv", return_value=0), self.assertRaises(m.local_copy.Refused):
            m.Move(self.drives).resume()
        self.assertEqual(self.original.read_bytes(), self.data)
        self.assertFalse(self.out.exists())
        m.Move(self.drives).resume()
        self.assertEqual(self.out.read_bytes(), self.data)

    def test_capacity_pause_uses_fresh_home_space_only(self):
        later = self.original.parent / "Next.txt"
        later.write_bytes(b"next")
        folder = m.scan(self.drives, "Documents")
        for free in (0, len(self.data) - 1, len(self.data), folder.size - 1, folder.size):
            with self.subTest(free=free):
                plan = setup.preview([folder], free, True)
                self.assertEqual(plan.home_short, folder.size - free)
                self.assertEqual(plan.before_pause, 0 if free < len(self.data) else
                                 len(self.data) if free < folder.size else folder.size)
                self.assertEqual(plan.next_short, len(self.data) - free if free < len(self.data)
                                 else folder.size - free)
                self.assertIsNone(plan.copy_seconds)
        with patch.object(m.io, "free", side_effect=[len(self.data), 0]), self.assertRaises(m.NeedsSpace) as pause:
            self.start()
        error = pause.exception
        self.assertEqual((error.index, error.required, error.free, error.app), (1, 4, 0, None))
        self.assertEqual(error.progress, m.Progress(error.job, 1, 2, len(self.data), 4, "Next.txt", None, True))
        self.assertFalse(self.original.exists())
        self.assertEqual(self.out.read_bytes(), self.data)
        # Replaying the previous publication doesn't consume its bytes again.
        with patch.object(m.io, "free", return_value=3), self.assertRaises(m.NeedsSpace):
            m.Move(self.drives).resume(error.job)
        self.assertEqual(later.read_bytes(), b"next")
        self.assertFalse((self.out.parent / later.name).exists())
        with patch.object(m.io, "free", return_value=4):
            self.assertEqual(m.Move(self.drives).resume(error.job), 2)
        self.assertFalse(later.exists())

    def test_paused_before_first_file_rejects_changed_plan_and_drive(self):
        with patch.object(m.io, "free", return_value=0), self.assertRaises(m.NeedsSpace) as pause:
            self.start()
        self.assertEqual(pause.exception.index, 0)
        self.assertEqual(pause.exception.progress.next_file, "Day 1.txt")
        self.assertEqual(pause.exception.progress.moved, 0)
        self.assertFalse(self.out.parent.exists())
        path = self.drives.state / "plan"
        plan = m.read_record(path)
        self.assertEqual(pause.exception.job, plan["id"])
        with self.assertRaises(ValueError):
            m.Move(self.drives).resume("another job")
        self.identity.reverse()
        with self.assertRaises(ValueError):
            m.Move(self.drives).resume()
        self.identity.reverse()
        for change in (dict(check=False), dict(files=[]), dict(rates={"transfer": 1})):
            m.record(path, dict(plan, **change))
            with self.assertRaises(ValueError):
                m.Move(self.drives).resume()
        self.assertEqual(self.original.read_bytes(), self.data)
        m.record(path, plan)
        self.original.write_bytes(b"edited while paused")
        with self.assertRaises(ValueError):
            m.Move(self.drives).resume()
        self.assertEqual(self.original.read_bytes(), b"edited while paused")
        self.assertFalse(self.out.exists())

    def test_whole_choice_gates_consent(self):
        folder = m.scan(self.drives, "Documents")
        rate = setup.Rates(10, 20, 0)
        for check in (True, False):
            self.assertFalse(setup.preview([], folder.size, check, rate).ready)
            self.assertFalse(setup.preview([folder], folder.size, check).ready)
            self.assertTrue(setup.preview([folder], folder.size, check, rate).ready)
            plan = setup.preview([folder], folder.size - 1, check, rate, windows_limit=10**12,
                                 staging=setup.Staging(True, 10**12, rate, rate))
            self.assertFalse(plan.ready)
            self.assertEqual((plan.next_file, plan.next_short), ("Day 1.txt", 1))
        self.assertEqual(setup.required_space(14_650_000_000), "14.65 GB")
        self.assertEqual(setup.required_space(14_650_000_001), "14.66 GB")

    def test_previous_journal_and_failed_probe(self):
        folder = m.scan(self.drives, "Documents")
        with patch.object(setup, "sample_rate", side_effect=OSError(errno.ENOSPC, "")):
            self.assertIsNone(setup.measure(self.drives, [folder]))
        with self.assertRaises(Cut):
            self.start(stop_at("approved"))
        path = self.drives.state / "plan"
        plan = m.read_record(path)
        plan["id"] = plan.pop("nonce")
        m.record(path, plan)
        self.assertEqual(m.Move(self.drives).resume(), 1)
        self.assertEqual(self.out.read_bytes(), self.data)

    def test_cannot_delete_after_failed_directory_flush(self):
        with patch("os.fsync", wraps=os.fsync) as flush:
            def fail():
                flush.side_effect = OSError(errno.EIO, "flush")
            with self.assertRaises(OSError):
                self.start(stop_at("linked", fail))
        self.assertEqual(self.original.read_bytes(), self.data)
        m.Move(self.drives).resume()
        self.assertFalse(self.original.exists())

    def test_name_translation_and_custom_folder(self):
        folder = self.root / "Projects"
        folder.mkdir()
        for name in ("NUL.txt", "Last.", 'a:b?', 'a|b?', '👀' * 60, "normal"):
            (folder / name).write_text(name)
            self.assertLessEqual(len(m.portable(name).encode()), 235)
        f = m.scan(self.drives, "Projects")
        m.Move(self.drives).start([f], True, self.identity)
        for path in (self.home / "From Windows/Projects").iterdir():
            self.assertEqual(path.name, m.portable(path.read_text()))
        self.assertFalse(list(folder.iterdir()))

    def test_measure_does_not_publish_and_adjusts(self):
        folder = m.scan(self.drives, "Documents")
        rates = setup.measure(self.drives, [folder])
        self.assertGreater(rates.transfer, 0)
        self.assertGreater(rates.verify, 0)
        self.assertFalse(list(self.home.iterdir()))
        self.assertEqual(self.original.read_bytes(), self.data)
        with patch.object(setup.time, "monotonic", side_effect=[0, 0, 100]):
            timer = setup.Remaining(folder.files * 2, setup.Rates(len(self.data), len(self.data), 0), True)
            self.assertEqual(timer.update(0, None), (0, 4))
            fraction, remaining = timer.update(1, None)
            self.assertEqual(fraction, .5)
            self.assertGreater(remaining, 4)

    def test_python_buffer_is_flushed_before_the_record_fsync(self):
        sync = os.fsync
        def inspect(fd):
            if not os.path.isdir(f"/proc/self/fd/{fd}"):
                self.assertGreater(os.fstat(fd).st_size, 0)
            sync(fd)
        with patch("os.fsync", side_effect=inspect):
            m.record(self.home / "record", {"approved": True})

    def test_defer_present_and_absent_then_recheck(self):
        later = self.root / "Pictures/later.jpg"
        later.parent.mkdir()
        later.write_bytes(b"second")
        with self.assertRaises(Cut):
            self.start(stop_at("flushed"))
        self.assertFalse(self.original.exists())
        with patch.object(m, "readonly", return_value=True):
            with self.assertRaises(Cut):
                m.Move(self.drives, checkpoint=stop_at("deferred")).resume()
            for _ in range(2):
                with self.assertRaises(m.NeedsWindows):
                    m.Move(self.drives).resume()
        pending = [m.read_record(p) for p in self.drives.state.glob("waiting-*")]
        self.assertEqual({p["index"]: p["original"] for p in pending}, {0: False, 1: True})
        self.assertEqual(later.read_bytes(), b"second")
        self.assertEqual((self.home / "Pictures/later.jpg").read_bytes(), b"second")
        with self.assertRaises(Cut):
            m.Move(self.drives, checkpoint=stop_at("settled")).resume()
        m.Move(self.drives).resume()
        self.assertFalse(later.exists())
        self.assertFalse((self.drives.state / "plan").exists())
        self.assertFalse(list(self.drives.state.glob("waiting-*")))

    def test_full_during_continuation_still_offers_windows(self):
        later = self.root / "Pictures/later.jpg"
        later.parent.mkdir()
        later.write_bytes(b"second")
        with self.assertRaises(Cut):
            self.start(stop_at("published"))
        with patch.object(m, "readonly", return_value=True), \
                patch("os.pwrite", side_effect=OSError(errno.ENOSPC, "full")), \
                self.assertRaises(m.NeedsWindows) as caught:
            m.Move(self.drives).resume()
        self.assertTrue(caught.exception.full)
        self.assertEqual(self.original.read_bytes(), self.data)
        self.assertEqual(later.read_bytes(), b"second")
        self.assertFalse((self.home / "Pictures/later.jpg").exists())
        m.Move(self.drives).resume()
        self.assertFalse(later.exists())
        self.assertFalse(self.original.exists())

    def test_never_delete_a_changed_pending_original_or_copy(self):
        with self.assertRaises(Cut):
            self.start(stop_at("published"), check=False)
        with patch.object(m, "readonly", return_value=True), self.assertRaises(m.NeedsWindows):
            m.Move(self.drives).resume()
        info = self.out.stat()
        self.out.write_bytes(b"x" * len(self.data))
        os.utime(self.out, ns=(info.st_atime_ns, info.st_mtime_ns))
        with self.assertRaises(m.local_copy.Refused):
            m.Move(self.drives).resume()
        self.assertEqual(self.original.read_bytes(), self.data)
        self.out.write_bytes(self.data)
        os.utime(self.out, ns=(info.st_atime_ns, info.st_mtime_ns))
        self.original.write_bytes(b"new file")
        with self.assertRaises(ValueError):
            m.Move(self.drives).resume()
        self.assertEqual(self.original.read_bytes(), b"new file")
        self.source.rename(self.base / "away")
        m.cancel_pending(self.home)
        self.assertFalse((self.drives.state / "plan").exists())

    def test_absent_setup_cannot_select_an_arbitrary_volume(self):
        with self.assertRaises(ValueError):
            setup.prepared()


if __name__ == "__main__":
    unittest.main()
