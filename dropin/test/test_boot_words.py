#!/usr/bin/env python3
"""The startup log's lettering and names: a font that isn't installed gives JetBrains Mono, and no part names who packed it."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "dropin/plymouth"), str(ROOT / "dropin/lib")]

import console  # noqa: E402
import gen_plymouth  # noqa: E402


class BootWords(unittest.TestCase):
    def test_a_font_that_is_not_here(self):
        # Decks may ask for a font BrOS doesn't ship. The startup log then looked plain on every PC but one with that font.
        for asked in ("A Font Nobody Has", "JetBrainsMono Nerd Font Nobody Has", "JetBrains Mono"):
            name, file = gen_plymouth.boot_font(asked, mono=True)
            self.assertEqual((name, Path(file).name), ("JetBrains Mono", "JetBrainsMono-Regular.ttf"))

    def test_no_other_name(self):
        names = [console.part_name(row[0]) for row in console.units()]
        self.assertIn("iw-set-regdomain", names)
        self.assertEqual([n for n in names if "cachy" in n.lower()], [])


if __name__ == "__main__":
    unittest.main()
