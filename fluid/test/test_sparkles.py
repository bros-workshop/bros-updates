#!/usr/bin/env python3
"""Sparkles, drawn off screen by tools/fxbook along scripted strokes. Run by fluid/test/run.sh effects."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

FXBOOK = Path(__file__).resolve().parents[1] / "tools/fxbook"
SIZE = (640, 360)

STROKE = [(i / 60, 60 + 8 * i, 180 + 60 * math.sin(i / 9)) for i in range(61)]
FLICK = [(i / 60, 60 + 34 * i, 180) for i in range(16)]
CIRCLE = [(i / 60, 320 + 80 * math.cos(i / 9), 180 + 80 * math.sin(i / 9)) for i in range(61)]
REST = [(0, 300, 180), (.06, 320, 180), (30, 320, 180)]


class Sparkles(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name)

    def draw(self, path, frames, *settings, at=None, click=None, suit=None, seed=1, args=()):
        """The summary's numbers, and the picture at frame `at` (RGBA bytes)."""
        (self.home / "path").write_text("".join(f"{t:.4f} {x:.1f} {y:.1f}\n" for t, x, y in path))
        env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home)}
        if click is not None:
            (self.home / "pulse").write_text(f"{click} 0 0\n")
            env["CF_PULSE"] = str(self.home / "pulse")
        if suit is not None:
            env["SPARKLES_SUIT"] = str(suit)
        out = subprocess.run([FXBOOK, "sparkles", self.home, "--size", "%dx%d" % SIZE, "--path", self.home / "path", "--frames", str(frames),
                              "--from", str(frames if at is None else at), "--every", "100000", "--rgba", "--missed", "--seed", str(seed),
                              *(a for s in settings for a in ("--set", "sparkles." + s)), *args],
                             env=env, check=True, capture_output=True, text=True).stdout
        numbers = {k: float(v) for k, v in re.findall(r"(\w+)=(-?[\d.]+)", out)}
        self.assertEqual(numbers["missed_px"], 0, "a piece of a star would stay on the screen")
        return numbers, b"" if at is None else (self.home / f"f{at:04d}.rgba").read_bytes()

    def lit(self, picture):
        return sum(1 for a in picture[3::4] if a > 100)

    def test_stars_come_and_the_screen_is_empty_soon_after(self):
        for name, path in (("a stroke", STROKE), ("a flick", FLICK), ("a circle", CIRCLE)):
            with self.subTest(name):
                last = round(path[-1][0] * 60)
                numbers, picture = self.draw(path, 900, at=last)
                self.assertGreater(self.lit(picture), 60)
                self.assertGreater(numbers["settled_s"], path[-1][0])
                self.assertLess(numbers["settled_s"], path[-1][0] + 8)

    def test_no_run_is_like_the_last(self):
        self.assertNotEqual(self.draw(STROKE, 50, at=45, seed=1)[1], self.draw(STROKE, 50, at=45, seed=2)[1])

    def test_as_much_as_it_can_be_asked_for(self):
        """Every star it has at the largest size, with a flick, a circle and a click among them."""
        path = STROKE + [(1 + i / 60, 540 - 30 * i, 180) for i in range(1, 15)] + [(1.3 + t, x, y) for t, x, y in CIRCLE]
        numbers, _ = self.draw(path, 900, "amount=1", "size=1.8", "twinkle=2", click=1.6, suit=2)
        self.assertGreater(numbers["settled_s"], 0)

    def test_a_star_is_white_and_never_gray(self):
        """Where a star covers what lies under it, it is all light, from its first frame to its last."""
        for at in (12, 30, 55, 75):
            picture = self.draw(STROKE, at + 1, at=at)[1]
            solid = [min(picture[i:i + 3]) for i in range(0, len(picture), 4) if picture[i + 3] > 250]
            self.assertGreater(len(solid), 40)
            self.assertLess(sum(v < 200 for v in solid), len(solid) * .04)

    def test_a_circle_brings_the_rabbit(self):
        on, off = (self.draw(CIRCLE, 130, f"rabbit={v}", at=115)[1] for v in ("on", "off"))
        self.assertGreater(self.lit(on), self.lit(off) + 200)

    def test_a_click_throws_what_was_picked(self):
        shown = [self.lit(self.draw(REST, 60, f"click={v}", at=42, click=.3, suit=s)[1]) for v, s in (("off", None), ("ring", None), ("cards", 0))]
        self.assertGreater(shown[1], shown[0] + 60)
        self.assertGreater(shown[2], shown[0] + 300)
        suits = {self.draw(REST, 60, at=42, click=.3, suit=s)[1] for s in range(4)}
        self.assertEqual(len(suits), 4)

    def test_chill_and_a_covering_window_calm_it(self):
        full = self.draw(STROKE, 120)[0]["drawn"]
        for quiet in ("--chill", "--covered"):
            self.assertLess(self.draw(STROKE, 120, args=(quiet,))[0]["drawn"], full * .75)

    def test_white_shows_on_white(self):
        """Under every star lies a little dark. Laid over white, something of the stroke has to be darker than the page."""
        picture = self.draw(STROKE, 60, at=55)[1]
        dark = sum(1 for i in range(0, len(picture), 4) if picture[i] + 255 - picture[i + 3] < 200)
        self.assertGreater(dark, 100)


if __name__ == "__main__":
    if not FXBOOK.exists():
        sys.exit("build fluid/tools/fxbook first")
    unittest.main()
