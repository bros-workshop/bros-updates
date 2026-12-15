"""Check the arriving face of the nested test's 45-degree pose against its wallpaper."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import math
import sys

import numpy as np
from PIL import Image, ImageOps

frame = Image.open(sys.argv[1]).convert("L")
w, h = frame.size
expected = np.asarray(ImageOps.fit(Image.open(sys.argv[2]).convert("L"), frame.size))
actual = np.asarray(frame)
# Interior samples, in face-local coordinates. Compare luminance correlation to
# tolerate the face shader's lighting and the GPU's texture filtering.
u, v = np.meshgrid(np.linspace(.12, .88, 48), np.linspace(.14, .86, 36))
focal = h / (2 * math.tan(math.radians(20)))
radius = w / 2
pullback = .42 * radius + .16 * focal
cosine = math.sqrt(.5)
sine = -cosine if sys.argv[3:] == ["left"] else cosine
x = (u - .5) * w
depth = focal + pullback + radius - radius * cosine + x * sine
px = np.rint(w / 2 + focal * (radius * sine + x * cosine) / depth).astype(int)
py = np.rint(h / 2 + focal * (v - .5) * h / depth).astype(int)
corr = np.corrcoef(actual[py, px].ravel(), expected[(v * h).astype(int), (u * w).astype(int)].ravel())[0, 1]
print(f"{sys.argv[1]} arriving-face correlation {corr:.3f}")
sys.exit(0 if corr > .70 else 1)
