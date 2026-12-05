#!/usr/bin/env python3
"""Hellfire head motion study (round 5): the head alone, r = 64 px, 30 fps, on a world-fixed background:
rest, start, steady move, stop, reverse, stop, a head turn in place (facing flip + a head nod sweep), rest.
Writes shots/fire-motion.mp4, shots/fire-motion-sheet.webp (every frame), and prints the seam score:
for each frame, the largest row-to-row change in the head's area divided by the median row-to-row change
around it (a horizontal tear shows up as a spike). usage: firemotion.py [OUTDIR] [--deck D] [--style S]"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *  # noqa
import common
import numpy as np
import render_clip as rc

R = 64
SZ = 300
FPS = 30
DUR = 7.0
VMAX = 3.0   # head radii per second (about 190 px/s at this size; a brisk walk is ~1.5)


def vel_at(t):
    def ramp(a, b):
        u = min(1.0, max(0.0, (t - a) / (b - a)))
        return u * u * (3 - 2 * u)
    v = VMAX * (ramp(0.8, 1.2) - ramp(2.4, 2.7)) - VMAX * (ramp(3.4, 3.8) - ramp(4.8, 5.1))
    return v


def build_path():
    dt = 1 / 240
    ts = np.arange(0, DUR + 1e-9, dt)
    xs = np.cumsum([vel_at(t) * dt for t in ts])
    return ts, xs


TS, XS = build_path()


def x_at(t):
    return float(np.interp(t, TS, XS))


def pf_at(t):
    return -1.0 if t >= 5.75 else 1.0


def segment(t):
    for a, b, n in ((0, 0.8, "rest"), (0.8, 1.2, "start"), (1.2, 2.4, "steady move"), (2.4, 2.7, "stop"),
                    (2.7, 3.4, "rest"), (3.4, 3.8, "reverse"), (3.8, 4.8, "steady move back"), (4.8, 5.1, "stop"),
                    (5.1, 5.6, "rest"), (5.6, 6.4, "head turn in place"), (6.4, 9, "rest")):
        if a <= t < b:
            return n
    return ""


def pose_at(t):
    hist = [(tau, x_at(tau), 0.0, pf_at(tau)) for tau in np.arange(max(0.0, t - 1.4), t + 1e-9, 1 / 60)]
    rot = 0.0
    if 5.6 <= t < 6.4:
        rot = 18 * math.sin((t - 5.6) / 0.8 * math.tau)
    return {"eyes": "open", "gaze_x": 0.2, "_time": t, "_hhist": hist, "_hr": 1.0, "_pf": pf_at(t)}, rot


def frame(deck, t, style=None, wide=None):
    pose, rot = pose_at(t)
    x = x_at(t)
    W, H = SZ, SZ
    img = wide.crop((int(400 + x * R), 0, int(400 + x * R) + W, H)).convert("RGBA")
    s, ctx = common.ctx_on(img)
    # world ticks on the floor line so motion reads
    ctx.set_source_rgba(1, 1, 1, 0.25)
    for k in range(-20, 40):
        px = k * R * 0.5 - x * R + W / 2
        if -2 < px < W + 2:
            ctx.rectangle(px, H - 16, 1.5, 8)
    ctx.fill()
    pf = pose["_pf"]
    vx = vel_at(t) * R * pf
    opts = {"style": style} if style else {}
    heads.draw(ctx, deck, (W / 2, H * 0.62), R, rot, t, (vx, 0.0), pf, 0.35, pose, period=DUR, opts=opts)
    im = draw.surface_to_pil(s).convert("RGB")
    s, ctx = common.ctx_on(im.convert("RGBA"))
    common.label(ctx, "%.2fs  %s" % (t, segment(t)), 8, 16, 12, color=(0.93, 0.94, 0.97, 1))
    return draw.surface_to_pil(s).convert("RGB")


def seam_score(im, box):
    a = np.asarray(im.convert("L"), np.float32)[box[1]:box[3], box[0]:box[2]]
    d = np.abs(np.diff(a, axis=0)).mean(axis=1)          # row-to-row change
    if len(d) < 9:
        return 0.0, 0
    best, by = 0.0, 0
    for y in range(4, len(d) - 4):
        nb = np.concatenate([d[y - 4:y - 1], d[y + 2:y + 5]])
        ratio = d[y] / (np.median(nb) + 1.0)
        if ratio > best:
            best, by = ratio, y + box[1]
    return best, by


def main():
    args = sys.argv[1:]
    out = SHOTS
    deck, style = "hellfire", None
    if "--deck" in args:
        i = args.index("--deck"); deck = args[i + 1]; del args[i:i + 2]
    if "--style" in args:
        i = args.index("--style"); style = args[i + 1]; del args[i:i + 2]
    if args:
        out = args[0]
    tag = "" if (deck == "hellfire" and not style) else "-" + deck
    wide = common.wallpaper(deck, SZ + 800 + int(VMAX * 2 * R * 2), SZ, (0.5, 0.45))
    frames, scores = [], []
    for f in range(int(DUR * FPS)):
        t = f / FPS
        im = frame(deck, t, style, wide)
        frames.append(im)
        sc, y = seam_score(im, (SZ // 2 - 120, 24, SZ // 2 + 120, SZ - 20))
        scores.append((sc, y, t))
    rc.encode(frames, FPS, None, os.path.join(out, "fire-motion%s.mp4" % tag))
    small = [f.resize((SZ // 2, SZ // 2), Image.LANCZOS) for f in frames]
    rc.contact(small, 1, 14, "%s head motion: every frame at 30 fps (half size)" % deck,
               os.path.join(out, "fire-motion%s-sheet.webp" % tag), FPS)
    worst = sorted(scores, reverse=True)[:5]
    print("seam score: max %.2f, median %.2f; worst frames %s" % (
        max(s[0] for s in scores), float(np.median([s[0] for s in scores])),
        ", ".join("%.2f@%.2fs(y%d)" % (s[0], s[2], s[1]) for s in worst)))


if __name__ == "__main__":
    main()
