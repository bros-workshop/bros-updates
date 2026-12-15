#!/usr/bin/env python3
"""Scan a recording frame by frame for black flashes (the bug the user saw: "the screen flickers violently with
black" when the bar's power button opened Peace Out).
usage: frames.py RECORDING.mkv OUTDIR      (ffmpeg extracts every recorded frame)
The test desktop is a bright window, so every legitimate frame (desktop, frosted menu, fade in/out) has almost
no near-black pixels; a black/undrawn buffer has nearly all. FAIL when any frame has > 35 % of its pixels below
luminance 16, or when fewer than 5 frames show the menu (bright saturated ring pixels near the center)."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import glob
import os
import subprocess
import sys

import numpy as np
from PIL import Image

rec, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
for f in glob.glob(os.path.join(out, "f*.png")):
    os.remove(f)
subprocess.run(["ffmpeg", "-loglevel", "error", "-i", rec, "-fps_mode", "vfr", "-vf", "scale=480:-1", os.path.join(out, "f%05d.png")],
               check=True)
frames = sorted(glob.glob(os.path.join(out, "f*.png")))
bad, menu = [], 0
rows = []
for i, f in enumerate(frames):
    a = np.asarray(Image.open(f).convert("RGB")).astype(np.float64)
    lum = a @ np.array([0.299, 0.587, 0.114])
    dark = float((lum < 16).mean())
    h, w = lum.shape
    c = a[h // 2 - h // 5:h // 2 + h // 5, w // 2 - h // 5:w // 2 + h // 5]
    sat = c.max(axis=2) - c.min(axis=2)
    ring = float(((sat > 90) & (c.max(axis=2) > 150)).mean())
    if ring > 0.004:
        menu += 1
    rows.append((i, lum.mean(), dark, ring))
    if dark > 0.35:
        bad.append(i)
with open(os.path.join(out, "luminance.tsv"), "w") as t:
    t.write("frame\tmean_luma\tdark_fraction\tring_fraction\n")
    for r in rows:
        t.write("%d\t%.1f\t%.3f\t%.4f\n" % r)
print(f"frames: {len(frames)}, showing the menu: {menu}, black/near-black: {len(bad)}"
      + (f" (first at frame {bad[0]}: dark {rows[bad[0]][2]:.0%})" if bad else ""))
sys.exit(1 if bad or menu < 5 or len(frames) < 20 else 0)
