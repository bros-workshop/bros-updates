#!/usr/bin/env python3
"""Composite Hellfire's two passes with the real cursor image, frame by frame (stills and clips; nothing live):

    hellfire-composite.py PATH BACKDIR FRONTDIR CURSOR.png HOT_X HOT_Y [--scale 1.5] [--keep] [--distort DIR] [--window PNG X Y]
    hellfire-composite.py --field DISTORT.rgba WxH OUT.png [--scale 1.5]      the offset field as a picture

BACKDIR: `fxbook hellfire BACKDIR --path PATH --bg WALL.png ...` (f%04d.png); FRONTDIR: the same run with
`--front --rgba` (premultiplied f%04d.rgba). Each frame becomes back + cursor (at the scripted pointer, hotspot
HOT_X,HOT_Y in image px) + front, written over BACKDIR/f%04d.png; front frames are deleted as they are used unless
--keep. PATH is the fxbook path file (lines "t x y", logical px).

--distort DIR: heat distortion as the compositor applies it (fluid/EFFECTS.md): DIR holds draw_distort's buffer per
frame (`HF_DISTORT_VIEW=1 fxbook hellfire DIR --front --rgba`, same path): red/green = x/y offset,
(v - 128) / 127 * 24 logical px. Wallpaper + back are bent (each pixel shows what lies that far away) before the
cursor and the front part go on top. Blue in that buffer (0 to 0.5) is the share of the offset applied in a second pass over
everything but the cursor (which stays crisp, with the front part drawn after it), the rest bends only what is under the windows. --window PNG X Y adds a stand-in
window for stills. --field draws one such buffer: hue = direction, brightness = strength, with
arrows every 24 px (drawn 6x their length).
"""
import os
import sys

import numpy as np
from PIL import Image

DMAX = 24.0


def offsets(fp, w, h, scale):
    d = np.fromfile(fp, dtype=np.uint8).reshape(h, w, 4).astype(np.float32)
    ox, oy = (d[..., 0] - 128) / 127 * DMAX * scale, (d[..., 1] - 128) / 127 * DMAX * scale   # buffer px
    return ox, oy, np.clip(d[..., 2] / 255.0 * 2.0, 0, 1)   # blue 0..0.5: the share applied over everything but the cursor


def bend(img, ox, oy):
    """img (h, w, 3 float): out(x, y) = img(x + ox, y + oy), bilinear, only where there is an offset."""
    ys, xs = np.nonzero((ox != 0) | (oy != 0))
    if len(ys) == 0:
        return img
    h, w = img.shape[:2]
    sx = np.clip(xs + ox[ys, xs], 0, w - 1.001); sy = np.clip(ys + oy[ys, xs], 0, h - 1.001)
    x0 = sx.astype(np.int32); y0 = sy.astype(np.int32); fx = (sx - x0)[:, None]; fy = (sy - y0)[:, None]
    out = img.copy()
    out[ys, xs] = (img[y0, x0] * (1 - fx) + img[y0, x0 + 1] * fx) * (1 - fy) + (img[y0 + 1, x0] * (1 - fx) + img[y0 + 1, x0 + 1] * fx) * fy
    return out


a = sys.argv[1:]
if a and a[0] == "--field":
    import colorsys
    from PIL import ImageDraw
    w, h = map(int, a[2].split("x"))
    sc = float(a[a.index("--scale") + 1]) if "--scale" in a else 1.5
    ox, oy, _ = offsets(a[1], w, h, sc)
    mag = np.hypot(ox, oy) / sc
    hue = (np.arctan2(oy, ox) / (2 * np.pi)) % 1.0
    val = np.clip(mag / 8.0, 0, 1)
    k = (hue * 6).astype(np.int32) % 6; f = hue * 6 - np.floor(hue * 6)
    r = np.choose(k, [1, 1 - f, 0, 0, f, 1]); g = np.choose(k, [f, 1, 1, 1 - f, 0, 0]); b = np.choose(k, [0, 0, f, 1, 1, 1 - f])
    im = Image.fromarray((np.stack([r, g, b], -1) * val[..., None] * 255).astype(np.uint8))
    dr = ImageDraw.Draw(im)
    for y in range(12, h, 24):
        for x in range(12, w, 24):
            if mag[y, x] > 0.15:
                dr.line([x, y, x + ox[y, x] * 6, y + oy[y, x] * 6], fill=(255, 255, 255), width=1)
    im.save(a[3])
    print("max offset %.2f logical px, bent area %.2f%%" % (mag.max(), 100.0 * (mag > 0).mean()))
    sys.exit(0)
