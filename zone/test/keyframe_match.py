#!/usr/bin/env python3
"""A hand-off frame must BE the boot chain's shared keyframe: compared against Drop In's
brandart.keyframe_full() (= dropin/tools/keyframe.py: ring + bloom + the "BrOS" word, what the splash, the greeter
and the entrance hand over on).
usage: keyframe_match.py [--no-word] FRAME.png [FRAME.png...]   (deck = defaults = Drop In's house palette)
  Peace Out's send-off end hands over to Plymouth: with the word (default).
  Zone's ring savers hand over to Bouncer, which captures whatever is on screen: the bare ring (--no-word).
Prints mean |diff| and p99 over the center square (ring + bloom, 0.5 S), the mean over the word box (0.07 S x
0.14 S around the center, Drop In's test/t_keyframe_stages.sh) and over the frame minus the bottom message band.
Exit 1 when center mean > 2/255, p99 > 20/255 or word box mean > 3/255 (Drop In's thresholds). (Center p99 is
~15/255: the tube core is identical; the 2-3 px glow band next to it is ~10% brighter because ringart derives
that glow from its blurred ring pieces, while every GLSL stage (Drop In's entrance, ours) uses the analytic tube.)"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "dropin", "lib"))
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

import brandart  # noqa: E402  (read-only use of Drop In's renderer)
from dropin_common import DEFAULT_PALETTE  # noqa: E402

args = sys.argv[1:]
word = "--no-word" not in args
paths = [a for a in args if a != "--no-word"]
bad = 0
ref_cache = {}
for path in paths:
    im = np.asarray(Image.open(path).convert("RGB")).astype(np.float64) / 255.0
    H, W = im.shape[:2]
    if (W, H) not in ref_cache:
        ref_cache[(W, H)] = brandart.keyframe_full(W, H, dict(DEFAULT_PALETTE), word=word)
    ref = ref_cache[(W, H)]
    S = min(W, H)
    c = int(0.25 * S)
    cy, cx = H // 2, W // 2
    d = np.abs(im - ref)
    center = d[cy - c:cy + c, cx - c:cx + c]
    wbox = d[cy - int(0.035 * S):cy + int(0.035 * S), cx - int(0.07 * S):cx + int(0.07 * S)]
    body = d[: int(H - 0.11 * S)]
    m, p99, wm = center.mean() * 255, np.percentile(center, 99) * 255, wbox.mean() * 255
    ok = m <= 2.0 and p99 <= 20.0 and wm <= 3.0
    bad += not ok
    print(f"{'PASS' if ok else 'FAIL'} {os.path.basename(path)} vs keyframe{'' if word else ' (bare ring)'}: "
          f"center mean {m:.2f}/255 p99 {p99:.1f}/255, word box {wm:.2f}/255, frame mean {body.mean() * 255:.2f}/255")
sys.exit(1 if bad else 0)
