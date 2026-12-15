#!/usr/bin/env python3
"""Decode a cursor-shape record (outline/FORMAT.md). decode.py FILE [OUT.png] -> one summary line."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import struct
import sys

HEADER = struct.Struct("<8sIIII5f")


def read(path):
    data = open(path, "rb").read()
    magic, serial, flags, w, h, hot_x, hot_y, scale, lw, lh = HEADER.unpack_from(data)
    if magic != b"BROSCUR1":
        raise SystemExit("bad magic")
    pixels = data[HEADER.size:]
    if flags & 2 and len(pixels) != w * h * 4:
        raise SystemExit("pixel payload has the wrong size")
    if not flags & 2 and (w or h or pixels):
        raise SystemExit("pixels without the pixels flag")
    return dict(serial=serial, visible=bool(flags & 1), has_pixels=bool(flags & 2), w=w, h=h, hot=(hot_x, hot_y),
                scale=scale, logical=(lw, lh), pixels=pixels)


def main():
    rec = read(sys.argv[1])
    px = rec.pop("pixels")
    solid = sum(1 for i in range(3, len(px), 4) if px[i] >= 128)
    print(" ".join(f"{k}={v}" for k, v in rec.items()), f"solid={solid}")
    if len(sys.argv) > 2 and rec["has_pixels"]:
        from PIL import Image
        Image.frombytes("RGBa", (rec["w"], rec["h"]), px).convert("RGBA").save(sys.argv[2])


if __name__ == "__main__":
    main()
