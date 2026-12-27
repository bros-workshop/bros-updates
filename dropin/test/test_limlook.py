"""The startup menu's pictures: what the loader checks before it uses them, and that every screen gets some."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import gzip
from pathlib import Path
import struct
import sys
import tempfile
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "limine"), str(ROOT / "lib")]
import limdial  # noqa: E402
import limlook  # noqa: E402
from dropin_common import DEFAULT_PALETTE  # noqa: E402

# LOOK_MARK in the loader's common/lib/look_draw.c. New pictures need a new loader in the same release.
LOADER_TAKES = 0x81bd8ae3


class Pictures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as where:
            path = Path(where) / "look-800x600.gz"
            limlook.write(path, 800, 600, DEFAULT_PALETTE)
            cls.packed = path.read_bytes()
        cls.raw = gzip.decompress(cls.packed)

    def test_the_loader_takes_it(self):
        name, mark, size, w, h, unit, pictures, fonts = struct.unpack_from("<8sIIHHIHH", self.raw)
        self.assertEqual((name, mark, size, w, h), (b"BrOSlook", LOADER_TAKES, len(self.raw), 800, 600))
        self.assertEqual((unit, pictures, fonts), (int(0.625 * 65536), 152, 4))
        for i in range(pictures):
            at, w, h, _, _, depth, _ = struct.unpack_from("<IHHhhBB", self.raw, 92 + 20 * i)
            self.assertLessEqual(at + w * h * depth, len(self.raw))

    def test_room_on_the_startup_partition(self):
        self.assertLess(len(self.packed), 400_000)

    def test_every_screen_gets_the_smallest_too(self):
        self.assertEqual(limlook.sizes(2560, 1600), [(2560, 1600), (1920, 1080), (800, 600)])
        self.assertEqual(limlook.sizes(1920, 1080), [(1920, 1080), (800, 600)])
        self.assertEqual(limlook.sizes(1366, 768), [(1366, 768), (800, 600)])

    def test_menu_fits_at_each_scale_change(self):
        for size in ((800, 600), (1280, 720), (1024, 768), (1366, 768), (1600, 900), (1920, 1080),
                     (1920, 1200), (2560, 1440), (2560, 1600), (1080, 1920), (3840, 2160)):
            unit = limlook.unit(*size)
            self.assertLessEqual(1280 * unit, size[0] + 1, size)
            self.assertLessEqual(960 * unit, size[1] + 1, size)

    def test_studio_shows_the_same_dial(self):
        """The ring's own pixels, where the file puts them, are what the preview shows."""
        dial = limdial.dial(800, 600, DEFAULT_PALETTE)
        plain = np.asarray(limdial.titled(dial, "BrOS"))
        x, y = 400 - round(140 * dial.p.u), 300 + round(-22 * dial.p.u)
        self.assertGreater(int(plain[y, x - 3:x + 4].max()), 200)
        self.assertTrue((np.asarray(limdial.titled(dial, "Caf\u00e9")) == plain).all())
        self.assertFalse((np.asarray(limdial.titled(dial, "Night Shift")) == plain).all())


if __name__ == "__main__":
    unittest.main()
