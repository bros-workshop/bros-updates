#!/usr/bin/env python3
"""Capture the same seeded Fluid simulation for each Studio slider detent and the on/off comparison."""
import argparse
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageOps

FLUID = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FLUID.parent / "fit/cursors"))
import render_looks as cursor


def atlas(binary, key, values, columns, work, output, env):
    width, height = 384, 216
    sheet = Image.new("RGB", (width * columns, height * math.ceil(len(values) / columns)), "#121212")
    for i, value in enumerate(values):
        path = work / "candidate.png"
        subprocess.run([binary, "preview", key, str(value), "--output", path], env=env, check=True)
        with Image.open(path) as frame:
            sheet.paste(frame, (i % columns * width, i // columns * height))
    sheet.save(output / f"{key}-steps.webp", quality=95, method=4)


def comparison(binary, work, output, env):
    width, height, frame = 480, 270, 68
    subprocess.run([binary, work, "--size", f"{width}x{height}", "--frames", str(frame + 1),
                    "--from", str(frame), "--seed", "99"], env=env, check=True, stdout=subprocess.DEVNULL)
    # Capture on a quiet desktop so the pointer and trail read clearly at tile scale.
    shade = Image.linear_gradient("L").resize((width, height))
    bg = ImageOps.colorize(shade, "#243a51", "#111924")
    desktop = ImageDraw.Draw(bg)
    desktop.rounded_rectangle((187, 237, 293, 261), 10, fill="#273341")
    for i, color in enumerate(("#63bac5", "#a98ccc", "#73a9d4", "#b0bb84")):
        x = 200 + i * 23
        desktop.rounded_rectangle((x, 242, x+13, 255), 3, fill=color)
    raw = Image.frombytes("RGBa", (width, height), (work / f"f{frame:04d}.rgba").read_bytes()).convert("RGBA")
    on = Image.alpha_composite(bg.convert("RGBA"), raw).convert("RGB")
    off = bg.copy()
    # Match the lookbook's swoosh path and Fit's real Xcursor hotspot at this frame.
    u = frame / 95
    e = 1 - (-2 * u + 2) ** 2 / 2
    t = e * 1.25 * math.pi
    x = round(width * (.14 + .62 * e + .1 * math.sin(t * 1.6)))
    y = round(height * (.66 - .30 * e + .17 * math.sin(t * 2)))
    shape = cursor.S.make_set("sharp")[0]
    art = cursor.frame(shape, 40, cursor.paint_for("rainbow", cursor.fitdeck.load()), .08, motion=True)
    tip = cursor.B.hotspot_px(shape, 40)
    for panel in (on, off):
        panel.paste(art, (x - tip[0], y - tip[1]), art)
    for selected in ("on", "off"):
        shot = Image.new("RGB", (960, 540), "#101620")
        draw = ImageDraw.Draw(shot)
        for index, (mode, panel) in enumerate((("on", on), ("off", off))):
            left = 16 + 472 * index
            box = (left, 66, left + 455, 458)
            draw.rounded_rectangle(box, 12, fill="#1e2939", outline="#71e0d9" if mode == selected else "#3a475a", width=3)
            cut = ImageOps.fit(panel, (432, 292), method=Image.Resampling.LANCZOS)
            shot.paste(cut, (left + 12, 87))
            draw.text((left + 25, 398), "Plasma " + mode, font=cursor.B._font(30), fill="#eef4ff")
        shot.save(output / f"enabled-{selected}.jpg", quality=94)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="Fluid's built tools/lookbook")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        config = work / "config/cursor-fluid"
        config.mkdir(parents=True)
        shutil.copy(FLUID / "config.default", config / "config")
        env = {**os.environ, "HOME": str(work), "XDG_CONFIG_HOME": str(config.parent), "HYPRBRO_NO_LIVE": "1"}
        binary = args.binary.resolve()
        atlas(binary, "swirl", range(0, 121, 5), 5, work, args.output, env)
        atlas(binary, "brightness", range(30, 301, 10), 7, work, args.output, env)
        comparison(binary, work, args.output, env)


if __name__ == "__main__":
    main()
