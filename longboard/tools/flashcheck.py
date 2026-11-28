#!/usr/bin/env python3
"""Photosensitivity check for frame sequences (the moving parts of a deck: drip open/close, the glitch clock,
the saver). A simplified WCAG 2.x general-flash / red-flash analysis:

- relative luminance per pixel (linear sRGB), averaged over small tiles (1/27 of the frame height: a flash is
  about AREA, so per-pixel film grain does not count);
- a transition = the tile's luminance moved >= 10% of full scale from its last turning point (hysteresis), with
  the darker side < 0.80; a flash = a pair of opposing transitions;
- red: the same, counted only while the tile is saturated red (R / (R+G+B) >= 0.8);
- per 1 s sliding window: the share of the frame's area that flashes more than 3 times (WCAG fails it when that
  area exceeds about 25% of a 10-degree field, roughly 11% of a laptop screen).

    flashcheck.py FRAME_DIR [--fps 30] [--glob '*.png'] [--json]

Prints the worst window: flashing area (% of the frame), the most flashes any tile made in one second, and the
same for red. House target for Zalgo: no tile above 3 flashes/s anywhere, and flicker that does happen stays
small (a digit, a window edge), never the whole screen.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image


def luminance(rgb: np.ndarray) -> np.ndarray:
    c = rgb.astype(np.float32) / 255.0
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2]


def tiles(a: np.ndarray, th: int) -> np.ndarray:
    h, w = a.shape[:2]
    h2, w2 = h // th * th, w // th * th
    a = a[:h2, :w2]
    return a.reshape(h2 // th, th, w2 // th, th, *a.shape[2:]).mean(axis=(1, 3))


def analyze(files: list[Path], fps: float) -> dict:
    first = np.asarray(Image.open(files[0]).convert("RGB"))
    th = max(2, first.shape[0] // 27)
    Ls, reds = [], []
    for f in files:
        rgb = np.asarray(Image.open(f).convert("RGB"))
        t = tiles(rgb.astype(np.float32), th)
        Ls.append(tiles(luminance(rgb), th))
        s = t.sum(axis=-1) + 1e-6
        reds.append((t[..., 0] / s >= 0.8) & (t[..., 0] > 40))
    L = np.stack(Ls)                      # (T, ty, tx)
    R = np.stack(reds)
    T = L.shape[0]
    trans = np.zeros(L.shape, dtype=bool)
    rtrans = np.zeros(L.shape, dtype=bool)
    ref = L[0].copy()                     # the extreme reached since the last transition
    direction = np.zeros(L.shape[1:], dtype=np.int8)
    for i in range(1, T):
        x = L[i]
        dark_ok = np.minimum(x, ref) < 0.8
        go_up = (direction <= 0) & (x - ref >= 0.1) & dark_ok
        go_dn = (direction >= 0) & (ref - x >= 0.1) & dark_ok
        t = go_up | go_dn
        trans[i] = t
        rtrans[i] = t & (R[i] | R[i - 1])
        # extend the current swing, or start a new one from here
        ref = np.where(t, x, np.where(direction > 0, np.maximum(ref, x), np.where(direction < 0, np.minimum(ref, x), ref)))
        direction = np.where(go_up, 1, np.where(go_dn, -1, direction)).astype(np.int8)
    win = max(1, int(round(fps)))
    cs = np.concatenate([np.zeros((1, *L.shape[1:])), np.cumsum(trans, axis=0)])
    rcs = np.concatenate([np.zeros((1, *L.shape[1:])), np.cumsum(rtrans, axis=0)])
    worst = {"area_pct": 0.0, "t": 0.0, "max_flashes_per_s": 0.0, "red_area_pct": 0.0, "red_max_flashes_per_s": 0.0}
    for s in range(0, max(1, T - win + 1)):
        n = (cs[s + win] - cs[s]) / 2.0          # flashes = pairs of opposing transitions
        rn = (rcs[s + win] - rcs[s]) / 2.0
        area = float((n > 3).mean() * 100)
        rarea = float((rn > 3).mean() * 100)
        if area > worst["area_pct"] or (area == worst["area_pct"] and n.max() > worst["max_flashes_per_s"]):
            worst.update(area_pct=area, t=s / fps)
        worst["max_flashes_per_s"] = max(worst["max_flashes_per_s"], float(n.max()))
        worst["red_area_pct"] = max(worst["red_area_pct"], rarea)
        worst["red_max_flashes_per_s"] = max(worst["red_max_flashes_per_s"], float(rn.max()))
    # whole-frame flicker: the mean luminance of the entire frame (a full-screen flash)
    m = L.mean(axis=(1, 2))
    worst["frame_mean_max_step"] = float(np.abs(np.diff(m)).max()) if T > 1 else 0.0
    worst.update(frames=T, fps=fps, tile_px=th, seconds=T / fps)
    return worst


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("dir")
    p.add_argument("--fps", type=float, default=30)
    p.add_argument("--glob", default="*.png")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    files = sorted(Path(a.dir).glob(a.glob))
    if len(files) < 2:
        print("flashcheck: need at least two frames", file=sys.stderr)
        return 2
    r = analyze(files, a.fps)
    if a.json:
        print(json.dumps(r))
    else:
        print(f"{len(files)} frames @ {a.fps:g} fps ({r['seconds']:.1f} s), tiles {r['tile_px']} px: "
              f"worst 1 s window at t={r['t']:.1f}s: {r['area_pct']:.2f}% of the frame flashes > 3/s; "
              f"most flashes by one tile in 1 s: {r['max_flashes_per_s']:.1f}; red: {r['red_area_pct']:.2f}% area, "
              f"{r['red_max_flashes_per_s']:.1f}/s; largest whole-frame mean step {r['frame_mean_max_step']:.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
