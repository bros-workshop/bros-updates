#!/usr/bin/env python3
"""Zalgo's review clips and stills, Studio previews and page snippet (headless fxbook, nothing live, a throwaway HOME).

    zalgo-previews.py review OUTDIR [--level elegant|default|max|0..1] [--story loop|rest] [--size 1280x720] [--scale 1.5]
                                    [--set KEY=VALUE ...] [--every 2] [--seconds S] [--times T1,T2,...] [--pulse "C K W"]
    zalgo-previews.py studio      fluid/previews/mouse-zalgo.jpg (960x540, a landing) and mouse-zalgo.webp (480x270, 5 s, 20 fps)
    zalgo-previews.py presets     fluid/previews/zalgo-preset-NAME.jpg for every [[preset]] (384x216, around the pointer)
    zalgo-previews.py choices     fluid/previews/zalgo-SETTING-VALUE.jpg for every choice setting (384x216)
    zalgo-previews.py snippet     fluid/patches/zalgo-studio.json from fluid/effects/zalgo.toml

`fxbook --pass` composites what the screen would show: a stand-in desktop (the Zalgo wallpaper with a dark terminal
and a bright document), the real cursor (an Outline cursor record of a plain arrow), the effect's pass buffers
through Outline's own shader (outline/pass/pass_glsl.h), and its front layer on top.
"""
import argparse
import math
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FLUID = os.path.dirname(HERE)
ROOT = os.path.dirname(FLUID)
FXBOOK = os.path.join(HERE, "fxbook")
WALL = os.path.join(ROOT, "longboard", "decks", "zalgo", "wallpaper.jpg")
LEVELS = {"elegant": 0.2, "default": 0.55, "max": 1.0}
DECK = {"cyan": (0, 232, 255), "pink": (255, 43, 214), "indigo": (95, 107, 255), "fg": (238, 237, 255),
        "red": (255, 59, 92), "bg": (7, 6, 11), "green": (61, 255, 139), "yellow": (255, 226, 61), "muted": (143, 138, 171)}


def mj(u):
    u = min(1.0, max(0.0, u))
    return 10 * u ** 3 - 15 * u ** 4 + 6 * u ** 5


def story(name, W, H):
    """t x y in logical px."""
    A, B, C = (0.37 * W, 0.42 * H), (0.51 * W, 0.47 * H), (0.73 * W, 0.29 * H)
    if name == "rest":
        pts = [(0, A[0] - 120, A[1] + 50)]
        for i in range(1, 21):
            u = mj(i / 20); pts.append((0.4 + i / 60, A[0] - 120 + 120 * u, A[1] + 50 - 50 * u))
        return pts
    pts = [(0, A[0], A[1]), (0.9, A[0], A[1])]
    for i in range(1, 73):
        u = i / 72; pts.append((0.9 + 1.2 * u, A[0] + (B[0] - A[0]) * u, A[1] + (B[1] - A[1]) * u + 4 * math.sin(u * 6)))
    pts.append((2.4, B[0], B[1]))
    for i in range(1, 14):
        u = mj(i / 13); pts.append((2.4 + 0.22 * i / 13, B[0] + (C[0] - B[0]) * u, B[1] + (C[1] - B[1]) * u))
    return pts


