#!/usr/bin/env python3
"""Zalgo's wallpapers: one signal, falling apart and coming back, around a seamless loop of panels.

    wallzalgo.py [--panels 4] [--size 3840x2160] [--preview] [--only K]   panels into decks/zalgo/
    wallzalgo.py sheet                                                     strip + cube corners into shots/
    wallzalgo.py card                                                      decks/zalgo/preview.webp (+ the badge)
    wallzalgo.py seams                                                     mean difference across each seam

The world (house style: near-black field, one luminous hero, emissive lines, bloom, filmic tonemap, grain,
vignette, subtle scanlines): a carrier of nine neon traces in the deck's colors, two of them carrying a
bitstream, over a violet haze with sparse square glints ("digital bokeh"). Panel k covers world x in
[k*A, (k+1)*A) (A = width/height); the loop is N*A long and everything is a function of world (x, y) that is
periodic over the loop, so panel N flows back into panel 1 and any two neighbors meet without a seam (the
cube shows exactly those corners).

Corruption c(x) runs around the loop: c_min at panel 1's center (a clean signal with a hint of what is
coming), 1.0 opposite it (panel N/2+1), back down to c_min. Rising and falling halves differ: on the way down
fresh damage (tears, RGB split, sync roll) fades first and residue (bit-rot, frozen datamosh blocks) lingers.
Operators, all in world coordinates: sync roll with a blanking bar (broken vertical hold), scanline tearing,
datamosh streaks (light dragged along block motion vectors), RGB channel split, interlace combing, bit-rot
macroblocks, channel swaps, dead-pixel sparkle, and an on-screen-display caption per panel in Zalgo type
(longboard.zalgo, wide marks: Noto Sans Mono draws them). Still images only: nothing here moves.

numpy + PIL only; deterministic (no RNG state: every random choice is a hash of world cell coordinates).
Kept apart from tools/wallgen.py on purpose (self-contained, so these outputs stay reproducible from this
file alone).
"""
from __future__ import annotations

import argparse
import math
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

LB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LB / "lib"))
from longboard import zalgo as Z  # noqa: E402

F32 = np.float32
DECK = LB / "decks" / "zalgo"
PAL = ["#00e8ff", "#5f6bff", "#ff2bd6", "#ff3b5c"]          # the deck's palette.rainbow
C_MIN = 0.12
U0 = 0.125                                                   # loop phase of panel 1's center (N = 4)


# ------------------------------------------------------------------------------------------- color
def hexrgb(h: str) -> np.ndarray:
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)], dtype=F32)


def lin(h: str) -> np.ndarray:
    c = hexrgb(h)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4).astype(F32)


def to_srgb(c):
    c = np.clip(c, 0, None)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055).astype(F32)


