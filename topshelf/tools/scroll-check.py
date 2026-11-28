#!/usr/bin/env python3
"""scroll-check.py SHOT.png... - Customize scroll test (test/scroll-test.sh).

Each shot was taken after reaching the end of a section with the keyboard, with the layout probe on. Passes when
  * the last option's top mark (green) and bottom mark (cyan) are both on screen: the whole last option is visible;
  * the stage marks (magenta) are on screen at the top and at the bottom: header and footer stayed pinned, nothing
    was cut by the panel.
Marks are solid probe boxes (no anti-aliasing inside), matched within a small tolerance.
"""
import sys

import numpy as np
from PIL import Image

MARKS = {"green": (0, 255, 0), "cyan": (0, 255, 255), "magenta": (255, 0, 255)}
TOL = 10


def find(img, rgb):
    a = np.asarray(img, dtype=np.int16)
    m = (np.abs(a - np.array(rgb, dtype=np.int16)) <= TOL).all(axis=2)
    ys, xs = np.nonzero(m)
    return list(zip(xs.tolist(), ys.tolist()))


def check(path):
    img = Image.open(path).convert("RGB")
    # the panel sits top center: only look there (a third of the width each side of the center, full height)
    w, h = img.size
    box = (w // 2 - w // 3, 0, w // 2 + w // 3, h)
    crop = img.crop(box)
    mg = find(crop, MARKS["magenta"])
    errs = []
    if len(mg) < 4:
        return ["no stage marks"]
    xs = sorted(x for x, _ in mg)
    ys = sorted(y for _, y in mg)
    if ys[-1] - ys[0] < 60:
        errs.append("stage marks only at one edge (header or footer cut)")
    # the option marks are looked for inside the panel only (the wallpaper can hold pure cyan/green pixels)
    inner = crop.crop((xs[0], ys[0], xs[-1] + 1, ys[-1] + 1))
    found = {k: [(x + xs[0], y + ys[0]) for x, y in find(inner, MARKS[k])] for k in ("green", "cyan")}
    for k in ("green", "cyan"):
        if len(found[k]) < 4:
            errs.append(f"no {k} mark (last option {'top' if k == 'green' else 'bottom'} not visible)")
    if not errs:
        gy = min(y for _, y in found["green"])
        cy = max(y for _, y in found["cyan"])
        if not (ys[0] < gy < cy < ys[-1]):
            errs.append(f"marks out of order (stage {ys[0]}..{ys[-1]}, option {gy}..{cy})")
    return errs


def main():
    bad = 0
    for p in sys.argv[1:]:
        errs = check(p)
        name = p.rsplit("/", 1)[-1]
        if errs:
            bad += 1
            print(f"FAIL {name}: " + "; ".join(errs))
        else:
            print(f"ok   {name}")
    print(f"scroll-check: {len(sys.argv) - 1 - bad}/{len(sys.argv) - 1} passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