def font(size, bold=False):
    for p in ("/usr/share/fonts/TTF/JetBrainsMono-Bold.ttf" if bold else "/usr/share/fonts/TTF/JetBrainsMono-Regular.ttf",
              "/usr/share/fonts/TTF/DejaVuSansMono.ttf"):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def plate(bw, bh, scale):
    """The Zalgo wallpaper with a dark terminal and a bright document: content for the glitch to bite on."""
    im = Image.open(WALL).convert("RGB").resize((bw, bh), Image.LANCZOS)
    d = ImageDraw.Draw(im, "RGBA")
    s = scale
    def box(x0, y0, x1, y1, fill):
        d.rectangle([x0 * s, y0 * s, x1 * s, y1 * s], fill=fill)
        d.line([(x0 * s, y0 * s), (x1 * s, y0 * s)], fill=DECK["pink"], width=max(1, int(2 * s)))
        d.line([(x0 * s, y1 * s), (x1 * s, y1 * s)], fill=DECK["cyan"], width=max(1, int(2 * s)))
        d.line([(x0 * s, y0 * s), (x0 * s, y1 * s)], fill=DECK["pink"], width=max(1, int(2 * s)))
        d.line([(x1 * s, y0 * s), (x1 * s, y1 * s)], fill=DECK["cyan"], width=max(1, int(2 * s)))
    W, H = bw / s, bh / s
    # bright document, left
    box(0.12 * W, 0.12 * H, 0.52 * W, 0.86 * H, (238, 237, 255, 255))
    fb, fr = font(int(22 * s), True), font(int(13 * s))
    d.text((0.14 * W * s, 0.15 * H * s), "Riding Zalgo", font=fb, fill=(20, 18, 30))
    for i, (c, w) in enumerate((("pink", 70), ("cyan", 70), ("indigo", 50), ("red", 86))):
        x = (0.14 * W + i * 92) * s
        d.rectangle([x, 0.22 * H * s, x + w * s, (0.22 * H + 22) * s], fill=DECK[c])
    words = ("glitches on purpose nothing is broken that is the look windows tear in and glitch out the signal falls "
             "apart across your desktops the lock clock cannot sit still the mouse carries the glitch with it").split()
    y = 0.30 * H
    line = ""
    while y < 0.62 * H:
        for w in words:
            if len(line) + len(w) > 44:
                d.text((0.14 * W * s, y * s), line, font=fr, fill=(40, 36, 56)); y += 19; line = ""
                if y >= 0.62 * H: break
            line += w + " "
    for i in range(4):
        x = (0.14 * W + i * 0.09 * W) * s
        d.rectangle([x, 0.66 * H * s, x + 0.08 * W * s, 0.80 * H * s], fill=DECK[["cyan", "indigo", "pink", "red"][i]])
    # dark terminal, right
    box(0.56 * W, 0.10 * H, 0.94 * W, 0.62 * H, (12, 10, 18, 240))
    fm = font(int(13 * s))
    cols = ["green", "fg", "fg", "yellow", "fg", "indigo", "fg", "green", "pink", "fg", "cyan", "fg", "red", "fg", "green", "fg"]
    for i, c in enumerate(cols):
        d.text((0.575 * W * s, (0.13 * H + i * 19) * s), ("ok   " if c == "green" else "warn " if c == "yellow" else "") +
               "drip: frame ready [%d/120] applied live" % (17 + i * 7), font=fm, fill=DECK[c])
    return np.asarray(im).astype(np.float32)


def run_fx(home, out, path_file, frames, start, every, size, scale, sets, bg, rec, extra=(), pulse=None):
    os.makedirs(out, exist_ok=True)
    env = {"PATH": "/usr/bin:/bin", "HOME": home, "XDG_CONFIG_HOME": home + "/.config", "XDG_STATE_HOME": home + "/.local/state",
           "XDG_CACHE_HOME": home + "/.cache", "XDG_DATA_HOME": home + "/.local/share", "CF_CURSOR_SHAPE": rec}
    if pulse:   # "click key window" moments on fxbook's clock (fx_input.last_click/last_key/last_window)
        pf = os.path.join(home, "pulse.txt"); open(pf, "w").write(pulse + "\n"); env["CF_PULSE"] = pf
    cmd = ["nice", "-n", "10", FXBOOK, "zalgo", out, "--pass", "--bg", bg, "--path", path_file, "--frames", str(frames),
           "--from", str(start), "--every", str(every), "--size", size, "--scale", str(scale)] + list(extra)
    for kv in sets:
        cmd += ["--set", kv]
    r = subprocess.run(cmd, env=env, capture_output=True, text=True)
    return r.stdout + r.stderr


