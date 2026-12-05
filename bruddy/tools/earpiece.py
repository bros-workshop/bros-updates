#!/usr/bin/env python3
"""Business in the Front's earpiece (round 6): views (front, three-quarter both ways, both profiles) at 96 and
64 px, a continuous head turn (shots/earpiece-turn.mp4, every frame on a sheet), and frames of the
'adjusts the earpiece before speaking' clip. usage: earpiece.py [OUTDIR]"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *  # noqa
import common
import render_clip as rc

DECK = "business"


def fig(yaw, scale, w, h, extra=None, t=0.5):
    img = common.wallpaper(DECK, w, h, (0.4, 0.45))
    s, ctx = common.ctx_on(img)
    p = rig.full_pose(rig.POSES["stand"])
    facing = 1 if yaw >= 0 else -1
    p.update({"turn": min(1.0, abs(yaw) / 90.0), "gaze_x": 0.25 if abs(yaw) > 5 else 0.0, "_time": t})
    if extra:
        p.update(extra)
    draw.draw_bruddy(ctx, p, DECK, w / 2, h - 8, scale=scale, facing=facing)
    return draw.surface_to_pil(s)


def main(out):
    rig.set_body()
    views = [(0, "front"), (45, "three-quarter, facing right"), (-45, "three-quarter, facing left"),
             (90, "profile, facing right"), (-90, "profile, facing left")]
    W = 16 + len(views) * 270
    sheet = Image.new("RGBA", (W, 520), (10, 9, 16, 255))
    s, ctx = common.ctx_on(sheet)
    common.label(ctx, "Business in the Front: a sleek over-one-ear earpiece on his right ear (no headband); the boom stops well short of the mouth",
                 16, 26, 15, weight=cairo.FONT_WEIGHT_BOLD)
    sheet = draw.surface_to_pil(s)
    for k, (yaw, lab) in enumerate(views):
        x = 16 + k * 270
        sheet.alpha_composite(fig(yaw, 1.4, 160, 220), (x, 46))
        sheet.alpha_composite(fig(yaw, 64 / 96, 96, 130), (x + 164, 136))
        s, ctx = common.ctx_on(sheet)
        common.label(ctx, lab + "  (1.4x | 64 px)", x + 2, 284, 11, color=(0.75, 0.78, 0.86, 1))
        sheet = draw.surface_to_pil(s)
    # nod and tilt
    for k, (hd, lab) in enumerate(((-16, "head down"), (16, "head back"), (0, "flat look"))):
        x = 16 + k * 180
        im = fig(45, 1.2, 170, 210, {"head": hd, "neck": hd * 0.4, "eyes": "flat" if k == 2 else "open"})
        sheet.alpha_composite(im, (x, 296))
        s, ctx = common.ctx_on(sheet)
        common.label(ctx, lab, x + 2, 514, 11, color=(0.75, 0.78, 0.86, 1))
        sheet = draw.surface_to_pil(s)
    clip = rig.Clip.load("earpiece_talk")
    for k, t in enumerate((0.3, 0.75, 1.0, 1.25, 1.6, 2.4)):
        p = clip.sample(t)
        p["_time"] = t
        img = common.wallpaper(DECK, 150, 210, (0.4, 0.45))
        s2, c2 = common.ctx_on(img)
        draw.draw_bruddy(c2, p, DECK, 60, 200, scale=1.2, clip=clip, clip_t=t, bounds=(0, 150))
        sheet.alpha_composite(draw.surface_to_pil(s2), (560 + k * 152, 296))
        s, ctx = common.ctx_on(sheet)
        common.label(ctx, "talk %.2fs" % t, 562 + k * 152, 514, 11, color=(0.75, 0.78, 0.86, 1))
        sheet = draw.surface_to_pil(s)
    sheet.convert("RGB").save(os.path.join(out, "earpiece.webp"), quality=90, method=6)
    # the turn: yaw sweeps +90 -> -90 -> +90 over 4 s
    frames = []
    for f in range(120):
        t = f / 30
        yaw = 90 * math.cos(t / 4 * math.tau)
        im = fig(yaw, 2.2, 260, 300, t=t).convert("RGB")
        s, ctx = common.ctx_on(im.convert("RGBA"))
        common.label(ctx, "yaw %+.0f deg" % yaw, 8, 16, 12, color=(0.93, 0.94, 0.97, 1))
        frames.append(draw.surface_to_pil(s).convert("RGB"))
    rc.encode(frames, 30, None, os.path.join(out, "earpiece-turn.mp4"))
    rc.contact([f.resize((130, 150), Image.LANCZOS) for f in frames], 1, 15,
               "earpiece: the head turn, every frame at 30 fps", os.path.join(out, "earpiece-turn-sheet.webp"), 30)
    print("done")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else SHOTS)
