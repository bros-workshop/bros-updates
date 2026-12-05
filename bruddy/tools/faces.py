#!/usr/bin/env python3
"""Every eye shape in every material (round 4: the face is made of the effect).
Rows: each deck's head (plus Hellfire's hot-core alternative and Zalgo option B); columns: the face
language. Each cell: the head at 96 px scale (cropped to head and shoulders) and the whole figure
at 64 px, on that deck's wallpaper. usage: faces.py [OUT]"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *  # noqa
import common

S64 = 64 / 96
SHAPES = [("open", {}), ("happy", {"fx_excite": 1.0}), ("wide", {"fx_excite": 0.6}), ("open", {"fx_sleep": 0.35}),
          ("open", {"fx_sleep": 0.62}), ("closed", {"fx_sleep": 1.0}), ("squint", {}), ("flat", {}), ("dizzy", {})]
LABELS = ["open", "excited (happy)", "wide", "sleepy 1", "sleepy 2", "asleep", "squint", "flat", "dizzy"]
ROWS = [("hellfire", None, "Hellfire (hollows)"), ("hellfire", {"eyes_style": "core"}, "Hellfire alt (hot cores)"),
        ("hyperborea", None, "Hyperborea (Dry Ice)"), ("hackerman", None, "Hackerman (Hackerman)"),
        ("golden-era", None, "Golden Era (glass ring)"), ("vaporwave", None, "Vaporwave (ADHD sun)"),
        ("zalgo", None, "Zalgo A (prism glass)"), ("zalgo", {"style": "zalgo_blocks"}, "Zalgo B (macroblocks)"),
        ("business", None, "Business (drawn face)"), ("business", {"style": "mullet_glint"}, "Business alt (glints)")]


def text(sheet, s, x, y, size=12, color=(0.6, 0.65, 0.75, 1), bold=False, align="left"):
    sf, ctx = common.ctx_on(sheet)
    common.label(ctx, s, x, y, size, color=color, weight=cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL, align=align)
    return draw.surface_to_pil(sf)


def fig(deck, opts, eyes, extra, scale, w, h, t, crop_head=False):
    img = common.wallpaper(deck, w, h, (0.35, 0.4))
    s, ctx = common.ctx_on(img)
    p = rig.full_pose(rig.POSES["stand"])
    p.update({"turn": 0.35, "gaze_x": 0.15, "eyes": eyes, "_time": t})
    p.update(extra)
    if crop_head:
        B = rig.solve(p)
        oy = h * 0.5 + B.head[1] * scale
        draw.draw_bruddy(ctx, p, deck, w / 2, oy, scale=scale, head_opts=opts)
    else:
        draw.draw_bruddy(ctx, p, deck, w / 2, h - 6, scale=scale, head_opts=opts)
    return draw.surface_to_pil(s)


def main(out):
    rig.set_body()
    cw, ch, sw = 96, 104, 64
    colw = cw + sw + 8
    W = 210 + len(SHAPES) * colw
    rowh = ch + 8
    sheet = Image.new("RGBA", (W, 70 + rowh * len(ROWS)), (10, 9, 16, 255))
    sheet = text(sheet, "Round 6 face language: excited, sleepy in stages, asleep as a state of the effect  ·  head at 96 px scale | whole figure at 64 px",
                 16, 26, 15, (0.93, 0.94, 0.97, 1), True)
    for k, (e, ex) in enumerate(SHAPES):
        lab = LABELS[k]
        sheet = text(sheet, lab, 210 + k * colw + colw / 2, 56, 11, (0.85, 0.87, 0.93, 1), align="center")
    for r_, (deck, opts, lab) in enumerate(ROWS):
        y = 64 + r_ * rowh
        sheet = text(sheet, lab, 16, y + 56, 12, (0.93, 0.94, 0.97, 1), True)
        for k, (e, ex) in enumerate(SHAPES):
            x = 210 + k * colw
            t = 0.35 + 0.23 * k + 0.4 * r_
            sheet.alpha_composite(fig(deck, opts, e, ex, 1.0, cw, ch, t, crop_head=True), (x, y))
            sheet.alpha_composite(fig(deck, opts, e, ex, S64, sw, ch, t), (x + cw + 2, y))
    img = sheet.convert("RGB")
    img.save(out, quality=90, method=6) if out.endswith(".webp") else img.save(out)
    print(out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(SHOTS, "faces.webp"))
