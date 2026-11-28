#!/usr/bin/env python3
"""Render a numeric candidate using the same pointer geometry and paint as the themes."""
import argparse
import math
from pathlib import Path

from PIL import Image, ImageDraw

import render_looks as render


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("key", choices=["lean", "size"])
    parser.add_argument("value", type=float)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    deck = render.fitdeck.load()
    look, foreign = render.L.deck_look(deck)
    if foreign:
        parser.error("The installed cursor theme supplies its own artwork.")
    stance, lean, style = render.naming.deck_cursor_opts(deck)
    size = int(render.fitdeck.get(deck, "cursor.size", 48))
    if not math.isfinite(args.value):
        parser.error("Enter a finite candidate value.")
    if args.key == "lean" and 0 <= args.value <= 50:
        lean = args.value
    elif args.key == "size" and args.value.is_integer() and 16 <= args.value <= 128:
        size = int(args.value)
    else:
        parser.error("Lean must be 0–50° and size must be 16–128 pixels.")

    shape = render.S.make_set(style if look == "rainbow" else "sharp", lean, stance == "goofy")[0]
    cursor = render.frame(shape, size, render.paint_for(look, deck))
    tip_x, tip_y = render.B.hotspot_px(shape, size)
    canvas = Image.new("RGB", (384, 216), "#151a23")
    draw = ImageDraw.Draw(canvas)
    x, y = 192, 42
    draw.line((x, y - 12, x, 177), fill="#46546d")
    draw.line((x - 85, y, x + 85, y), fill="#46546d")
    for offset in range(0, 129, 16):
        draw.line((x - 4, y + offset, x + 4, y + offset), fill="#68809a")
    draw.text((18, 184), f"{lean:g}°   /   {size} px", fill="#edf2ff")
    canvas.paste(cursor, (x - tip_x, y - tip_y), cursor)
    canvas.save(args.output, format="PNG", compress_level=1)


if __name__ == "__main__":
    main()
