#!/usr/bin/env python3
"""ADHD's review clips, stills and Studio preset previews (headless fxbook; nothing live).

    adhd-previews.py clips OUTDIR [--only a,b] [--tag T] [--set KEY=VALUE]...   drift, swipe, foldback, window, sunset, jitter:
                                                          mp4 (h264) + a still and a six-frame strip each
    adhd-previews.py taper OUTDIR                         one mid-swipe frame at three tapers (0.30, 0.15, 0) side by side
    adhd-previews.py presets                              fluid/previews/adhd-preset-NAME.jpg for every [[preset]]
    adhd-previews.py studio                               main JPG and GIF plus the presets and choice tiles
    adhd-previews.py snippet                              fluid/patches/adhd-studio.json from fluid/effects/adhd.toml

Studio and preset tiles use fxbook --pass directly, with the normal cursor feed and resolved palette.
The older review clips composite the three layers with a stand-in window (fluid/EFFECTS.md): wallpaper + draw() -> the row shift's
"under the windows" share -> a stand-in window (80% opaque, blurred behind, deck border) -> the share over
everything but the cursor -> the cursor (fluid/test/hellfire-cursors/arrow.png) -> draw_front(). Three fxbook runs per
scenario: the back (--bg), the front (--front --rgba) and the offset buffer (ADHD_DISTORT_VIEW=1 --front --rgba).
The window doubles as fxbook's over_window (fxbook --window X,Y,W,H, logical px).
Work happens in a temp dir under $TMPDIR; frames are deleted as they are used.
"""
import os
from pathlib import Path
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
ARROW = os.path.join(FLUID, "test", "hellfire-cursors", "arrow.png")   # 72x72 at scale 1.5
HOT = (9, 4)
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


def studio(tmp, presets_only=False):
    """Render the real pass over the left side of Vaporwave, away from the wallpaper's own sun."""
    sys.path.insert(0, os.path.join(FLUID, "lib"))
    import mouse
    cat = mouse.catalog()
    adhd = cat["adhd"]
    deck = mouse.named_deck(adhd["decks"][0])
    tmp = Path(tmp)
    out = Path(FLUID) / "previews"
    wall = deck_wallpaper()
    w, h = wall.size
    top = int(h * 0.46)
    crop = wall.crop((0, top, int(w * 0.375), top + int(w * 0.375) * 9 // 16))
    os.environ["XDG_CACHE_HOME"] = os.path.join(os.environ["ADHD_HOME"], ".cache")
    cursor = mouse.preview_cursor()
    if not cursor:
        raise SystemExit("ADHD previews need the arrow cursor record")
    env = dict(os.environ, HOME=os.environ["ADHD_HOME"], XDG_CONFIG_HOME=os.environ["ADHD_HOME"] + "/.config",
               CF_CURSOR_SHAPE=str(cursor))
    pts = [(0, 125, 335)]
    for offset, reverse in [(0.35, False), (1.90, True)]:
        for k in range(31):
            u = k / 30
            t = 3 * u ** 2 - 2 * u ** 3
            if reverse:
                t = 1 - t
            pts.append((offset + k / 60, 125 + 650 * t, 335 - 135 * t + 30 * np.sin(np.pi * t)))
    path = path_file(tmp, "studio", pts)

    def render(settings, first, last, step=1, click=False):
        scale = 0.5 if step == 3 else 1
        bg = tmp / f"wall-{scale}.png"
        if not bg.exists():
            crop.resize((int(960 * scale), int(540 * scale)), Image.Resampling.LANCZOS).save(bg)
        local = env.copy()
        if click:
            pulse = tmp / "pulse.txt"
            pulse.write_text("1.55 0 0\n")
            local["CF_PULSE"] = str(pulse)
        with tempfile.TemporaryDirectory(dir=tmp) as work:
            cmd = [FXBOOK, "adhd", work, "--size", "960x540", "--scale", str(scale), "--path", path,
                   "--frames", str(last + 1), "--from", str(first), "--every", str(step),
                   "--pass", "--bg", bg, *mouse.fx_args(cat, {}, deck, "adhd", settings)]
            subprocess.run(cmd, env=local, check=True, stdout=subprocess.DEVNULL)
            return [Image.open(f).convert("RGB") for f in sorted(Path(work).glob("f*.png"))]

    def still(tag, settings, frame=45, click=False):
        image, = render(settings, frame, frame, click=click)
        if tag != "mouse-adhd":
            image = image.resize((512, 288), Image.Resampling.LANCZOS)
        image.save(out / f"{tag}.jpg", quality=91, subsampling=0)

    for preset in adhd["preset"]:
        still(preset.get("preview", "adhd-preset-" + preset["name"]), preset["settings"])
    if presets_only:
        return
    for param in adhd["params"]:
        key = param["name"]
        for value, _, _ in param.get("choices", []):
            # Show a real click after the fold, a landing during the fold, or both moments side by side.
            tag = f"adhd-{key}-{value}"
            if key == "ripples":
                left, right = render({key: value}, 66, 105, 39, click=True)
                tile = Image.new("RGB", (512, 288))
                for n, shot in enumerate((left, right)):
                    tile.paste(shot.crop((560, 18, 960, 468)).resize((256, 288), Image.Resampling.LANCZOS), (n * 256, 0))
                tile.save(out / f"{tag}.jpg", quality=91, subsampling=0)
            else:
                still(tag, {key: value})
    still("mouse-adhd", {})
    # Use one palette for the loop so the stationary sky doesn't sparkle from frame to frame.
    frames = render({}, 18, 225, 3)
    stack = Image.new("RGB", (480, 270 * len(frames[::5])))
    for i, image in enumerate(frames[::5]):
        stack.paste(image, (0, 270 * i))
    palette = stack.quantize(colors=256)
    indexed = [im.quantize(palette=palette, dither=Image.Dither.NONE) for im in frames]
    indexed[0].save(out / "mouse-adhd.gif", save_all=True, append_images=indexed[1:], duration=50, loop=0)
    print("adhd-previews: wrote Studio tiles and the loop")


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
        "help": "Choose a starting point for all ADHD settings.",
        "choices": [dict({"value": p["name"], "label": p["label"], "help": p["help"], "preview": {"image": pv(p.get("preview", "adhd-preset-" + p["name"]) + ".jpg")}},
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
                              "preview": {"image": still, "loop": pv("mouse-adhd.gif")}},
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
    try:
        if cmd in ("clips", "taper"):
            os.environ["ADHD_WALL"] = wallpaper(tmp)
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
            studio(tmp, presets_only=True)
        else:
            raise SystemExit(__doc__)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
