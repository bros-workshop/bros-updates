#!/usr/bin/env python3
"""Render Hellfire's Studio previews into fluid/previews/ and its page snippet into fluid/patches/ (headless fxbook,
nothing live, a throwaway HOME so no real config is read).

    hellfire-previews.py [--only tile|presets|choices] [--keep DIR]

mouse-hellfire.jpg   960x540 still on the Hellfire wallpaper: the plume mid-turn with its wake, a scorch smoldering
mouse-hellfire.webp  480x270, 5 s at 20 fps: rest, a slow curve, a swipe, the smolder (the tile loop)
hellfire-preset-NAME.jpg, hellfire-fire-VALUE.jpg, hellfire-{torch,scorch}-{on,off}.jpg   384x216 stills
patches/hellfire-studio.json   the Mouse effects page snippet (effect tile + one section per group)
The pointer arrow (tools/hellfire-arrow.png, the Hellfire deck's Brimstone cursor, hotspot 9,4 at 72 px) is drawn
in so the torch reads against the real pointer.
"""
import json
import math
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
OUT = os.path.join(FLUID, "previews")
WALL = os.path.join(ROOT, "longboard", "decks", "hellfire", "wallpaper.jpg")
ARROW, HOT = os.path.join(HERE, "hellfire-arrow.png"), (9, 4)


def mj(u):
    u = min(1.0, max(0.0, u))
    return 10 * u ** 3 - 15 * u ** 4 + 6 * u ** 5


def story(W, H):
    """t x y (logical): rest, slow curve, pause, swipe, rest. Fractions of the size so any preview size works."""
    pts = [(0, 0.30 * W, 0.40 * H), (0.6, 0.30 * W, 0.40 * H)]
    for i in range(1, 181):
        t = 0.6 + i / 120; u = mj(i / 180)
        pts.append((t, (0.30 + 0.22 * u) * W, (0.40 + 0.10 * math.sin(u * math.pi * 1.3)) * H))
    x0, y0 = pts[-1][1], pts[-1][2]
    pts.append((2.3, x0, y0))
    for i in range(1, 40):
        t = 2.3 + i / 120; u = mj(i / 38)
        pts.append((t, x0 - (0.40 * u) * W, y0 + (0.18 * u - 0.05 * math.sin(u * math.pi)) * H))
    return pts


def at(pts, t):
    if t <= pts[0][0]:
        return pts[0][1:]
    for (t0, x0, y0), (t1, x1, y1) in zip(pts, pts[1:]):
        if t0 <= t < t1:
            u = (t - t0) / (t1 - t0)
            return x0 + (x1 - x0) * u, y0 + (y1 - y0) * u
    return pts[-1][1:]


def fxbook(tmp, outdir, size, scale, path, frames, every, start, sets):
    env = {"HOME": tmp, "XDG_CONFIG_HOME": tmp + "/c", "XDG_STATE_HOME": tmp + "/s", "XDG_DATA_HOME": tmp + "/d",
           "XDG_CACHE_HOME": tmp + "/k", "PATH": "/usr/bin:/bin"}
    bw, bh = round(size[0] * scale), round(size[1] * scale)
    bgp = os.path.join(tmp, "bg-%dx%d.png" % (bw, bh))
    if not os.path.exists(bgp):
        im = Image.open(WALL).convert("RGB")
        im.resize((bw, bh), Image.LANCZOS).save(bgp)
    os.makedirs(outdir, exist_ok=True)
    cmd = ["nice", "-n", "10", FXBOOK, "hellfire", outdir, "--size", "%dx%d" % size, "--scale", str(scale), "--path", path,
           "--frames", str(frames), "--every", str(every), "--from", str(start), "--bg", bgp]
    for k, v in sets.items():
        cmd += ["--set", "hellfire.%s=%s" % (k, v)]
    subprocess.run(cmd, check=True, env=env, stdout=subprocess.DEVNULL)


def with_arrow(png, pts, frame, scale, out, size=None):
    im = Image.open(png).convert("RGBA")
    a = Image.open(ARROW).convert("RGBA")
    k = scale / 1.5
    if k != 1:
        a = a.resize((max(1, round(a.width * k)), max(1, round(a.height * k))), Image.LANCZOS)
    x, y = at(pts, frame / 60.0)
    im.alpha_composite(a, (round(x * scale - HOT[0] * k), round(y * scale - HOT[1] * k)))
    im = im.convert("RGB")
    if size:
        im = im.resize(size, Image.LANCZOS)
    return im if out is None else im.save(out, quality=88)


