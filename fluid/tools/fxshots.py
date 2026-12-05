#!/usr/bin/env python3
"""Stills and 2x crops of a mouse effect over a deck wallpaper, rendered headless with tools/fxbook.

    fxshots.py OUTDIR --effect hackerman --wallpaper WALL.jpg [--set k=v ...] [--scale 1.5]
               [--moment NAME:PATH:FRAME ...] [--crop WxH] [--keep]

Every moment is one fxbook run (PATH = sweep|curve|still|swoosh|loop, FRAME at 60 Hz). Writes per moment
OUTDIR/NAME.png (the whole 1920x1080 buffer over the wallpaper, a stand-in arrow where the pointer is: the real
cursor is drawn by the compositor) and OUTDIR/NAME-2x.png (a crop around the pointer, scaled 2x with nearest
neighbor so single pixels show), plus OUTDIR/sheet.png (the crops side by side, labeled). Frames are deleted
unless --keep.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FXBOOK = os.path.join(HERE, "fxbook")
ARROW = [(0, 0), (0, 34), (8.5, 26.5), (14, 39), (20, 36.5), (14.5, 24), (26, 24)]  # 40-unit arrow, tip = hotspot


def arrow(img, x, y, size_px):
    k = size_px / 40.0
    pts = [(x + px * k, y + py * k) for px, py in ARROW]
    d = ImageDraw.Draw(img)
    d.polygon(pts, fill=(6, 22, 12), outline=(0, 255, 83), width=max(2, round(2 * k)))


def window(img, box, scale):
    """Hyprland-ish: the desktop behind blurred, then the window body at 0.88 (the Hackerman deck's active opacity)."""
    from PIL import ImageFilter
    x, y, w, h = (round(v) for v in box)
    region = img.crop((x, y, x + w, y + h)).filter(ImageFilter.GaussianBlur(9 * scale / 1.5))
    body = Image.new("RGB", (w, h), (7, 22, 12))
    region = Image.blend(region, body, 0.88)
    d = ImageDraw.Draw(region)
    try:
        font = ImageFont.truetype("/usr/share/fonts/TTF/JetBrainsMono-Regular.ttf", round(11 * scale))
    except OSError:
        font = ImageFont.load_default()
    lines = ["~ $ bro set mouse effect hackerman", "mouse effect: hackerman (the deck's pick) - live now",
             "~ $ git log --oneline -3", "f9dfc25d fluid: Hackerman v0", "76fd9c9a fluid: mouse-effect slot",
             "0fee0247 Render Plasma slider candidates", "~ $ make -C fluid fxbook && ./run.sh",
             "fluid tests: 112 passed, 0 failed", "~ $ _"]
    for i, t in enumerate(lines):
        d.text((round(10 * scale), round((10 + 17 * i) * scale)), t, fill=(201, 255, 217), font=font)
    img.paste(region, (x, y))
    ImageDraw.Draw(img).rectangle((x, y, x + w - 1, y + h - 1), outline=(0, 255, 102), width=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--effect", default="hackerman")
    ap.add_argument("--wallpaper", required=True)
    ap.add_argument("--set", action="append", default=[])
    ap.add_argument("--scale", type=float, default=1.5)
    ap.add_argument("--moment", action="append", default=[])
    ap.add_argument("--crop", default="760x520")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--extra", default="", help="more fxbook arguments, space-separated")
    ap.add_argument("--deck", help="resolve the effect's palette for this deck (fluid/lib/mouse.py colors)")
    ap.add_argument("--palette", default="deck")
    ap.add_argument("--window", help="x,y,w,h in logical px: a stand-in terminal (blur + smoked glass + text) over the effect")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    bw, bh = round(1280 * a.scale), round(720 * a.scale)
    tmp = tempfile.mkdtemp(prefix="fxshots.", dir=os.environ.get("TMPDIR"))
    try:
        wall = Image.open(a.wallpaper).convert("RGB")
        r = max(bw / wall.width, bh / wall.height)
        wall = wall.resize((round(wall.width * r), round(wall.height * r)), Image.LANCZOS)
        wall = wall.crop(((wall.width - bw) // 2, (wall.height - bh) // 2, (wall.width - bw) // 2 + bw,
                          (wall.height - bh) // 2 + bh))
        bg = os.path.join(tmp, "bg.png")
        wall.save(bg)
        cw, ch = (int(v) for v in a.crop.split("x"))
        if a.deck:
            r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "..", "lib", "mouse.py"), "colors", a.effect,
                                a.palette, a.deck], capture_output=True, text=True, check=True)
            a.set = r.stdout.splitlines() + a.set
        crops = []
        for m in a.moment or ["sweep:sweep:22", "curve:curve:96", "drizzle:still:132"]:
            name, path, frame = m.split(":")
            frame = int(frame)
            d = os.path.join(tmp, name)
            os.makedirs(d)
            cmd = [FXBOOK, a.effect, d, "--path", path, "--frames", str(frame + 1), "--from", str(frame),
                   "--every", "1000", "--bg", bg, "--scale", str(a.scale), "--cost"] + a.extra.split()
            for s in a.set:
                cmd += ["--set", s]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode:
                sys.exit("fxshots: %s\n%s" % (" ".join(cmd), res.stderr))
            print("%s: %s" % (name, res.stdout.strip()))
            img = Image.open(os.path.join(d, "f%04d.png" % frame)).convert("RGB")
            px = py = None
            with open(os.path.join(d, "pointer.txt")) as f:
                for line in f:
                    fr, x, y = line.split()
                    if int(fr) == frame:
                        px, py = float(x), float(y)
            if a.window:
                window(img, [float(v) * a.scale for v in a.window.split(",")], a.scale)
            if px is not None:
                arrow(img, px, py, 48 * a.scale)
            img.save(os.path.join(a.out, name + ".png"))
            cx = int(min(max(0, (px or bw / 2) - cw * 0.45), bw - cw))
            cy = int(min(max(0, (py or bh / 2) - ch * 0.25), bh - ch))
            crop = img.crop((cx, cy, cx + cw, cy + ch)).resize((cw * 2, ch * 2), Image.NEAREST)
            crop.save(os.path.join(a.out, name + "-2x.png"))
            crops.append((name, img.crop((cx, cy, cx + cw, cy + ch))))
            if a.keep:
                shutil.copytree(d, os.path.join(a.out, name + "-frames"), dirs_exist_ok=True)
        pad, label = 12, 34
        sheet = Image.new("RGB", (len(crops) * (cw + pad) + pad, ch + label + pad), (2, 10, 4))
        dr = ImageDraw.Draw(sheet)
        try:
            font = ImageFont.truetype("/usr/share/fonts/TTF/JetBrainsMono-Medium.ttf", 20)
        except OSError:
            font = ImageFont.load_default()
        for i, (name, c) in enumerate(crops):
            x = pad + i * (cw + pad)
            sheet.paste(c, (x, label))
            dr.text((x, 6), name, fill=(157, 255, 203), font=font)
        sheet.save(os.path.join(a.out, "sheet.png"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