def tonemap(c, exposure=1.0):
    x = c * exposure
    return np.clip((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0, 1).astype(F32)


def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def ramp(cols: list[np.ndarray], t):
    """Piecewise-linear palette lookup, t in [0, 1] (array) -> (..., 3)."""
    t = np.clip(np.asarray(t, dtype=F32), 0, 1) * (len(cols) - 1)
    i = np.clip(t.astype(np.int32), 0, len(cols) - 2)
    f = (t - i)[..., None]
    c = np.stack(cols)
    return c[i] * (1 - f) + c[i + 1] * f


# ------------------------------------------------------------------------------------------- hashing
def H(*ints, salt: int = 0) -> np.ndarray:
    """Uniform [0, 1) from integer arrays (stateless, deterministic, same on every machine)."""
    h = np.uint64(0x9E3779B97F4A7C15 ^ (salt * 0x632BE59BD9B4E019 & 0xFFFFFFFFFFFFFFFF))
    acc = np.full(np.broadcast(*ints).shape if len(ints) > 1 else np.shape(ints[0]), h, dtype=np.uint64)
    for k, a in enumerate(ints):
        a = np.asarray(a).astype(np.int64).astype(np.uint64)
        acc = (acc ^ (a + np.uint64(0x9E3779B97F4A7C15) + (acc << np.uint64(6)) + (acc >> np.uint64(2)))) \
            * np.uint64(0xBF58476D1CE4E5B9 + 2 * k)
        acc ^= acc >> np.uint64(31)
    acc = (acc ^ (acc >> np.uint64(29))) * np.uint64(0x94D049BB133111EB)
    acc ^= acc >> np.uint64(32)
    return ((acc >> np.uint64(40)).astype(np.float64) / float(1 << 24)).astype(F32)


class World:
    """Loop geometry: N panels of aspect A; P = N*A world units around."""

    def __init__(self, n: int, aspect: float):
        self.N, self.A = n, aspect
        self.P = n * aspect

    def cells(self, size: float) -> tuple[int, float]:
        """A periodic grid along x: (number of cells around the loop, exact cell width) close to `size`."""
        n = max(1, round(self.P / size))
        return n, self.P / n

    def ix(self, X, size: float, phase: float = 0.37) -> np.ndarray:
        """Cell index of a periodic grid. The phase keeps cell edges off the panel seams (the cube corners):
        a tear or a slice that changes exactly at a corner would look like a seam."""
        n, w = self.cells(size)
        return np.floor(X / w + phase).astype(np.int64) % n

    def u(self, X):
        return np.mod(X / self.P, 1.0).astype(F32)

    def corruption(self, X):
        """c in [C_MIN, 1] and rising r in [0, 1] (1 = getting worse, 0 = recovering), periodic over the loop."""
        u = self.u(X)
        c = C_MIN + (1 - C_MIN) * np.sin(np.pi * (u - U0 * 4 / self.N)) ** 2
        r = 0.5 + 0.5 * np.sin(2 * np.pi * (u - U0 * 4 / self.N))
        return c.astype(F32), r.astype(F32)

    def noise(self, X, Y, cells: float, salt: int, octaves: int = 3, gain: float = 0.5):
        """Value noise, periodic in X over the loop."""
        out = np.zeros(np.broadcast(X, Y).shape, dtype=F32)
        amp, tot, c = 1.0, 0.0, cells
        for o in range(octaves):
            n = max(1, round(self.P * c))
            x = np.asarray(X, dtype=np.float64) * (n / self.P)
            y = np.asarray(Y, dtype=np.float64) * c
            x0, y0 = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
            fx, fy = (x - x0).astype(F32), (y - y0).astype(F32)
            fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
            a = H(x0 % n, y0, salt=salt * 16 + o)
            b = H((x0 + 1) % n, y0, salt=salt * 16 + o)
            cc = H(x0 % n, y0 + 1, salt=salt * 16 + o)
            d = H((x0 + 1) % n, y0 + 1, salt=salt * 16 + o)
            out += amp * ((a * (1 - fx) + b * fx) * (1 - fy) + (cc * (1 - fx) + d * fx) * fy)
            tot += amp
            amp *= gain
            c *= 2
        return out / tot


# ------------------------------------------------------------------------------------------- the clean signal
def carrier_y(w: World, X):
    """The carrier's center line: a slow periodic swell around the loop (integer frequencies = seamless)."""
    u = w.u(X)
    tau = 2 * np.pi
    return (0.655 + 0.048 * np.sin(tau * (2 * u + 0.10)) + 0.021 * np.sin(tau * (5 * u + 0.37))
            + 0.007 * np.sin(tau * (11 * u + 0.80))).astype(F32)


def clean(w: World, X, Y) -> np.ndarray:
    """The uncorrupted world at (X, Y) (linear rgb, unbounded)."""
    cols = [lin(c) for c in PAL]
    t = np.clip(Y, 0, 1)[..., None]
    img = lin("#030208") * (1 - t) + lin("#0b0716") * t
    haze = w.noise(X, Y, 1.6, 1, octaves=4)
    img = img + (haze ** 3)[..., None] * lin("#1c0f36") * 0.55
    img = img + (w.noise(X, Y, 3.5, 2, octaves=2) ** 4)[..., None] * lin("#06283a") * 0.35
    yc = carrier_y(w, X)
    # a soft phosphor floor under the carrier
    floor = np.exp(-((Y - yc - 0.05) / 0.16) ** 2)
    img = img + floor[..., None] * lin("#1a0a2e") * 0.35
    # nine traces; the middle one white-hot; two carry a bitstream
    u = w.u(X)
    sp = (0.0064 + 0.0024 * np.sin(2 * np.pi * (3 * u + 0.2))).astype(F32)
    dydx = (carrier_y(w, X + 1e-3) - carrier_y(w, X - 1e-3)) / 2e-3
    norm = 1.0 / np.sqrt(1 + dydx * dydx)
    nbit, _ = w.cells(1 / 64)
    bits = H(w.ix(X, 1 / 64), salt=77)
    bitpos = np.mod(X / (w.P / nbit), 1.0)
    for j in range(9):
        off = (j - 4) * sp
        d = (Y - (yc + off)) * norm
        col = ramp(cols, np.full_like(X, j / 8))
        if j == 4:
            col = col * 0.35 + 0.65 * np.array([1.0, 0.97, 1.0], dtype=F32)
        amp = 1.0 if j == 4 else 0.62 + 0.25 * math.cos(j)
        if j in (1, 7):   # data lines: dashes where the bit is set, soft ends
            dash = np.where(bits > 0.45, 1.0, 0.18) * (smoothstep(0.0, 0.12, bitpos) * smoothstep(1.0, 0.88, bitpos) * 0.85 + 0.15)
            amp = amp * dash
        core = np.exp(-(d / 0.00085) ** 2) * 1.5
        halo = np.exp(-(d / 0.0042) ** 2) * 0.22
        bloom = np.exp(-(d / 0.024) ** 2) * 0.045
        img = img + ((core + halo + bloom) * amp)[..., None] * col
    # square glints: "digital bokeh", one candidate per world cell
    cw = 0.085
    n, wcell = w.cells(cw)
    gx = np.floor(X / wcell).astype(np.int64)
    gy = np.floor(Y / cw).astype(np.int64)
    gxm = gx % n
    on = H(gxm, gy, salt=11) < 0.2
    cx = (gx + 0.2 + 0.6 * H(gxm, gy, salt=12)) * wcell
    cy = (gy + 0.2 + 0.6 * H(gxm, gy, salt=13)) * cw
    s = 0.0018 + 0.0055 * H(gxm, gy, salt=14) ** 2
    cheb = np.maximum(np.abs(X - cx), np.abs(Y - cy))
    body = smoothstep(s * 1.15, s * 0.85, cheb)
    glow = np.exp(-(cheb / (s * 3.0)) ** 2) * 0.12
    gcol = ramp(cols, H(gxm, gy, salt=15))
    gint = (0.12 + 0.42 * H(gxm, gy, salt=16) ** 2) * on * (0.4 + 0.6 * smoothstep(0.9, 0.2, Y))
    img = img + ((body + glow) * gint)[..., None] * gcol
    return img.astype(F32)


# ------------------------------------------------------------------------------------------- corruption
def sample(src: np.ndarray, px, py) -> np.ndarray:
    """Bilinear lookup of src (H, W, 3) at float pixel coords (clamped)."""
    h, w = src.shape[:2]
    px = np.clip(px, 0, w - 1.001)
    py = np.clip(py, 0, h - 1.001)
    x0, y0 = px.astype(np.int32), py.astype(np.int32)
    fx, fy = (px - x0)[..., None], (py - y0)[..., None]
    return (src[y0, x0] * (1 - fx) * (1 - fy) + src[y0, x0 + 1] * fx * (1 - fy)
            + src[y0 + 1, x0] * (1 - fx) * fy + src[y0 + 1, x0 + 1] * fx * fy).astype(F32)


def render_panel(k: int, n: int, W: int, Hh: int) -> Image.Image:
    A = W / Hh
    w = World(n, A)
    M = 0.34                                      # world margin left/right for displaced samples
    Mp = int(math.ceil(M * Hh))
    x0 = k * A
    # the clean world on a padded canvas, in row chunks (memory)
    cols_ = np.arange(-Mp, W + Mp, dtype=F32)
    Xc = (x0 + (cols_ + 0.5) / Hh).astype(F32)
    canvas = np.zeros((Hh, W + 2 * Mp, 3), dtype=F32)
    step = 256
    for r0 in range(0, Hh, step):
        rows = np.arange(r0, min(Hh, r0 + step), dtype=F32)
        Y = ((rows + 0.5) / Hh)[:, None]
        canvas[r0:r0 + len(rows)] = clean(w, Xc[None, :], Y)

    def px_of(Xs):
        return (Xs - x0) * Hh - 0.5 + Mp

    out = np.zeros((Hh, W, 3), dtype=F32)
    colsx = np.arange(W, dtype=F32)
    Xrow = (x0 + (colsx + 0.5) / Hh).astype(F32)[None, :]
    c, r = w.corruption(Xrow)
    fresh = c * (0.55 + 0.45 * r)
    resid = c * (0.55 + 0.45 * (1 - r))
    seg = w.ix(Xrow, 0.7)
    seg2 = w.ix(Xrow, 0.23)
    for r0 in range(0, Hh, step):
        rows = np.arange(r0, min(Hh, r0 + step), dtype=F32)
        Y = ((rows + 0.5) / Hh)[:, None] + np.zeros_like(Xrow)
        X = np.broadcast_to(Xrow, Y.shape).astype(F32)
        # 1. sync roll: broken vertical hold where the signal is worst. The picture breaks into vertical slices,
        #    each rolled by its own amount, each with its blanking bar (dark) and a row of sync pulses
        rs = w.ix(X, 0.42)
        cslice, _r = w.corruption((rs.astype(F32) + 0.5 - 0.37) * w.cells(0.42)[1])
        strength = smoothstep(0.80, 0.99, cslice)              # one roll per slice: flat bars, hard edges
        roll = strength * (0.08 + 0.24 * H(rs, salt=19))
        Ys = np.mod(Y + roll, 1.0)
        live = roll > 0.004
        blank = np.where(live, smoothstep(0.0, 0.003, Ys) * smoothstep(0.034, 0.030, Ys), 0.0)
        pulses = (H(w.ix(X, 0.018), salt=18) < 0.7).astype(F32)
        syncline = np.where(live, np.exp(-((Ys - 0.0335) / 0.0010) ** 2) * pulses * smoothstep(0.0, 0.3, strength), 0.0)
        # 2. tearing: coarse strips and thin lines thrown sideways, per stretch of the loop
        cb = np.floor(Ys / 0.045).astype(np.int64)
        fb = np.floor(Ys / 0.0055).astype(np.int64)
        dx = np.zeros_like(X)
        tear_c = H(cb, seg, salt=21) < 0.42 * fresh ** 1.5
        dx += np.where(tear_c, (H(cb, seg, salt=22) - 0.5) * 0.30 * fresh ** 1.1, 0)
        tear_f = H(fb, seg2, salt=23) < 0.30 * fresh ** 1.2
        dx += np.where(tear_f, (H(fb, seg2, salt=24) - 0.5) * 0.11 * fresh, 0)
        # wave shear while the signal is strongest
        dx += np.sin(Ys * 47.0 + 2 * np.pi * 2 * w.u(X)) * 0.006 * smoothstep(0.55, 1.0, fresh)
        # 5. interlace combing (odd scan lines lag)
        odd = (rows.astype(np.int64)[:, None] % 2 == 1)
        dx += np.where(odd, 0.0032 * smoothstep(0.6, 1.0, fresh), 0)
        # 4. RGB split, a little uneven per strip
        s = (0.0011 + 0.0115 * fresh ** 1.3) * (0.6 + 0.8 * H(cb, seg, salt=25))
        Xs = X + dx
        pyy = Ys * Hh - 0.5
        cr = sample(canvas, px_of(Xs + s), pyy)[..., 0]
        cg = sample(canvas, px_of(Xs), pyy)[..., 1]
        cbb = sample(canvas, px_of(Xs - 0.75 * s), pyy + 0.25 * s * Hh)[..., 2]
        img = np.stack([cr, cg, cbb], axis=-1)
        # 3. datamosh: blocks drag light along their motion vector (a streak), or freeze a stale copy
        bw = w.cells(0.05)[1]
        bx = w.ix(Xs, 0.05)
        by = np.floor(Ys / 0.034).astype(np.int64)
        mosh_p = 0.42 * smoothstep(0.22, 0.95, 0.5 * fresh + 0.5 * resid)
        mosh = H(bx, by, salt=31) < mosh_p
        if mosh.any():
            mvx = (H(bx, by, salt=32) - 0.5) * 0.16 * (0.5 + c)
            mvy = (H(bx, by, salt=33) - 0.22) * 0.11 * (0.5 + c)
            ii = np.nonzero(mosh)
            acc = np.zeros((len(ii[0]), 3), dtype=F32)
            for t in range(7):
                f = t / 6.0
                sx = Xs[ii] - mvx[ii] * f
                sy = (Ys[ii] - mvy[ii] * f) * Hh - 0.5
                acc = np.maximum(acc, sample(canvas, px_of(sx), sy) * (1.0 - 0.09 * t))
            rb = np.broadcast_to(r, X.shape)[ii]
            stale = H(bx, by, salt=34)[ii] < 0.2 + 0.6 * (1 - rb)          # recovering: more frozen blocks
            base = img[ii]
            img[ii] = np.where(stale[:, None], acc * 0.92, np.maximum(base * 0.55, acc))
        # blanking bar + sync line of the roll
        img = img * (1 - 0.95 * blank)[..., None] + (syncline * 0.45)[..., None] * lin("#bdfcff")
        out[r0:r0 + len(rows)] = img
    # finish: tonemap, then the post-sampling damage in display space
    rgb = tonemap(out, 1.15)
    # 6. bit-rot macroblocks: flat, posterized; some swap channels (residue lingers on the way back)
    Yall = ((np.arange(Hh, dtype=F32) + 0.5) / Hh)[:, None]
    Xall = np.broadcast_to(Xrow, (Hh, W))
    c2, r2 = w.corruption(Xall)
    resid2 = c2 * (0.55 + 0.45 * (1 - r2))
    bsz = 0.0074 * 2                                         # 32 px at 4K
    bwid = A / max(1, round(A / bsz))                        # tiles every panel exactly: no block on a seam
    bn = round(w.P / bwid)
    mbx = np.floor(Xall / bwid + 1e-6).astype(np.int64)
    mby = np.floor(Yall / bsz).astype(np.int64) + np.zeros((1, W), dtype=np.int64)
    rot = H(mbx % bn, mby, salt=41) < 0.16 * smoothstep(0.30, 1.0, resid2)
    if rot.any():
        cxp = np.clip(((mbx + 0.5) * bwid - x0) * Hh, 0, W - 1).astype(np.int64)
        cyp = np.clip((mby + 0.5) * bsz * Hh, 0, Hh - 1).astype(np.int64)
        lum = rgb[cyp, cxp].max(axis=-1)
        rot &= lum > 0.07                                     # rot eats the signal, not the empty sky
        ii = np.nonzero(rot)
        flat = rgb[cyp[ii], cxp[ii]]
        lv = 4.0
        flat = np.floor(flat * lv + 0.5) / lv
        swap = H(mbx % bn, mby, salt=42)[ii] < 0.22
        flat = np.where(swap[:, None], flat[:, [1, 2, 0]], flat)
        # keep a hint of the texture under the block (macroblock, not a hole)
        rgb[ii] = flat * 0.82 + rgb[ii] * 0.18
    # house scanlines (subtle) + grain + vignette, in sRGB
    yy = np.arange(Hh, dtype=F32)[:, None]
    scan = 1 - (0.10 + 0.08 * smoothstep(0.5, 1.0, c2)) * (np.sin(yy * np.pi / 3.0) ** 2)
    srgb = to_srgb(rgb * scan[..., None])
    cxv, cyv = A / 2, 0.5
    Xl = (np.arange(W, dtype=F32)[None, :] + 0.5) / Hh
    dv = np.sqrt(((Xl - cxv) / A) ** 2 + (Yall - cyv) ** 2) * 1.6
    srgb = srgb * (1 - 0.38 * smoothstep(0.35, 1.15, dv))[..., None]
    g = (H(np.arange(Hh)[:, None] + np.zeros((1, W), dtype=np.int64), np.arange(W)[None, :] + k * W, salt=51) - 0.5)
    srgb = srgb + (0.026 + 0.03 * c2)[..., None] * g[..., None] + (H(np.arange(Hh)[:, None], np.arange(W)[None, :], salt=52 + k) - 0.5)[..., None] / 255
    arr = np.clip(np.round(srgb * 255), 0, 255).astype(np.uint8)
    # 7. dead-pixel sparkle: stuck pure R/G/B/white pixels (world cells, so neighbors agree at the seams)
    cell = 1.0 / 1080
    pn, pw = w.cells(cell)
    pxi = np.floor(Xall / pw).astype(np.int64) % pn
    pyi = np.floor(Yall / cell).astype(np.int64) + np.zeros((1, W), dtype=np.int64)
    dens = 0.00012 + 0.0017 * c2 ** 1.5
    stuck = H(pxi, pyi, salt=61) < dens
    kind = H(pxi, pyi, salt=62)
    pure = np.array([[255, 30, 60], [40, 255, 120], [70, 90, 255], [245, 245, 255]], dtype=np.uint8)
    kk = np.clip((kind * 4).astype(np.int64), 0, 3)
    arr[stuck] = pure[kk[stuck]]
    img = Image.fromarray(arr, "RGB")
    osd(img, k, n, float(w.corruption(np.array([x0 + A / 2], dtype=F32))[0][0]))
    return img


# ------------------------------------------------------------------------------------------- the OSD caption
CAPTIONS = ["CH 01 · SIGNAL", "CH 01 · DRIFT", "CH 01 · NO SIGNAL", "CH 01 · RE-SYNC"]


def _mono(px: int):
    for p in ("/usr/share/fonts/noto/NotoSansMono-Medium.ttf", "/usr/share/fonts/noto/NotoSansMono-Regular.ttf",
              "/usr/share/fonts/TTF/DejaVuSansMono.ttf"):
        try:
            return ImageFont.truetype(p, px, layout_engine=ImageFont.Layout.RAQM)
        except (OSError, KeyError):
            try:
                return ImageFont.truetype(p, px)
            except OSError:
                continue
    return ImageFont.load_default()


def caption_for(k: int, n: int, cmid: float) -> str:
    base = CAPTIONS[k] if n == 4 and k < len(CAPTIONS) else f"CH 01 · {k + 1:02d}/{n:02d}"
    lvl = max(0.0, min(1.0, (cmid - C_MIN) / (1 - C_MIN)))
    return Z.zalgo(base, 0.12 + 0.88 * lvl, seed=f"osd{k}", marks="wide", creep=0.3)


def osd(img: Image.Image, k: int, n: int, cmid: float) -> None:
    """A broadcast on-screen caption, top left, small and muted, with its own tiny RGB split."""
    W, Hh = img.size
    px = max(12, int(Hh * 0.0135))
    font = _mono(px)
    txt = caption_for(k, n, cmid)
    x, y = int(W * 0.045), int(Hh * 0.06)
    lay = Image.new("RGB", img.size, (0, 0, 0))
    d = ImageDraw.Draw(lay)
    sh = max(1, int(Hh * (0.0006 + 0.0025 * cmid)))
    for dx, col in ((-sh, (90, 0, 70)), (sh, (0, 70, 90)), (0, (150, 205, 215))):
        d.text((x + dx, y), txt, font=font, fill=col)
    tc = f"{k + 1:02d}:{(k * 17) % 60:02d}:{(k * 41 + 7) % 60:02d}:{(k * 13 + 1) % 25:02d}"
    d.text((x, y + int(px * 1.7)), tc, font=_mono(max(10, int(px * 0.8))), fill=(70, 80, 105))
    a = np.asarray(img, dtype=np.int16) + np.asarray(lay, dtype=np.int16) // 2
    img.paste(Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)))