def main():
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    man = tomllib.load(open(os.path.join(FLUID, "effects", "hellfire.toml"), "rb"))
    tmp = tempfile.mkdtemp(prefix="hellfire-previews.")
    try:
        W, H = 1280, 720
        pts = story(W, H)
        path = os.path.join(tmp, "story.txt")
        open(path, "w").write("".join("%.4f %.2f %.2f\n" % p for p in pts))
        if only in (None, "tile"):
            d = os.path.join(tmp, "tile")
            fxbook(tmp, d, (W, H), 0.75, path, 300, 3, 0, {})
            frames = sorted(int(f[1:5]) for f in os.listdir(d) if f.startswith("f") and f.endswith(".png"))
            with_arrow(os.path.join(d, "f0144.png"), pts, 144, 0.75, os.path.join(OUT, "mouse-hellfire.jpg"))
            loop = [with_arrow(os.path.join(d, "f%04d.png" % f), pts, f, 0.75, None, (480, 270)) for f in frames]
            loop[0].save(os.path.join(OUT, "mouse-hellfire.webp"), save_all=True, append_images=loop[1:], duration=50,
                         loop=0, quality=72, method=5)
        small = {}
        for pr in man.get("preset", []):
            small["preset-" + pr["name"]] = pr.get("settings", {})
        for c in next(p for p in man["param"] if p["name"] == "fire")["choices"]:
            small["fire-" + c[0]] = {"fire": c[0], "resolved": "inferno" if c[0] == "deck" else ("hellfire" if c[0] == "match" else "inferno")}
        rb = json.load(open(os.path.join(ROOT, "longboard", "decks", "hellfire", "deck.json")))["palette"]["rainbow"]
        small["fire-palette"]["colors"] = " ".join(c.lstrip("#") for c in rb)   # what bro writes on the Hellfire deck
        for k in ("torch", "scorch"):
            for v in ("on", "off"):
                small["%s-%s" % (k, v)] = {k: v}
        if only in (None, "presets", "choices"):
            for name, sets in small.items():
                if only == "presets" and not name.startswith("preset-"):
                    continue
                d = os.path.join(tmp, name)
                fxbook(tmp, d, (W, H), 0.3, path, 172, 1000, 171, sets)   # 0.5 s after the swipe: blaze + plume
                with_arrow(os.path.join(d, "f0171.png"), pts, 171, 0.3, os.path.join(OUT, "hellfire-%s.jpg" % name))
        if only in (None, "heat"):
            heat_previews(tmp)
        write_page(man)
    finally:
        if "--keep" not in sys.argv:
            shutil.rmtree(tmp, ignore_errors=True)


HEAT_PREVIEWS = {   # setting -> the values its still shows (strong enough to read at tile size)
    "heat": {"heat": 0.8, "heat_windows": 0.7},
    "heat_radius": {"heat": 0.8, "heat_radius": 240, "heat_windows": 0.7},
    "heat_windows": {"heat": 0.8, "heat_windows": 1},
}


def heat_previews(tmp):
    """hellfire-heat*.jpg: fxbook cannot render draw_distort, so these are composites of all three passes
    (tools/hellfire-composite.py) over a striped, gridded plate with a small text window: what the heat bends."""
    from PIL import ImageDraw, ImageFont
    W, H = 640, 360
    plate = Image.new("RGB", (W, H), (22, 14, 12))
    d = ImageDraw.Draw(plate)
    for x in range(0, W, 16):
        d.rectangle([x, 0, x + 7, H], fill=(52, 30, 24))
    for y in range(0, H, 40):
        d.line([0, y, W, y], fill=(255, 120, 40), width=1)
    bg = os.path.join(tmp, "plate.png")
    plate.save(bg)
    win = Image.new("RGBA", (300, 150), (16, 14, 18, 255))
    wd = ImageDraw.Draw(win)
    wd.rectangle([0, 0, 299, 149], outline=(255, 94, 26, 255), width=2)
    try:
        font = ImageFont.truetype("/usr/share/fonts/TTF/DejaVuSansMono.ttf", 13)
    except OSError:
        font = ImageFont.load_default()
    for i in range(6):
        wd.text((10, 10 + i * 22), "window text bends too ||||||||||", font=font, fill=(230, 228, 215, 255))
    winp = os.path.join(tmp, "win.png")
    win.save(winp)
    path = os.path.join(tmp, "heat-rest.txt")
    open(path, "w").write("0 250 250\n")
    env = {"HOME": tmp, "XDG_CONFIG_HOME": tmp + "/c", "XDG_STATE_HOME": tmp + "/s", "XDG_DATA_HOME": tmp + "/d",
           "XDG_CACHE_HOME": tmp + "/k", "PATH": "/usr/bin:/bin"}
    comp = os.path.join(HERE, "hellfire-composite.py")
    for name, sets in HEAT_PREVIEWS.items():
        dirs = {k: os.path.join(tmp, "heat-%s-%s" % (name, k)) for k in "bfd"}
        for k, extra, e in (("b", ["--bg", bg], env), ("f", ["--front", "--rgba"], env),
                            ("d", ["--front", "--rgba"], dict(env, HF_DISTORT_VIEW="1"))):
            os.makedirs(dirs[k], exist_ok=True)
            cmd = ["nice", "-n", "10", FXBOOK, "hellfire", dirs[k], "--size", "%dx%d" % (W, H), "--scale", "1", "--path", path,
                   "--frames", "181", "--every", "180", "--from", "180"] + extra
            for a, b in sets.items():
                cmd += ["--set", "hellfire.%s=%s" % (a, b)]
            subprocess.run(cmd, check=True, env=e, stdout=subprocess.DEVNULL)
        small = Image.open(ARROW).convert("RGBA").resize((48, 48), Image.LANCZOS)
        ap = os.path.join(tmp, "arrow48.png")
        small.save(ap)
        subprocess.run([sys.executable, "-I", comp, path, dirs["b"], dirs["f"], ap, "6", "3", "--scale", "1", "--distort", dirs["d"],
                        "--window", winp, "300", "120"], check=True, env=env)
        Image.open(os.path.join(dirs["b"], "f0180.png")).convert("RGB").resize((384, 216), Image.LANCZOS).save(
            os.path.join(OUT, "hellfire-%s.jpg" % name), quality=88)


