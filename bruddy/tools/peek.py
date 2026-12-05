#!/usr/bin/env python3
"""Quick review strip: chosen times of a clip at a given scale, side by side.
usage: peek.py CLIP OUT.png T [T ...] [--scale 2] [--crop x0,y0,x1,y1 (fractions)]"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *  # noqa
import render_clip as rc

args = sys.argv[1:]
scale = 2.0
crop = None
if "--scale" in args:
    i = args.index("--scale")
    scale = float(args[i + 1])
    del args[i:i + 2]
if "--crop" in args:
    i = args.index("--crop")
    crop = [float(v) for v in args[i + 1].split(",")]
    del args[i:i + 2]
deck = None
if "--deck" in args:
    i = args.index("--deck")
    deck = args[i + 1]
    del args[i:i + 2]
chub = None
if "--chubby" in args:
    i = args.index("--chubby")
    chub = float(args[i + 1])
    del args[i:i + 2]
outfit = None
if "--outfit" in args:
    i = args.index("--outfit")
    outfit = {"kind": args[i + 1], "hood": "down"}
    del args[i:i + 2]
rig.set_body(chub)
name, out, ts = args[0], args[1], [float(v) for v in args[2:]]
clip = rig.Clip.load(name)
deck = deck or clip.data.get("view", {}).get("deck", "hellfire")
_, fr = rc.render(clip, deck, scale, 30, outfit=outfit)
ims = []
for t in ts:
    im = fr[min(len(fr) - 1, int(round(t * 30)))]
    if crop:
        w, h = im.size
        im = im.crop((int(crop[0] * w), int(crop[1] * h), int(crop[2] * w), int(crop[3] * h)))
    ims.append((t, im))
w, h = ims[0][1].size
sheet = Image.new("RGBA", (w * len(ims), h + 18), (10, 9, 16, 255))
for k, (t, im) in enumerate(ims):
    sheet.paste(im, (k * w, 18))
s, ctx = ctx_on(sheet)
for k, (t, im) in enumerate(ims):
    label(ctx, "%.2fs" % t, k * w + 4, 13, 11, color=(0.7, 0.75, 0.85, 1))
draw.surface_to_pil(s).convert("RGB").save(out)
