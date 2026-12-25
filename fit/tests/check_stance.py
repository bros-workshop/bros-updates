#!/usr/bin/env python3
"""Decode an installed cursor theme's arrow and say which way it points (no compositor needed).

  check_stance.py THEME_DIR [--expect regular|goofy] [--size 48]

Reads the XCursor file cursors/x11.py writes for left_ptr (header, TOC, image chunk: width, height, xhot, yhot, pixels) and
the hyprcursor shape hyprcursors/default.hlc (zip: meta.hl hotspot_x/y), and checks both agree:
regular = hotspot in the left third, arrow body to its right; goofy = hotspot in the right third, body to
its left (the mirror). Prints one line per format; exit 1 if a check fails.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import argparse
import os
import struct
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cursors"))
import x11  # noqa: E402

XCURSOR_IMAGE = 0xFFFD0002


def xcursor_images(path):
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"Xcur":
        raise ValueError("not an Xcursor file: %s" % path)
    _magic, hsize, _ver, ntoc = struct.unpack_from("<4sIII", data, 0)
    out = []
    for i in range(ntoc):
        typ, sub, pos = struct.unpack_from("<III", data, hsize + 12 * i)
        if typ != XCURSOR_IMAGE:
            continue
        _hl, _t, nominal, _v, w, h, xhot, yhot, delay = struct.unpack_from("<IIIIIIIII", data, pos)
        px = data[pos + 36: pos + 36 + 4 * w * h]
        out.append({"nominal": nominal, "w": w, "h": h, "xhot": xhot, "yhot": yhot, "delay": delay, "px": px})
    return out


def body_side(img):
    """Mean x of opaque pixels minus the hotspot x (positive = body to the right)."""
    w, h, px = img["w"], img["h"], img["px"]
    sx = n = 0
    for y in range(h):
        row = px[4 * w * y: 4 * w * (y + 1)]
        for x in range(w):
            if row[4 * x + 3] > 128:          # ARGB little-endian: byte 3 = alpha
                sx += x
                n += 1
    return (sx / max(1, n)) - img["xhot"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("theme")
    ap.add_argument("--expect", choices=["regular", "goofy"])
    ap.add_argument("--size", type=int, default=48)
    a = ap.parse_args()
    ok = True
    with tempfile.TemporaryDirectory() as temp:
        x11.write(a.theme, os.path.join(temp, "cursors"))
        imgs = [i for i in xcursor_images(os.path.join(temp, "cursors", "left_ptr")) if i["nominal"] == a.size]
    if not imgs:
        print("xcursor: no %d px image" % a.size)
        return 1
    im = imgs[0]
    side = body_side(im)
    xs = "goofy" if im["xhot"] > im["w"] * 2 / 3 and side < 0 else (
        "regular" if im["xhot"] < im["w"] / 3 and side > 0 else "unclear")
    print("xcursor   left_ptr %dpx: hotspot (%d,%d) of %dx%d, body %+.1f px from it, %d frame(s) -> %s"
          % (a.size, im["xhot"], im["yhot"], im["w"], im["h"], side, len(imgs), xs))
    with zipfile.ZipFile(os.path.join(a.theme, "hyprcursors", "default.hlc")) as z:
        meta = z.read("meta.hl").decode()
    hx = float([ln.split("=")[1] for ln in meta.splitlines() if ln.startswith("hotspot_x")][0])
    hs = "goofy" if hx > 2 / 3 else ("regular" if hx < 1 / 3 else "unclear")
    print("hyprcursor default.hlc: hotspot_x %.4f -> %s" % (hx, hs))
    if a.expect:
        ok = xs == a.expect and hs == a.expect
        print("expect %s: %s" % (a.expect, "OK" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
