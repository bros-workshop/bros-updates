#!/usr/bin/env python3
"""Bake Hackerman's glyph atlas (fluid/effects/hackerman.c) at build time; no font or atlas is bundled.

    bake-glyphs.py OUT.bin

The glyphs are Rain Check's (rain/atlas.py): half-width katakana U+FF66-U+FF9D plus "0123456789Z:・.=*+-<>|" from
Noto Sans CJK Medium, so the cursor's code and the Hackerman deck's wallpaper rain are the same world. Also hex (0-9A-F),
binary (01) and A-Z for the "bro words" set, from JetBrains Mono (DejaVu Sans Mono if it is missing).
Every set is rasterized at each pixel size in SIZES (the cell's height on screen in physical pixels): the effect
picks the size nearest to glyph size x monitor scale and samples it 1:1, so glyphs stay crisp at fractional
scales. Two channels per pixel: R = ink (antialiased at that exact size), G = glow (the ink blurred by ~S/7).

Format (little-endian): b"HKGL", u32 version 1, u32 width, u32 height, u32 entries; then per entry
u8 set, u8 0, u16 size, u16 cw, u16 ch, u16 pad, u16 count, u16 per_line, u16 x, u32 y; then width*height RG8.
A glyph cell is (cw + 2 pad) x (ch + 2 pad); glyph i of an entry sits at (x + (i % per_line) * cellw, y + (i / per_line) * cellh).
The row pitch on screen is ch and the column pitch cw; the pad holds the glow that spills into the neighbors.
"""
import os
import struct
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

SIZES = [12, 14, 16, 18, 21, 24, 28, 32, 37, 43, 50]
MAX_W = 4096
CJK = ["/usr/share/fonts/noto-cjk/NotoSansCJK-Medium.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Medium.ttc",
       "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc"]
MONO = ["/usr/share/fonts/TTF/JetBrainsMono-Medium.ttf", "/usr/share/fonts/TTF/JetBrainsMono-Regular.ttf",
        "/usr/share/fonts/TTF/DejaVuSansMono.ttf", "/usr/share/fonts/dejavu/DejaVuSansMono.ttf"]
SETS = [  # set id order = the `glyphs` choice order in hackerman.c: katakana | hex | binary | bro
    ("katakana", "".join(map(chr, range(0xFF66, 0xFF9E))) + "0123456789Z:・.=*+-<>|", CJK, 0.72),
    ("hex", "0123456789ABCDEF", MONO, 0.64),
    ("binary", "01", MONO, 0.64),
    ("bro", "ABCDEFGHIJKLMNOPQRSTUVWXYZ", MONO, 0.64),
]


def first(paths):
    for p in paths:
        if os.path.exists(p):
            return p
    sys.exit("bake-glyphs: none of these fonts exist: %s" % ", ".join(paths))


def bake(chars, font_path, aspect, size):
    ch = size
    cw = max(5, round(size * aspect))
    pad = max(2, round(size * 0.2))
    cellw, cellh = cw + 2 * pad, ch + 2 * pad
    # largest font size whose glyphs fit 92% of the cell height
    fs = size
    font = ImageFont.truetype(font_path, fs)
    while fs > 4:
        font = ImageFont.truetype(font_path, fs)
        body = [c for c in chars if c.isalnum()] or chars   # punctuation may be smaller/narrower
        hmax = max(font.getbbox(c)[3] - font.getbbox(c)[1] for c in body)
        wmax = max(font.getbbox(c)[2] - font.getbbox(c)[0] for c in body)
        if hmax <= ch * 0.80 and wmax <= cw * 1.0:
            break
        fs -= 1
    cells = []
    for c in chars:
        img = Image.new("L", (cellw, cellh))
        x0, y0, x1, y1 = font.getbbox(c)
        # whole-pixel origin: crisp, centered in the inner cw x ch box
        ox = pad + (cw - (x1 - x0)) // 2 - x0
        oy = pad + (ch - (y1 - y0)) // 2 - y0
        ImageDraw.Draw(img).text((ox, oy), c, 255, font)
        glow = img.filter(ImageFilter.GaussianBlur(max(1.0, size / 7.0)))
        g = glow.tobytes()
        m = max(g) or 1
        glow = bytes(min(255, v * 255 // m) for v in g)
        cells.append((img.tobytes(), glow))
    return cw, ch, pad, cells


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: bake-glyphs.py OUT.bin")
    blocks = []
    for set_id, (_, chars, fonts, aspect) in enumerate(SETS):
        font = first(fonts)
        for size in SIZES:
            cw, ch, pad, cells = bake(chars, font, aspect, size)
            cellw, cellh = cw + 2 * pad, ch + 2 * pad
            per_line = max(1, min(len(cells), MAX_W // cellw))
            lines = (len(cells) + per_line - 1) // per_line
            blocks.append({"set": set_id, "size": size, "cw": cw, "ch": ch, "pad": pad, "cells": cells,
                           "cellw": cellw, "cellh": cellh, "per_line": per_line,
                           "w": per_line * cellw, "h": lines * cellh})
    # shelf packing, tallest first
    x = y = shelf_h = 0
    for b in sorted(blocks, key=lambda b: -b["h"]):
        if x + b["w"] > MAX_W:
            x, y, shelf_h = 0, y + shelf_h, 0
        b["x"], b["y"] = x, y
        x += b["w"]
        shelf_h = max(shelf_h, b["h"])
    width = max(b["x"] + b["w"] for b in blocks)
    height = y + shelf_h
    buf = bytearray(width * height * 2)
    for b in blocks:
        for i, (ink, glow) in enumerate(b["cells"]):
            cx = b["x"] + (i % b["per_line"]) * b["cellw"]
            cy = b["y"] + (i // b["per_line"]) * b["cellh"]
            for r in range(b["cellh"]):
                row = 2 * ((cy + r) * width + cx)
                inter = bytearray(2 * b["cellw"])
                inter[0::2] = ink[r * b["cellw"]:(r + 1) * b["cellw"]]
                inter[1::2] = glow[r * b["cellw"]:(r + 1) * b["cellw"]]
                buf[row:row + 2 * b["cellw"]] = inter
    entries = [(b["set"], b["size"], b["cw"], b["ch"], b["pad"], len(b["cells"]), b["per_line"], b["x"], b["y"]) for b in blocks]
    with open(sys.argv[1] + ".tmp", "wb") as f:
        f.write(b"HKGL" + struct.pack("<III", 1, width, height) + struct.pack("<I", len(entries)))
        for e in entries:
            f.write(struct.pack("<BBHHHHHHHI", e[0], 0, e[1], e[2], e[3], e[4], e[5], e[6], e[7], e[8]))
        f.write(bytes(buf))
    os.replace(sys.argv[1] + ".tmp", sys.argv[1])
    print("bake-glyphs: %d entries, %dx%d (%.1f MB)" % (len(entries), width, height, width * height * 2 / 1e6))


if __name__ == "__main__":
    main()