def setup(a):
    W, H = (int(v) for v in a.size.split("x"))
    bw, bh = int(round(W * a.scale)), int(round(H * a.scale))
    tmp = tempfile.mkdtemp(prefix="zalgo-rev-", dir=a.scratch)
    home = os.path.join(tmp, "home")
    for d in (".config", ".local/state", ".cache", ".local/share"):
        os.makedirs(os.path.join(home, d), exist_ok=True)
    bg = os.path.join(tmp, "bg.png")
    Image.fromarray(plate(bw, bh, a.scale).astype(np.uint8)).save(bg)
    rec = os.path.join(tmp, "cursor.rec")
    subprocess.run([sys.executable, "-I", os.path.join(FLUID, "test", "hellfire-record.py"), rec,
                    os.path.join(FLUID, "test", "hellfire-cursors", "arrow.png"), "9", "4", "--scale", str(a.scale)], check=True)
    return W, H, tmp, home, bg, rec


def level_sets(a):
    lv = LEVELS.get(a.level)
    if lv is None:
        lv = float(a.level)
    return ["zalgo.glitch=%g" % lv] + a.set


def review(a):
    W, H, tmp, home, bg, rec = setup(a)
    pf = os.path.join(tmp, "path.txt")
    open(pf, "w").write("".join("%.4f %.2f %.2f\n" % p for p in story(a.story, W, H)))
    sets = level_sets(a)
    if a.pulse is None and a.story == "loop":
        a.pulse = "2.1 0 0"
    os.makedirs(a.out, exist_ok=True)
    tag = "%s-%s" % (a.level, a.story)
    if a.times:   # stills at given seconds (long sequences): one run per still
        for t in (float(x) for x in a.times.split(",")):
            f = int(round(t * 60)); od = os.path.join(tmp, "s")
            log = run_fx(home, od, pf, f + 1, f, 1, a.size, a.scale, sets, bg, rec, pulse=a.pulse)
            src = os.path.join(od, "f%04d.png" % f)
            if os.path.exists(src):
                shutil.copy(src, os.path.join(a.out, "%s-t%06.1f.png" % (tag, t)))
            shutil.rmtree(od, ignore_errors=True)
    else:
        n = int(round(a.seconds * 60)); od = os.path.join(tmp, "f")
        log = run_fx(home, od, pf, n, 0, a.every, a.size, a.scale, sets, bg, rec, pulse=a.pulse)
        frames = sorted(x for x in os.listdir(od) if x.endswith(".png"))
        for k, f in enumerate(frames):
            os.rename(os.path.join(od, f), os.path.join(od, "g%05d.png" % k))
        mp4 = os.path.join(a.out, "%s.mp4" % tag)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(60 // a.every), "-i", os.path.join(od, "g%05d.png"),
                        "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-preset", "slow", "-pix_fmt", "yuv420p", "-crf", "20",
                        "-movflags", "+faststart", mp4], check=True)
        for k in range(0, len(frames), max(1, len(frames) // 8)):
            shutil.copy(os.path.join(od, "g%05d.png" % k), os.path.join(a.out, "%s-f%05d.png" % (tag, k * a.every)))
    print((log.strip().splitlines() or [""])[-1])
    shutil.rmtree(tmp, ignore_errors=True)


PREVIEWS = os.path.join(FLUID, "previews")
LANDING, REST_T = 2.70, 6.0   # the loop story's landing burst; the rest story turning (6 s after it stops moving)


def still(a, story_name, t, sets, out, size=(384, 216), crop=(640, 360)):
    """One frame of a story through the pass, cropped around the pointer (crop = None: the whole frame)."""
    W, H, tmp, home, bg, rec = setup(a)
    try:
        pf = os.path.join(tmp, "path.txt")
        open(pf, "w").write("".join("%.4f %.2f %.2f\n" % p for p in story(story_name, W, H)))
        f = int(round(t * 60)); od = os.path.join(tmp, "s")
        run_fx(home, od, pf, f + 1, f, 1, a.size, a.scale, sets, bg, rec, pulse="2.1 0 0" if story_name == "loop" else None)
        im = Image.open(os.path.join(od, "f%04d.png" % f)).convert("RGB")
        if crop:
            x, y = (float(v) for v in open(os.path.join(od, "pointer.txt")).read().split()[1:3])
            cw, ch = int(crop[0] * a.scale), int(crop[1] * a.scale)
            x0 = int(min(max(0, x - cw * 0.45), im.width - cw)); y0 = int(min(max(0, y - ch * 0.5), im.height - ch))
            im = im.crop((x0, y0, x0 + cw, y0 + ch))
        im.resize(size, Image.LANCZOS).save(out, quality=90)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def manifest():
    return tomllib.load(open(os.path.join(FLUID, "effects", "zalgo.toml"), "rb"))


def studio(a):
    still(a, "loop", LANDING, ["zalgo.glitch=0.55"], os.path.join(PREVIEWS, "mouse-zalgo.jpg"), size=(960, 540), crop=None)
    W, H, tmp, home, bg, rec = setup(a)
    try:
        pf = os.path.join(tmp, "path.txt")
        pts = story("loop", W, H) + [(5.0, story("loop", W, H)[-1][1], story("loop", W, H)[-1][2])]
        open(pf, "w").write("".join("%.4f %.2f %.2f\n" % p for p in pts))
        od = os.path.join(tmp, "f")
        run_fx(home, od, pf, 300, 0, 3, a.size, a.scale, ["zalgo.glitch=0.55"], bg, rec, pulse="2.1 0 0")
        ims = [Image.open(os.path.join(od, f)).convert("RGB").resize((480, 270), Image.LANCZOS) for f in sorted(os.listdir(od)) if f.endswith(".png")]
        ims[0].save(os.path.join(PREVIEWS, "mouse-zalgo.webp"), save_all=True, append_images=ims[1:], duration=50, loop=0, quality=80)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("zalgo-previews: mouse-zalgo.jpg, mouse-zalgo.webp")


def presets(a):
    for pr in manifest()["preset"]:
        sets = ["zalgo.%s=%s" % (k, v) for k, v in pr["settings"].items()]
        if "glitch" not in pr["settings"]:
            sets.append("zalgo.glitch=0.55")
        still(a, "loop", LANDING, sets, os.path.join(PREVIEWS, "zalgo-preset-%s.jpg" % pr["name"]))
        print("zalgo-previews: zalgo-preset-%s.jpg" % pr["name"])


# Which moment shows each choice best: the landing (loop story) or the rest (rest story, the border turning, or with
# spin 0 the shimmer itself); settings that only change how long something lasts share one rest still.
CHOICE_SCENE = {"planes": ("loop", LANDING, []), "reduce_flashing": ("loop", LANDING, []),
                "ring": ("rest", REST_T, []), "orbit": ("rest", REST_T, ["zalgo.ring=off"]), "rim": ("rest", REST_T, ["zalgo.ring=off"]),
                "idle": ("rest", REST_T, ["zalgo.spin=0", "zalgo.wind_down=0"]), "glitch_cursor": ("rest", REST_T, ["zalgo.ring=off"]),
                "shimmer": ("rest", REST_T, ["zalgo.spin=0", "zalgo.wind_down=0"])}


def choices(a):
    for p in manifest()["param"]:
        if p["type"] != "choice" or p.get("hidden"):
            continue
        story_name, t, extra = CHOICE_SCENE[p["name"]]
        crop = (400, 225) if story_name == "rest" else (640, 360)   # resting looks are small: closer in
        shared = None
        for v, _, _ in p["choices"]:
            out = os.path.join(PREVIEWS, "zalgo-%s-%s.jpg" % (p["name"], v))
            if p["name"] == "shimmer":   # a duration: every value looks the same in a still
                if shared:
                    shutil.copy(shared, out); continue
                shared = out
                still(a, story_name, t, ["zalgo.glitch=0.55"] + extra, out, crop=crop)
            else:
                still(a, story_name, t, ["zalgo.glitch=0.55", "zalgo.%s=%s" % (p["name"], v)] + extra, out, crop=crop)
            print("zalgo-previews: zalgo-%s-%s.jpg" % (p["name"], v))


def snippet():
    """The Mouse effects page's Zalgo tile and sections (fluid/customize/mouse.json is regenerated at integration)."""
    import json
    man = manifest()
    pv = lambda f: "{root}/fluid/previews/" + f
    still_img = pv("mouse-zalgo.jpg")
    sections = [{"title": "Zalgo", "subtitle": "used when Zalgo follows the mouse", "options": [{
        "key": "zalgo.preset", "label": "Presets", "type": "choice", "layout": "tiles", "default": "zalgo",
        "help": "a starting point: sets the sliders below in one go",
        "choices": [dict({"value": p["name"], "label": p["label"], "help": p["help"], "preview": {"image": pv("zalgo-preset-%s.jpg" % p["name"])}},
                         **({"pick": True} if p.get("pick") else {})) for p in man["preset"]]}]}]
    for g in man["groups"]:
        opts = []
        for p in man["param"]:
            if p.get("group") != g or p.get("hidden"):
                continue
            if p["type"] == "choice":
                opts.append({"key": "zalgo." + p["name"], "label": p["label"], "type": "choice", "layout": "tiles", "default": p["default"],
                             "help": p["help"],
                             "choices": [dict({"value": v, "label": l, "help": h, "preview": {"image": pv("zalgo-%s-%s.jpg" % (p["name"], v))}},
                                              **({"pick": True} if v == p["default"] else {})) for v, l, h in p["choices"]]})
            else:
                o = {"key": "zalgo." + p["name"], "label": p["label"], "help": p["help"], "type": "slider", "default": p["default"],
                     "min": p["min"], "max": p["max"], "step": p["step"]}
                if p.get("unit"):
                    o["unit"] = p["unit"]
                o["preview"] = {"image": still_img, "argv": ["bro", "mouse", "preview", "zalgo." + p["name"], "{value}", "--output", "{output}"]}
                opts.append(o)
        if opts:
            sections.append({"title": "Zalgo: " + g.lower(), "subtitle": "used when Zalgo follows the mouse", "options": opts})
    data = {"_comment": "Zalgo on the Mouse effects page (fluid/customize/mouse.json): add `effect_choice` to the Effect section's choices "
                        "(before Nothing) and `sections` after the other effects. Generated from fluid/effects/zalgo.toml by "
                        "fluid/tools/zalgo-previews.py snippet.",
            "effect_choice": {"value": "zalgo", "label": man["title"], "help": man["blurb"],
                              "preview": {"image": still_img, "loop": pv("mouse-zalgo.webp")}},
            "sections": sections}
    out = os.path.join(FLUID, "patches", "zalgo-studio.json")
    open(out, "w").write(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    print("zalgo-previews: wrote", out)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("review")
    r.add_argument("out"); r.add_argument("--level", default="default"); r.add_argument("--story", default="loop")
    r.add_argument("--size", default="1280x720"); r.add_argument("--scale", type=float, default=1.5)
    r.add_argument("--set", action="append", default=[]); r.add_argument("--every", type=int, default=2)
    r.add_argument("--seconds", type=float, default=4.5); r.add_argument("--times")
    r.add_argument("--pulse", help='"click key window" seconds (0 = never); the loop story clicks at 2.1 s by default')
    r.add_argument("--scratch", default=os.environ.get("TMPDIR", "/tmp"))
    for name in ("studio", "presets", "choices"):
        q = sub.add_parser(name)
        q.add_argument("--size", default="960x540"); q.add_argument("--scale", type=float, default=1.0)
        q.add_argument("--scratch", default=os.environ.get("TMPDIR", "/tmp"))
    sub.add_parser("snippet")
    a = ap.parse_args()
    if a.cmd == "review":
        review(a)
    elif a.cmd == "studio":
        studio(a)
    elif a.cmd == "presets":
        presets(a)
    elif a.cmd == "choices":
        choices(a)
    elif a.cmd == "snippet":
        snippet()


if __name__ == "__main__":
    main()
