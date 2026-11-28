#!/usr/bin/env python3
"""Procedural wallpapers for the built-in decks (numpy + PIL only; no third-party assets, so no
license question: the images are our own output, MIT like the code).

    wallgen.py DECK [--size 3840x2160] [--out FILE] [--seed N]
    wallgen.py all --preview          # 1280x720 drafts into $TMPDIR for quick looks

Everything is computed in resolution-independent units (fractions of the height), so a draft and the
4K render show the same picture. Deterministic per seed.
"""
import argparse
import math
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

F32 = np.float32


# ------------------------------------------------------------------------------------- helpers
def hexrgb(h: str) -> np.ndarray:
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)], dtype=F32)


def srgb_to_lin(c):
    c = np.asarray(c, dtype=F32)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4).astype(F32)


def lin_to_srgb(c):
    c = np.clip(c, 0, None)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055).astype(F32)


def L(h: str) -> np.ndarray:
    """hex -> linear rgb"""
    return srgb_to_lin(hexrgb(h))


class Canvas:
    def __init__(self, w: int, h: int, seed: int):
        self.w, self.h = w, h
        self.rng = np.random.default_rng(seed)
        ys, xs = np.mgrid[0:h, 0:w].astype(F32)
        self.x = (xs + 0.5) / h          # 0..aspect
        self.y = (ys + 0.5) / h          # 0..1 (top -> bottom)
        self.aspect = w / h

    def zeros(self, ch: int = 3):
        return np.zeros((self.h, self.w, ch) if ch > 1 else (self.h, self.w), dtype=F32)

    def noise(self, cells: float, seed_off: int = 0, octaves: int = 1, gain: float = 0.5, lac: float = 2.0) -> np.ndarray:
        """Smooth value noise / fBm in [0,1]-ish via bicubic upsampling of random grids.
        `cells` = number of noise cells across the image height."""
        rng = np.random.default_rng(int(self.rng.integers(1 << 30)) + seed_off)
        out = np.zeros((self.h, self.w), dtype=F32)
        amp, total, c = 1.0, 0.0, cells
        for _ in range(octaves):
            gh = max(2, int(math.ceil(c)) + 3)
            gw = max(2, int(math.ceil(c * self.aspect)) + 3)
            grid = rng.random((gh, gw), dtype=F32)
            img = Image.fromarray(grid, mode="F")
            # crop so cell size is exact, then upsample
            big = img.resize((int(self.w * gw / (c * self.aspect)), int(self.h * gh / c)), Image.BICUBIC)
            ox = int(rng.integers(0, max(1, big.size[0] - self.w)))
            oy = int(rng.integers(0, max(1, big.size[1] - self.h)))
            out += amp * np.asarray(big.crop((ox, oy, ox + self.w, oy + self.h)), dtype=F32)
            total += amp
            amp *= gain
            c *= lac
        return np.clip(out / total, 0.0, 1.0)

    def blur(self, a: np.ndarray, sigma_h: float) -> np.ndarray:
        """Gaussian-ish blur, sigma in fractions of the height (pyramid down/up: fast for big radii)."""
        s = sigma_h * self.h
        if s < 0.5:
            return a
        chans = [a] if a.ndim == 2 else [a[..., i] for i in range(a.shape[2])]
        out = []
        for ch in chans:
            img = Image.fromarray(np.ascontiguousarray(ch, dtype=F32), mode="F")
            f = max(1, int(s / 3))
            if f > 1:
                small = img.resize((max(1, self.w // f), max(1, self.h // f)), Image.BOX)
                small = _gauss_f(small, s / f)
                img = small.resize((self.w, self.h), Image.BICUBIC)
            else:
                img = _gauss_f(img, s)
            out.append(np.asarray(img, dtype=F32))
        return out[0] if a.ndim == 2 else np.stack(out, axis=-1)

    def sample(self, a: np.ndarray, px: np.ndarray, py: np.ndarray) -> np.ndarray:
        """Bilinear lookup of a at pixel coords (px, py) (clamped)."""
        px = np.clip(px, 0, self.w - 1.001)
        py = np.clip(py, 0, self.h - 1.001)
        x0 = px.astype(np.int32)
        y0 = py.astype(np.int32)
        fx = (px - x0)[..., None] if a.ndim == 3 else px - x0
        fy = (py - y0)[..., None] if a.ndim == 3 else py - y0
        a00, a10 = a[y0, x0], a[y0, x0 + 1]
        a01, a11 = a[y0 + 1, x0], a[y0 + 1, x0 + 1]
        return ((a00 * (1 - fx) + a10 * fx) * (1 - fy) + (a01 * (1 - fx) + a11 * fx) * fy).astype(F32)


def _gauss_f(img: Image.Image, sigma: float) -> Image.Image:
    """Separable gaussian on a mode-F image with numpy (PIL's GaussianBlur doesn't do F everywhere)."""
    a = np.asarray(img, dtype=F32)
    r = max(1, int(sigma * 3))
    k = np.exp(-0.5 * (np.arange(-r, r + 1, dtype=F32) / max(sigma, 1e-3)) ** 2)
    k /= k.sum()
    pad = np.pad(a, ((0, 0), (r, r)), mode="edge")
    a = sum(k[i] * pad[:, i:i + a.shape[1]] for i in range(2 * r + 1))
    pad = np.pad(a, ((r, r), (0, 0)), mode="edge")
    a = sum(k[i] * pad[i:i + a.shape[0], :] for i in range(2 * r + 1))
    return Image.fromarray(a.astype(F32), mode="F")


def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def tonemap(c: np.ndarray, exposure: float = 1.0) -> np.ndarray:
    """ACES-ish filmic curve (Narkowicz), linear in -> linear out (0..1)."""
    x = c * exposure
    return np.clip((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0, 1).astype(F32)


def finish(cv: Canvas, lin: np.ndarray, grain: float = 0.012, vignette: float = 0.35, gray: bool = False) -> Image.Image:
    """linear rgb (0..1) -> sRGB 8-bit with vignette, grain and dither (no banding in smooth gradients)."""
    cx, cy = cv.aspect / 2, 0.5
    d = np.sqrt(((cv.x - cx) / cv.aspect) ** 2 + (cv.y - cy) ** 2) * 1.6
    vig = (1 - vignette * smoothstep(0.35, 1.15, d))
    lin = lin * (vig[..., None] if lin.ndim == 3 else vig)
    s = lin_to_srgb(lin)
    n = cv.rng.standard_normal(s.shape[:2]).astype(F32)
    if s.ndim == 3:
        s = s + grain * n[..., None]
    else:
        s = s + grain * n
    s = s + (cv.rng.random(s.shape, dtype=F32) - 0.5) / 255.0  # dither
    arr = np.clip(np.round(s * 255), 0, 255).astype(np.uint8)
    return Image.fromarray(arr, mode="L" if gray else "RGB")


def disc(cv: Canvas, layer: np.ndarray, cx: float, cy: float, r: float, color: np.ndarray, soft: float = 0.06,
         rim: float = 0.25, texture: float = 0.0):
    """Additive soft bokeh disc (units: fractions of height)."""
    pr = r * cv.h
    ext = 1.0 + soft * 0.3 + 0.08 + 2.0 / max(pr, 1.0)      # bbox covers the whole soft edge
    x0, x1 = int(max(0, (cx - r * ext) * cv.h)), int(min(cv.w, (cx + r * ext) * cv.h + 1))
    y0, y1 = int(max(0, (cy - r * ext) * cv.h)), int(min(cv.h, (cy + r * ext) * cv.h + 1))
    if x0 >= x1 or y0 >= y1:
        return
    ys, xs = np.mgrid[y0:y1, x0:x1].astype(F32)
    d = np.sqrt((xs + 0.5 - cx * cv.h) ** 2 + (ys + 0.5 - cy * cv.h) ** 2) / max(pr, 1e-3)
    edge = 1 - smoothstep(1 - soft, 1 + soft * 0.3, d)
    body = edge * (1 - rim + rim * smoothstep(0.55, 0.98, d))
    if texture:
        body *= 1 - texture * 0.5 * (1 + np.sin(d * 23.0 + cx * 50))
    layer[y0:y1, x0:x1] += body[..., None] * color


# ------------------------------------------------------------------------------------- scenes
def splat(cv: Canvas, acc: np.ndarray, px: np.ndarray, py: np.ndarray, col: np.ndarray) -> None:
    """Additively splat points (pixel coords) with per-point color (N,3) into acc (bilinear)."""
    ok = (px >= 0) & (py >= 0) & (px < cv.w - 1) & (py < cv.h - 1)
    px, py, col = px[ok], py[ok], col[ok]
    x0, y0 = px.astype(np.int64), py.astype(np.int64)
    fx, fy = (px - x0)[:, None], (py - y0)[:, None]
    flat = acc.reshape(-1, 3)
    for dx, dy, wgt in ((0, 0, (1 - fx) * (1 - fy)), (1, 0, fx * (1 - fy)), (0, 1, (1 - fx) * fy), (1, 1, fx * fy)):
        np.add.at(flat, (y0 + dy) * cv.w + (x0 + dx), col * wgt)


def ribbon(cv: Canvas, acc: np.ndarray, palette: list[str], strands: int, path, width, twist, seed: int,
           gain: float = 1.0, density: float = 1.4, hue_along: bool = False) -> None:
    """Silk ribbon of light: `strands` thin lines spread across a twisting width, rainbow across it."""
    rng = np.random.default_rng(seed)
    n = int(cv.w * density * 1.6)
    t = np.linspace(0, 1, n, dtype=F32)
    x, y = path(t)
    dx, dy = np.gradient(x), np.gradient(y)
    nl = np.sqrt(dx * dx + dy * dy) + 1e-9
    nx, ny = -dy / nl, dx / nl
    wid = width(t) * np.cos(twist(t))
    cols = np.stack([L(c) for c in palette])
    env_ = smoothstep(0.0, 0.18, t) * smoothstep(1.0, 0.8, t)
    for k in range(strands):
        u = k / max(1, strands - 1)
        o = (u - 0.5) * wid + rng.normal(0, 0.0012, n).astype(F32).cumsum() * 0.02
        sx = (x + nx * o) * cv.h
        sy = (y + ny * o) * cv.h
        pos = (t if hue_along else np.full_like(t, u)) * (len(palette) - 1)
        i0 = np.clip(pos.astype(int), 0, len(palette) - 2)
        f = (pos - i0)[:, None]
        col = cols[i0] * (1 - f) + cols[i0 + 1] * f
        shimmer = 0.55 + 0.45 * np.sin(t * (40 + 30 * rng.random()) + rng.random() * 6.28) ** 2
        w = (env_ * shimmer * gain * (0.5 + rng.random()))[:, None] / (density * 1.6)
        splat(cv, acc, sx, sy, col * w * (cv.h / 1080))


def golden_era(cv: Canvas) -> Image.Image:
    """Night drive: a twisting ribbon of rainbow light-silk across a deep night, gold bokeh behind it."""
    rng = cv.rng
    A = cv.aspect
    t = cv.y[..., None]
    img = L("#03050b") * (1 - t) + L("#0b1022") * t
    img = img + np.exp(-(((cv.x - A * 0.62) / 0.9) ** 2 + ((cv.y - 0.62) / 0.35) ** 2))[..., None] * L("#24170e") * 0.8
    haze = cv.noise(2.5, 1, octaves=4)
    img = img + (haze ** 3)[..., None] * L("#1a1430") * 0.5
    # restrained bokeh: few, soft, mostly gold, mostly upper right / far
    bok = cv.zeros()
    golds = ["#ffb347", "#ffcf6b", "#ff9a3c", "#ffe29a"]
    rainbow = ["#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"]
    for i in range(48):
        depth = rng.random()
        r = 0.014 + 0.07 * (1 - depth) ** 2
        cx = A * (0.3 + 0.75 * rng.random() ** 0.7)
        cy = 0.14 + 0.46 * rng.random()
        col = L(golds[rng.integers(4)]) if rng.random() < 0.8 else L(rainbow[rng.integers(7)])
        inten = (0.05 + 0.16 * rng.random()) * (0.4 + 0.6 * depth)
        disc(cv, bok, cx, cy, r, col * inten, soft=0.15 + 0.3 * (1 - depth), rim=0.3, texture=0.0)
    bok = cv.blur(bok, 0.003)
    img = img + bok + cv.blur(bok, 0.04) * 0.3
    # the ribbon
    acc = cv.zeros()
    def path(tt):
        x = A * (-0.08 + 1.16 * tt)
        y = 0.70 - 0.22 * tt + 0.085 * np.sin(2 * np.pi * (0.9 * tt + 0.15)) + 0.03 * np.sin(2 * np.pi * (2.1 * tt + 0.6))
        return x.astype(F32), y.astype(F32)
    ribbon(cv, acc, rainbow, 46, path, lambda tt: 0.085 + 0.03 * np.sin(6.0 * tt), lambda tt: 2 * np.pi * (0.75 * tt + 0.1),
           seed=11, gain=0.42)
    def path2(tt):
        x = A * (-0.05 + 1.1 * tt)
        y = 0.80 - 0.18 * tt + 0.06 * np.sin(2 * np.pi * (1.1 * tt + 0.55))
        return x.astype(F32), y.astype(F32)
    ribbon(cv, acc, golds + golds[::-1], 18, path2, lambda tt: 0.05 + 0.0 * tt, lambda tt: 2 * np.pi * (0.5 * tt + 0.3),
           seed=12, gain=0.22)
    core = cv.blur(acc, 0.0007)
    img = img + core * 1.5 + cv.blur(acc, 0.005) * 1.1 + cv.blur(acc, 0.025) * 0.8 + cv.blur(acc, 0.1) * 0.55
    # dust sparkles along the ribbon
    sp = cv.zeros()
    for i in range(140):
        tt = rng.random() ** 0.8
        x, y = path(np.array([tt], dtype=F32))
        disc(cv, sp, float(x[0]) + rng.normal(0, 0.04), float(y[0]) + rng.normal(0, 0.045), 0.0012 + 0.0022 * rng.random(),
             L(golds[rng.integers(4)]) * (0.25 + 0.8 * rng.random()), soft=0.7, rim=0)
    img = img + sp + cv.blur(sp, 0.004) * 2
    return finish(cv, tonemap(img, 1.15), grain=0.012, vignette=0.5)


def _hstreak(img: Image.Image, length: float) -> Image.Image:
    w, h = img.size
    small = img.resize((max(1, int(w / max(1, length / 16))), h), Image.BOX)
    return small.resize((w, h), Image.BICUBIC)


def _bricks(cv: Canvas, horizon: float) -> np.ndarray:
    """Perspective brick pavement intensity (0..1) below the horizon."""
    depth = np.clip(cv.y - horizon, 1e-3, None)
    z = 0.09 / depth                                   # distance
    gx = (cv.x - cv.aspect / 2) * z * 3.0
    row = np.floor(z * 3.0)
    gx = gx + 0.5 * (row % 2)
    fx = gx - np.floor(gx)
    fz = z * 3.0 - row
    line = np.minimum(smoothstep(0.0, 0.06, fx) * smoothstep(1.0, 0.94, fx), smoothstep(0.0, 0.08, fz) * smoothstep(1.0, 0.92, fz))
    tex = cv.noise(80, 9) * 0.5 + 0.5
    far = smoothstep(0.0, 0.08, depth)
    return (line * tex * far).astype(F32)


def noise1d(n_out: int, cells: float, seed: int, octaves: int = 1, gain: float = 0.5) -> np.ndarray:
    """Smooth 1-D value noise / fBm in [0,1] (bicubic upsampling), length n_out, `cells` features."""
    rng = np.random.default_rng(seed)
    out = np.zeros(n_out, dtype=F32)
    amp, tot, c = 1.0, 0.0, cells
    for _ in range(octaves):
        n = max(4, int(c) + 4)
        pts = rng.random((1, n)).astype(F32)
        up = np.asarray(Image.fromarray(pts, mode="F").resize((int(n_out * n / max(c, 1)), 1), Image.BICUBIC), dtype=F32)[0]
        off = int(rng.integers(0, max(1, len(up) - n_out)))
        out += amp * up[off:off + n_out]
        tot += amp
        amp *= gain
        c *= 2.0
    return out / tot


def ridge(cv: Canvas, base: float, amp: float, cells: float, seed: int, octaves: int = 5, sharp: float = 0.0) -> np.ndarray:
    """Mountain ridgeline y(x) (fraction of height), one value per column. sharp>0 = ridged peaks."""
    y = noise1d(cv.w, cells * cv.aspect, seed, octaves)
    if sharp:
        y2 = 1 - np.abs(2 * noise1d(cv.w, cells * cv.aspect * 1.3, seed + 1, octaves) - 1)
        y = y * (1 - sharp) + y2 * sharp
    return (base - amp * (y - y.min()) / (np.ptp(y) + 1e-6)).astype(F32)


def sunset_cruise(cv: Canvas) -> Image.Image:
    """Retro sunset: sliced sun, synth mountains with rim light, neon perspective grid, pearl haze."""
    rng = cv.rng
    A = cv.aspect
    hz = 0.635
    sky_t = np.clip(cv.y / hz, 0, 1)[..., None]
    stops = [(0.0, "#0c0420"), (0.35, "#2a0c4e"), (0.62, "#7a1a7c"), (0.82, "#e0407a"), (1.0, "#ff9a5a")]
    sky = np.zeros((cv.h, cv.w, 3), dtype=F32)
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
        m = ((sky_t >= t0) & (sky_t <= t1)).astype(F32)
        f = np.clip((sky_t - t0) / (t1 - t0), 0, 1)
        sky += m * (L(c0) * (1 - f) + L(c1) * f)
    sky = sky / np.maximum(1, ((sky_t == 0.35) | (sky_t == 0.62) | (sky_t == 0.82)).astype(F32))
    # stars (upper sky)
    st = cv.zeros()
    for i in range(700):
        y = rng.random() ** 1.7 * hz * 0.75
        disc(cv, st, rng.random() * A, y, 0.0007 + 0.0012 * rng.random() ** 3,
             L("#fff0ff") * (0.2 + rng.random() ** 2 * 1.4) * (1 - y / hz), soft=0.8, rim=0)
    sky += st + cv.blur(st, 0.002) * 0.8
    # sun
    sx, sy, sr = A * 0.5, 0.43, 0.215
    d = np.sqrt((cv.x - sx) ** 2 + (cv.y - sy) ** 2)
    v = np.clip((cv.y - (sy - sr)) / (2 * sr), 0, 1)
    sun_col = np.where(v[..., None] < 0.5, L("#fff27a") * (1 - v[..., None] * 2) + L("#ffa23c") * (v[..., None] * 2),
                       L("#ffa23c") * (2 - v[..., None] * 2) + L("#ff2f8a") * (v[..., None] * 2 - 1))
    inside = 1 - smoothstep(sr - 0.0015, sr + 0.0015, d)
    # slices: gaps grow toward the bottom
    k = np.clip((cv.y - (sy - 0.02)) / (sr + 0.02), 0, 1)
    band = (cv.y - sy) * 34.0
    gap = k ** 1.3 * 0.62
    cut = smoothstep(gap - 0.03, gap + 0.03, np.abs(band - np.round(band)) * 2) * (k > 0.02) + (k <= 0.02)
    sun = inside * cut
    glow = np.exp(-np.clip(d - sr, 0, None) / 0.07) * (1 - inside)
    sky = sky * (1 - sun[..., None]) + sun[..., None] * sun_col * 2.2 + glow[..., None] * L("#ff5a9a") * 0.55
    # mountains: far (purple) and near (dark), rim light on ridges
    img = sky
    for base, amp, cells, seed, col, rim_col, rim_w in ((hz, 0.13, 3.5, 21, "#3a1460", "#ff71ce", 0.0025),
                                                          (hz, 0.075, 5.0, 22, "#12062a", "#01cdfe", 0.0018)):
        r = ridge(cv, base + 0.002, amp, cells, seed)
        # keep the sun visible in a central valley
        valley = np.exp(-((np.linspace(0, A, cv.w) - sx) / 0.32) ** 2).astype(F32)
        r = r + (base - r) * valley * 0.82
        below = cv.y >= r[None, :]
        shade = smoothstep(0, 0.12, cv.y - r[None, :])
        mcol = L(col) * (1.2 - 0.6 * shade[..., None])
        img = np.where(below[..., None], mcol, img)
        rim = np.exp(-np.abs(cv.y - r[None, :]) / rim_w) * (cv.y >= r[None, :] - 0.004)
        img = img + rim[..., None] * L(rim_col) * 0.9 + cv.blur(rim[..., None] * L(rim_col), 0.004) * 0.6
    # floor + grid
    below = cv.y > hz
    depth = np.clip(cv.y - hz, 1e-4, None)
    z = 0.06 / depth
    floor = L("#07020f") + L("#3a0c40") * np.exp(-depth / 0.02)[..., None]
    gx = (cv.x - sx) * 1.7 / depth
    gz = 0.95 / depth
    def gline(u, w):
        fw = np.abs(np.gradient(u, axis=1)) + np.abs(np.gradient(u, axis=0)) + 1e-6
        dd = np.abs(u - np.round(u)) / fw
        return np.clip(1 - dd / w, 0, 1)
    lines = np.maximum(gline(gx, 1.1), gline(gz, 1.1)) * smoothstep(0.004, 0.07, depth)
    lines *= (0.3 + 0.7 * smoothstep(0.0, 0.25, depth))
    grid_col = L("#ff3fb4") * (1 - smoothstep(0.0, 0.35, depth))[..., None] + L("#24d8ff") * smoothstep(0.0, 0.35, depth)[..., None]
    gl = lines[..., None] * grid_col
    floor = floor + gl * 1.3 + cv.blur(gl, 0.003) * 1.2 + cv.blur(gl, 0.015) * 0.45
    # sun reflection on the floor
    refl = np.exp(-((cv.x - sx) / 0.16) ** 2) * np.exp(-depth / 0.12) * (0.6 + 0.4 * np.sin(depth * 400) ** 2)
    floor = floor + refl[..., None] * L("#ff6a9a") * 0.35
    img = np.where(below[..., None], floor, img)
    # horizon line + pearl haze
    hl_ = np.exp(-np.abs(cv.y - hz) / 0.0025)
    img = img + hl_[..., None] * L("#ffd0f0") * 1.2 + cv.blur(hl_[..., None] * L("#ff71ce"), 0.01) * 1.2
    haze = np.exp(-((cv.y - hz) / 0.035) ** 2)[..., None] * L("#ff71ce") * 0.12
    img = img + haze
    # subtle scanlines
    scan = 1 - 0.06 * (np.sin(cv.y * cv.h * np.pi / 2.0) ** 2) * (cv.h / 2160 + 0.5)
    return finish(cv, tonemap(img * scan[..., None], 1.1), grain=0.012, vignette=0.4)


def voronoi(cv: Canvas, px: np.ndarray, py: np.ndarray, cell: float, seed: int):
    """Jittered-grid Voronoi at pixel coords: -> (F1, F2, cell id hash) in cell units."""
    rng = np.random.default_rng(seed)
    gx, gy = px / cell, py / cell
    ix, iy = np.floor(gx).astype(np.int64), np.floor(gy).astype(np.int64)
    T = 512
    jit = rng.random((T, T, 2)).astype(F32)
    f1 = np.full(px.shape, 9.0, dtype=F32)
    f2 = np.full(px.shape, 9.0, dtype=F32)
    idv = np.zeros(px.shape, dtype=F32)
    id2 = np.zeros(px.shape, dtype=F32)
    hashv = rng.random((T, T)).astype(F32)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            cx, cy = ix + dx, iy + dy
            j = jit[cy % T, cx % T]
            fx = cx + 0.1 + 0.8 * j[..., 0] - gx
            fy = cy + 0.1 + 0.8 * j[..., 1] - gy
            d = np.sqrt(fx * fx + fy * fy)
            h = hashv[cy % T, cx % T]
            closer = d < f1
            second = (~closer) & (d < f2)
            id2 = np.where(closer, idv, np.where(second, h, id2))
            f2 = np.where(closer, f1, np.minimum(f2, d))
            idv = np.where(closer, h, idv)
            f1 = np.minimum(f1, d)
    voronoi.id2 = id2
    return f1, f2, idv


def hellfire(cv: Canvas) -> Image.Image:
    """Macro lava crust: dark basalt plates, molten cracks along a river of heat, green hellfire seeping
    through a few seams, smoke and embers rising."""
    rng = cv.rng
    A = cv.aspect
    # organic warp of the plate pattern
    wx = (cv.noise(3, 1, octaves=3) - 0.5) * 0.13 + (cv.noise(7, 13, octaves=2) - 0.5) * 0.05 + (cv.noise(20, 11, octaves=2) - 0.5) * 0.016
    wy = (cv.noise(3, 2, octaves=3) - 0.5) * 0.13 + (cv.noise(7, 14, octaves=2) - 0.5) * 0.05 + (cv.noise(20, 12, octaves=2) - 0.5) * 0.016
    px, py = (cv.x + wx) * cv.h, (cv.y + wy) * cv.h
    f1, f2, cid = voronoi(cv, px, py, 0.085 * cv.h, 3)
    cid2 = voronoi.id2
    lo, hi = np.minimum(cid, cid2), np.maximum(cid, cid2)
    eid = np.mod(np.sin(lo * 127.1 + hi * 311.7) * 43758.5453, 1.0).astype(F32)   # one random value per crack
    g1, g2, _ = voronoi(cv, px * 2.3 + 77, py * 2.3 + 13, 0.085 * cv.h, 4)   # sub-cracks
    edge = f2 - f1
    sub = g2 - g1
    # heat: a diagonal river from bottom-left to the right, plus noise
    river = np.exp(-((cv.y - (0.92 - 0.55 * (cv.x / A) + 0.08 * np.sin(cv.x * 3.2))) / 0.22) ** 2)
    heat = np.clip(river * 0.9 + (cv.noise(2.2, 5, octaves=4) - 0.45) * 0.9, 0, 1)
    heat = heat * (0.55 + 0.45 * cv.noise(8, 6, octaves=2))
    # crack glow: width and brightness grow with heat
    w = (0.012 + 0.06 * heat ** 1.5) * (0.4 + 1.3 * eid ** 2)
    crack = np.exp(-edge / w) * heat ** 0.8 * (0.6 + 0.6 * eid)
    crack += np.exp(-sub / (0.012 + 0.02 * heat)) * heat ** 2 * 0.45
    molten = smoothstep(0.62, 0.95, heat) * (1 - smoothstep(0.0, 0.55, f1)) * 0.35   # plates melting in the hottest spots
    # green hellfire: a few seams
    gzone = 0.25 + 0.75 * np.exp(-(((cv.x - A * 0.72) / 0.5) ** 2 + ((cv.y - 0.4) / 0.3) ** 2))
    gmask = (eid < 0.2 * gzone).astype(F32) * smoothstep(0.0, 0.25, 0.25 - edge) + 0 * edge
    gmask = cv.blur(gmask, 0.002)
    t_ = np.clip(crack + molten, 0, 2.5)
    fire = L("#3a0202")[None, None, :] * np.clip(t_ * 3, 0, 1)[..., None] \
        + L("#ff2a06") * np.clip(t_ * 1.6 - 0.15, 0, 1)[..., None] \
        + L("#ff8a1a") * np.clip(t_ * 1.4 - 0.7, 0, 1)[..., None] \
        + L("#ffe08a") * np.clip(t_ - 1.1, 0, 1)[..., None]
    green = L("#14ff4e")[None, None, :] * np.clip(t_ * 1.5, 0, 1.2)[..., None] + L("#d6ff7a") * np.clip(t_ - 0.9, 0, 1)[..., None]
    lava = fire * (1 - gmask[..., None]) + green * gmask[..., None] * 1.15
    # basalt plates: domed, textured, faintly lit by the cracks
    dome = np.clip(1 - f1 / 0.8, 0, 1)
    tex = cv.noise(110, 8, octaves=4)
    ridged = 1 - np.abs(2 * cv.noise(30, 15, octaves=4) - 1)
    rock = L("#2c211e") * (0.3 + 0.9 * dome[..., None] ** 0.7) * (0.3 + 1.2 * tex[..., None] ** 1.5) * (0.6 + 0.6 * ridged[..., None] ** 3)
    rock = rock * (0.75 + 0.5 * cid[..., None])
    lip = np.exp(-edge / 0.05) * (1 - np.exp(-edge / 0.012))           # raised crust lip next to each crack
    light = cv.blur(lava, 0.01)
    img = rock + rock * light * 9.0 + lip[..., None] * light * 1.2 + lava * 1.4 + light * 0.7 + cv.blur(lava, 0.05) * 0.5
    # smoke drifting up over the top, darkening it
    smoke = cv.noise(2.0, 9, octaves=5)
    top = 1 - smoothstep(0.0, 0.55, cv.y)
    img = img * (1 - 0.65 * top[..., None] * smoke[..., None])
    img = img + (smoke * top)[..., None] * L("#2a0604") * 0.25
    # embers: fewer, elongated upward, mostly orange, a few green
    em = cv.zeros()
    for i in range(150):
        x, y = rng.random() * A, rng.random() ** 0.8
        col = L("#ff7a1a") if rng.random() < 0.85 else L("#5dff7a")
        b = (0.4 + 1.6 * rng.random() ** 3)
        r0 = 0.0009 + 0.0012 * rng.random()
        drift = rng.normal(0, 0.0004)
        for k in range(14):
            disc(cv, em, x + k * drift, y + k * 0.0009, r0 * (1 - k / 16), col * b * (1 - k / 14) ** 1.5 * 0.5, soft=0.7, rim=0)
    img = img + em + cv.blur(em, 0.004) * 1.2
    return finish(cv, tonemap(img, 1.1), grain=0.014, vignette=0.55)


def brain_freeze(cv: Canvas) -> Image.Image:
    """Aurora ribbons over black-ice mountains, mirrored and smeared in a frozen lake."""
    rng = cv.rng
    A = cv.aspect
    hz = 0.70
    t = np.clip(cv.y / hz, 0, 1)[..., None]
    sky = L("#020409") * (1 - t) + L("#081626") * t
    band = np.exp(-((cv.y - (0.12 + 0.3 * cv.x / A)) / 0.1) ** 2) * cv.noise(5, 31, octaves=5) ** 2
    sky += band[..., None] * L("#1c2a48") * 0.6
    st = cv.zeros()
    for i in range(1400):
        y = rng.random() * hz
        disc(cv, st, rng.random() * A, y, 0.0005 + 0.001 * rng.random() ** 4,
             L("#e8f4ff") * (0.12 + rng.random() ** 3 * 1.5), soft=0.8, rim=0)
    sky += st + cv.blur(st, 0.0015) * 0.5
    # aurora ribbons
    aur = cv.zeros()
    xs = np.linspace(0, A, cv.w, dtype=F32)
    for k, (yb, amp, ph, inten, hmax) in enumerate(((0.42, 0.09, 0.4, 1.0, 0.13), (0.28, 0.06, 2.3, 0.45, 0.09))):
        yc = yb + amp * np.sin(2 * np.pi * (0.55 * xs / A) + ph) + 0.035 * np.sin(2 * np.pi * (1.7 * xs / A) + 2 * ph) \
            + 0.04 * (noise1d(cv.w, 4, 90 + k, 3) - 0.5)
        yc = yc.astype(F32)
        hgt = (0.025 + hmax * noise1d(cv.w, 3, 95 + k, 2) ** 1.5).astype(F32)
        rays = noise1d(cv.w, 160, 100 + k, 2) ** 2 * 0.7 + 0.3 * noise1d(cv.w, 40, 105 + k, 1)
        env_ = smoothstep(0.0, 0.3, noise1d(cv.w, 3.0, 110 + k, 2) - 0.32)          # gaps along the ribbon
        slope = np.abs(np.gradient(yc) * cv.w / A)
        fold = 1 + 1.5 * np.clip(slope - 0.15, 0, 2)
        dy = cv.y - yc[None, :]
        lower = np.exp(-np.clip(dy, 0, None) / 0.0045)
        upper = np.exp(-np.clip(-dy, 0, None) / hgt[None, :])
        curtain = lower * upper * (rays * env_ * fold * inten)[None, :]
        h = np.clip(-dy / (hgt[None, :] * 2.2), 0, 1)
        col = L("#38ffb0")[None, None, :] * (1 - smoothstep(0.0, 0.5, h))[..., None] \
            + L("#3cc8ff") * (smoothstep(0.15, 0.55, h) * (1 - smoothstep(0.55, 0.95, h)))[..., None] \
            + L("#9b7dff") * smoothstep(0.5, 1.0, h)[..., None]
        aur += curtain[..., None] * col
    aur = cv.blur(aur, 0.0012)
    sky = sky + aur * 1.7 + cv.blur(aur, 0.012) * 0.9 + cv.blur(aur, 0.06) * 0.45
    # mountains: far (bluish, hazy) and near (black), snow on the upper lit faces
    img = sky
    for (amp, cells, seed, col, snow_amt, sharp) in ((0.19, 1.6, 51, "#0d1828", 0.9, 0.6), (0.10, 2.6, 52, "#03060b", 0.35, 0.5)):
        r = ridge(cv, hz, amp, cells, seed, octaves=6, sharp=sharp)
        below = cv.y >= r[None, :]
        depthm = np.clip(cv.y - r[None, :], 0, None)
        k_ = np.exp(-0.5 * (np.linspace(-3, 3, max(7, int(cv.w * 0.08) | 1))) ** 2)
        rs = np.convolve(np.pad(r, len(k_), mode="edge"), k_ / k_.sum(), mode="same")[len(k_):-len(k_)]
        slope = np.gradient(rs) * cv.w / A                  # dy/dx: <0 = rising to the right
        lit = (smoothstep(-0.3, 0.4, -slope)[None, :] * 0.7 + 0.3)
        # gullies running diagonally down the faces (sheared ridged noise), not per-column stripes
        gfield = 1 - np.abs(2 * cv.noise(9, seed + 7, octaves=4) - 1)
        gul = cv.sample(gfield, (cv.x + 0.9 * depthm * np.sign(slope + 1e-6)[None, :]) * cv.h, (r[None, :] + depthm * 0.25) * cv.h)
        snow = np.exp(-depthm / (0.025 + 0.06 * gul ** 2)) * lit * snow_amt
        mcol = L(col) * (1 + 0.6 * np.exp(-depthm / 0.08))[..., None] + snow[..., None] * L("#7fa6cc") * 0.55
        img = np.where(below[..., None], mcol, img)
        rim = np.exp(-np.abs(cv.y - r[None, :]) / 0.0012) * below
        img = img + rim[..., None] * L("#6fd6ff") * 0.12
    # frozen lake: mirror, vertical smear, ice sheen
    lake = cv.y > hz
    src = np.clip(2 * hz - cv.y, 0, hz)
    wob = (noise1d(cv.h, 300, 61, 1)[:, None] - 0.5) * 0.004
    mir = cv.sample(img, (cv.x + wob) * cv.h, src * cv.h)
    smear = np.stack([np.asarray(Image.fromarray(np.ascontiguousarray(mir[..., c], dtype=F32), mode="F")
                                 .resize((cv.w, max(1, cv.h // 18)), Image.BOX).resize((cv.w, cv.h), Image.BICUBIC), dtype=F32)
                      for c in range(3)], -1)
    fade = np.exp(-(cv.y - hz) / 0.3)[..., None]
    sheen = cv.noise(3, 64, octaves=3)
    streak = np.asarray(Image.fromarray(cv.noise(40, 65, octaves=2), mode="F").resize((cv.w // 30, cv.h), Image.BOX)
                        .resize((cv.w, cv.h), Image.BICUBIC), dtype=F32)
    ice = L("#050b14") + (sheen * streak)[..., None] * L("#12243c") * 0.5
    lakec = (mir * 0.35 + smear * 0.35) * fade + ice
    img = np.where(lake[..., None], lakec, img)
    shore = np.exp(-np.abs(cv.y - hz) / 0.0015)
    img = img + shore[..., None] * L("#8fe3ff") * 0.18
    return finish(cv, tonemap(img, 1.3), grain=0.011, vignette=0.45)


def _glyph_font(px: int):
    for p in ("/usr/share/fonts/noto-cjk/NotoSansCJK-Medium.ttc", "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
              "/usr/share/fonts/noto/NotoSansMono-Bold.ttf", "/usr/share/fonts/TTF/DejaVuSansMono.ttf"):
        try:
            return ImageFont.truetype(p, px, index=0) if p.endswith(".ttc") else ImageFont.truetype(p, px)
        except OSError:
            continue
    return ImageFont.load_default()


def root_access(cv: Canvas) -> Image.Image:
    """Glyph rain in three depths over green phosphor, CRT scanlines and bloom."""
    rng = cv.rng
    glyphs = [chr(c) for c in range(0xFF66, 0xFF9D)] + list("0123456789Z:・.=*+-<>|")
    img = np.zeros((cv.h, cv.w, 3), dtype=F32)
    t = cv.y[..., None]
    img += L("#010603") * (1 - t) + L("#02140a") * t
    img += (cv.noise(2, 71, octaves=3) ** 2)[..., None] * L("#03240f") * 0.6
    for layer, (size, dens, bright, blur, trail) in enumerate(((0.016, 0.7, 0.22, 0.0012, 18), (0.024, 0.42, 0.5, 0.0005, 22), (0.036, 0.22, 1.0, 0.0, 26))):
        px = max(6, int(size * cv.h))
        font = _glyph_font(px)
        mask = Image.new("L", (cv.w, cv.h), 0)
        heads = Image.new("L", (cv.w, cv.h), 0)
        dr, dh = ImageDraw.Draw(mask), ImageDraw.Draw(heads)
        ncol = int(cv.w / (px * 0.95))
        for c in range(ncol):
            if rng.random() > dens:
                continue
            x = int(c * px * 0.95 + rng.normal(0, px * 0.05))
            for _s in range(1 + int(rng.random() * 1.6)):
                head = rng.random() * (cv.h + px * trail) - px * 2
                length = int(trail * (0.5 + rng.random()))
                for j in range(length):
                    y = int(head - j * px * 1.05)
                    if y < -px or y > cv.h:
                        continue
                    a = (1 - j / length) ** 1.6
                    g = glyphs[rng.integers(len(glyphs))]
                    (dh if j == 0 else dr).text((x, y), g, fill=int(255 * (1.0 if j == 0 else a * (0.55 + 0.45 * rng.random()))), font=font)
        m = np.asarray(mask, dtype=F32) / 255
        h = np.asarray(heads, dtype=F32) / 255
        if blur:
            m = cv.blur(m, blur)
            h = cv.blur(h, blur)
        lay = m[..., None] * L("#00ff55") * bright + h[..., None] * L("#d8ffe6") * bright * 1.6
        img += lay + cv.blur(lay, 0.004) * 0.9 + cv.blur(lay, 0.02) * 0.35
    scan = 1 - 0.12 * (np.sin(cv.y * cv.h * np.pi / 3.0) ** 2)
    img = img * scan[..., None]
    return finish(cv, tonemap(img, 1.2), grain=0.014, vignette=0.55)


def business(cv: Canvas) -> Image.Image:
    """Topographic contours in exact grays (R=G=B): a quiet map, index lines every fifth, soft relief."""
    h = cv.noise(1.6, 81, octaves=6, gain=0.48)
    h = cv.blur(h, 0.003)
    N = 34.0
    u = h * N
    gy, gx = np.gradient(u)
    fw = np.sqrt(gx * gx + gy * gy) + 1e-6
    dist = np.abs(u - np.round(u)) / fw
    k = cv.h / 1080.0                                   # line widths scale with the resolution
    line = np.clip(1.2 - dist / (0.9 * k), 0, 1)
    idx = (np.round(u) % 5 == 0)
    line5 = np.clip(1.6 - dist / (1.3 * k), 0, 1) * idx
    # hillshade from the height field (light from the top-left), very low contrast
    hy, hx = np.gradient(h * 60)
    shade = np.clip(0.5 + (-hx * 0.7 - hy * 0.7) * 0.6, 0, 1)
    base = 0.0095 + 0.004 * shade + 0.003 * (1 - cv.y)
    g = base + line * 0.013 + line5 * 0.026
    img = np.repeat(g[..., None], 1, axis=-1)[..., 0]
    out = finish(cv, img, grain=0.008, vignette=0.25, gray=True)
    return out


SCENES = {"golden-era": golden_era, "sunset-cruise": sunset_cruise, "hellfire": hellfire,
          "brain-freeze": brain_freeze, "root-access": root_access, "business": business}


def render(deck: str, w: int, h: int, seed: int) -> Image.Image:
    cv = Canvas(w, h, seed)
    return SCENES[deck](cv)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("deck", help="deck name or 'all'")
    p.add_argument("--size", default="3840x2160")
    p.add_argument("--out")
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--preview", action="store_true", help="1280x720 into $TMPDIR/wallgen/")
    a = p.parse_args(argv)
    w, h = (1280, 720) if a.preview else map(int, a.size.lower().split("x"))
    decks = list(SCENES) if a.deck == "all" else [a.deck]
    root = Path(__file__).resolve().parents[1] / "decks"
    for d in decks:
        img = render(d, w, h, a.seed)
        if a.preview:
            out = Path(os.environ.get("TMPDIR", "/tmp")) / "wallgen" / f"{d}.png"
        else:
            out = Path(a.out) if a.out and len(decks) == 1 else root / d / "wallpaper.jpg"
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.suffix.lower() in (".jpg", ".jpeg"):
            img.save(out, quality=92, subsampling=0, optimize=True, progressive=True)
        else:
            img.save(out)
        print(f"{d}: {out} ({out.stat().st_size // 1024} KiB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