# ------------------------------------------------------------------------------------------- sheets
def panel_files(n: int = 4) -> list[Path]:
    return [DECK / "wallpaper.jpg"] + [DECK / f"wallpaper-{i}.jpg" for i in range(2, n + 1)]


def sheet(files: list[Path], out_dir: Path) -> list[Path]:
    """Strip + cube corners (every neighbor pair, including N -> 1) like tools/wallset.py's sheets."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    ims = [Image.open(f).convert("RGB").resize((640, 360), Image.LANCZOS) for f in files]
    n = len(ims)
    strip = Image.new("RGB", (640 * n, 360), (0, 0, 0))      # no gaps: it is one continuous scene
    for i, im in enumerate(ims):
        strip.paste(im, (i * 640, 0))
    out_dir.mkdir(parents=True, exist_ok=True)
    outs = [out_dir / "set-zalgo-strip.webp"]
    strip.save(outs[0], quality=88)
    try:
        from wallset import cube_corner
    except Exception:                                      # the shared tool is mid-edit: skip the corners
        return outs
    corners = Image.new("RGB", (800 * n, 360), (8, 9, 14))
    for i in range(n):
        c = cube_corner(ims[i], ims[(i + 1) % n], 1600, 720).resize((800, 360), Image.LANCZOS)
        corners.paste(c, (i * 800, 0))
    outs.append(out_dir / "set-zalgo-corners.webp")
    corners.save(outs[1], quality=88)
    return outs


def seam_error(files: list[Path]) -> list[float]:
    """Mean abs difference across each seam (last column of k vs first column of k+1), 0..255, for the tests:
    a continuation set must meet itself (scanline, grain and the sparkle are per-pixel, so not exactly 0)."""
    errs = []
    ims = [np.asarray(Image.open(f).convert("RGB"), dtype=np.float32) for f in files]
    for i in range(len(ims)):
        a, b = ims[i][:, -2:].mean(axis=1), ims[(i + 1) % len(ims)][:, :2].mean(axis=1)
        errs.append(float(np.abs(a - b).mean()))
    return errs


def card(out: Path | None = None) -> Path:
    """decks/zalgo/preview.webp: LongBoard's standard card (tools/preview.py) plus the opt-in badge, so every
    picker that only shows the picture still says it: GLITCHES ON PURPOSE."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import preview
    out = out or (DECK / "preview.webp")
    tmp = out.with_suffix(".tmp.png")
    preview.card("zalgo", tmp)
    im = Image.open(tmp).convert("RGB")
    tmp.unlink()
    W, Hh = im.size
    d = ImageDraw.Draw(im)
    f = None
    for fp in ("/usr/share/fonts/noto/NotoSans-Bold.ttf", "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"):
        try:
            f = ImageFont.truetype(fp, int(Hh * 0.024))
            break
        except OSError:
            continue
    f = f or _mono(int(Hh * 0.024))
    txt = "GLITCHES ON PURPOSE"                              # plain ASCII: no glyph can go missing
    tw = d.textlength(txt, font=f)
    pad, ih = int(Hh * 0.012), int(Hh * 0.024)
    x0, yc = int(W * 0.215), int(Hh * 0.783)                 # on the title row, after the deck's name
    icon = int(ih * 1.15)
    x1 = int(x0 + pad * 3 + icon + tw)
    y0, y1 = yc - ih // 2 - pad, yc + ih // 2 + pad
    cut = int(Hh * 0.011)                                    # house geometry: a chamfered tag, not a box
    poly = [(x0 + cut, y0), (x1, y0), (x1, y1 - cut), (x1 - cut, y1), (x0, y1), (x0, y0 + cut)]
    amber = (255, 226, 61)
    d.polygon(poly, fill=(14, 10, 20))
    d.line(poly + [poly[0]], fill=amber, width=max(1, Hh // 375))
    # the warning triangle, drawn (fonts differ; a drawn one never turns into a box)
    tx, ty = x0 + pad * 1.6, yc
    tri = [(tx + icon / 2, ty - icon / 2), (tx + icon, ty + icon / 2), (tx, ty + icon / 2)]
    d.polygon(tri, outline=amber, width=max(1, Hh // 375))
    d.line([(tx + icon / 2, ty - icon * 0.12), (tx + icon / 2, ty + icon * 0.18)], fill=amber, width=max(2, Hh // 300))
    d.point([(tx + icon / 2, ty + icon * 0.32)], fill=amber)
    d.ellipse([tx + icon / 2 - 1.5, ty + icon * 0.30 - 1.5, tx + icon / 2 + 1.5, ty + icon * 0.30 + 1.5], fill=amber)
    d.text((tx + icon + pad, yc), txt, font=f, fill=amber, anchor="lm")
    im.save(out, quality=88)
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", nargs="?", default="panels", choices=["panels", "sheet", "seams", "card"])
    p.add_argument("--panels", type=int, default=4)
    p.add_argument("--size", default="3840x2160")
    p.add_argument("--preview", action="store_true", help="1280x720 PNGs into $TMPDIR/wallzalgo/")
    p.add_argument("--only", type=int, help="render only panel K (1..N)")
    a = p.parse_args(argv)
    if a.what == "sheet":
        for o in sheet(panel_files(a.panels), LB / "shots"):
            print(o)
        return 0
    if a.what == "card":
        print(card())
        return 0
    if a.what == "seams":
        print(" ".join(f"{e:.2f}" for e in seam_error(panel_files(a.panels))))
        return 0
    W, Hh = (1280, 720) if a.preview else map(int, a.size.lower().split("x"))
    tmp = Path(os.environ.get("TMPDIR", "/tmp")) / "wallzalgo"
    files = []
    for k in range(a.panels):
        out = (tmp / f"zalgo-{k + 1}.png") if a.preview else (DECK / ("wallpaper.jpg" if k == 0 else f"wallpaper-{k + 1}.jpg"))
        files.append(out)
        if a.only and a.only != k + 1:
            continue
        img = render_panel(k, a.panels, W, Hh)
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.suffix == ".png":
            img.save(out)
        else:
            img.save(out, quality=90, subsampling=0, optimize=True, progressive=True)
        print(f"zalgo panel {k + 1}/{a.panels}: {out} ({out.stat().st_size // 1024} KiB)")
    if a.preview and not a.only:
        for o in sheet(files, tmp):
            print(o)
    return 0


if __name__ == "__main__":
    sys.exit(main())
