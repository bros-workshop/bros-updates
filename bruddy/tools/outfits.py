#!/usr/bin/env python3
"""Outfit feasibility: the hoodie (hood up / hood down) at chubby 0, 0.2, 0.6, 1.0, standing, sitting on an
edge and mid-walk, at 96 and 64 px, on the Zalgo deck with its glitch head. usage: outfits.py [OUT]"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *  # noqa
import common

DECK = "zalgo"
S64 = 64 / 96
TRIM = [(0.0, 0.91, 1.0, 1), (1.0, 0.17, 0.84, 1)]


def poses():
    st = rig.full_pose(rig.POSES["stand"])
    si = rig.full_pose(rig.POSES["sit_edge"])
    si.update({"knee_n": -70, "knee_f": -96, "gaze_y": 0.2})
    wk = rig.Clip.load("walk").sample(0.0)
    for p in (st, si, wk):
        p["_time"] = 0.6
    return [("standing", st, False), ("sitting", si, True), ("mid-walk", wk, False)]


def cell(pose, ledge, scale, w, h, hood):
    img = common.wallpaper(DECK, w, h, (0.4, 0.5))
    s, ctx = common.ctx_on(img)
    base = h - (22 if ledge else 8)
    if ledge:
        common.window_edge(ctx, DECK, 6, base, w - 12, 80, light=False, scale=0.75)
    draw.draw_bruddy(ctx, pose, DECK, w / 2 - (6 * scale if ledge else 0), base, scale=scale,
                     outfit={"kind": "hoodie", "hood": hood, "trim": TRIM})
    return draw.surface_to_pil(s)


def main(out):
    ts = [0.0, 0.2, 0.6, 1.0]
    cw, ch, cw2, ch2 = 116, 150, 80, 104
    colw = cw + cw2 + 6
    W = 160 + 6 * colw
    rowh = ch + 10
    sheet = Image.new("RGBA", (W, 80 + rowh * len(ts)), (10, 9, 16, 255))
    s, ctx = common.ctx_on(sheet)
    common.label(ctx, "Outfit feasibility: the hoodie as garment pieces on the bones (fit computed from the body; no per-chubby art)  ·  96 | 64 px",
                 16, 26, 15, weight=cairo.FONT_WEIGHT_BOLD)
    labs = [(p, h) for h in ("up", "down") for p in ("standing", "sitting", "mid-walk")]
    for k, (pl, hd) in enumerate(labs):
        common.label(ctx, "%s, hood %s" % (pl, hd), 160 + k * colw + 4, 58, 12, color=(0.85, 0.87, 0.93, 1))
    sheet = draw.surface_to_pil(s)
    for r_, t in enumerate(ts):
        rig.set_body(t)
        y = 66 + r_ * rowh
        s, ctx = common.ctx_on(sheet)
        common.label(ctx, "chubby %.1f" % t, 16, y + 76, 15, weight=cairo.FONT_WEIGHT_BOLD)
        sheet = draw.surface_to_pil(s)
        P = poses()
        for k, (pl, hd) in enumerate(labs):
            lab, pose, ledge = [p for p in P if p[0] == pl][0]
            x = 160 + k * colw
            sheet.alpha_composite(cell(pose, ledge, 1.0, cw, ch, hd), (x, y))
            sheet.alpha_composite(cell(pose, ledge, S64, cw2, ch2, hd), (x + cw + 2, y + ch - ch2))
    rig.set_body()
    img = sheet.convert("RGB")
    img.save(out, quality=90, method=6) if out.endswith(".webp") else img.save(out)
    print(out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(SHOTS, "outfits.webp"))
