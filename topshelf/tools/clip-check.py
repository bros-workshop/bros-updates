#!/usr/bin/env python3
"""clip-check.py SHOT.png [SHOT.png ...] - fail when a Top Shelf panel draws past its content bounds.

The test bed's layout probe (lib/house.luau, ~/.topshelf-probe in the bed HOME) paints two magenta marks at the
left and right ends of the panel's content width, above and below the content. Anything a panel lays out wider than that overflows into
Noctalia's panel padding and gets clipped at the panel edge. This script
finds the marks and counts bright "ink" pixels (text, glyphs, edge lines) in the strips just outside them, over the
panel's height. Exit 1 if any shot has ink there.
"""
import sys
from PIL import Image, ImageChops

def marks(im):
    red, green, blue = im.split()
    bright = [255 if n > 230 else 0 for n in range(256)]
    dark = [255 if n < 40 else 0 for n in range(256)]
    mask = ImageChops.darker(ImageChops.darker(red.point(bright), blue.point(bright)), green.point(dark))
    bounds = mask.getbbox()
    if not bounds:
        return None
    _, y0, _, end = bounds
    x0, _, right, _ = mask.crop((0, y0, im.width, y0 + 3)).getbbox()
    return x0, right - 1, y0, end - 1

def check(path, strip=14, inkdelta=70):
    im = Image.open(path).convert("RGB")
    m = marks(im)
    if m is None:
        return f"{path}: no layout-probe marks (probe off, or the panel did not open)", False
    x0, x1, y0, y1 = m          # top and bottom marks bound the panel's content vertically
    if y1 - y0 < 20:
        return f"{path}: only one row of probe marks", False
    g = im.convert("L").load()
    w, h = im.size
    bad = []
    for side, xs in (("right", range(x1 + 3, min(w, x1 + 3 + strip))), ("left", range(max(0, x0 - 3 - strip), max(0, x0 - 3)))):
        for x in xs:
            col = [g[x, y] for y in range(y0 + 4, y1)]
            base = sorted(col)[len(col) // 2]
            for y, v in zip(range(y0 + 4, y1), col):
                if v > base + inkdelta:
                    bad.append((side, x, y))
    if bad:
        side, x, y = bad[0]
        return f"{path}: {len(bad)} ink px past the {side} content edge (first at x={x}, y={y})", False
    return f"{path}: ok (content {x1 - x0 + 1} px wide, no ink past either edge)", True

if __name__ == "__main__":
    ok = True
    for p in sys.argv[1:]:
        msg, good = check(p)
        print(("ok   " if good else "FAIL ") + msg)
        ok = ok and good
    sys.exit(0 if ok else 1)
