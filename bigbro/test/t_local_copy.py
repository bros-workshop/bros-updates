"""tools/testguard run python3 -ISB bigbro/test/t_local_copy.py"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from dataclasses import FrozenInstanceError
import errno
import fcntl
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import local_copy as copy


class FileCopy(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.source = self.base / "example"
        self.source.write_bytes(b"A" * copy.CHUNK + b"b" * copy.CHUNK + b"tail")
        self.part = self.base / "new.part"
        self.src = os.open(self.source, os.O_RDONLY)
        self.dst = os.open(self.part, os.O_WRONLY | os.O_EXCL | os.O_CREAT, 0o600)
        self.parent = os.open(self.base, os.O_DIRECTORY | os.O_RDONLY)
        for fd in (self.src, self.dst, self.parent):
            self.addCleanup(os.close, fd)

    def run_copy(self, **kwargs):
        return copy.copy_file(self.src, self.dst, **kwargs)

    def test_standalone_immutable_receipt_positions_and_publication(self):
        updates = []
        os.lseek(self.src, 73, os.SEEK_SET)
        os.lseek(self.dst, 21, os.SEEK_SET)
        result = self.run_copy(progress=updates.append)
        self.assertEqual((os.lseek(self.src, 0, os.SEEK_CUR), os.lseek(self.dst, 0, os.SEEK_CUR)), (73, 21))
        self.assertTrue(result.source_matches(self.src))
        self.assertTrue(result.destination_matches(self.dst))
        self.assertEqual(result.size, self.source.stat().st_size)
        self.assertEqual((result.checked, result.repairs, result.passes), (True, 0, 1))
        self.assertEqual([u.phase for u in updates], ["write"] * 3 + ["verify"] * 3)
        with self.assertRaises(FrozenInstanceError):
            result.checked = False
        occupied = self.base / "occupied"
        occupied.write_text("keep")
        with self.assertRaises(FileExistsError):
            copy.publish(self.parent, "new.part", "occupied")
        self.assertEqual(occupied.read_text(), "keep")
        for name in ("..", "../new", "/new", "a/b", "", "ok\x00other"):
            with self.assertRaises(ValueError):
                copy.publish(self.parent, "new.part", name)
        with patch.object(os, "fsync", wraps=os.fsync) as flush:
            self.assertEqual(copy.publish(self.parent, "new.part", "finished"), "finished")
            flush.assert_called_once_with(self.parent)
        self.assertEqual((self.base / "finished").read_bytes(), self.source.read_bytes())
        self.source.write_bytes(b"changed")
        self.assertFalse(result.source_matches(self.src))

    def test_off_still_flushes_and_checks_length_without_hash_or_readback(self):
        with patch.object(copy.hashlib, "sha256", side_effect=AssertionError), \
             patch.object(os, "preadv", side_effect=AssertionError), patch.object(os, "fsync", wraps=os.fsync) as sync:
            result = self.run_copy(check=False)
            sync.assert_called_once_with(self.dst)
        self.assertEqual((result.checked, result.repairs, result.passes), (False, 0, 0))
        self.assertEqual(result.size, self.part.stat().st_size)

    def test_no_size_or_flush_failure_can_issue_a_receipt(self):
        with patch.object(os, "pwrite", side_effect=lambda fd, block, at: len(block)):
            with self.assertRaisesRegex(copy.Refused, "size"):
                self.run_copy(check=False)
        with patch.object(os, "fsync", side_effect=OSError):
            with self.assertRaises(OSError):
                self.run_copy(check=False)
        self.assertTrue(self.source.is_file())

    def test_rewrite_only_the_corrupt_block_then_read_the_whole_file(self):
        reads, writes = [], []
        read, write = os.preadv, os.pwrite

        def damage(fd, data, at):
            writes.append(at)
            if at == copy.CHUNK and writes.count(at) == 1:
                data = b"!" + data[1:]
            return write(fd, data, at)

        def direct(fd, buffers, at):
            self.assertTrue(fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_DIRECT)
            reads.append(at)
            return read(fd, buffers, at)

        with patch.object(os, "preadv", side_effect=direct), patch.object(os, "pwrite", side_effect=damage):
            receipt = self.run_copy()
        full = [0, copy.CHUNK, 2 * copy.CHUNK]
        self.assertEqual(writes, full + [copy.CHUNK])
        self.assertEqual(reads, full + [copy.CHUNK] + full)
        self.assertEqual((receipt.repairs, receipt.passes), (1, 3))
        self.assertEqual(self.part.read_bytes(), self.source.read_bytes())

    def test_six_bad_passes_five_repairs_and_no_success(self):
        self.source.write_bytes(b"one block")
        with patch.object(os, "preadv", side_effect=OSError(errno.EIO, "device read")) as direct, \
             patch.object(os, "pwrite", wraps=os.pwrite) as write, patch.object(os, "fsync", wraps=os.fsync) as sync:
            with self.assertRaisesRegex(copy.Refused, "verify"):
                self.run_copy()
        self.assertEqual((direct.call_count, write.call_count, sync.call_count), (6, 6, 6))
        self.assertEqual(self.source.read_bytes(), b"one block")

    def test_last_pass_is_full_even_when_the_drive_only_recovers_on_the_sixth(self):
        read = os.preadv
        reads = []

        def short(fd, buffers, at):
            reads.append(at)
            if at == 0 and reads.count(at) < 6:
                return 0
            return read(fd, buffers, at)

        with patch.object(os, "preadv", side_effect=short):
            result = self.run_copy()
        self.assertEqual((result.passes, result.repairs), (6, 5))
        self.assertEqual(reads[-3:], [0, copy.CHUNK, 2 * copy.CHUNK])

    def test_no_buffered_fallback(self):
        with patch.object(os, "preadv", side_effect=OSError(errno.EINVAL, "device")) as direct:
            with self.assertRaisesRegex(copy.Refused, "unsupported"):
                self.run_copy()
        self.assertEqual(direct.call_count, 1)

    def test_cancel_repair_releases_descriptors(self):
        def cancel(event):
            if event.phase == "repair":
                raise InterruptedError

        before = len(os.listdir("/proc/self/fd"))
        with patch.object(os, "preadv", return_value=0):
            with self.assertRaises(InterruptedError):
                self.run_copy(progress=cancel)
        self.assertEqual(len(os.listdir("/proc/self/fd")), before)
        self.assertTrue(self.source.is_file())

    def test_manual_changes_win_before_repair(self):
        for target, reason in ((self.source, "changed"), (self.part, "destination")):
            self.source.write_bytes(b"initial")
            os.ftruncate(self.dst, 0)

            def replace(event):
                if event.phase == "verify":
                    target.write_bytes(b"manual!")

            with patch.object(os, "preadv", return_value=0), patch.object(os, "pwrite", wraps=os.pwrite) as write:
                with self.assertRaisesRegex(copy.Refused, reason):
                    self.run_copy(progress=replace)
                self.assertEqual(write.call_count, 1)
                self.assertEqual(target.read_bytes(), b"manual!")

    def test_reject_existing_linked_or_same_inode_targets_and_mistyped_modes(self):
        with self.assertRaises(ValueError):
            self.run_copy(check=0)
        with self.assertRaisesRegex(copy.Refused, "destination"):
            copy.copy_file(self.dst, self.dst)
        os.link(self.part, self.base / "another")
        with self.assertRaisesRegex(copy.Refused, "destination"):
            self.run_copy()
        self.part.write_bytes(b"keep")
        with self.assertRaisesRegex(copy.Refused, "destination"):
            self.run_copy()
        self.assertEqual(self.part.read_bytes(), b"keep")


if __name__ == "__main__":
    unittest.main()
