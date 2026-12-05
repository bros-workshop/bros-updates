#!/usr/bin/env python3
"""All seven heads side by side cycling calm -> excited -> calm -> sleepy (a seamless 6 s loop):
shots/heads-alive.webp / .mp4"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *  # noqa
import render_clip as rc

PER, FPS, SC = 6.0, 30, 1.5
rig.set_body()
cw, ch = int(80 * SC), int(120 * SC)
frames = []
for f in range(int(PER * FPS)):
    t = f / FPS
    u = t / PER
    ex = max(0.0, math.sin(u * 2 * math.pi)) ** 1.5
    sl = max(0.0, -math.sin(u * 2 * math.pi)) ** 1.5
    eyes = "happy" if ex > 0.5 else ("half" if sl > 0.4 else "open")
    img = Image.new("RGBA", (cw * 7, ch + 22), (10, 9, 16, 255))
    for i, deck in enumerate(DECK_ORDER):
        cell = wallpaper(deck, cw, ch, (0.3, 0.3))
        s, ctx = ctx_on(cell)
        p = rig.full_pose(rig.POSES["stand"])
        p.update({"turn": 0.4, "gaze_x": 0.2, "fx_excite": ex, "fx_sleep": sl * 0.75, "eyes": eyes,
                  "fx_glitch": 1.0 if (deck == "zalgo" and 0.47 < u < 0.5) else 0.0})
        draw.draw_bruddy(ctx, p, deck, cw / 2, ch - 8 * SC, scale=SC, t=t, period=PER)
        img.alpha_composite(draw.surface_to_pil(s), (i * cw, 0))
    s, ctx = ctx_on(img)
    for i, deck in enumerate(DECK_ORDER):
        label(ctx, heads.palette(deck)["_title"].replace("Business in the Front", "Business"), i * cw + cw / 2, ch + 15, 11,
              color=(0.6, 0.65, 0.75, 1), align="center")
    frames.append(draw.surface_to_pil(s).convert("RGB"))
out = os.path.join(SHOTS, "heads-alive")
rc.encode(frames, FPS, out + ".webp", out + ".mp4")
print(out)
