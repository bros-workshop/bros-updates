#!/usr/bin/env python3
"""The `chubby` range: standing, sitting on an edge, hands behind his back, at chubby 0 / 0.1 / 0.3 / 0.6 / 1.0,
each at 96 px, 64 px and 64 px 2x, on the busy Hellfire wallpaper. The poses are the named poses (authored once,
on the author body) adapted by rig.adapt(), so this sheet is also the proof that one pose drives every body.
usage: bodies.py [OUT] [chubby ...]"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *  # noqa
import common

DECK = "hellfire"
S64 = 64 / 96


def poses():
    st = rig.full_pose(rig.POSES["stand"])
    si = rig.full_pose(rig.POSES["sit_edge"])
    si.update({"knee_n": -70, "knee_f": -96, "eyes": "half", "gaze_y": 0.3})
    hb = rig.full_pose(rig.POSES["hands_behind"])
    for p in (st, si, hb):
        p["_time"] = 0.7
    return [("standing", st, False), ("on an edge", si, True), ("hands behind back", hb, False)]


def cell(pose, ledge, scale, w, h, where):
    img = common.wallpaper(DECK, w, h, where)
    s, ctx = common.ctx_on(img)
    base = h - (24 if ledge else 8) * (scale if scale > 0.8 else 1) - 2
    if ledge:
        common.window_edge(ctx, DECK, 6, base, w - 12, 80, light=False, scale=0.75)
    draw.draw_bruddy(ctx, pose, DECK, w / 2 + (-6 * scale if ledge else 0), base, scale=scale)
    return draw.surface_to_pil(s)


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(SHOTS, "bodies.webp")
    ts = [float(x) for x in sys.argv[2:]] or [0.0, 0.2, 0.4, 0.6, 1.0]
    cw, ch, cw2, ch2 = 120, 156, 86, 110
    rowh = ch + 22
    colw = cw + cw2 + 8 + cw2 * 2 + 10
    W = 200 + 3 * colw
    sheet = Image.new("RGBA", (W, 60 + rowh * len(ts) + 10), (10, 9, 16, 255))
    s, ctx = common.ctx_on(sheet)
    common.label(ctx, "chubby: 0 (stick) .. 1 (the boards' figure), default 0.2  ·  96 px | 64 px | 64 px 2x  ·  one set of poses, adapted per body",
                 20, 28, 15, weight=cairo.FONT_WEIGHT_BOLD)
    sheet = draw.surface_to_pil(s)
    for r_, t in enumerate(ts):
        rig.set_body(t)
        y = 52 + r_ * rowh
        s, ctx = common.ctx_on(sheet)
        common.label(ctx, "chubby %.1f%s" % (t, "  (default)" if abs(t - 0.2) < 1e-6 else ""), 20, y + 70, 15,
                     weight=cairo.FONT_WEIGHT_BOLD)
        sheet = draw.surface_to_pil(s)
        x = 200
        for k, (lab, pose, ledge) in enumerate(poses()):
            where = (0.3 + 0.2 * k, 0.45)
            sheet.alpha_composite(cell(pose, ledge, 1.0, cw, ch, where), (x, y))
            c64 = cell(pose, ledge, S64, cw2, ch2, where)
            sheet.alpha_composite(c64, (x + cw + 4, y + ch - ch2))
            big = c64.resize((cw2 * 2, ch2 * 2), Image.NEAREST).crop((0, ch2 * 2 - ch, cw2 * 2, ch2 * 2))
            sheet.alpha_composite(big, (x + cw + cw2 + 8, y))
            if r_ == 0:
                s, ctx = common.ctx_on(sheet)
                common.label(ctx, lab, x + 4, y - 6, 12, color=(0.75, 0.78, 0.86, 1))
                sheet = draw.surface_to_pil(s)
            x += colw
    rig.set_body()
    img = sheet.convert("RGB")
    img.save(out, quality=90, method=6) if out.endswith(".webp") else img.save(out)
    print(out)


if __name__ == "__main__":
    main()
