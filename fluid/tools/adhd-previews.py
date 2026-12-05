#!/usr/bin/env python3
"""ADHD's review clips, stills and Studio preset previews (headless fxbook; nothing live).

    adhd-previews.py clips OUTDIR [--only a,b] [--tag T] [--set KEY=VALUE]...   drift, swipe, foldback, window, sunset, jitter:
                                                          mp4 (h264) + a still and a six-frame strip each
    adhd-previews.py taper OUTDIR                         one mid-swipe frame at three tapers (0.30, 0.15, 0) side by side
    adhd-previews.py presets                              fluid/previews/adhd-preset-NAME.jpg for every [[preset]]
    adhd-previews.py studio                               fluid/previews/mouse-adhd.jpg/.webp (Studio's tile, away from the wallpaper's sun)
    adhd-previews.py snippet                              fluid/patches/adhd-studio.json from fluid/effects/adhd.toml

Each frame is composited like the compositor shows it (fluid/EFFECTS.md): wallpaper + draw() -> the row shift's
"under the windows" share -> a stand-in window (80% opaque, blurred behind, deck border) -> the share over
everything but the cursor -> the cursor (fluid/tools/hellfire-arrow.png) -> draw_front(). Three fxbook runs per
scenario: the back (--bg), the front (--front --rgba) and the offset buffer (ADHD_DISTORT_VIEW=1 --front --rgba).
The window doubles as fxbook's over_window (fxbook --window X,Y,W,H, logical px).
Work happens in a temp dir under $TMPDIR; frames are deleted as they are used.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FLUID = os.path.dirname(HERE)
ROOT = os.path.dirname(FLUID)
FXBOOK = os.path.join(HERE, "fxbook")
ARROW = os.path.join(HERE, "hellfire-arrow.png")   # 72x72 at scale 1.5, hotspot 7, 1
HOT = (7, 1)
LW, LH, SC = 1280, 720, 1.5
BW, BH = int(LW * SC), int(LH * SC)
DMAX = 24.0
WIN = (760, 70, 480, 330)   # the stand-in window, logical px (x y w h)


def deck_wallpaper():
    """The paired deck's wallpaper: the first of the manifest's `decks` (ADHD_DECK=ID overrides, e.g. mid-rename)."""
    deck = os.environ.get("ADHD_DECK") or tomllib.load(open(os.path.join(FLUID, "effects", "adhd.toml"), "rb"))["decks"][0]
    return Image.open(os.path.join(ROOT, "longboard", "decks", deck, "wallpaper.jpg")).convert("RGB")


def wallpaper(tmp):
    out = os.path.join(tmp, "wall.png")
    if not os.path.exists(out):
        im = deck_wallpaper()
        w, h = im.size
        im.crop((0, int(h * 0.28), w // 2, int(h * 0.28) + w // 2 * 9 // 16)).resize((BW, BH), Image.LANCZOS).save(out)
    return out


def studio(tmp):
    """Studio's tile: mouse-adhd.jpg (960x540 still) and mouse-adhd.webp (480x270, 4 s loop at 20 fps) on the showcase
    path, over the deck wallpaper's left side (mountains, horizon and grid), away from its own big sun, which would
    read as the effect."""
    im = deck_wallpaper()
    w, h = im.size
    crop = im.crop((0, int(h * 0.46), int(w * 0.375), int(h * 0.46) + int(w * 0.375) * 9 // 16))
    out = os.path.join(FLUID, "previews")
    for name, size, scale, frames, first, every in (("still", "960x540", 1, 28, 27, 1000), ("loop", "960x540", 0.5, 240, 0, 3)):
        bw, bh = int(960 * scale), int(540 * scale)
        bg = os.path.join(tmp, "studio-%s.png" % name)
        crop.resize((bw, bh), Image.LANCZOS).save(bg)
        d = os.path.join(tmp, "studio-" + name)
        os.makedirs(d)
        env = {"PATH": "/usr/bin:/bin", "HOME": os.environ["ADHD_HOME"], "XDG_CONFIG_HOME": os.environ["ADHD_HOME"] + "/.config"}
        subprocess.run(["nice", "-n", "10", FXBOOK, "adhd", d, "--size", size, "--scale", str(scale), "--path", "showcase",
                        "--frames", str(frames), "--from", str(first), "--every", str(every), "--bg", bg], env=env, check=True,
                       capture_output=True)
        fr = sorted(f for f in os.listdir(d) if f.endswith(".png"))
        if name == "still":
            Image.open(os.path.join(d, fr[0])).convert("RGB").save(os.path.join(out, "mouse-adhd.jpg"), quality=88)
        else:
            ims = [Image.open(os.path.join(d, f)).convert("RGB") for f in fr]
            ims[0].save(os.path.join(out, "mouse-adhd.webp"), save_all=True, append_images=ims[1:], duration=50, loop=0, quality=80, method=4)
    print("adhd-previews: studio tile -> previews/mouse-adhd.jpg, .webp")


def mj(u):
    u = min(1.0, max(0.0, u))
    return 10 * u ** 3 - 15 * u ** 4 + 6 * u ** 5


def path_file(tmp, name, pts):
    p = os.path.join(tmp, name + ".txt")
    open(p, "w").write("".join("%.4f %.2f %.2f\n" % q for q in pts))
    return p


SCENES = {
    # name: (path points (t, x, y logical), first frame, last frame, window?)
    "drift": ([(0, 250, 470)] + [(0.4 + i / 60, 250 + 520 * (i / 180) + 30 * np.sin(i / 40), 470 - 120 * mj(i / 180)) for i in range(181)], 0, 300, False),
    "swipe": ([(0, 160, 420), (0.6, 160, 420)] + [(0.6 + i / 120, 160 + 900 * mj(i / 40), 420 - 20 * np.sin(np.pi * i / 40)) for i in range(1, 41)], 0, 210, False),
    "foldback": ([(0, 200, 520), (0.4, 200, 520)] + [(0.4 + i / 120, 200 + 700 * mj(i / 60), 520 - 330 * mj(i / 60)) for i in range(1, 61)], 30, 210, False),
    "window": ([(0, 380, 470), (0.4, 380, 470)] + [(0.4 + i / 60, 380 + 620 * mj(i / 90), 470 - 210 * mj(i / 90)) for i in range(1, 91)], 0, 270, True),
    "sunset": ([(0, 420, 330), (0.3, 430, 325)], 7.4 * 60, 9.4 * 60, False),
    # a near-still pointer that jitters by 2 px (a hand on the mouse): the sun must stay a clean disc
    "jitter": ([(i / 30, 420 + (i % 3 - 1) * 1.3, 330 + ((i // 2) % 3 - 1) * 1.3) for i in range(91)], 0, 180, False),
}


def fx(out, path, extra, env_extra, first, last, every, front=False):
    os.makedirs(out, exist_ok=True)
    env = {"PATH": "/usr/bin:/bin", "HOME": os.environ["ADHD_HOME"], "XDG_CONFIG_HOME": os.environ["ADHD_HOME"] + "/.config"}
    env.update(env_extra)
    cmd = ["nice", "-n", "10", FXBOOK, "adhd", out, "--path", path, "--frames", str(int(last) + 1), "--from", str(int(first)),
           "--every", str(every)] + extra
    cmd += ["--front", "--rgba"] if front else ["--bg", os.environ["ADHD_WALL"]]
    r = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("fxbook failed: " + r.stderr[-400:])
    return r.stdout.strip()


def bend(img, ox, oy):
    ys, xs = np.nonzero((np.abs(ox) > 0.01) | (np.abs(oy) > 0.01))
    if len(ys) == 0:
        return img
    h, w = img.shape[:2]
    sx = np.clip(xs + ox[ys, xs], 0, w - 1.001)
    sy = np.clip(ys + oy[ys, xs], 0, h - 1.001)
    x0 = sx.astype(np.int32)
    y0 = sy.astype(np.int32)
    fx_ = (sx - x0)[:, None]
    fy = (sy - y0)[:, None]
    out = img.copy()
    out[ys, xs] = (img[y0, x0] * (1 - fx_) + img[y0, x0 + 1] * fx_) * (1 - fy) + (img[y0 + 1, x0] * (1 - fx_) + img[y0 + 1, x0 + 1] * fx_) * fy
    return out


def window_layer():
    x, y, w, h = [int(v * SC) for v in WIN]
    body = Image.new("RGB", (w, h), (33, 18, 59))
    d = ImageDraw.Draw(body)
    d.rectangle([0, 0, w, int(22 * SC)], fill=(44, 26, 76))
    for i, (ln, col) in enumerate([(160, (165, 139, 196)), (250, (165, 139, 196)), (120, (1, 205, 254)), (220, (165, 139, 196)),
                                   (180, (165, 139, 196)), (280, (255, 113, 206)), (140, (165, 139, 196)), (230, (165, 139, 196)),
                                   (200, (165, 139, 196)), (130, (165, 139, 196)), (240, (165, 139, 196))]):
        yy = int((40 + i * 24) * SC)
        if yy > h - 20:
            break
        d.rounded_rectangle([int(20 * SC), yy, int((20 + ln) * SC), yy + int(7 * SC)], int(3 * SC), fill=col)
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, w - 1, h - 1], int(18 * SC), fill=255)
    border = Image.new("L", (w, h), 0)
    ImageDraw.Draw(border).rounded_rectangle([0, 0, w - 1, h - 1], int(18 * SC), outline=255, width=int(2 * SC))
    return (x, y, w, h), np.asarray(body, np.float32) / 255, np.asarray(mask, np.float32)[..., None] / 255, np.asarray(border, np.float32)[..., None] / 255


def pointer(pts, t):
    j = 0
    while j + 1 < len(pts) and pts[j + 1][0] <= t:
        j += 1
    if j + 1 < len(pts) and t >= pts[j][0]:
        (t0, x0, y0), (t1, x1, y1) = pts[j], pts[j + 1]
        u = (t - t0) / (t1 - t0)
        return x0 + (x1 - x0) * u, y0 + (y1 - y0) * u
    return pts[j][1], pts[j][2]


def composite(pts, back, front, dist, frames, win, out_png_dir):
    arrow = Image.open(ARROW).convert("RGBA")
    wl = window_layer() if win else None
    os.makedirs(out_png_dir, exist_ok=True)
    for n, f in enumerate(frames):
        img = np.asarray(Image.open("%s/f%04d.png" % (back, f)).convert("RGB"), np.float32)
        dp = "%s/f%04d.rgba" % (dist, f)
        top = None
        if os.path.exists(dp):
            d = np.fromfile(dp, dtype=np.uint8).reshape(BH, BW, 4).astype(np.float32)
            ox, oy = (d[..., 0] - 128) / 127 * DMAX * SC, (d[..., 1] - 128) / 127 * DMAX * SC
            blue = np.clip(d[..., 2] / 255.0 * 2.0, 0, 1)
            img = bend(img, ox * (1 - blue), oy * (1 - blue))
            top = (ox * blue, oy * blue)
            os.remove(dp)
        if wl:
            (x, y, w, h), body, mask, border = wl
            reg = Image.fromarray(np.clip(img[y:y + h, x:x + w], 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(10 * SC))
            reg = np.asarray(reg, np.float32)
            glass = body * 255 * 0.8 + reg * 0.2
            r = img[y:y + h, x:x + w] * (1 - mask) + glass * mask
            img[y:y + h, x:x + w] = r * (1 - border) + np.array([255, 113, 206], np.float32) * border
        if top is not None:
            img = bend(img, top[0], top[1])
        im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)).convert("RGBA")
        px, py = pointer(pts, f / 60.0)
        im.alpha_composite(arrow, (round(px * SC) - HOT[0], round(py * SC) - HOT[1]))
        fp = "%s/f%04d.rgba" % (front, f)
        if os.path.exists(fp):
            fr = np.fromfile(fp, dtype=np.uint8).reshape(BH, BW, 4).astype(np.float32) / 255
            b = np.asarray(im.convert("RGB"), np.float32) / 255
            im = Image.fromarray((np.clip(fr[..., :3] + b * (1 - fr[..., 3:4]), 0, 1) * 255).astype(np.uint8))
            os.remove(fp)
        im.convert("RGB").save("%s/c%04d.png" % (out_png_dir, n), compress_level=1)
        os.remove("%s/f%04d.png" % (back, f))


def scene(tmp, name, outdir, extra, every=2):
    pts, first, last, win = SCENES[name]
    p = path_file(tmp, name, pts)
    env = {}
    if win:
        extra = extra + ["--window", "%d,%d,%d,%d" % WIN]
    base = os.path.join(tmp, name)
    summary = fx(base + "-b", p, extra, env, first, last, every)
    fx(base + "-f", p, extra, env, first, last, every, front=True)
    fx(base + "-d", p, extra, dict(env, ADHD_DISTORT_VIEW="1"), first, last, every, front=True)
    frames = sorted(int(f[1:5]) for f in os.listdir(base + "-b") if f.startswith("f") and f.endswith(".png"))
    composite(pts, base + "-b", base + "-f", base + "-d", frames, win, base + "-c")
    return base + "-c", len(frames), summary


def snippet():
    """The Mouse effects page's ADHD tile and sections (fluid/customize/mouse.json is regenerated at integration)."""
    import json
    man = tomllib.load(open(os.path.join(FLUID, "effects", "adhd.toml"), "rb"))
    pv = lambda f: "{root}/fluid/previews/" + f
    still = pv("mouse-adhd.jpg")
    sections = [{"title": "ADHD", "subtitle": "used when ADHD follows the mouse", "options": [{
        "key": "adhd.preset", "label": "Presets", "type": "choice", "layout": "tiles", "default": "cruise",
        "help": "a starting point: sets the sliders below in one go",
        "choices": [dict({"value": p["name"], "label": p["label"], "help": p["help"], "preview": {"image": pv("adhd-preset-%s.jpg" % p["name"])}},
                         **({"pick": True} if p.get("pick") else {})) for p in man["preset"]]}]}]
    for g in man["groups"]:
        opts = []
        for p in man["param"]:
            if p.get("group") != g or p.get("hidden"):
                continue
            if p["type"] == "choice":
                opts.append({"key": "adhd." + p["name"], "label": p["label"], "type": "choice", "layout": "tiles", "default": p["default"],
                             "help": p["help"],
                             "choices": [dict({"value": v, "label": l, "help": h, "preview": {"image": pv("adhd-%s-%s.jpg" % (p["name"], v))}},
                                              **({"pick": True} if v == p["default"] else {})) for v, l, h in p["choices"]]})
            else:
                o = {"key": "adhd." + p["name"], "label": p["label"], "help": p["help"], "type": "slider", "default": p["default"],
                     "min": p["min"], "max": p["max"], "step": p["step"]}
                if p.get("unit"):
                    o["unit"] = p["unit"]
                o["preview"] = {"image": still, "argv": ["bro", "mouse", "preview", "adhd." + p["name"], "{value}", "--output", "{output}"]}
                opts.append(o)
        if opts:
            sections.append({"title": "ADHD: " + g.lower(), "subtitle": "used when ADHD follows the mouse", "options": opts})
    data = {"_comment": "ADHD on the Mouse effects page (fluid/customize/mouse.json): add `effect_choice` to the Effect section's choices "
                        "(before Nothing) and `sections` after the other effects. Generated from fluid/effects/adhd.toml by "
                        "fluid/tools/adhd-previews.py snippet.",
            "effect_choice": {"value": "adhd", "label": man["title"], "help": man["blurb"],
                              "preview": {"image": still, "loop": pv("mouse-adhd.webp")}},
            "sections": sections}
    out = os.path.join(FLUID, "patches", "adhd-studio.json")
    open(out, "w").write(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    print("adhd-previews: wrote", out)


def main():
    a = sys.argv[1:]
    if not a:
        raise SystemExit(__doc__)
    cmd = a[0]
    if cmd == "snippet":
        return snippet()
    extra = []
    for i, v in enumerate(a):
        if v == "--set":
            extra += ["--set", "adhd." + a[i + 1] if not a[i + 1].startswith("adhd.") else a[i + 1]]
    tmp = tempfile.mkdtemp(prefix="adhd-previews.", dir=os.environ.get("TMPDIR"))
    home = os.path.join(tmp, "home")
    os.makedirs(home + "/.config")
    os.environ["ADHD_HOME"] = home
    os.environ["ADHD_WALL"] = wallpaper(tmp)
    try:
        if cmd == "clips":
            out = os.path.abspath(a[1])
            os.makedirs(out, exist_ok=True)
            stills = {"drift": 0.62, "swipe": 0.35, "foldback": 0.35, "window": 0.55, "sunset": 0.55, "jitter": 0.8}
            tag = a[a.index("--tag") + 1] if "--tag" in a else ""
            only = a[a.index("--only") + 1].split(",") if "--only" in a else list(SCENES)
            for name in only:
                cdir, n, summary = scene(tmp, name, out, extra)
                subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-framerate", "30", "-i", cdir + "/c%04d.png", "-c:v", "libx264",
                                "-pix_fmt", "yuv420p", "-crf", "20", "-movflags", "+faststart", os.path.join(out, "adhd-%s%s.mp4" % (tag, name))], check=True)
                k = int(n * stills[name])
                Image.open("%s/c%04d.png" % (cdir, k)).convert("RGB").save(os.path.join(out, "adhd-%s%s.jpg" % (tag, name)), quality=90)
                strip = Image.new("RGB", (6 * 480, 270))
                for j in range(6):
                    strip.paste(Image.open("%s/c%04d.png" % (cdir, int((n - 1) * j / 5))).resize((480, 270), Image.LANCZOS), (j * 480, 0))
                strip.save(os.path.join(out, "adhd-%s%s-strip.jpg" % (tag, name)), quality=88)
                shutil.rmtree(cdir)
                print("adhd-previews: %s (%d frames) %s" % (name, n, summary))
        elif cmd == "taper":
            out = os.path.abspath(a[1])
            os.makedirs(out, exist_ok=True)
            tiles = []
            for tp in (0.30, 0.15, 0.0):
                pts, first, last, win = SCENES["swipe"]
                p = path_file(tmp, "taper", pts)
                f = 60 * 0.6 + 26
                base = os.path.join(tmp, "taper%.2f" % tp)
                ex = extra + ["--set", "adhd.taper=%g" % tp]
                fx(base + "-b", p, ex, {}, f, f, 1)
                fx(base + "-f", p, ex, {}, f, f, 1, front=True)
                fx(base + "-d", p, ex, {"ADHD_DISTORT_VIEW": "1"}, f, f, 1, front=True)
                composite(pts, base + "-b", base + "-f", base + "-d", [int(f)], False, base + "-c")
                im = Image.open(base + "-c/c0000.png")
                px, py = pointer(pts, f / 60.0)
                cx, cy = px * SC, py * SC
                tiles.append((tp, im.crop((int(cx - 1100), int(cy - 230), int(cx + 260), int(cy + 330)))))
            w, h = tiles[0][1].size
            sheet = Image.new("RGB", (w, 3 * (h + 40)), (20, 10, 38))
            d = ImageDraw.Draw(sheet)
            for i, (tp, im) in enumerate(tiles):
                sheet.paste(im, (0, i * (h + 40) + 40))
                d.text((12, i * (h + 40) + 8), "taper %.2f: the stretched top half ends at %.2f R%s" % (tp, 1 - tp, "  (default)" if tp == 0.15 else ""), fill=(251, 234, 255), font=ImageFont.truetype("/usr/share/fonts/TTF/DejaVuSans-Bold.ttf", 22))
            sheet.save(os.path.join(out, "adhd-taper.jpg"), quality=90)
            print("adhd-previews: taper ->", os.path.join(out, "adhd-taper.jpg"))
        elif cmd == "studio":
            studio(tmp)
        elif cmd == "presets":
            man = tomllib.load(open(os.path.join(FLUID, "effects", "adhd.toml"), "rb"))
            for pr in man["preset"]:
                ex = []
                for k, v in pr["settings"].items():
                    ex += ["--set", "adhd.%s=%s" % (k, v)]
                pts, first, last, win = SCENES["swipe"]
                p = path_file(tmp, "preset", pts)
                f = 60 * 0.6 + 30
                base = os.path.join(tmp, "preset-" + pr["name"])
                fx(base + "-b", p, ex, {}, f, f, 1)
                fx(base + "-f", p, ex, {}, f, f, 1, front=True)
                fx(base + "-d", p, ex, {"ADHD_DISTORT_VIEW": "1"}, f, f, 1, front=True)
                composite(pts, base + "-b", base + "-f", base + "-d", [int(f)], False, base + "-c")
                Image.open(base + "-c/c0000.png").resize((512, 288), Image.LANCZOS).convert("RGB").save(
                    os.path.join(FLUID, "previews", "adhd-preset-%s.jpg" % pr["name"]), quality=88)
                print("adhd-previews: preset", pr["name"])
        else:
            raise SystemExit(__doc__)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
