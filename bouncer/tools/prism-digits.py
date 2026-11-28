#!/usr/bin/env python3
"""Rebuild the Prism engraving texture from the bundled Chakra Petch font."""
# SPDX-License-Identifier: MIT
from math import hypot
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[1]
WIDTH, HEIGHT, SCALE = 32, 48, 3
RADIUS = 5


def glyph(digit, font):
    mask = Image.new("L", (WIDTH * SCALE, HEIGHT * SCALE))
    left, top, right, bottom = font.getbbox(digit)
    x = (mask.width - (right - left)) / 2 - left
    y = (mask.height - (bottom - top)) / 2 - top
    ImageDraw.Draw(mask).text((x, y), digit, 255, font=font)
    mask = mask.point(lambda x: 255 if x >= 128 else 0)
    pixels = mask.load()
    boundary = [
        (x, y)
        for y in range(1, mask.height - 1)
        for x in range(1, mask.width - 1)
        if pixels[x, y] and not all(
            pixels[i, j] for i, j in ((x-1, y), (x+1, y), (x, y-1), (x, y+1))
        )
    ]
    field = Image.new("L", (WIDTH, HEIGHT))
    for y in range(HEIGHT):
        for x in range(WIDTH):
            sx, sy = x * SCALE + 1, y * SCALE + 1
            dist = min(hypot(sx-i, sy-j) for i, j in boundary) / SCALE
            signed = dist if pixels[sx, sy] else -dist
            code = round(127.5 + 127.5 * max(-1, min(1, signed / RADIUS)))
            field.putpixel((x, HEIGHT-1-y), code)  # GL's origin is at the bottom
    return field


def main():
    atlas = Image.new("L", (WIDTH * 10, HEIGHT))
    font = ImageFont.truetype(
        str(ROOT / "fonts/chakra-petch/ChakraPetch-Medium.ttf"), 35 * SCALE
    )
    for digit in range(10):
        atlas.paste(glyph(str(digit), font), (digit * WIDTH, 0))
    atlas.save(ROOT / "shaders/prism_digits.png", optimize=True)


if __name__ == "__main__":
    main()
