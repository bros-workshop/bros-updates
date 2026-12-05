#!/usr/bin/env python3
"""Why the hoodie leaves the drip demo (round 6): at chubby 0.2 the garment is a few px of torso under a big
effect head. Same pose with / without the hoodie at chubby 0.2 and 0.6, 96 and 64 px, Zalgo and Golden Era."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *  # noqa
import common

TRIM = [(0.0, 0.91, 1.0, 1), (1.0, 0.17, 0.84, 1)]


def cell(deck, ch_, of, scale, w, h):
    rig.set_body(ch_)
    img = common.wallpaper(deck, w, h, (0.4, 0.5))
    s, ctx = common.ctx_on(img)
    p = rig.full_pose(rig.POSES["stand"])
    p.update({"turn": 0.45, "gaze_x": 0.2, "_time": 0.6})
    draw.draw_bruddy(ctx, p, deck, w / 2, h - 8, scale=scale, outfit=of)
    return draw.surface_to_pil(s)


def main(out):
    cols = [("zalgo", 0.2, None, "Zalgo, chubby 0.2, no hoodie"), ("zalgo", 0.2, {"kind": "hoodie", "hood": "down", "trim": TRIM}, "Zalgo, chubby 0.2, hoodie"),
            ("golden-era", 0.2, {"kind": "hoodie", "hood": "down", "trim": TRIM}, "Golden Era, 0.2, hoodie"),
            ("zalgo", 0.6, {"kind": "hoodie", "hood": "down", "trim": TRIM}, "Zalgo, chubby 0.6, hoodie")]
    W = 16 + len(cols) * 250
    sheet = Image.new("RGBA", (W, 260), (10, 9, 16, 255))
    s, ctx = common.ctx_on(sheet)
    common.label(ctx, "The hoodie at chubby 0.2: the torso it dresses is ~8 px wide at 96 px, and the effect head covers the hood. Dropped from the demo.",
                 16, 24, 14, weight=cairo.FONT_WEIGHT_BOLD)
    sheet = draw.surface_to_pil(s)
    for k, (deck, ch_, of, lab) in enumerate(cols):
        x = 16 + k * 250
        sheet.alpha_composite(cell(deck, ch_, of, 1.0, 140, 200), (x, 40))
        sheet.alpha_composite(cell(deck, ch_, of, 64 / 96, 96, 140), (x + 144, 100))
        s, ctx = common.ctx_on(sheet)
        common.label(ctx, lab, x + 2, 254, 11, color=(0.75, 0.78, 0.86, 1))
        sheet = draw.surface_to_pil(s)
    rig.set_body()
    sheet.convert("RGB").save(out, quality=90, method=6)
    print(out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(SHOTS, "hoodie-decision.webp"))
