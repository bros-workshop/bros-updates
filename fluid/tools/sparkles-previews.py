#!/usr/bin/env python3
"""The Sparkles pictures on the Mouse effects page, drawn by the effect itself (tools/fxbook, nothing live).

    make -C fluid fxbook && python3 -I fluid/tools/sparkles-previews.py [--fxbook PATH]

Writes fluid/previews/mouse-sparkles.jpg and .mp4, a still for every choice, and a loop where the choice only shows in motion.
"""
import argparse
import math
import os
from pathlib import Path
import subprocess
import tempfile

from PIL import Image

FLUID = Path(__file__).resolve().parents[1]
OUT = FLUID / "previews"
DECK = FLUID.parent / "longboard/decks/abracadabro"


def line(t0, t1, a, b, bow=0.0):
    """A stroke that starts and ends gently: (seconds, x, y), in shares of the picture's width."""
    steps = max(2, round((t1 - t0) * 120))
    for i in range(steps + 1):
        u = i / steps
        e = 2 * u * u if u < .5 else 1 - (2 - 2 * u) ** 2 / 2
        side = bow * math.sin(math.pi * e)
        yield t0 + (t1 - t0) * u, a[0] + (b[0] - a[0]) * e - (b[1] - a[1]) * side, a[1] + (b[1] - a[1]) * e + (b[0] - a[0]) * side


def circle(t0, t1, middle, r):
    steps = round((t1 - t0) * 120)
    for i in range(steps + 1):
        a = -1.2 + 2 * math.pi * 1.05 * i / steps
        yield t0 + (t1 - t0) * i / steps, middle[0] + r * math.cos(a), middle[1] + r * math.sin(a)


class Stage:
    def __init__(self, fxbook, work):
        self.fxbook, self.work, self.count = fxbook, Path(work), 0
        self.wall = Image.open(DECK / "wallpaper.jpg").convert("RGB")

    def frames(self, path, seconds, every, first, size, crop, settings=(), click=None, suit=None, seed=3, zoom=1.0):
        """The effect's frames over the wallpaper. `crop` is the piece of the Deck's picture, `zoom` how near we stand."""
        self.count += 1
        folder = self.work / str(self.count)
        folder.mkdir()
        wall = self.wall.resize(size, Image.LANCZOS, crop)
        wall.save(folder / "wall.png")
        w, h = round(size[0] / zoom), round(size[1] / zoom)
        (folder / "path").write_text("".join(f"{t:.4f} {x * w:.2f} {y * w:.2f}\n" for t, x, y in path))
        env = {k: v for k, v in os.environ.items() if k not in ("CF_PULSE", "SPARKLES_SUIT")}
        env["HOME"] = env["XDG_CONFIG_HOME"] = str(folder)
        if click is not None:
            (folder / "pulse").write_text(f"{click} 0 0\n")
            env["CF_PULSE"] = str(folder / "pulse")
        if suit is not None:
            env["SPARKLES_SUIT"] = str(suit)
        subprocess.run([self.fxbook, "sparkles", folder, "--size", f"{w}x{h}", "--scale", str(zoom), "--path", folder / "path", "--frames",
                        str(round(seconds * 60)), "--from", str(first), "--every", str(every), "--bg", folder / "wall.png", "--seed", str(seed),
                        *(a for s in settings for a in ("--set", "sparkles." + s))], env=env, check=True, capture_output=True)
        pictures = [Image.open(p).convert("RGB") for p in sorted(folder.glob("f*.png"))]
        for p in folder.glob("f*.png"):
            p.unlink()
        return pictures


def still(picture, name):
    picture.save(OUT / name, quality=90, optimize=True)


def loop(pictures, name):
    """Thirty pictures a second, as a small film."""
    size = "%dx%d" % pictures[0].size
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", size, "-r", "30", "-i", "-", "-c:v", "libx264", "-preset",
                    "veryslow", "-crf", "20", "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart", OUT / name],
                   input=b"".join(p.tobytes() for p in pictures), check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fxbook", default=str(FLUID / "tools/fxbook"))
    fxbook = parser.parse_args().fxbook
    whole, dark = (0, 0, 3840, 2160), (1850, 130, 2490, 490)   # the whole picture; the night inside the hat
    with tempfile.TemporaryDirectory(prefix="sparkles.") as work:
        stage = Stage(fxbook, work)
        tour = [*line(0, 1.1, (.10, .44), (.34, .16), -.2), *line(1.15, 1.42, (.34, .16), (.86, .30), .1), *line(1.95, 2.35, (.86, .30), (.36, .17)),
                *circle(2.36, 3.3, (.30, .285), .115)]
        run = stage.frames(tour, 5.7, 2, 0, (960, 540), whole, [], seed=5)
        still(run[49], "mouse-sparkles.jpg")
        loop([p.resize((640, 360), Image.LANCZOS) for p in run], "mouse-sparkles.mp4")
        size = (384, 216)
        stroke = list(line(0, .8, (.10, .42), (.88, .20), .14))
        for shape in ("mixed", "four", "six", "eight"):
            still(stage.frames(stroke, .8, 60, 47, size, dark, [f"stars={shape}", "amount=.35", "size=1.2"], seed=22, zoom=1.6)[0], f"sparkles-stars-{shape}.jpg")
        for palette, colors in (("white", "ffffff e3ebff"), ("deck", "ff7a2b 6b93ff"), ("rainbow", "ff5a14 ff9a3d fff0c4 4f80ff 2136e0")):
            still(stage.frames(stroke, .8, 60, 47, size, dark, [f"colors={colors}", "amount=.35", "size=1.2"], seed=22, zoom=1.6)[0], f"sparkles-palette-{palette}.jpg")
        rest = [(0, .47, .37), (.06, .5, .35), (9, .5, .35)]
        for click, suit in (("cards", 0), ("ring", None), ("off", None)):
            run = stage.frames(rest, 2.1, 2, 12, size, dark, [f"click={click}"], click=.5, suit=suit, seed=2, zoom=1.15)
            still(run[24 if suit is not None else 14], f"sparkles-click-{click}.jpg")
            loop(run, f"sparkles-click-{click}.mp4")
        ring = list(circle(0, .95, (.5, .285), .17))
        for rabbit in ("on", "off"):
            run = stage.frames(ring, 3.7, 2, 0, size, dark, [f"rabbit={rabbit}"], seed=4, zoom=1.2)
            still(run[62 if rabbit == "on" else 25], f"sparkles-rabbit-{rabbit}.jpg")
            loop(run, f"sparkles-rabbit-{rabbit}.mp4")


if __name__ == "__main__":
    main()
