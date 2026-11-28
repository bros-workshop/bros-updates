#!/usr/bin/env python3
"""Animated webp + strip of the dial sweep from `PEACEOUT_RENDER_HOVER=1 hyprbro-peace render --out DIR`.
usage: hover-webp.py DIR/hover OUT.webp STRIP.webp [WIDTH]"""
import os
import sys

from PIL import Image, ImageDraw

src, out, strip = sys.argv[1], sys.argv[2], sys.argv[3]
w = int(sys.argv[4]) if len(sys.argv) > 4 else 800
fs = sorted(f for f in os.listdir(src) if f.endswith(".png"))
frames = []
for f in fs:
    im = Image.open(os.path.join(src, f)).convert("RGB")
    frames.append(im.resize((w, w * im.size[1] // im.size[0]), Image.LANCZOS))
frames[0].save(out, "WEBP", save_all=True, append_images=frames[1:], duration=17, loop=0, quality=78, method=4)
print("webp:", out, len(frames), "frames,", os.path.getsize(out) // 1024, "KB")
idx = [0, 10, 20, 35, 50, 70, 90, 110, 130, 150, 175, len(fs) - 1]
sw, sh = 400, 225
S = Image.new("RGB", (4 * sw, 3 * (sh + 16)), (12, 13, 18))
D = ImageDraw.Draw(S)
for i, k in enumerate(idx):
    im = Image.open(os.path.join(src, fs[k])).convert("RGB").resize((sw, sh), Image.LANCZOS)
    x, y = (i % 4) * sw, (i // 4) * (sh + 16)
    S.paste(im, (x, y))
    D.text((x + 4, y + sh + 2), "%d ms" % round(k * 1000 / 60), fill=(190, 196, 210))
S.save(strip, "WEBP", quality=82)
print("strip:", strip, os.path.getsize(strip) // 1024, "KB")