def write_page(man):
    img = lambda n: {"image": "{root}/fluid/previews/%s" % n}
    tile = {"value": "hellfire", "label": man["title"], "help": man["blurb"],
            "preview": {"image": "{root}/fluid/previews/mouse-hellfire.jpg", "loop": "{root}/fluid/previews/mouse-hellfire.webp"}}
    sections = [{"title": "Hellfire", "subtitle": "used when Hellfire follows the mouse", "options": [{
        "key": "hellfire.preset", "label": "Presets", "type": "choice", "layout": "tiles", "default": "hellfire",
        "help": "a starting point: sets the sliders below in one go (needs `bro mouse set preset NAME`, see fluid/REQUESTS.md)",
        "choices": [dict({"value": p["name"], "label": p["label"], "help": p["help"],
                          "preview": img("hellfire-preset-%s.jpg" % p["name"])}, **({"pick": True} if p.get("pick") else {}))
                    for p in man["preset"]]}]}]
    for g in man["groups"]:
        opts = []
        for p in man["param"]:
            if p.get("group") != g or p.get("hidden"):
                continue
            o = {"key": "hellfire." + p["name"], "label": p["label"], "help": p["help"], "default": p["default"]}
            if p["type"] == "choice":
                o.update(type="choice", layout="tiles", choices=[dict({"value": c[0], "label": c[1], "help": c[2],
                         "preview": img("hellfire-%s-%s.jpg" % (p["name"], c[0]))},
                         **({"pick": True} if c[0] == p["default"] else {})) for c in p["choices"]])
            else:
                o.update(type="slider", min=p["min"], max=p["max"], step=p["step"])
                if "unit" in p:
                    o["unit"] = p["unit"]
                o["preview"] = {"image": "{root}/fluid/previews/mouse-hellfire.jpg",
                                "argv": ["bro", "mouse", "preview", "hellfire." + p["name"], "{value}", "--output", "{output}"]}
                if p["name"] in HEAT_PREVIEWS:   # the one-shot renderer cannot show distortion: a composited still instead
                    o["preview"] = {"image": "{root}/fluid/previews/hellfire-%s.jpg" % p["name"]}
            opts.append(o)
        sections.append({"title": "Hellfire · " + g, "subtitle": {"Torch": "the flame on your cursor at rest",
                         "Plume": "the flame while you move (below the scorch speed)",
                         "Scorch": "the burning trail a fast swipe leaves", "Fire": "color and strength of the whole fire"}[g],
                         "options": opts})
    snippet = {"_comment": "Hellfire on the Mouse effects page (fluid/customize/mouse.json): add `effect_choice` to the "
               "Effect section's choices (before Nothing) and the `sections` after Hackerman's. Generated from "
               "fluid/effects/hellfire.toml by tools/hellfire-previews.py.", "effect_choice": tile, "sections": sections}
    open(os.path.join(FLUID, "patches", "hellfire-studio.json"), "w").write(json.dumps(snippet, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
