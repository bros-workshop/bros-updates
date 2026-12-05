#!/usr/bin/env python3
"""Render Dry Ice's Studio previews into fluid/previews/ with tools/fxbook (headless, nothing live).

    dryice-previews.py [--fxbook PATH]

Writes mouse-dryice.jpg (960x540 still, showcase path at the manifest's preview_frame) and mouse-dryice.webp
(480x270, 4 s loop at 20 fps), dryice-color-<choice>.jpg (384x216; the aurora on Hyperborea, the others on Golden
Era) and dryice-preset-<name>.jpg (384x216). Same layout and sizes as tools/fxpreviews.py; separate because Dry Ice
needs a later still frame and its colors are two FX_COLORS lists (see fluid/REQUESTS.md).
"""
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
FLUID = os.path.dirname(HERE)
ROOT = os.path.dirname(FLUID)
OUT = os.path.join(FLUID, "previews")
MOUSE = os.path.join(FLUID, "lib", "mouse.py")


def wallpaper(deck):
    return os.path.join(ROOT, "longboard", "decks", deck, "wallpaper.jpg")


def bg(deck, w, h, tmp):
    out = os.path.join(tmp, "bg-%s-%dx%d.png" % (deck, w, h))
    if not os.path.exists(out):
        im = Image.open(wallpaper(deck)).convert("RGB")
        r = max(w / im.width, h / im.height)
        im = im.resize((max(w, round(im.width * r)), max(h, round(im.height * r))), Image.LANCZOS)
        im = im.crop(((im.width - w) // 2, (im.height - h) // 2, (im.width - w) // 2 + w, (im.height - h) // 2 + h))
        im.save(out)
    return out


def colors(deck):
    r = subprocess.run([sys.executable, "-I", MOUSE, "colors", "dryice", "deck", deck], capture_output=True, text=True,
                       check=True)
    out = []
    for line in r.stdout.splitlines():
        if line.startswith(("dryice.rainbow=", "dryice.accents=")):  # (mouse.py also prints a palette word line)
            out += ["--set", line]
    return out


def render(fx, tmp, tag, size, scale, frames, start, every, bgfile, extra):
    d = os.path.join(tmp, tag)
    os.makedirs(d)
    cmd = [fx, "dryice", d, "--size", size, "--scale", str(scale), "--path", "showcase", "--frames", str(frames),
           "--from", str(start), "--every", str(every), "--bg", bgfile, "--seed", "3"] + extra
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    return [os.path.join(d, f) for f in sorted(os.listdir(d)) if f.endswith(".png")]


def main():
    fx = os.path.join(HERE, "fxbook")
    if len(sys.argv) == 3 and sys.argv[1] == "--fxbook":
        fx = sys.argv[2]
    man = tomllib.loads(open(os.path.join(FLUID, "effects", "dryice.toml")).read())
    frame = int(man.get("preview_frame", 160))
    tmp = tempfile.mkdtemp(prefix="dryice-previews.", dir=os.environ.get("TMPDIR"))
    try:
        golden = colors("golden-era")
        fr = render(fx, tmp, "still", "1280x720", 0.75, frame + 1, frame, 1000, bg("golden-era", 960, 540, tmp), golden)
        Image.open(fr[0]).convert("RGB").save(os.path.join(OUT, "mouse-dryice.jpg"), quality=88)
        fr = render(fx, tmp, "loop", "1280x720", 0.375, 240, 0, 3, bg("golden-era", 480, 270, tmp), golden)
        ims = [Image.open(f).convert("RGB") for f in fr]
        ims[0].save(os.path.join(OUT, "mouse-dryice.webp"), save_all=True, append_images=ims[1:], duration=50, loop=0,
                    quality=80, method=4)
        small = ("1280x720", 0.3, frame + 1, frame, 1000)  # a whole 1280x720 desktop, scaled down: true proportions
        for p in man["param"]:
            if p["name"] != "color":
                continue
            for value, *_ in p["choices"]:
                deck = "hyperborea" if value == "aurora" else "golden-era"
                fr = render(fx, tmp, "color-" + value, *small, bg(deck, 384, 216, tmp),
                            colors(deck) + ["--set", "dryice.color=" + value])
                Image.open(fr[0]).convert("RGB").save(os.path.join(OUT, "dryice-color-%s.jpg" % value), quality=88)
        for pre in man.get("preset", []):
            sets = pre.get("settings", {})
            deck = "hyperborea" if sets.get("color") == "aurora" else "golden-era"
            extra = colors(deck)
            for k, v in sets.items():
                extra += ["--set", "dryice.%s=%s" % (k, v)]
            fr = render(fx, tmp, "preset-" + pre["name"], *small, bg(deck, 384, 216, tmp), extra)
            Image.open(fr[0]).convert("RGB").save(os.path.join(OUT, "dryice-preset-%s.jpg" % pre["name"]), quality=88)
        print("dryice-previews: done")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
