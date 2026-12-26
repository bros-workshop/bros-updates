#!/usr/bin/env python3
"""The Black hole, drawn off screen by tools/fxbook along scripted strokes. Run by fluid/test/run.sh effects."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import tomllib
import unittest

from PIL import Image, ImageChops, ImageStat

FLUID = Path(__file__).resolve().parents[1]
FXBOOK = FLUID / "tools/fxbook"
W, H = 800, 450
REST = [(0, 396, 250), (.2, 396, 250), (.3, 400, 252), (60, 400, 252)]
STROKE = [(0, 100, 360), (.2, 100, 360), (1, 350, 215), (1.6, 630, 130), (2.2, 415, 335), (60, 415, 335)]
WINDOW = ("--window", "30,40,740,380")


class BlackHole(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name)
        # An arrow (a plain square will do) so that there is a cursor to leave alone, and a picture with something to bend.
        pixels = b"".join(bytes((255, 90, 40, 255)) if x + y < 24 else bytes(4) for y in range(24) for x in range(24))
        (self.home / "arrow").write_bytes(struct.pack("<8sIIII5f", b"BROSCUR1", 1, 3, 24, 24, 0, 0, 1, 24, 24) + pixels)
        ground = Image.new("RGB", (W, H), "#20284a")
        for x in range(0, W, 12):
            ground.paste((200, 205, 220), (x, 0, x + 2, H))
        for y in range(0, H, 12):
            ground.paste((200, 205, 220), (0, y, W, y + 2))
        ground.save(self.home / "ground.png")
        self.ground = ground

    def draw(self, path, first, last, *args, every=1, sun=False, seed=1, **env):
        """The summary's numbers, and the pictures from frame `first` to `last`."""
        out = Path(tempfile.mkdtemp(dir=self.home))
        (out / "path").write_text("".join(f"{t:.4f} {x:.1f} {y:.1f}\n" for t, x, y in path))
        env |= {"PATH": "/usr/bin:/bin", "HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home), "CF_CURSOR_SHAPE": str(self.home / "arrow")}
        if sun:
            env["CF_SUN"] = ".72 .4 .12"
        text = subprocess.run([FXBOOK, "blackhole", out, "--size", f"{W}x{H}", "--scale", "1", "--path", out / "path", "--frames", str(last + 1),
                               "--from", str(first), "--every", str(every), "--seed", str(seed), "--rgba", *args],
                              env=env, check=True, capture_output=True, text=True).stdout
        return ({k: float(v) for k, v in re.findall(r"(\w+)=(-?[\d.]+)", text)}, [Image.frombytes("RGBA", (W, H), f.read_bytes()) for f in sorted(out.glob("f*.rgba"))])

    def screen(self, path, first, last, *args, **more):
        return self.draw(path, first, last, "--pass", "--bg", self.home / "ground.png", *args, **more)[1]

    def bent(self, picture, box=None):
        """How far the picture is from the plain one."""
        apart = ImageChops.difference(picture.convert("RGB"), self.ground)
        return sum(ImageStat.Stat(apart.crop(box) if box else apart).mean)

    def test_it_comes_and_goes_and_then_costs_nothing(self):
        for where in ((), WINDOW):
            with self.subTest(where):
                numbers, _ = self.draw(STROKE, 1200, 1200, "--missed", *where)
                self.assertEqual(numbers["missed_px"], 0, "a piece of it would stay on the screen")
                self.assertGreater(numbers["settled_s"], 3)
                self.assertLess(numbers["settled_s"], 19)

    def test_the_pointer_stays_in_sight_and_its_tip_is_free(self):
        """However it moves, the arrow is never covered, and over a window hardly any light falls on the spot that is clicked."""
        # Keep every frame through both turns, at twice the speed of the settling test.
        path = [(t / 2, x, y) for t, x, y in STROKE]
        at = lambda t: next(tuple(a + (b - a) * (t - s) / (e - s) for a, b in ((x, u), (y, v))) for (s, x, y), (e, u, v) in zip(path, path[1:]) if s <= t <= e)
        for where in ((), WINDOW):
            for frame, picture in enumerate(self.screen(path, 0, 80, *where)):
                x, y = at(frame / 60)
                got = picture.getpixel((int(x) + 5, int(y) + 5))
                self.assertLess(max(abs(a - b) for a, b in zip(got, (255, 90, 40))), 40, (where, frame, got))  # its light may warm it
        pictures = self.draw(path, 0, 80, "--front", *WINDOW)[1]
        self.assertGreater(max(p.getchannel("A").getextrema()[1] for p in pictures), 200)
        for frame, picture in enumerate(pictures):
            x, y = (int(v) for v in at(frame / 60))
            self.assertLess(picture.getchannel("A").crop((x - 2, y - 2, x + 3, y + 3)).getextrema()[1], 60, frame)

    def test_over_a_window_what_is_pointed_at_stays_put(self):
        picture = self.screen(REST, 100, 100, *WINDOW)[0]
        self.assertGreater(self.bent(picture, (356, 200, 400, 250)), 8, "it bends beside the tip")
        straight = self.screen(REST, 100, 100, *WINDOW, "--set", "blackhole.gravity=0")[0]
        tip = (395, 248, 405, 252)  # just above it, clear of the arrow itself
        self.assertEqual(picture.crop(tip).tobytes(), straight.crop(tip).tobytes())
        large = self.screen(REST, 100, 100)[0]
        self.assertGreater(self.bent(large), 4 * self.bent(picture), "and it is far smaller than on the desktop")

    def test_the_arrow_leaves_no_trace_in_what_is_bent(self):
        """The bend looks past the pointer. None of its color shows up beside it."""
        for where in ((), WINDOW):
            red, green, _, _ = self.screen(REST, 100, 100, *where)[0].split()
            strong = ImageChops.subtract(red, green).point(lambda v: 255 * (v > 110))
            strong.paste(0, (400, 252, 424, 276))
            self.assertLess(ImageStat.Stat(strong.crop((370, 230, 460, 330))).sum[0] / 255, 3, where)

    def test_gravity(self):
        """More bends more. None leaves the picture as it is, but for the hole and its light."""
        amounts = [self.bent(self.screen(REST, 100, 100, *WINDOW, "--set", f"blackhole.gravity={g}")[0]) for g in (0, .25, .5, 1)]
        self.assertEqual(amounts, sorted(amounts))
        self.assertGreater(amounts[3], 1.5 * amounts[1])
        field = (402, 150, 476, 240)
        self.assertLess(self.bent(self.screen(REST, 100, 100, *WINDOW, "--set", "blackhole.gravity=0")[0], field), 1.5)

    def test_it_can_stay_off_windows(self):
        self.assertLess(self.bent(self.screen(REST, 100, 100, *WINDOW, "--set", "blackhole.windows=off")[0], (220, 60, 396, 240)), .01)
        self.assertGreater(self.bent(self.screen(REST, 100, 100, "--set", "blackhole.windows=off")[0]), 2)

    def test_it_goes_while_you_type(self):
        (self.home / "pulse").write_text("0 1.5 0\n")
        beside = (220, 60, 396, 240)
        self.assertGreater(self.bent(self.screen(REST, 125, 125)[0], beside), 2)
        self.assertLess(self.bent(self.screen(REST, 125, 125, CF_PULSE=str(self.home / "pulse"))[0], beside), .01)

    def test_no_run_is_like_the_last(self):
        one, two = (self.draw(REST, 60, 150, every=30, seed=s)[1] for s in (1, 2))
        self.assertTrue(all(a.tobytes() != b.tobytes() for a, b in zip(one, two)))

    def test_nothing_flashes(self):
        """A pass through the sun, with clicks: the whole screen never gets much brighter from one picture to the next."""
        path = [(0, 160, 250), (.1, 160, 250), (.5, 575, 200), (1.1, 582, 204), (1.4, 350, 350), (60, 350, 350)]
        pictures = self.screen(path, 0, 108, "--click", ".6", "--click", ".75", "--click", ".9", sun=True)
        light = [sum(ImageStat.Stat(p.convert("RGB")).mean) / 3 for p in pictures]
        self.assertLess(max(abs(b - a) for a, b in zip(light, light[1:])), 4)

    def test_chill_draws_less(self):
        full, calm = (self.draw(STROKE, 600, 600, *more)[0]["drawn"] for more in ((), ("--chill",)))
        self.assertLess(calm, full * .75)

    def test_the_picture_is_told_where_it_is_and_when_it_is_gone(self):
        log = self.home / "lights"
        self.draw(STROKE, 1200, 1200, CF_LIGHTS=str(log), CF_LIGHTS_LOG="1")
        raw, size = log.read_bytes(), 24 + 64 * 16
        records = [raw[i:i + size] for i in range(0, len(raw), size)]
        counts = [struct.unpack_from("<I", r, 16)[0] for r in records]
        self.assertEqual(set(counts[:-1]), {1})
        self.assertEqual(counts[-1], 0)
        for r in records[:-1]:
            x, y, glow, soft = struct.unpack_from("<4f", r, 24)
            self.assertTrue(-.1 <= x <= 1.1 and -.1 <= y <= 1.1 and 0 < glow <= 1 and 0 <= soft < .2, (x, y, glow, soft))
        times = [struct.unpack_from("<d", r, 8)[0] for r in records]
        self.assertLess(max(b - a for a, b in zip(times, times[1:])), .6, "the picture forgets a hole it has not heard of for that long")

    def test_totality_starts_with_it_and_every_choice_has_its_picture(self):
        self.assertEqual(json.loads((FLUID.parent / "longboard/decks/totality/deck.json").read_text())["mouse"], {"effect": "blackhole"})
        effect = tomllib.loads((FLUID / "effects/blackhole.toml").read_text())
        want = {"mouse-blackhole.jpg", "mouse-blackhole.mp4"} | {f"blackhole-{p['name']}-{c[0]}.jpg" for p in effect["param"] for c in p.get("choices", [])}
        self.assertEqual(want, {f.name for f in (FLUID / "previews").glob("*blackhole*")})
        page = (FLUID / "customize/mouse.json").read_text()
        self.assertEqual([], [name for name in want if f"/{name}" not in page])


if __name__ == "__main__":
    if not FXBOOK.exists():
        sys.exit("build fluid/tools/fxbook first")
    unittest.main()
