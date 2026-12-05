#!/usr/bin/env python3
"""Draw cost, pycairo on the CPU, one Bruddy at 1x (96 px) into a 200x200 ARGB32 surface.
Reports median microseconds per frame for: the full live draw; body + live face with
the head effect blitted from a HeadCache (the shipping plan); and the cache build.
Python overhead dominates; a C port of the same calls will be several times cheaper."""
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *  # noqa

rig.set_body()
clip = rig.Clip.load("sit_idle")
poses = [p for _, p, _ in rig.run(clip, fps=30)][:60]
surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 200, 200)
ctx = cairo.Context(surf)


def clear():
    ctx.set_operator(cairo.OPERATOR_CLEAR)
    ctx.paint()
    ctx.set_operator(cairo.OPERATOR_OVER)


orig = heads.draw
print("%-14s %10s %12s %12s %10s" % ("deck", "live us", "cached us", "build ms", "cache MB"))
for deck in DECK_ORDER:
    live = []
    for rep in range(2):
        for i, p in enumerate(poses):
            clear()
            t0 = time.perf_counter()
            draw.draw_bruddy(ctx, p, deck, 100, 160, scale=1.0, t=i / 30, period=6.0)
            surf.flush()
            live.append(time.perf_counter() - t0)
    t0 = time.perf_counter()
    hc = heads.HeadCache(deck, 18.6, frames=24, period=2.4)
    build = time.perf_counter() - t0
    mb = sum(s.get_stride() * s.get_height() for seq in hc.cache.values() for s in seq) / 1e6
    cached = []

    def fake(ctx_, deck_, center, r, rot, t, vel, facing, turn, pose, period=4.8, squash=1.0, opts=None,
             parts=("back", "live", "front")):
        for part in parts:
            if part == "live":
                orig(ctx_, deck_, center, r, rot, t, vel, facing, turn, pose, period, squash, opts, parts=("live",))
            else:
                hc.blit(ctx_, part, "calm", t, center[0], center[1])
    heads.draw = fake
    for rep in range(2):
        for i, p in enumerate(poses):
            clear()
            t0 = time.perf_counter()
            draw.draw_bruddy(ctx, p, deck, 100, 160, scale=1.0, t=i / 30, period=6.0)
            surf.flush()
            cached.append(time.perf_counter() - t0)
    heads.draw = orig
    print("%-14s %10.0f %12.0f %12.0f %10.1f" % (deck, statistics.median(live) * 1e6, statistics.median(cached) * 1e6,
                                                build * 1e3, mb))
t0 = time.perf_counter()
for _ in range(2000):
    rig.solve(poses[7])
print("rig.solve %.1f us" % ((time.perf_counter() - t0) / 2000 * 1e6))
