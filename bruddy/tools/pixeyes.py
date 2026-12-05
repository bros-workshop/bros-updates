#!/usr/bin/env python3
"""Pixel eyes before/after: Hackerman (lit glyph cells) and Zalgo (split pixel blocks) at eye scale 1.0
(round 4), 1.5 and 2.0, every face shape, as a head close-up at 96 px scale and the whole figure at 64 px,
on each deck's wallpaper. usage: pixeyes.py [OUT]"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *  # noqa
import common
import faces

SHAPES = [("open", {}), ("half", {}), ("closed", {}), ("happy", {}), ("wide", {}), ("squint", {}),
          ("flat", {}), ("dizzy", {})]


def main(out):
    rig.set_body()
    rows = []
    for deck, name in (("hackerman", "Hackerman"), ("zalgo", "Zalgo")):
        for es in (1.0, 1.5, 2.0):
            rows.append((deck, {"eye_scale": es}, "%s, eyes x%.1f%s" % (name, es, "  (round 4)" if es == 1.0 else "")))
    cw, ch, sw = 96, 104, 64
    colw = cw + sw + 8
    W = 230 + len(SHAPES) * colw
    rowh = ch + 8
    sheet = Image.new("RGBA", (W, 70 + rowh * len(rows)), (10, 9, 16, 255))
    sheet = faces.text(sheet, "Pixel eyes before / after: eye scale 1.0 (round 4), 1.5, 2.0  ·  head at 96 px scale | whole figure at 64 px",
                       16, 26, 15, (0.93, 0.94, 0.97, 1), True)
    for k, (e, ex) in enumerate(SHAPES):
        sheet = faces.text(sheet, e, 230 + k * colw + colw / 2, 56, 11, (0.85, 0.87, 0.93, 1), align="center")
    for r_, (deck, opts, lab) in enumerate(rows):
        y = 64 + r_ * rowh
        sheet = faces.text(sheet, lab, 16, y + 56, 12, (0.93, 0.94, 0.97, 1), True)
        for k, (e, ex) in enumerate(SHAPES):
            x = 230 + k * colw
            t = 0.35 + 0.23 * k
            sheet.alpha_composite(faces.fig(deck, opts, e, ex, 1.0, cw, ch, t, crop_head=True), (x, y))
            sheet.alpha_composite(faces.fig(deck, opts, e, ex, 64 / 96, sw, ch, t), (x + cw + 2, y))
    img = sheet.convert("RGB")
    img.save(out, quality=90, method=6) if out.endswith(".webp") else img.save(out)
    print(out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(SHOTS, "pixel-eyes.webp"))
