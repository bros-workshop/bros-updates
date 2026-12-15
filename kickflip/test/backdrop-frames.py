"""Compare fixed screen regions outside the cube's faces at a frozen mid-turn."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from itertools import combinations
from pathlib import Path
import sys

from PIL import Image, ImageChops, ImageStat

root, *backdrops = sys.argv[1:]
for stage in ("native", "stock"):
    crops = {}
    for mode in backdrops:
        with Image.open(Path(root) / f"{stage}-{mode}.png") as image:
            width, height = image.size
            crops[mode] = image.convert("RGB").crop((0, height // 8, width, height // 4))
    scores = []
    for left, right in combinations(backdrops, 2):
        differences = ImageChops.difference(crops[left], crops[right])
        scores.append((sum(ImageStat.Stat(differences).mean) / 3, left, right))
    score, left, right = min(scores)
    print(f"{stage}: smallest top-strip RGB difference {score:.3f}/255 ({left} to {right})")
    if score <= 0.5:
        raise SystemExit(f"{stage}: {left} and {right} rendered effectively the same backdrop")
