#!/usr/bin/env python3
"""Fairy dust's pictures on the Mouse effects page (fluid/previews/), drawn by the effect itself over Moonshine's
picture. Headless, nothing live. Needs `make -C fluid fxbook` first (or FXBOOK=PATH).

    fairydust-previews.py            # mouse-fairydust.jpg and .gif, and one still for every preset, click and color
"""
import os
import subprocess
import sys
import tempfile
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

FLUID = Path(__file__).resolve().parent.parent
DECKS = FLUID.parent / "longboard/decks"
FXBOOK = os.environ.get("FXBOOK", str(FLUID / "tools/fxbook"))
OUT = FLUID / "previews"
# seconds, and where on a 960 x 540 desktop: a slow turn past the bottle, a quick flick, then a rest
TILE = "0 900 60\n.2 900 60\n.8 760 150\n1.25 560 120\n1.7 470 210\n2.0 620 330\n2.3 860 300\n9 860 300\n"
SMALL = "0 470 40\n.15 470 40\n.6 360 90\n.95 250 80\n1.3 210 150\n1.6 300 200\n1.9 420 160\n9 420 160\n"
CLICK = "0 440 60\n.2 440 60\n.5 400 150\n9 400 150\n"


def ground(deck, box, size, to):
    picture = Image.open(DECKS / deck / "wallpaper.jpg").convert("RGB")
    if box:
        picture = picture.crop(box)
    else:
        picture = picture.crop((0, 0, picture.width, picture.width * size[1] // size[0]))
    picture.resize(size, Image.LANCZOS).save(to)
    return str(to)


def frames(to, path, size, scale, first, last, every, back, *more):
    to.mkdir()
    (to / "path").write_text(path)
    subprocess.run([FXBOOK, "fairydust", str(to), "--size", size, "--scale", str(scale), "--path", str(to / "path"), "--from", str(first),
                    "--frames", str(last), "--every", str(every), "--seed", "5", "--bg", back, *more], check=True, capture_output=True, text=True)
    return sorted(to.glob("*.png"))


def colors(palette, deck="moonshine"):
    lines = subprocess.run([sys.executable, "-I", str(FLUID / "lib/mouse.py"), "colors", "fairydust", palette, deck], capture_output=True, text=True, check=True).stdout
    return [word for line in lines.splitlines() for word in ("--set", line)]


def main():
    effect = tomllib.loads((FLUID / "effects/fairydust.toml").read_text())
    with tempfile.TemporaryDirectory(prefix="fairydust.", dir=os.environ.get("TMPDIR")) as tmp:
        tmp = Path(tmp)
        wide = (1900, 1080, 3820, 2160)
        tile, loop, small = (ground("moonshine", wide, s, tmp / f"{s[0]}.png") for s in ((960, 540), (480, 270), (384, 216)))
        other = ground("hackerman", None, (384, 216), tmp / "other.png")
        gold = colors("gold")

        def still():
            Image.open(frames(tmp / "still", TILE, "960x540", 1, 150, 151, 1000, tile, *gold)[0]).convert("RGB").save(OUT / "mouse-fairydust.jpg", quality=90)

        def moving():
            frames(tmp / "loop", TILE, "960x540", .5, 6, 282, 4, loop, *gold)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", "15", "-pattern_type", "glob", "-i", str(tmp / "loop/*.png"), "-filter_complex",
                            "split[a][b];[a]palettegen=max_colors=96:stats_mode=full[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle", str(OUT / "mouse-fairydust.gif")], check=True)

        def one(name, path, at, back, more):
            Image.open(frames(tmp / name, path, "512x288", .75, at, at + 1, 1000, back, *more)[0]).convert("RGB").save(OUT / f"fairydust-{name}.jpg", quality=90)

        jobs = [(still,), (moving,)]
        for p in effect["preset"]:
            jobs.append((one, "preset-" + p["name"], SMALL, 125, small, gold + [w for k, v in p["settings"].items() for w in ("--set", f"fairydust.{k}={v}")]))
        for p in effect["param"]:
            for value, *_ in p.get("choices", []):
                if p["name"] == "click":
                    # A surprise shows the puff on its way to a moth, the others what they always do.
                    how = [] if value == "off" else ["--click", ".6"]
                    jobs.append((one, "click-" + value, CLICK, {"surprise": 49, "puff": 62, "moth": 92, "off": 62}[value], small, gold + ["--set", "fairydust.click=" + ("moth" if value == "surprise" else value)] + how))
                else:
                    jobs.append((one, "palette-" + value, SMALL, 125, other if value == "deck" else small, colors(value, "hackerman" if value == "deck" else "moonshine")))
        with ThreadPoolExecutor(2) as two:
            for done in [two.submit(*job) for job in jobs]:
                done.result()
    print(f"{len(jobs)} pictures, {sum(f.stat().st_size for f in OUT.glob('*fairydust*')) / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
