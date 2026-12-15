#!/usr/bin/env python3
"""Check the curated release contract without running a package tool."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import hashlib
import io
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "apps/lib"), str(ROOT / "core/lib")]
import curated


class FakeTransaction:
    def __init__(self, *, installed=(), removals=()):
        self.before = list(installed)
        self.removals = list(removals)
        self.committed = False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def installed(self):
        return self.before

    def prepare_batch(self, payloads, removals):
        assert not removals
        self.additions = [{key: row[key] for key in ("name", "version", "arch")} for _, row in payloads]
        return self.additions, self.removals

    def apply(self):
        self.committed = True

    def installed_from_disk(self):
        assert self.committed
        return self.before + self.additions


class CuratedPlanTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=os.environ["APPS_TEST_SCRATCH"])
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)
        self.root = self.work / "trial"
        (self.root / "var/lib/pacman").mkdir(parents=True)
        self.objects = self.work / "objects"
        self.objects.mkdir()

    def archive(self, name, *, entry="usr/bin/fixture", mode=0o755):
        path = self.objects / "temp"
        with tarfile.open(path, "w:zst") as artifact:
            member = tarfile.TarInfo(entry)
            member.size = 3
            member.mode = mode
            artifact.addfile(member, io.BytesIO(b"app"))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        path.rename(self.objects / (digest + ".pkg.tar.zst"))
        return {"name": name, "version": "1-1", "arch": "x86_64", "sha256": digest}

    def staged(self, transaction, app, *closure):
        with patch.object(curated, "CuratedTransaction", return_value=transaction):
            return curated.install_in_trial(self.root, app, list(closure), self.objects)

    def test_mangohud_needs_32_bit_layer(self):
        app = self.archive("mangohud")
        transaction = FakeTransaction()
        with self.assertRaisesRegex(ValueError, "missing required packages"):
            self.staged(transaction, "mangohud", app)
        self.assertFalse(transaction.committed)
        layer = self.archive("lib32-mangohud", entry="usr/lib32/mangohud/layer.so")
        plan = self.staged(transaction, "mangohud", app, layer)
        self.assertEqual(set(plan), {"mangohud", "lib32-mangohud"})
        self.assertTrue(transaction.committed)

    def test_refuses_touching_installed_base_dependency(self):
        app = self.archive("gamescope")
        dep = self.archive("libcap")
        transaction = FakeTransaction(installed=[{"name": "libcap", "version": "2-1", "arch": "x86_64"}])
        with self.assertRaisesRegex(ValueError, "installed packages: libcap"):
            self.staged(transaction, "gamescope", app, dep)
        self.assertFalse(transaction.committed)

    def test_preserves_matching_dependency(self):
        app = self.archive("gamescope")
        dep = self.archive("libcap")
        transaction = FakeTransaction(installed=[{"name": "libcap", "version": "1-1", "arch": "x86_64"}])
        plan = self.staged(transaction, "gamescope", app, dep)
        self.assertEqual(set(plan), {"gamescope"})
        self.assertTrue(transaction.committed)

    def test_refuses_unexpected_removal(self):
        app = self.archive("gamescope")
        transaction = FakeTransaction(removals=["xorg-xwayland"])
        with self.assertRaisesRegex(ValueError, "dependency plan differs"):
            self.staged(transaction, "gamescope", app)
        self.assertFalse(transaction.committed)

    def test_refuses_unsafe_or_tampered_archive(self):
        transaction = FakeTransaction()
        for path, mode in (("../escape", 0o755), ("usr/bin/fixture", 0o4755)):
            with self.subTest(path=path, mode=mode):
                app = self.archive("gamescope", entry=path, mode=mode)
                with self.assertRaisesRegex(ValueError, "Unsupported path or privileges"):
                    self.staged(transaction, "gamescope", app)
        app = self.archive("gamescope")
        (self.objects / (app["sha256"] + ".pkg.tar.zst")).write_bytes(b"corrupt package")
        with self.assertRaisesRegex(ValueError, "release checksum"):
            self.staged(transaction, "gamescope", app)
        self.assertFalse(transaction.committed)


if __name__ == "__main__":
    unittest.main()
