#!/usr/bin/env python3
"""Drip demo (round 5): three pieces, each on two decks' heads at chubby 0.2, standing / sitting / mid-walk,
96 and 64 px, plus a dark and a light wallpaper check. Pieces: hoodie (hood down), scarf, headset.
usage: drip.py [OUT]"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *  # noqa
import common
import outfits

TRIM = [(0.0, 0.91, 1.0, 1), (1.0, 0.17, 0.84, 1)]
ROWS = [("scarf", "hyperborea", "scarf (cloth): Hyperborea"), ("scarf", "hackerman", "scarf (cloth): Hackerman"),
        ("headset", "business", "earpiece: Business (its own)"), ("headset", "golden-era", "earpiece: Golden Era")]


def cell(deck, kind, pose, ledge, scale, w, h, where=(0.4, 0.5), light=False):
    img = common.wallpaper(deck, w, h, where)
    if light:
        img = Image.new("RGBA", (w, h), (236, 238, 242, 255))
    s, ctx = common.ctx_on(img)
    base = h - (22 if ledge else 8)
    if ledge:
        common.window_edge(ctx, deck, 6, base, w - 12, 80, light=light, scale=0.75)
    of = None if (kind == "headset" and deck == "business") else {"kind": kind, "hood": "down", "trim": TRIM}
    draw.draw_bruddy(ctx, pose, deck, w / 2 - (6 * scale if ledge else 0), base, scale=scale, outfit=of)
    return draw.surface_to_pil(s)


def main(out):
    rig.set_body()
    cw, ch, cw2, ch2 = 120, 160, 82, 110
    colw = cw + cw2 + 6
    W = 230 + 4 * colw
    rowh = ch + 10
    sheet = Image.new("RGBA", (W, 80 + rowh * len(ROWS)), (10, 9, 16, 255))
    s, ctx = common.ctx_on(sheet)
    common.label(ctx, "Drip demo (round 6): scarf and earpiece at chubby 0.2 (the hoodie is dropped: see hoodie-decision.webp)  ·  96 | 64 px  ·  last column: the same pose on a light window",
                 16, 26, 15, weight=cairo.FONT_WEIGHT_BOLD)
    for k, lab in enumerate(("standing", "sitting", "mid-walk", "on a light window")):
        common.label(ctx, lab, 230 + k * colw + 4, 58, 12, color=(0.85, 0.87, 0.93, 1))
    sheet = draw.surface_to_pil(s)
    P = outfits.poses()
    for r_, (kind, deck, lab) in enumerate(ROWS):
        y = 66 + r_ * rowh
        s, ctx = common.ctx_on(sheet)
        common.label(ctx, lab, 16, y + 80, 13, weight=cairo.FONT_WEIGHT_BOLD)
        sheet = draw.surface_to_pil(s)
        for k in range(4):
            lab2, pose, ledge = P[min(k, 2)] if k < 3 else P[1]
            pose = dict(pose)
            if k == 2:
                pose["_vel"] = (-110.0, 0.0)
            x = 230 + k * colw
            light = k == 3
            sheet.alpha_composite(cell(deck, kind, pose, ledge, 1.0, cw, ch, light=light), (x, y))
            sheet.alpha_composite(cell(deck, kind, pose, ledge, 64 / 96, cw2, ch2, light=light), (x + cw + 2, y + ch - ch2))
    img = sheet.convert("RGB")
    img.save(out, quality=90, method=6) if out.endswith(".webp") else img.save(out)
    print(out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(SHOTS, "drip.webp"))
