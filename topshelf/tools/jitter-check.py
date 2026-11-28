#!/usr/bin/env python3
"""Measure the island's geometry frame by frame in a test-bed recording (test/shoot.sh jitter).

    jitter-check.py RECORDING.mp4 [--strip OUT.png]

For every frame it finds, in the top strip of the output:
  pill   left/right x of the island's accent border (top edge row of the pill)
  led    left x of the LED bar (its first, red segment) and the number of lit segments
Frames where the pill is fully open (its width is at the burst's maximum) must all have the same pill edges and the
same LED x, or the card jitters. Prints a summary and exits 1 on any geometry change while open.
Needs ffmpeg, numpy, Pillow (dev-time only).
"""
import argparse
import subprocess
import sys

import numpy as np

W, H = 1920, 70


def frames(path):
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-i", path, "-vf", f"crop={W}:{H}:0:0", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    n = W * H * 3
    while True:
        b = p.stdout.read(n)
        if len(b) < n:
            break
        yield np.frombuffer(b, np.uint8).reshape(H, W, 3).astype(np.int16)


def measure(f):
    """Pill edges = leftmost/rightmost accent (cyan) pixels on the rows through the middle of the bar, inside the
    bar center; LED x = first red (#ff4545-ish) column between them; lit = number of saturated runs."""
    mid = f[22:30, 480:1440].astype(np.int16)
    r, g, b = mid[..., 0], mid[..., 1], mid[..., 2]
    acc = ((g > 90) & (b > 90) & (g - r > 40) & (np.abs(g - b) < 70)).any(axis=0)
    xs = np.where(acc)[0]
    if len(xs) < 2 or xs.max() - xs.min() < 120:
        return None, None
    left, right = int(480 + xs.min()), int(480 + xs.max())
    band = f[18:34, left:right + 1].astype(np.int16)
    red = ((band[..., 0] > 190) & (band[..., 1] < 120) & (band[..., 2] < 120)).any(axis=0)
    cols = np.where(red)[0]
    led = None
    if len(cols):
        sat = ((band.max(axis=2) - band.min(axis=2) > 90) & (band.max(axis=2) > 150)).any(axis=0).astype(np.int8)
        runs = int(((sat[1:] == 1) & (sat[:-1] == 0)).sum())
        led = (int(left + cols.min()), runs)
    return (left, right, 0), led


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--strip")
    a = ap.parse_args()
    rows = []
    keep = []
    crops = {}
    for i, f in enumerate(frames(a.video)):
        pill, led = measure(f)
        rows.append((i, pill, led))
        if a.strip and pill and led:
            crops[i] = f[: 64, 560:1360].astype(np.uint8)
    if a.strip and crops:
        idx = sorted(crops)
        step = max(1, len(idx) // 10)
        keep = [crops[i] for i in idx[::step][:10]]
    # the open level card is the most common pill width (other cards, e.g. REC from the recorder itself, differ)
    import collections
    widths = collections.Counter(p[1] - p[0] for _, p, _ in rows if p)
    open_w = widths.most_common(1)[0][0] if widths else 0
    opened = [(i, p, l) for i, p, l in rows if p and abs((p[1] - p[0]) - open_w) <= 1]
    # group consecutive open frames into bursts (volume card, brightness card)
    groups, cur = [], []
    for item in opened:
        if cur and item[0] != cur[-1][0] + 1:
            groups.append(cur)
            cur = []
        cur.append(item)
    if cur:
        groups.append(cur)
    bad = False
    print(f"frames {len(rows)}, open frames {len(opened)}, open width {open_w}px")
    for gi, gr in enumerate(groups):
        lefts = sorted({p[0] for _, p, _ in gr})
        rights = sorted({p[1] for _, p, _ in gr})
        leds = sorted({l[0] for _, _, l in gr if l})
        lits = sorted({l[1] for _, _, l in gr if l})
        spread = lambda v: (max(v) - min(v)) if v else 0
        moved = spread(lefts) > 1 or spread(rights) > 1 or spread(leds) > 1
        bad |= moved
        print(f"  open run {gi + 1}: frames {gr[0][0]}-{gr[-1][0]} ({len(gr)}), pill x {lefts}..{rights}, "
              f"LED x {leds}, lit-segment counts {lits} -> {'JITTER' if moved else 'steady'}")
    if a.strip and keep:
        from PIL import Image
        Image.fromarray(np.concatenate(keep, axis=0)).save(a.strip)
        print("strip:", a.strip)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
