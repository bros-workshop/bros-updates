#!/usr/bin/env python3
"""Render the Mouse effects page's previews into fluid/previews/ with tools/fxbook (headless, nothing live).

    fxpreviews.py [EFFECT...]      default: every effect with a manifest in fluid/effects/*.toml

Per effect: mouse-NAME.jpg (960x540 still, the paired deck's wallpaper, mid-swoosh) and mouse-NAME.webp (480x270,
4 s loop at 20 fps: two flicks, then the resting tail). Per choice param: NAME-PARAM-VALUE.jpg (384x216 still).
Plasma and None reuse the plasma page's stills (previews/classic.jpg, previews/off.jpg) plus mouse-plasma.webp.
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
FXBOOK = os.path.join(HERE, "fxbook")
MOUSE = os.path.join(FLUID, "lib", "mouse.py")
OUT = os.path.join(FLUID, "previews")


def wallpaper(deck):
    return os.path.join(ROOT, "longboard", "decks", deck, "wallpaper.jpg")


def bg(path, w, h, tmp):
    im = Image.open(path).convert("RGB")
    r = max(w / im.width, h / im.height)
    im = im.resize((max(w, round(im.width * r)), max(h, round(im.height * r))), Image.LANCZOS)
    im = im.crop(((im.width - w) // 2, (im.height - h) // 2, (im.width - w) // 2 + w, (im.height - h) // 2 + h))
    out = os.path.join(tmp, "bg-%dx%d-%s.png" % (w, h, os.path.basename(os.path.dirname(path))))
    im.save(out)
    return out


def colors(effect, palette, deck):
    r = subprocess.run([sys.executable, "-I", MOUSE, "colors", effect, palette, deck], capture_output=True, text=True,
                       check=True)
    out = []
    for line in r.stdout.splitlines():
        out += ["--set", line]
    return out


def render(effect, outdir, size, scale, frames, start, every, bgfile, extra):
    cmd = [FXBOOK, effect, outdir, "--size", size, "--scale", str(scale), "--path", "showcase", "--frames", str(frames),
           "--from", str(start), "--every", str(every), "--bg", bgfile] + extra
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    return sorted(f for f in os.listdir(outdir) if f.endswith(".png"))


def main():
    cat = {}
    for f in sorted(os.listdir(os.path.join(FLUID, "effects"))):
        if f.endswith(".toml"):
            d = tomllib.loads(open(os.path.join(FLUID, "effects", f)).read())
            cat[d["name"]] = d
    names = sys.argv[1:] or list(cat)
    tmp = tempfile.mkdtemp(prefix="fxpreviews.", dir=os.environ.get("TMPDIR"))
    try:
        for name in names:
            eff = cat[name]
            deck = (eff.get("decks") or ["golden-era"])[0]
            pal = "deck"
            base = colors(name, pal, deck)
            # still 960x540 (buffer), glyphs at their real size
            d = os.path.join(tmp, name + "-still")
            os.makedirs(d)
            fr = render(name, d, "960x540", 1, 49, 48, 1000, bg(wallpaper(deck), 960, 540, tmp), base)
            Image.open(os.path.join(d, fr[0])).convert("RGB").save(os.path.join(OUT, "mouse-%s.jpg" % name), quality=88)
            # loop 480x270 (buffer at scale 0.5 of 960x540 logical: the tile's size, still pixel-crisp)
            d = os.path.join(tmp, name + "-loop")
            os.makedirs(d)
            fr = render(name, d, "960x540", 0.5, 240, 0, 3, bg(wallpaper(deck), 480, 270, tmp), base)
            ims = [Image.open(os.path.join(d, f)).convert("RGB") for f in fr]
            ims[0].save(os.path.join(OUT, "mouse-%s.webp" % name), save_all=True, append_images=ims[1:], duration=50,
                        loop=0, quality=80, method=4)
            # one still per choice of every choice param
            for p in eff.get("param", []):
                if p.get("type") != "choice":
                    continue
                for value, *_ in p["choices"]:
                    d = os.path.join(tmp, "%s-%s-%s" % (name, p["name"], value))
                    os.makedirs(d)
                    vdeck = "golden-era" if (p["name"] == "palette" and value == "rainbow") else deck
                    extra = colors(name, value, vdeck) if p["name"] == "palette" else base + ["--set", "%s.%s=%s" % (name, p["name"], value)]
                    fr = render(name, d, "512x288", 0.75, 41, 40, 1000, bg(wallpaper(vdeck), 384, 216, tmp), extra)
                    Image.open(os.path.join(d, fr[0])).convert("RGB").save(
                        os.path.join(OUT, "%s-%s-%s.jpg" % (name, p["name"], value)), quality=88)
            print("fxpreviews: %s done" % name)
        # plasma's loop for the effect tile (the still is previews/classic.jpg)
        src = os.path.join(FLUID, "shots", "looks-classic.webp")
        if os.path.exists(src) and not os.path.exists(os.path.join(OUT, "mouse-plasma.webp")):
            shutil.copyfile(src, os.path.join(OUT, "mouse-plasma.webp"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