dd = a[a.index("--distort") + 1] if "--distort" in a else None
win = None
if "--window" in a:   # --window PNG X Y: a stand-in window (buffer px), drawn above the back part like a real one
    i = a.index("--window")
    win = (Image.open(a[i + 1]).convert("RGBA"), (int(a[i + 2]), int(a[i + 3])))
path, bd, fd, cur, hx, hy = a[0], a[1], a[2], a[3], int(a[4]), int(a[5])
scale = float(a[a.index("--scale") + 1]) if "--scale" in a else 1.5
pts = [tuple(map(float, l.split())) for l in open(path) if l.strip()]
arrow = Image.open(cur).convert("RGBA")
frames = sorted(int(f[1:5]) for f in os.listdir(bd) if f.startswith("f") and f.endswith(".png"))
j = 0
for f in frames:
    t = f / 60.0
    while j + 1 < len(pts) and pts[j + 1][0] <= t:
        j += 1
    if j + 1 < len(pts) and t >= pts[j][0]:
        (t0, x0, y0), (t1, x1, y1) = pts[j], pts[j + 1]
        u = (t - t0) / (t1 - t0)
        x, y = x0 + (x1 - x0) * u, y0 + (y1 - y0) * u
    else:
        x, y = pts[j][1], pts[j][2]
    im = Image.open("%s/f%04d.png" % (bd, f)).convert("RGBA")
    top = None
    front = None
    dp = "%s/f%04d.rgba" % (dd, f) if dd else None
    if dp and os.path.exists(dp):
        ox, oy, blue = offsets(dp, im.size[0], im.size[1], scale)
        top = (ox * blue, oy * blue)
        bent = bend(np.asarray(im).astype(np.float32)[..., :3], ox * (1 - blue), oy * (1 - blue))   # under the windows
        im = Image.fromarray(np.clip(bent, 0, 255).astype(np.uint8)).convert("RGBA")
        if "--keep" not in a:
            os.remove(dp)
    if win:
        im.alpha_composite(win[0], win[1])
    cpos = (round(x * scale) - hx, round(y * scale) - hy)
    if top is None:
        im.alpha_composite(arrow, cpos)
    fp = "%s/f%04d.rgba" % (fd, f)
    if os.path.exists(fp):
        fr = np.fromfile(fp, dtype=np.uint8).reshape(im.size[1], im.size[0], 4).astype(np.float32) / 255
        front = fr
        if top is None:
            b = np.asarray(im).astype(np.float32)[..., :3] / 255
            im = Image.fromarray((np.clip(fr[..., :3] + b * (1 - fr[..., 3:4]), 0, 1) * 255).astype(np.uint8))
        if "--keep" not in a:
            os.remove(fp)
    if top is not None:   # the second pass: over everything but the cursor, which stays crisp and is not smeared around
        bent = Image.fromarray(np.clip(bend(np.asarray(im.convert("RGB")).astype(np.float32), top[0], top[1]), 0, 255).astype(np.uint8)).convert("RGBA")
        bent.alpha_composite(arrow, cpos)
        if front is not None:
            b = np.asarray(bent).astype(np.float32)[..., :3] / 255
            bent = Image.fromarray((np.clip(front[..., :3] + b * (1 - front[..., 3:4]), 0, 1) * 255).astype(np.uint8))
        im = bent
    im.convert("RGB").save("%s/f%04d.png" % (bd, f), compress_level=1)
