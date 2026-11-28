#!/usr/bin/env python3
"""Generate assets/bg.png: a procedural bokeh night scene (1920x1080) for the offscreen harness.

Replaces the inherited test background whose origin was not recorded (CHARTER rule 7). Deterministic (fixed
seed), numpy only. Busy enough to judge glass, blur and refraction: dark sky gradient, warm and cool bokeh
discs of several sizes, a glowing horizon, a cobbled ground with warm reflections.

    python3 -I tools/make_bg.py assets/bg.png
"""
import sys
import zlib
import struct

import numpy as np

W, H = 1920, 1080
rng = np.random.default_rng(20261125)
y, x = np.mgrid[0:H, 0:W].astype(np.float32)

# sky: deep blue-violet at the top to warm dark at the horizon
t = y / H
img = np.zeros((H, W, 3), np.float32)
img[..., 0] = 0.03 + 0.10 * t**2
img[..., 1] = 0.03 + 0.04 * t**2
img[..., 2] = 0.08 + 0.02 * t

# horizon glow
hz = 0.58 * H
img += np.exp(-((y - hz) / 90.0) ** 2)[..., None] * np.array([0.35, 0.16, 0.05], np.float32)

# ground: below the horizon, cobble cells + warm light streaks
ground = (y > hz).astype(np.float32)
depth = np.clip((y - hz) / (H - hz), 0, 1)
cx = x / (40 + 160 * depth)
cy = (y - hz) / (14 + 70 * depth ** 1.4)
cell = (np.abs(np.sin(cx * np.pi)) * np.abs(np.sin(cy * np.pi))) ** 0.25
img += ground[..., None] * (0.06 + 0.10 * cell)[..., None] * np.array([0.9, 0.55, 0.25], np.float32) * (0.4 + 0.6 * depth)[..., None]
for sx in rng.uniform(200, 1700, 5):
    streak = np.exp(-((x - sx - (y - hz) * rng.uniform(-0.6, 0.6)) / (6 + 30 * depth)) ** 2) * ground * depth
    img += streak[..., None] * np.array([0.9, 0.5, 0.15], np.float32) * 0.5

# bokeh discs: soft-edged, slightly brighter rim, additive
def disc(cx_, cy_, r, col, a):
    d = np.sqrt((x - cx_) ** 2 + (y - cy_) ** 2) / r
    m = np.clip((1.0 - d) * r / 2.5, 0, 1)            # anti-aliased edge
    rim = np.exp(-((d - 0.92) / 0.06) ** 2) * 0.35
    return (m * (0.75 + 0.25 * (1 - d * d)) + rim * m)[..., None] * col * a

palette = [np.array(c, np.float32) for c in ([1.0, 0.62, 0.22], [1.0, 0.82, 0.45], [0.35, 0.85, 1.0], [1.0, 0.35, 0.25],
                                              [0.95, 0.95, 0.85], [0.75, 0.9, 0.35])]
for i in range(55):
    r = rng.uniform(18, 75) if i < 45 else rng.uniform(90, 140)
    cx_ = rng.uniform(-50, W + 50)
    cy_ = rng.uniform(0.05 * H, 0.70 * H)
    col = palette[rng.integers(len(palette))]
    img += disc(cx_, cy_, r, col, rng.uniform(0.25, 0.8))

# vignette + gentle tone map
v = 1.0 - 0.45 * (((x - W / 2) / (W / 2)) ** 2 + ((y - H / 2) / (H / 2)) ** 2)
img *= np.clip(v, 0.3, 1)[..., None]
img = 1.0 - np.exp(-img * 1.3)
out = (np.clip(img, 0, 1) ** (1 / 1.15) * 255 + 0.5).astype(np.uint8)

def png(path, a):
    raw = b"".join(b"\x00" + a[r].tobytes() for r in range(a.shape[0]))
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", a.shape[1], a.shape[0], 8, 2, 0, 0, 0)) +
                chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))

png(sys.argv[1] if len(sys.argv) > 1 else "assets/bg.png", out)
