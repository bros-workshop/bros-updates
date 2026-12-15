#!/usr/bin/env python3
"""Write an Outline cursor-shape record (outline/FORMAT.md) from a cursor PNG, for offscreen tests and renders:

    hellfire-record.py OUT PNG HOT_X HOT_Y [--serial N] [--scale 1.5] [--hidden] [--size-only]

HOT_X/HOT_Y are image pixels; the record stores them in logical px (pixels / scale), as the plugin does.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import struct
import sys

from PIL import Image

a = sys.argv[1:]
out, png, hx, hy = a[0], a[1], float(a[2]), float(a[3])
serial = int(a[a.index("--serial") + 1]) if "--serial" in a else 1
scale = float(a[a.index("--scale") + 1]) if "--scale" in a else 1.5
im = Image.open(png).convert("RGBA")
w, h = im.size
if "--hidden" in a:
    rec = struct.pack("<8sIIII5f", b"BROSCUR1", serial, 0, 0, 0, 0, 0, 0, 0, 0)
elif "--size-only" in a:
    rec = struct.pack("<8sIIII5f", b"BROSCUR1", serial, 1, 0, 0, hx / scale, hy / scale, scale, w / scale, h / scale)
else:
    px = bytearray(im.tobytes())
    for i in range(0, len(px), 4):   # premultiplied, as the plugin publishes it
        al = px[i + 3]
        px[i] = px[i] * al // 255; px[i + 1] = px[i + 1] * al // 255; px[i + 2] = px[i + 2] * al // 255
    rec = struct.pack("<8sIIII5f", b"BROSCUR1", serial, 3, w, h, hx / scale, hy / scale, scale, w / scale, h / scale) + bytes(px)
open(out, "wb").write(rec)
