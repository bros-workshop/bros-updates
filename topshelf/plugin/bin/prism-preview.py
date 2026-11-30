#!/usr/bin/env python3
"""Illustrate a draft Prism setting without sending a desktop notification."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

COMPONENT = Path(__file__).resolve().parents[2]
CONTROLS = {
    "prism_" + key: (label, default, limits)
    for key, label, _, default, *limits in json.loads(
        (COMPONENT / "tools/prism-controls.json").read_text()
    )
}
SIZE = (768, 432)
DEFAULT_COLORS = ("#ffb091", "#fff1bd", "#d8eefa", "#c9b8ff")
WHITE = "#fff6e6"


def font(size, bold=False):
    return ImageFont.truetype("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", size)


def shape(x, y, w, h, big, small):
    return [(x + big, y), (x + w - small, y), (x + w, y + small),
            (x + w, y + h - big), (x + w - big, y + h), (x + small, y + h),
            (x, y + h - small), (x, y + big)]


def card(base, x, second, key, value):
    def tuning(name, default):
        return value if key == "prism_" + name else default

    y, w, h = 125, 318, 168
    big = tuning("primary_cut", 16)
    small = min(tuning("secondary_cut", 6), big)
    points = shape(x, y, w, h, big, small)
    scale = tuning("speed", 25) / 25
    motion = tuning("motion", "full")
    progress = min(1, (0.57 if second else 0.22) * scale)
    if motion == "calm":
        progress = min(1, progress * 2)
    if motion == "still":
        progress = 1
    if key not in ("prism_motion", "prism_speed"):
        progress = 0.74 if second else 0.46
    outline = Image.new("RGBA", SIZE)
    d = ImageDraw.Draw(outline)
    d.polygon(shape(x - 2, y - 2, w + 4, h + 4, big, small),
              fill=(0, 0, 0, round(tuning("keyline", 42) * 2.55)))
    d.polygon(points, fill=(31, 37, 52, round(tuning("glass", 66) * 2.55)),
              outline="#767889")
    bed_alpha = round(tuning("text_bed", 25) * 2.55)
    d.rounded_rectangle((x + 43, y + 30, x + w - 18, y + h - 36), radius=13,
                        fill=(25, 26, 38, bed_alpha))
    base.alpha_composite(outline)
    refraction = Image.new("RGBA", SIZE)
    r = ImageDraw.Draw(refraction)
    colors = DEFAULT_COLORS
    if key == "prism_spectrum" and value:
        colors = tuple(color.strip() for color in value.split(","))
    bright = min(255, int(190 * tuning("seed", 100) / 100))
    r.line((points[7], points[0], (x + w * progress, y)), fill=(255, 245, 225, bright), width=2)
    if motion != "still":
        fan = tuning("fan", 100) if key != "prism_exit_glint" else value
        if key == "prism_restrike":
            fan = value
        for n, color in enumerate(colors):
            edge_x = min(x + w - 13, x + w * progress)
            if fan:
                r.line((edge_x, y, edge_x + 12 + n * 4, y - fan * (0.15 + 0.03 * n)), fill=color)
        ripple = tuning("ripple", 100)
        if ripple:
            for a in range(1, 4):
                r.arc((x + 40 + a * 12, y + 12, x + w * progress + 12 + a * 12, y + h - 8),
                      280, 355, fill=(129, 157, 227, min(255, int(ripple * 0.35))), width=1)
        for line in range(0, tuning("scan", 100), 20):
            r.line((x + 13, y + 12 + line, x + min(w - 13, w * progress), y + 12 + line),
                   fill=(210, 214, 255, 24))
    base.alpha_composite(refraction.filter(ImageFilter.GaussianBlur(5)))
    base.alpha_composite(refraction)
    d = ImageDraw.Draw(base)
    d.polygon(shape(x + 15, y + 22, 24, 24, 7, 4),
              fill=(115 + min(140, tuning("icon_flash", 100)), 214, 239))
    if tuning("fuse", True):
        d.line((x + 15, y + 5, x + w * (0.45 if second else 0.72), y + 5), fill="#f5ddb7")
    for row, text, size, bold, default in (
        ("meta", "Studio", 15, False, "fade"),
        ("title", "A little more light", 24, True, "loom"),
        ("body", "Your desktop is ready.", 17, False, "focus")
    ):
        style = tuning(row, default)
        if key == "prism_replacement" and row == "title":
            style, text = value, "Your draft is ready"
        if style == "auto":
            style = default
        top = y + {"meta": 22, "title": 52, "body": 90}[row]
        glyphs = font(size, bold)
        if style in ("off", "fade") or progress >= 1:
            opacity = 1 if style == "off" else 0.42 + progress * 0.58
            shade = round(244 * opacity)
            d.text((x + 52, top), text, fill=(shade, shade, min(255, shade + 11)), font=glyphs)
            continue
        advance = glyphs.getlength(text)
        lit = round(223 * min(1, tuning("text_energy", 100) / 130))
        ghost = round(min(0.85, tuning("text_ghost", 100) / 200) * 145)
        for n, letter in enumerate(text):
            dx = x + 52 + glyphs.getlength(text[:n])
            visible = dx < x + 52 + progress * advance
            hue = (255, 248, 230) if visible else (ghost, ghost, ghost + 18)
            if not visible and style in ("loom", "weave") and letter.strip():
                d.line((dx, top + 5, dx + 3, top + 2), fill=(lit, lit, 234))
            if not visible and style == "dust" and letter.strip():
                for point in range(5):
                    d.point((dx + (n * 3 + point * 7) % max(2, round(glyphs.getlength(letter))), top + 8 + (n * 11 + point * 13) % (size - 7)), fill=(lit, lit, 234))
            elif style in ("filament", "weave") and not visible:
                d.text((dx, top), letter, fill=(31, 37, 52), stroke_width=1, stroke_fill=hue, font=glyphs)
            else:
                d.text((dx, top), letter, fill=hue, font=glyphs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("key", choices=CONTROLS)
    parser.add_argument("value", type=json.loads)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    label, default, limits = CONTROLS[args.key]
    value = args.value
    if type(value) is not type(default):
        value = default
    if type(default) is int:
        value = max(limits[0], min(limits[1], value))
    if args.key == "prism_spectrum" and value:
        import re
        if not re.fullmatch(r"\s*#[0-9a-fA-F]{6}(\s*,\s*#[0-9a-fA-F]{6}){0,7}\s*", value):
            value = default
    base = Image.new("RGBA", SIZE)
    d = ImageDraw.Draw(base)
    for y in range(SIZE[1]):
        d.line((0, y, SIZE[0], y), fill=(15 + y // 20, 17 + y // 22, 31 + y // 17))
    for n in range(3):
        d.arc((-240, 70 + n * 9, 1020, 430 + n * 9), 198, 350,
              fill=("#3e486a", "#465579", "#45406c")[n], width=2)
    d.text((38, 30), label, font=font(31, True), fill=WHITE)
    d.text((39, 75), "Illustrated preview", font=font(16), fill="#b4bfd6")
    card(base, 39, False, args.key, value)
    card(base, 407, True, args.key, value)
    d = ImageDraw.Draw(base)
    d.text((39, 316), "Earlier", font=font(17), fill="#c5cce1")
    d.text((407, 316), "Later", font=font(17), fill="#c5cce1")
    base.convert("RGB").save(args.output, format="PNG")


if __name__ == "__main__":
    main()
