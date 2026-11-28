#!/usr/bin/env python3
"""Per-workspace wallpaper sets for the built-in decks (house style = the approved wallpapers).

Panel 1 of every set IS the existing deck wallpaper (never re-rendered). This renders panels 2..N.

  continuation  one world seen as N panels around a loop: panel k covers world x in [k*A, (k+1)*A)
                (A = width/height). Analytic features (ribbons, horizon, rivers, aurora, ridgelines) are
                defined in world coordinates and pinned to panel 1's values and slopes at both of its edges,
                so panel N flows back into panel 1; noise is periodic over the loop. Random elements of
                panel 1 that cross its edges are replayed from panel 1's own RNG sequence.
  variants      the same world in meaningful variations (another act of the same story).

    wallset.py DECK [--panels N] [--size 3840x2160] [--preview] [--only K]
    wallset.py hellfire --acts  hellfire's variants set (act-2.jpg, act-3.jpg: the eruption, the gate)
    wallset.py sheet DECK      strip + cube-corner mock-ups into shots/ (from the rendered files)

hellfire's continuation (round 5) goes further than pinning curves: its crack network is ONE Voronoi diagram
around the loop that uses panel 1's own cells (LoopVoronoi), and every noise group and both glows of panel 1
are replayed at 4K and pinned at its edge columns, so the seams with panel 1 are continuous pixel for pixel
(seam step = the step between two columns inside a panel; `shots/set-hellfire-seams.webp`).
"""
import argparse
import math
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wallgen as W  # noqa: E402
from wallgen import F32, L, Canvas, smoothstep, tonemap, finish, disc, splat  # noqa: E402

LB = Path(__file__).resolve().parents[1]
GOLDS = ["#ffb347", "#ffcf6b", "#ff9a3c", "#ffe29a"]
RAINBOW = ["#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"]


# ------------------------------------------------------------------------------------- helpers
def hermite(xs, pts):
    """Cubic Hermite through pts = [(x, y, slope), ...] (sorted by x), evaluated at xs (array)."""
    xs = np.asarray(xs, dtype=np.float64)
    out = np.zeros_like(xs)
    for (x0, y0, m0), (x1, y1, m1) in zip(pts, pts[1:]):
        sel = (xs >= x0) & (xs <= x1) if x1 == pts[-1][0] else (xs >= x0) & (xs < x1)
        h = x1 - x0
        t = (xs[sel] - x0) / h
        t2, t3 = t * t, t * t * t
        out[sel] = (2 * t3 - 3 * t2 + 1) * y0 + (t3 - 2 * t2 + t) * h * m0 + (-2 * t3 + 3 * t2) * y1 + (t3 - t2) * h * m1
    out[xs < pts[0][0]] = pts[0][1] + (xs[xs < pts[0][0]] - pts[0][0]) * pts[0][2]
    out[xs > pts[-1][0]] = pts[-1][1] + (xs[xs > pts[-1][0]] - pts[-1][0]) * pts[-1][2]
    return out


def _hash(ix, iy, seed):
    h = (ix.astype(np.uint64) * np.uint64(374761393) + iy.astype(np.uint64) * np.uint64(668265263)
         + np.uint64(seed) * np.uint64(1442695041)) & np.uint64(0xFFFFFFFF)
    h = ((h ^ (h >> np.uint64(13))) * np.uint64(1274126177)) & np.uint64(0xFFFFFFFF)
    return ((h ^ (h >> np.uint64(16))) & np.uint64(0xFFFFFF)).astype(np.float32) / np.float32(16777216.0)


def wnoise(X, Y, cells, seed, period=None, octaves=1, gain=0.5):
    """World value noise / fBm in [0,1]: `cells` features per unit height, periodic in X with `period`
    (world units) when given. Same world point -> same value in every panel (seamless between panels)."""
    out = np.zeros(np.broadcast(X, Y).shape, dtype=F32)
    amp, tot, c = 1.0, 0.0, float(cells)
    for o in range(octaves):
        px = None
        if period:
            px = max(1, round(period * c))
            c_x = px / period
        else:
            c_x = c
        x = np.asarray(X, dtype=np.float64) * c_x
        y = np.asarray(Y, dtype=np.float64) * c
        ix, iy = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
        fx, fy = (x - ix).astype(F32), (y - iy).astype(F32)
        ux, uy = fx * fx * fx * (fx * (fx * 6 - 15) + 10), fy * fy * fy * (fy * (fy * 6 - 15) + 10)
        ix0, ix1 = (ix % px, (ix + 1) % px) if px else (ix, ix + 1)
        ix0, ix1 = ix0 + 100000, ix1 + 100000
        iy0, iy1 = iy + 100000, iy + 100001
        s = seed * 31 + o
        a = _hash(ix0, iy0, s); b = _hash(ix1, iy0, s); cc = _hash(ix0, iy1, s); d = _hash(ix1, iy1, s)
        out += amp * ((a * (1 - ux) + b * ux) * (1 - uy) + (cc * (1 - ux) + d * ux) * uy)
        tot += amp
        amp *= gain
        c *= 2.0
    return out / tot


def seam_weight(X, A, P, width=0.28):
    """0 at the seams with panel 1 (world x = A and x = P), 1 away from them (smooth)."""
    d = np.minimum(np.abs(X - A), np.abs(P - X)) / (width * A)
    return smoothstep(0.0, 1.0, d)


# ------------------------------------------------------------------------------------- golden-era
def _ge_path(t, A):
    x = A * (-0.08 + 1.16 * t)
    y = 0.70 - 0.22 * t + 0.085 * np.sin(2 * np.pi * (0.9 * t + 0.15)) + 0.03 * np.sin(2 * np.pi * (2.1 * t + 0.6))
    return x, y


def _ge_path2(t, A):
    return A * (-0.05 + 1.1 * t), 0.80 - 0.18 * t + 0.06 * np.sin(2 * np.pi * (1.1 * t + 0.55))


def _edge(fn, A, side, dt=1e-4):
    """Panel-1 path value/slope/param at its right (side=1, x=A) or left (side=0, x=0) edge."""
    lo, hi = -1.0, 2.0
    target = A if side else 0.0
    for _ in range(60):  # bisection on x(t) (x is monotonic in t)
        mid = (lo + hi) / 2
        if fn(np.array(mid), A)[0] < target:
            lo = mid
        else:
            hi = mid
    t = (lo + hi) / 2
    x0, y0 = fn(np.array(t - dt), A)
    x1, y1 = fn(np.array(t + dt), A)
    y = float(fn(np.array(t), A)[1])
    return y, float((y1 - y0) / (x1 - x0)), t


def golden_replay(A):
    """Panel 1's bokeh discs and sparkles, replayed from its RNG sequence (wallgen.golden_era, seed 7)."""
    rng = np.random.default_rng(7)
    rng.integers(1 << 30)  # the haze noise call
    bok = []
    for i in range(48):
        depth = rng.random()
        r = 0.014 + 0.07 * (1 - depth) ** 2
        cx = A * (0.3 + 0.75 * rng.random() ** 0.7)
        cy = 0.14 + 0.46 * rng.random()
        col = L(GOLDS[rng.integers(4)]) if rng.random() < 0.8 else L(RAINBOW[rng.integers(7)])
        inten = (0.05 + 0.16 * rng.random()) * (0.4 + 0.6 * depth)
        bok.append((cx, cy, r, col * inten, 0.15 + 0.3 * (1 - depth)))
    sp = []
    for i in range(140):
        tt = rng.random() ** 0.8
        x, y = _ge_path(np.array([tt]), A)
        sp.append((float(x[0]) + rng.normal(0, 0.04), float(y[0]) + rng.normal(0, 0.045),
                   0.0012 + 0.0022 * rng.random(), L(GOLDS[rng.integers(4)]) * (0.25 + 0.8 * rng.random())))
    return bok, sp


def golden_world(A, N):
    """Ribbon curves over the loop's world x in [A, P]: Hermite through panel 1's exit and entry."""
    P = N * A
    yr, sr, tr = _edge(_ge_path, A, 1)
    yl, sl, tl = _edge(_ge_path, A, 0)
    y2r, s2r, t2r = _edge(_ge_path2, A, 1)
    y2l, s2l, t2l = _edge(_ge_path2, A, 0)
    U = lambda u: A + u * (P - A)  # noqa: E731
    # main ribbon: dips under panel 2, sweeps up through the 2/3 seam, arcs high over panel 3, lands in panel 1
    main = [(A, yr, sr), (U(0.16), 0.80, 0.0), (U(0.36), 0.52, -0.55), (U(0.50), 0.36, -0.15), (U(0.70), 0.25, 0.08),
            (U(0.86), 0.50, 0.55), (P, yl, sl)]
    # gold ribbon: rides high in panel 2, crosses under the main one, low through panel 3
    gold = [(A, y2r, s2r), (U(0.22), 0.42, -0.1), (U(0.45), 0.66, 0.35), (U(0.62), 0.84, 0.0), (U(0.82), 0.70, -0.2),
            (P, y2l, s2l)]
    # twist phase: continuous with panel 1 at both ends, ~1.3 turns over the loop
    ph_r = 2 * np.pi * (0.75 * tr + 0.1)
    ph_l = 2 * np.pi * (0.75 * tl + 0.1)
    turns = round((ph_r + 2 * np.pi * 1.3 * (N - 1) / 2 - ph_l) / (2 * np.pi))
    ph_l2 = ph_l + 2 * np.pi * turns
    g_r = 2 * np.pi * (0.5 * t2r + 0.3)
    g_l = 2 * np.pi * (0.5 * t2l + 0.3) + 2 * np.pi * round((g_r + 2 * np.pi * 0.8 * (N - 1) / 2 - 2 * np.pi * (0.5 * t2l + 0.3)) / (2 * np.pi))
    env_r = float(smoothstep(1.0, 0.8, tr))
    env_l = float(smoothstep(0.0, 0.18, tl))
    genv_r = float(smoothstep(1.0, 0.8, t2r))
    genv_l = float(smoothstep(0.0, 0.18, t2l))
    w_r = 0.085 + 0.03 * math.sin(6.0 * tr)
    w_l = 0.085 + 0.03 * math.sin(6.0 * tl)
    return {
        "P": P, "main": main, "gold": gold,
        "twist": [(A, ph_r, 0), (P, ph_l2, 0)], "gtwist": [(A, g_r, 0), (P, g_l, 0)],
        "env": [(A, env_r, 0.0), (U(0.18), 1.0, 0.0), (U(0.48), 0.78, 0.0), (U(0.78), 1.0, 0.0), (P, env_l, 0.0)],
        "genv": [(A, genv_r, 0.0), (U(0.25), 0.9, 0.0), (U(0.75), 0.9, 0.0), (P, genv_l, 0.0)],
        "width": [(A, w_r, 0.0), (U(0.3), 0.11, 0.0), (U(0.7), 0.075, 0.0), (P, w_l, 0.0)],
    }


def world_ribbon(cv, acc, k, A, wd, curve, twist_pts, env_pts, width_fn, palette, strands, seed, gain):
    """A ribbon defined over world x in [A, P]; draws the part that falls into panel k."""
    P = wd["P"]
    dens = 1.4 * 1.6
    n = int(cv.w * dens * (P - A) / A)
    X = np.linspace(A, P, n)
    Y = hermite(X, curve)
    tw = np.interp(X, [p[0] for p in twist_pts], [p[1] for p in twist_pts])
    tw = tw + 0.6 * np.sin((X - A) / (P - A) * np.pi * 2) * 0  # (kept linear: steady twist)
    env = np.clip(hermite(X, env_pts), 0, 1.2)
    wid = width_fn(X) * np.cos(tw)
    dX, dY = np.gradient(X), np.gradient(Y)
    nl = np.sqrt(dX * dX + dY * dY) + 1e-9
    nx, ny = -dY / nl, dX / nl
    cols = np.stack([L(c) for c in palette])
    rng = np.random.default_rng(seed)
    lx = X - k * A
    keep = (lx > -0.05 * A) & (lx < 1.05 * A)
    tpar = (X - A) / A  # shimmer phase in panel-1 units
    for s in range(strands):
        u = s / max(1, strands - 1)
        o = (u - 0.5) * wid + rng.normal(0, 0.0012, n).cumsum() * 0.02
        pos = np.full(n, u) * (len(palette) - 1)
        i0 = np.clip(pos.astype(int), 0, len(palette) - 2)
        f = (pos - i0)[:, None]
        col = cols[i0] * (1 - f) + cols[i0 + 1] * f
        shimmer = 0.55 + 0.45 * np.sin(tpar / 1.16 * (40 + 30 * rng.random()) + rng.random() * 6.28) ** 2
        w = (env * shimmer * gain * (0.5 + rng.random()))[:, None] / dens
        sx = ((lx + nx * o) * cv.h)[keep]
        sy = ((Y + ny * o) * cv.h)[keep]
        splat(cv, acc, sx.astype(F32), sy.astype(F32), (col * w * (cv.h / 1080))[keep].astype(F32))
    return X, Y


def golden_panel(cv: Canvas, k: int, N: int) -> Image.Image:
    A = cv.aspect
    wd = golden_world(A, N)
    P = wd["P"]
    rng = np.random.default_rng(1000 + k)
    Xw = cv.x + k * A
    t = cv.y[..., None]
    img = L("#03050b") * (1 - t) + L("#0b1022") * t
    # panel 1's warm glow (center 0.62 A) continues across both seams; each panel adds its own away from them
    g1 = np.exp(-(((Xw - A * 0.62) / 0.9) ** 2 + ((cv.y - 0.62) / 0.35) ** 2)) + \
        np.exp(-(((Xw - P - A * 0.62) / 0.9) ** 2 + ((cv.y - 0.62) / 0.35) ** 2))
    own = [(1.45, 0.72), (2.62, 0.52)] if N == 3 else [(A + (i + 0.5) * (P - A) / (N - 1) / A, 0.62) for i in range(N - 1)]
    g2 = sum(np.exp(-(((Xw - A * cx) / 0.8) ** 2 + ((cv.y - cy) / 0.33) ** 2)) for cx, cy in own) * seam_weight(Xw, A, P)
    img = img + (g1 + 0.9 * g2)[..., None] * L("#24170e") * 0.8
    haze = wnoise(Xw, cv.y, 2.5, 3, period=P, octaves=4)
    img = img + (haze ** 3 * (0.55 + 0.45 * seam_weight(Xw, A, P)))[..., None] * L("#1a1430") * 0.5
    # bokeh: panel 1's discs that cross into this panel (replayed), plus this panel's own (away from panel 1)
    bok = cv.zeros()
    p1, sp1 = golden_replay(A)
    for (cx, cy, r, col, soft) in p1:
        for shift in (A * k, A * k - P):  # panel 1 sits at world [0, A) and again at [P, P + A)
            lx = cx - shift
            if -0.2 < lx + r * 1.4 and lx - r * 1.4 < A + 0.2:
                disc(cv, bok, lx, cy, r, col, soft=soft, rim=0.3, texture=0.0)
    for i in range(40):
        depth = rng.random()
        r = 0.014 + 0.075 * (1 - depth) ** 2
        lx = A * (0.08 + 0.84 * rng.random())
        cy = 0.12 + (0.5 if k == 1 else 0.36) * rng.random() ** (0.8 if k == 1 else 1.4)
        if k == N - 1 and rng.random() < 0.3:
            cy = 0.62 + 0.25 * rng.random()
        wgt = float(seam_weight(np.array(lx + k * A), A, P, 0.22))
        col = L(GOLDS[rng.integers(4)]) if rng.random() < 0.78 else L(RAINBOW[rng.integers(7)])
        inten = (0.05 + 0.16 * rng.random()) * (0.4 + 0.6 * depth) * wgt
        if inten > 0.004:
            disc(cv, bok, lx, cy, r, col * inten, soft=0.15 + 0.3 * (1 - depth), rim=0.3)
    bok = cv.blur(bok, 0.003)
    img = img + bok + cv.blur(bok, 0.04) * 0.3
    # the ribbons
    acc = cv.zeros()
    wfn = lambda X: hermite(X, wd["width"])  # noqa: E731
    Xm, Ym = world_ribbon(cv, acc, k, A, wd, wd["main"], wd["twist"], wd["env"], wfn, RAINBOW, 46, 11, 0.42)
    world_ribbon(cv, acc, k, A, wd, wd["gold"], wd["gtwist"], wd["genv"], lambda X: 0.05 + 0 * X,
                 GOLDS + GOLDS[::-1], 18, 12, 0.22)
    core = cv.blur(acc, 0.0007)
    img = img + core * 1.5 + cv.blur(acc, 0.005) * 1.1 + cv.blur(acc, 0.025) * 0.8 + cv.blur(acc, 0.1) * 0.55
    # sparkles: panel 1's that cross over + this panel's own along the ribbon
    sp = cv.zeros()
    for (x, y, r, col) in sp1:
        for shift in (A * k, A * k - P):
            lx = x - shift
            if -0.01 < lx < A + 0.01:
                disc(cv, sp, lx, y, r, col, soft=0.7, rim=0)
    sel = np.where((Xm >= k * A) & (Xm < (k + 1) * A))[0]
    for i in range(120):
        j = sel[rng.integers(len(sel))]
        lx, y = Xm[j] - k * A, Ym[j]
        wgt = float(seam_weight(np.array(Xm[j]), A, P, 0.15))
        disc(cv, sp, lx + rng.normal(0, 0.04), y + rng.normal(0, 0.045), 0.0012 + 0.0022 * rng.random(),
             L(GOLDS[rng.integers(4)]) * (0.25 + 0.8 * rng.random()) * wgt, soft=0.7, rim=0)
    img = img + sp + cv.blur(sp, 0.004) * 2
    return finish(cv, tonemap(img, 1.15), grain=0.012, vignette=0.5)


# ------------------------------------------------------------------------------------- sunset-cruise
SC_STOPS = [(0.0, "#0c0420"), (0.35, "#2a0c4e"), (0.62, "#7a1a7c"), (0.82, "#e0407a"), (1.0, "#ff9a5a")]
SC_NIGHT = [(0.0, "#05021a"), (0.35, "#160a3e"), (0.62, "#3a1a72"), (0.82, "#8a2c84"), (1.0, "#d24a86")]


def _gradient(t, stops):
    out = np.zeros(t.shape[:2] + (3,), dtype=F32)
    t3 = t[..., None]
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
        m = ((t3 >= t0) & (t3 <= t1)).astype(F32)
        f = np.clip((t3 - t0) / (t1 - t0), 0, 1)
        out += m * (L(c0) * (1 - f) + L(c1) * f)
    dup = np.zeros(t.shape, dtype=F32)
    for t0, _ in stops[1:-1]:
        dup += (t == t0)
    return out / np.maximum(1, dup)[..., None]


_SC_CACHE = {}


def sunset_p1_ridges():
    """Panel 1's two ridgelines exactly as rendered at 4K (noise1d is resolution-dependent; the shipped image
    is 3840 wide), with its central sun valley. -> [(r(x) normalized 0..1 over panel width, ...)]."""
    if "r" not in _SC_CACHE:
        cv = Canvas(3840, 2160, 7)
        A, hz, sx = cv.aspect, 0.635, cv.aspect * 0.5
        out = []
        for base, amp, cells, seed in ((hz, 0.13, 3.5, 21), (hz, 0.075, 5.0, 22)):
            r = W.ridge(cv, base + 0.002, amp, cells, seed)
            valley = np.exp(-((np.linspace(0, A, cv.w) - sx) / 0.32) ** 2).astype(F32)
            out.append(r + (base - r) * valley * 0.82)
        _SC_CACHE["r"] = out
    return _SC_CACHE["r"]


def sunset_panel(cv: Canvas, k: int, N: int) -> Image.Image:
    rng = np.random.default_rng(2000 + k)
    A, hz = cv.aspect, 0.635
    P = N * A
    xs = np.linspace(0, A, cv.w)
    Xc = xs + k * A                                      # world x per column
    Xw = cv.x + k * A
    feature = "city" if k % 2 == 1 else "moon"
    # how far into the night: 0 at panel 1's edges, dusk over the city, full night under the moon, one continuous
    # curve over the loop (round 5: it used to jump from 0.55 to 1.0 at the city|moon seam)
    U = lambda u: A + u * (P - A)  # noqa: E731
    nmax = 0.55 + 0.45 * smoothstep(U(0.25), U(0.75), Xw)
    night = seam_weight(Xw, A, P, 0.35) * nmax
    sky_t = np.clip(cv.y / hz, 0, 1)
    sky = _gradient(sky_t, SC_STOPS) * (1 - night)[..., None] + _gradient(sky_t, SC_NIGHT) * night[..., None]
    # stars: denser where the sky is darker
    st = cv.zeros()
    for i in range(900):
        y = rng.random() ** 1.6 * hz * 0.8
        x = rng.random() * A
        dark = 0.4 + 0.6 * float(seam_weight(np.array(x + k * A), A, P, 0.35))
        disc(cv, st, x, y, 0.0007 + 0.0012 * rng.random() ** 3,
             L("#fff0ff") * (0.2 + rng.random() ** 2 * 1.4) * (1 - y / hz) * dark, soft=0.8, rim=0)
    sky += st + cv.blur(st, 0.002) * 0.8
    if feature == "moon":
        # a sliced crescent moon on the night side: the sun's motif, in cold pearl
        mx, my, mr = A * 0.6, 0.27, 0.105
        d = np.sqrt((cv.x - mx) ** 2 + (cv.y - my) ** 2)
        d2 = np.sqrt((cv.x - mx - 0.055) ** 2 + (cv.y - my + 0.03) ** 2)
        disc_m = (1 - smoothstep(mr - 0.0015, mr + 0.0015, d)) * smoothstep(mr * 0.86 - 0.002, mr * 0.86 + 0.002, d2)
        band = (cv.y - my) * 40.0
        kk = np.clip((cv.y - (my - mr * 0.2)) / (mr * 1.2), 0, 1)
        cut = smoothstep(kk ** 1.4 * 0.55 - 0.03, kk ** 1.4 * 0.55 + 0.03, np.abs(band - np.round(band)) * 2)
        moon = disc_m * np.where(kk > 0.02, cut, 1)
        v = np.clip((cv.y - (my - mr)) / (2 * mr), 0, 1)[..., None]
        mcol = L("#f4f0ff") * (1 - v) + L("#7fe8ff") * v * 0.9 + L("#ff9ad8") * (v ** 2) * 0.5
        glow = np.exp(-np.clip(d - mr, 0, None) / 0.09) * (1 - disc_m) * 0.5
        sky = sky * (1 - moon[..., None]) + moon[..., None] * mcol * 1.6 + glow[..., None] * L("#7a5cff") * 0.35
    img = sky
    # ridgelines: world-continuous, pinned to panel 1's at both of its edges
    p1 = sunset_p1_ridges()
    for idx, (amp, cells, seed, col, rim_col, rim_w) in enumerate(((0.13, 3.5, 21, "#3a1460", "#ff71ce", 0.0025),
                                                                   (0.075, 5.0, 22, "#12062a", "#01cdfe", 0.0018))):
        f = wnoise(Xc, np.full_like(Xc, 7.3 + idx), cells, 400 + seed, period=P, octaves=5)
        r = (hz + 0.002) - amp * 1.25 * (f - 0.25) / 0.5
        if feature == "moon" and idx == 0:   # a big central peak under the moon
            r = r - 0.11 * np.exp(-((xs - A * 0.55) / 0.33) ** 2)
        if feature == "city":                # low ground where the skyline stands
            r = r + (hz + 0.002 - r) * 0.85 * np.exp(-((xs - A * 0.56) / 0.38) ** 4)
        r1 = p1[idx]
        eR, eL = float(r1[-1]), float(r1[0])          # panel 1's right and left edge heights
        r = r + (eR - float(_wr(wnoise, A, idx, cells, seed, P, hz, amp))) * np.exp(-(Xc - A) / (0.22 * A)) \
            + (eL - float(_wr(wnoise, P, idx, cells, seed, P, hz, amp))) * np.exp(-(P - Xc) / (0.22 * A))
        r = np.minimum(r, hz + 0.002).astype(F32)
        below = cv.y >= r[None, :]
        shade = smoothstep(0, 0.12, cv.y - r[None, :])
        mcol = L(col) * (1.2 - 0.6 * shade[..., None])
        img = np.where(below[..., None], mcol, img)
        rim = np.exp(-np.abs(cv.y - r[None, :]) / rim_w) * (cv.y >= r[None, :] - 0.004)
        img = img + rim[..., None] * L(rim_col) * 0.9 + cv.blur(rim[..., None] * L(rim_col), 0.004) * 0.6
        if feature == "city" and idx == 0:
            img = _skyline(cv, rng, img, hz, A)
    # floor + grid (this face's own vanishing point: a cube face looks straight ahead)
    below = cv.y > hz
    depth = np.clip(cv.y - hz, 1e-4, None)
    floor = L("#07020f") + L("#3a0c40") * np.exp(-depth / 0.02)[..., None]
    gx = (cv.x - A * 0.5) * 1.7 / depth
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
    if feature == "moon":
        refl = np.exp(-((cv.x - A * 0.6) / 0.07) ** 2) * np.exp(-depth / 0.14) * (0.5 + 0.5 * np.sin(depth * 420) ** 2)
        floor = floor + refl[..., None] * L("#7fe8ff") * 0.22
    img = np.where(below[..., None], floor, img)
    hl_ = np.exp(-np.abs(cv.y - hz) / 0.0025)
    img = img + hl_[..., None] * L("#ffd0f0") * 1.2 + cv.blur(hl_[..., None] * L("#ff71ce"), 0.01) * 1.2
    img = img + np.exp(-((cv.y - hz) / 0.035) ** 2)[..., None] * L("#ff71ce") * 0.12
    scan = 1 - 0.06 * (np.sin(cv.y * cv.h * np.pi / 2.0) ** 2) * (cv.h / 2160 + 0.5)
    return finish(cv, tonemap(img * scan[..., None], 1.1), grain=0.012, vignette=0.4)


def _wr(wn, X, idx, cells, seed, P, hz, amp):
    f = wn(np.array([X]), np.array([7.3 + idx]), cells, 400 + seed, period=P, octaves=5)
    return (hz + 0.002) - amp * 1.25 * (f[0] - 0.25) / 0.5


def _skyline(cv, rng, img, hz, A):
    """A neon city on the far shore: dark towers, rim-lit tops, a few lit windows, red beacons."""
    sil = np.zeros((cv.h, cv.w), dtype=F32)
    rim = np.zeros((cv.h, cv.w), dtype=F32)
    win = cv.zeros()
    x = A * 0.24
    while x < A * 0.9:
        bw = 0.018 + 0.04 * rng.random()
        mid = np.exp(-((x - A * 0.56) / 0.25) ** 2)
        bh = (0.02 + 0.13 * rng.random() ** 1.5) * (0.35 + 0.65 * mid)
        x0, x1 = int(x * cv.h), int((x + bw) * cv.h)
        y0, y1 = int((hz - bh) * cv.h), int(hz * cv.h)
        sil[y0:y1, x0:x1] = 1
        rim[max(0, y0 - 1):y0 + max(1, cv.h // 1080), x0:x1] = 1
        c = L("#ff71ce") if rng.random() < 0.55 else L("#01cdfe")
        for wy in range(y0 + 3 * cv.h // 1080, y1 - 2, max(2, int(0.006 * cv.h))):
            for wx in range(x0 + 2, x1 - 2, max(2, int(0.005 * cv.h))):
                if rng.random() < 0.22:
                    win[wy:wy + max(1, cv.h // 900), wx:wx + max(1, cv.h // 700)] += c * (0.4 + rng.random())
        if bh > 0.1 and rng.random() < 0.6:
            disc(cv, win, x + bw / 2, hz - bh - 0.006, 0.0018, L("#ff3040") * 2.0, soft=0.6, rim=0)
        x += bw + 0.002 + 0.01 * rng.random()
    body = L("#0d0420")
    img = img * (1 - sil[..., None]) + sil[..., None] * body
    rl = rim[..., None] * L("#ff9ae0")
    img = img + rl * 0.8 + cv.blur(rl, 0.003) * 0.8 + win + cv.blur(win, 0.002) * 1.2
    return img


# ------------------------------------------------------------------------------------- brain-freeze
_BF = {}


def bf_p1():
    """Panel 1's aurora ribbons and ridgelines exactly as rendered at 4K (all per-column, deterministic)."""
    if _BF:
        return _BF
    cv = Canvas(3840, 2160, 7)
    A = cv.aspect
    xs = np.linspace(0, A, cv.w, dtype=F32)
    rib = []
    for k, (yb, amp, ph, inten, hmax) in enumerate(((0.42, 0.09, 0.4, 1.0, 0.13), (0.28, 0.06, 2.3, 0.45, 0.09))):
        yc = yb + amp * np.sin(2 * np.pi * (0.55 * xs / A) + ph) + 0.035 * np.sin(2 * np.pi * (1.7 * xs / A) + 2 * ph) \
            + 0.04 * (W.noise1d(cv.w, 4, 90 + k, 3) - 0.5)
        hgt = 0.025 + hmax * W.noise1d(cv.w, 3, 95 + k, 2) ** 1.5
        env = smoothstep(0.0, 0.3, W.noise1d(cv.w, 3.0, 110 + k, 2) - 0.32)
        rib.append({"yc": yc, "hgt": hgt, "env": env, "inten": inten, "hmax": hmax})
    ridges = [W.ridge(cv, 0.70, amp, cells, seed, octaves=6, sharp=sharp)
              for (amp, cells, seed, sharp) in ((0.19, 1.6, 51, 0.6), (0.10, 2.6, 52, 0.5))]
    _BF.update(rib=rib, ridges=ridges, n=cv.w, A=A)
    return _BF


def _edges(arr, n, A):
    """(left value, left slope, right value, right slope) of a per-column array (slopes per world unit)."""
    du = A / (n - 1)
    return float(arr[0]), float((arr[1] - arr[0]) / du), float(arr[-1]), float((arr[-1] - arr[-2]) / du)


def _pin(vals, Xc, A, P, left_val, right_val, world_at_A, world_at_P, reach=0.18):
    """Shift a world-defined per-column curve so it meets panel 1 at both seams, fading out over `reach`."""
    return vals + (right_val - world_at_A) * np.exp(-(Xc - A) / (reach * A)) \
        + (left_val - world_at_P) * np.exp(-(P - Xc) / (reach * A))


def brain_panel(cv: Canvas, k: int, N: int) -> Image.Image:
    rng = np.random.default_rng(3000 + k)
    A, hz = cv.aspect, 0.70
    P = N * A
    U = lambda u: A + u * (P - A)  # noqa: E731
    bf = bf_p1()
    xs = np.linspace(0, A, cv.w)
    Xc = xs + k * A
    Xw = cv.x + k * A
    t = np.clip(cv.y / hz, 0, 1)[..., None]
    sky = L("#020409") * (1 - t) + L("#081626") * t
    # the milky band keeps climbing out of panel 1 and comes back down into it
    band_y = hermite(Xc, [(A, 0.12 + 0.3, 0.3 / A), (U(0.3), 0.30, -0.05), (U(0.65), 0.08, 0.0), (P, 0.12, 0.3 / A)])
    band = np.exp(-((cv.y - band_y[None, :]) / 0.1) ** 2) * wnoise(Xw, cv.y, 5, 31, period=P, octaves=5) ** 2
    sky += band[..., None] * L("#1c2a48") * 0.6
    st = cv.zeros()
    for i in range(1400):
        disc(cv, st, rng.random() * A, rng.random() * hz, 0.0005 + 0.001 * rng.random() ** 4,
             L("#e8f4ff") * (0.12 + rng.random() ** 3 * 1.5), soft=0.8, rim=0)
    sky += st + cv.blur(st, 0.0015) * 0.5
    # aurora: both ribbons continue out of panel 1 and back into it
    designs = [  # (control points over the loop between panel 1's exit and entry)
        [(0.30, 0.20, 0.0), (0.50, 0.33, 0.25), (0.72, 0.52, 0.0)],     # main: high arc over panel 2, low over panel 3
        [(0.22, 0.40, 0.0), (0.55, 0.15, 0.0), (0.85, 0.24, -0.1)],     # second: low in panel 2, crown in panel 3
    ]
    aur = cv.zeros()
    for i, (r1, des) in enumerate(zip(bf["rib"], designs)):
        lv, ls, rv, rs = _edges(r1["yc"], bf["n"], A)
        yc = hermite(Xc, [(A, rv, rs)] + [(U(u), y, sl) for u, y, sl in des] + [(P, lv, ls)])
        hw = 0.025 + r1["hmax"] * 1.3 * wnoise(Xc, np.full_like(Xc, 2.0 + i), 3 / A, 95 + i, period=P, octaves=2) ** 1.5
        hw = _pin(hw, Xc, A, P, float(r1["hgt"][0]), float(r1["hgt"][-1]),
                  float(0.025 + r1["hmax"] * 1.3 * wnoise(np.array([A]), np.array([2.0 + i]), 3 / A, 95 + i, period=P, octaves=2)[0] ** 1.5),
                  float(0.025 + r1["hmax"] * 1.3 * wnoise(np.array([P]), np.array([2.0 + i]), 3 / A, 95 + i, period=P, octaves=2)[0] ** 1.5))
        hw = np.clip(hw, 0.02, 0.3)
        rays = wnoise(Xc, np.full_like(Xc, 5.0 + i), 160 / A, 100 + i, period=P, octaves=2) ** 2 * 0.7 \
            + 0.3 * wnoise(Xc, np.full_like(Xc, 9.0 + i), 40 / A, 105 + i, period=P)
        envw = smoothstep(0.0, 0.3, wnoise(Xc, np.full_like(Xc, 3.0 + i), 3.0 / A, 110 + i, period=P, octaves=2) - 0.25)
        envw = np.maximum(envw, 0.85 * np.exp(-((Xc - U(designs[i][0][0])) / (0.25 * A)) ** 2))   # the arc is lit
        e0 = float(smoothstep(0.0, 0.3, wnoise(np.array([A]), np.array([3.0 + i]), 3.0 / A, 110 + i, period=P, octaves=2)[0] - 0.25))
        e1 = float(smoothstep(0.0, 0.3, wnoise(np.array([P]), np.array([3.0 + i]), 3.0 / A, 110 + i, period=P, octaves=2)[0] - 0.25))
        envw = np.clip(_pin(envw, Xc, A, P, float(r1["env"][0]), float(r1["env"][-1]), e0, e1, 0.12), 0, 1)
        slope = np.abs(np.gradient(yc) * cv.w / A)
        fold = 1 + 1.5 * np.clip(slope - 0.15, 0, 2)
        dy = cv.y - yc[None, :]
        lower = np.exp(-np.clip(dy, 0, None) / 0.0045)
        upper = np.exp(-np.clip(-dy, 0, None) / hw[None, :])
        curtain = lower * upper * (rays * envw * fold * r1["inten"])[None, :]
        h = np.clip(-dy / (hw[None, :] * 2.2), 0, 1)
        col = L("#38ffb0")[None, None, :] * (1 - smoothstep(0.0, 0.5, h))[..., None] \
            + L("#3cc8ff") * (smoothstep(0.15, 0.55, h) * (1 - smoothstep(0.55, 0.95, h)))[..., None] \
            + L("#9b7dff") * smoothstep(0.5, 1.0, h)[..., None]
        aur += curtain[..., None].astype(F32) * col
    aur = cv.blur(aur, 0.0012)
    sky = sky + aur * 1.7 + cv.blur(aur, 0.012) * 0.9 + cv.blur(aur, 0.06) * 0.45
    img = sky
    for j, (amp, cells, seed, col, snow_amt, sharp) in enumerate(((0.19, 1.6, 51, "#0d1828", 0.9, 0.6),
                                                                  (0.10, 2.6, 52, "#03060b", 0.35, 0.5))):
        def rw(X):
            f = wnoise(X, np.full_like(X, 4.0 + j), cells, 500 + seed, period=P, octaves=6)
            g = 1 - np.abs(2 * wnoise(X, np.full_like(X, 6.0 + j), cells * 1.3, 600 + seed, period=P, octaves=6) - 1)
            return hz - amp * 1.6 * np.clip((f * (1 - sharp) + g * sharp) - 0.3, 0, 1)
        r = rw(Xc)
        if k % 2 == 1 and j == 0:      # the glacier: one tall peak under the aurora's arc
            r = r - 0.2 * np.clip(1 - np.abs(xs - A * 0.5) / (0.42 * A), 0, 1) ** 1.6
        if k % 2 == 0 and j == 0:      # the lake side: the far range sinks low
            r = r + (hz - r) * 0.55 * seam_weight(Xc, A, P, 0.5)
        lv, rvv = float(bf["ridges"][j][0]), float(bf["ridges"][j][-1])
        r = _pin(r, Xc, A, P, lv, rvv, float(rw(np.array([A]))[0]), float(rw(np.array([P]))[0]), 0.16)
        r = np.minimum(r, hz).astype(F32)
        below = cv.y >= r[None, :]
        depthm = np.clip(cv.y - r[None, :], 0, None)
        k_ = np.exp(-0.5 * (np.linspace(-3, 3, max(7, int(cv.w * 0.08) | 1))) ** 2)
        rs = np.convolve(np.pad(r, len(k_), mode="edge"), k_ / k_.sum(), mode="same")[len(k_):-len(k_)]
        slope = np.gradient(rs) * cv.w / A
        lit = (smoothstep(-0.3, 0.4, -slope)[None, :] * 0.7 + 0.3)
        gfield = 1 - np.abs(2 * wnoise(Xw, cv.y, 9, seed + 7, period=P, octaves=4) - 1)
        gul = cv.sample(gfield, (cv.x + 0.9 * depthm * np.sign(slope + 1e-6)[None, :]) * cv.h, (r[None, :] + depthm * 0.25) * cv.h)
        snow = np.exp(-depthm / (0.025 + 0.06 * gul ** 2)) * lit * snow_amt
        mcol = L(col) * (1 + 0.6 * np.exp(-depthm / 0.08))[..., None] + snow[..., None] * L("#7fa6cc") * 0.55
        img = np.where(below[..., None], mcol, img)
        rim = np.exp(-np.abs(cv.y - r[None, :]) / 0.0012) * below
        img = img + rim[..., None] * L("#6fd6ff") * 0.12
    lake = cv.y > hz
    src = np.clip(2 * hz - cv.y, 0, hz)
    wob = (W.noise1d(cv.h, 300, 61, 1)[:, None] - 0.5) * 0.004
    mir = cv.sample(img.astype(F32), (cv.x + wob) * cv.h, src * cv.h)
    smear = np.stack([np.asarray(Image.fromarray(np.ascontiguousarray(mir[..., c], dtype=F32), mode="F")
                                 .resize((cv.w, max(1, cv.h // 18)), Image.BOX).resize((cv.w, cv.h), Image.BICUBIC), dtype=F32)
                      for c in range(3)], -1)
    fade = np.exp(-(cv.y - hz) / 0.3)[..., None]
    sheen = wnoise(Xw, cv.y, 3, 64, period=P, octaves=3)
    streak = wnoise(Xw * 0.03, cv.y, 40, 65, octaves=2)
    ice = L("#050b14") + (sheen * streak)[..., None] * L("#12243c") * 0.5
    lakec = (mir * 0.35 + smear * 0.35) * fade + ice
    img = np.where(lake[..., None], lakec, img)
    img = img + np.exp(-np.abs(cv.y - hz) / 0.0015)[..., None] * L("#8fe3ff") * 0.18
    return finish(cv, tonemap(img.astype(F32), 1.3), grain=0.011, vignette=0.45)


# ------------------------------------------------------------------------------------- hellfire (continuation)
class LoopVoronoi:
    """Jittered-grid Voronoi on a loop of circumference `circ` px, identical to wallgen.voronoi(seed) for the
    table columns ix_lo..ix_hi (panel 1's own cells, so its cracks continue exactly across both of its edges);
    the rest of the loop is closed with uniform columns (within 1 % of the cell size). One point per cell, 3x3
    search, same update order as wallgen.voronoi -> (F1, F2, id, id2) in cell units."""
    T = 512

    def __init__(self, cell, seed, circ, ix_lo, ix_hi):
        rng = np.random.default_rng(seed)
        jit = rng.random((self.T, self.T, 2)).astype(F32)
        hashv = rng.random((self.T, self.T)).astype(F32)
        self.cell, self.circ = float(cell), float(circ)
        x_a, x_b = (ix_hi + 1) * cell, ix_lo * cell + circ
        n_new = max(1, int(round((x_b - x_a) / cell)))
        w_new = (x_b - x_a) / n_new
        ixs = list(range(ix_lo, ix_hi + 1)) + [100000 + i for i in range(n_new)]
        left = [ix * cell for ix in range(ix_lo, ix_hi + 1)] + [x_a + i * w_new for i in range(n_new)]
        width = [cell] * (ix_hi - ix_lo + 1) + [w_new] * n_new
        self.x0 = ix_lo * cell
        self.left = np.array(left, dtype=np.float64) - self.x0
        self.ncol = len(left)
        self.row0 = -12
        rows = np.arange(self.row0, 80)
        C, R = np.meshgrid(np.arange(self.ncol), rows, indexing="ij")
        IX = np.array(ixs)[C] % self.T
        IY = R % self.T
        self.ptx = (np.array(left)[C] - self.x0 + (0.1 + 0.8 * jit[IY, IX, 0]) * np.array(width)[C]).astype(np.float64)
        self.pty = ((R + 0.1 + 0.8 * jit[IY, IX, 1]) * cell).astype(np.float64)
        self.hsh = hashv[IY, IX]

    def __call__(self, px, py):
        px = np.asarray(px, dtype=np.float64)
        py = np.asarray(py, dtype=np.float64)
        rel = px - self.x0
        base = np.floor(rel / self.circ) * self.circ
        u = rel - base
        c = np.clip(np.searchsorted(self.left, u, side="right") - 1, 0, self.ncol - 1)
        r = np.floor(py / self.cell).astype(np.int64) - self.row0
        shape = px.shape
        f1 = np.full(shape, 9.0, dtype=F32)
        f2 = np.full(shape, 9.0, dtype=F32)
        idv = np.zeros(shape, dtype=F32)
        id2 = np.zeros(shape, dtype=F32)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                cc = c + dx
                shift = np.where(cc < 0, -self.circ, np.where(cc >= self.ncol, self.circ, 0.0)) + base
                cc = cc % self.ncol
                rr = np.clip(r + dy, 0, self.ptx.shape[1] - 1)
                d = (np.hypot(self.ptx[cc, rr] + shift - rel, self.pty[cc, rr] - py) / self.cell).astype(F32)
                h = self.hsh[cc, rr]
                closer = d < f1
                second = (~closer) & (d < f2)
                id2 = np.where(closer, idv, np.where(second, h, id2))
                f2 = np.where(closer, f1, np.minimum(f2, d))
                idv = np.where(closer, h, idv)
                f1 = np.minimum(f1, d)
        return f1, f2, idv, id2


_HF = {}


def hellfire_p1():
    """Panel 1 (wallgen.hellfire, 3840x2160, seed 7) replayed: the edge columns of every large-scale field it
    draws from (each noise octave group separately), and its embers. Deterministic: same calls, same order."""
    if _HF:
        return _HF
    cv = Canvas(3840, 2160, 7)
    rng = cv.rng
    comps = {}
    for name, args in (("wx3", (3, 1, 3)), ("wx7", (7, 13, 2)), ("wx20", (20, 11, 2)),
                       ("wy3", (3, 2, 3)), ("wy7", (7, 14, 2)), ("wy20", (20, 12, 2))):
        comps[name] = cv.noise(args[0], args[1], octaves=args[2])
    comps["heat22"] = cv.noise(2.2, 5, octaves=4)
    comps["heat8"] = cv.noise(8, 6, octaves=2)
    comps["tex"] = cv.noise(110, 8, octaves=4)
    comps["ridged"] = cv.noise(30, 15, octaves=4)
    comps["smoke"] = cv.noise(2.0, 9, octaves=5)
    # panel 1's lava and its two glows, exactly as wallgen.hellfire draws them (for the glow at the seams)
    A = cv.aspect
    wx = (comps["wx3"] - 0.5) * 0.13 + (comps["wx7"] - 0.5) * 0.05 + (comps["wx20"] - 0.5) * 0.016
    wy = (comps["wy3"] - 0.5) * 0.13 + (comps["wy7"] - 0.5) * 0.05 + (comps["wy20"] - 0.5) * 0.016
    px, py = (cv.x + wx) * cv.h, (cv.y + wy) * cv.h
    f1, f2, cid = W.voronoi(cv, px, py, 0.085 * cv.h, 3)
    cid2 = W.voronoi.id2
    lo, hi = np.minimum(cid, cid2), np.maximum(cid, cid2)
    eid = np.mod(np.sin(lo * 127.1 + hi * 311.7) * 43758.5453, 1.0).astype(F32)
    g1, g2, _ = W.voronoi(cv, px * 2.3 + 77, py * 2.3 + 13, 0.085 * cv.h, 4)
    edge, subd = f2 - f1, g2 - g1
    river = np.exp(-((cv.y - (0.92 - 0.55 * (cv.x / A) + 0.08 * np.sin(cv.x * 3.2))) / 0.22) ** 2)
    heat = np.clip(river * 0.9 + (comps["heat22"] - 0.45) * 0.9, 0, 1) * (0.55 + 0.45 * comps["heat8"])
    w = (0.012 + 0.06 * heat ** 1.5) * (0.4 + 1.3 * eid ** 2)
    crack = np.exp(-edge / w) * heat ** 0.8 * (0.6 + 0.6 * eid) + np.exp(-subd / (0.012 + 0.02 * heat)) * heat ** 2 * 0.45
    molten = smoothstep(0.62, 0.95, heat) * (1 - smoothstep(0.0, 0.55, f1)) * 0.35
    gzone = 0.25 + 0.75 * np.exp(-(((cv.x - A * 0.72) / 0.5) ** 2 + ((cv.y - 0.4) / 0.3) ** 2))
    gmask = cv.blur((eid < 0.2 * gzone).astype(F32) * smoothstep(0.0, 0.25, 0.25 - edge), 0.002)
    t_ = np.clip(crack + molten, 0, 2.5)
    lava = _fire_cols(t_) * (1 - gmask[..., None]) + _green_cols(t_) * gmask[..., None] * 1.15
    glows = {"light": cv.blur(lava, 0.01), "glow": cv.blur(lava, 0.05)}
    del wx, wy, px, py, f1, f2, cid, cid2, eid, g1, g2, edge, subd, heat, crack, molten, gmask, t_, lava
    embers = []
    for i in range(150):
        x, y = rng.random() * A, rng.random() ** 0.8
        col = "#ff7a1a" if rng.random() < 0.85 else "#5dff7a"
        b = (0.4 + 1.6 * rng.random() ** 3)
        r0 = 0.0009 + 0.0012 * rng.random()
        drift = rng.normal(0, 0.0004)
        embers.append((x, y, col, b, r0, drift))
    _HF.update(edges={k: (v[:, 0].copy(), v[:, -1].copy()) for k, v in comps.items()}, embers=embers, A=A,
               glow_edges={k: (v[:, 0].copy(), v[:, -1].copy()) for k, v in glows.items()})
    return _HF


HF_COMPS = {  # name: (cells per unit height, octaves, world seed, weight in the panel-1 formula)
    "wx3": (3, 3, 901), "wx7": (7, 2, 902), "wx20": (20, 2, 903), "wy3": (3, 3, 904), "wy7": (7, 2, 905), "wy20": (20, 2, 906),
    "heat22": (2.2, 4, 907), "heat8": (8, 2, 908), "smoke": (2.0, 5, 909), "tex": (110, 4, 910), "ridged": (30, 4, 911),
}


def _hf_field(name, X, Y, A, P):
    """A panel-1 noise group continued over the loop: periodic world noise, shifted to meet panel 1's exact edge
    columns at both seams (the shift fades out over about one feature of that group, so it reads as noise)."""
    cells, octs, seed = HF_COMPS[name]
    left, right = hellfire_p1()["edges"][name]
    n = Y.shape[0]
    ys = np.linspace(0, 1, len(left))
    yv = Y[:, 0]
    eL = np.interp(yv, ys, left).astype(F32)[:, None]
    eR = np.interp(yv, ys, right).astype(F32)[:, None]
    f = wnoise(X, Y, cells, seed, period=P, octaves=octs)
    reach = 0.9 / cells
    fA = wnoise(np.full_like(Y, A), Y, cells, seed, period=P, octaves=octs)
    fP = wnoise(np.full_like(Y, P), Y, cells, seed, period=P, octaves=octs)
    return (f + (eR - fA) * np.exp(-(X - A) / reach) + (eL - fP) * np.exp(-(P - X) / reach)).astype(F32)


def hellfire_world(A, N):
    """The river of heat over the loop: panel 1's river (y = 0.92 - 0.55 x/A + 0.08 sin 3.2x) leaves its right
    edge high and enters its left edge at the bottom; between, it crests in panel 2 and sinks through panel 3."""
    P = N * A
    yR = 0.92 - 0.55 + 0.08 * math.sin(3.2 * A)
    sR = -0.55 / A + 0.256 * math.cos(3.2 * A)
    yL, sL = 0.92, -0.55 / A + 0.256
    U = lambda u: A + u * (P - A)  # noqa: E731
    river = [(A, yR, sR), (U(0.16), 0.25, 0.0), (U(0.42), 0.46, 0.42), (U(0.66), 0.74, 0.22), (U(0.86), 0.93, 0.02), (P, yL, sL)]
    green = [(U(0.27), 0.30, 0.5), (U(0.74), 0.70, 0.45)]          # (x, y, radius): where hellfire seeps
    return {"P": P, "river": river, "green": green}


def hellfire_cont_panel(cv: Canvas, k: int, N: int) -> Image.Image:
    """Continuation: the crust of panel 1 goes on around the loop. One crack network (LoopVoronoi: panel 1's
    cells, continued), one river of heat, smoke and warp pinned to panel 1 at both seams, panel 1's embers that
    cross its edges replayed. Panel k covers world x in [kA, (k+1)A)."""
    A = cv.aspect
    wd = hellfire_world(A, N)
    P = wd["P"]
    rng = np.random.default_rng(6000 + k)
    # drawn on a canvas that reaches into a neighbor made here too (not into panel 1, whose glow was blurred with
    # its edge held), so the glow at a seam between two of these panels is the true, continuous one
    m = int(0.18 * cv.h)
    mL = 0 if k == 1 else m
    mR = 0 if k == N - 1 else m
    fin = cv
    cv = Canvas(fin.w + mL + mR, fin.h, 100 + k)
    ox = mL / cv.h
    X = cv.x + k * A - ox
    Y = cv.y
    F = {nm: _hf_field(nm, X, Y, A, P) for nm in HF_COMPS}
    wx = (F["wx3"] - 0.5) * 0.13 + (F["wx7"] - 0.5) * 0.05 + (F["wx20"] - 0.5) * 0.016
    wy = (F["wy3"] - 0.5) * 0.13 + (F["wy7"] - 0.5) * 0.05 + (F["wy20"] - 0.5) * 0.016
    s4 = cv.h / 2160.0                                   # Voronoi runs in panel 1's 4K pixel units at any size
    px, py = (X + wx) * 2160.0, (Y + wy) * 2160.0
    cell = 0.085 * 2160.0
    circ = P * 2160.0
    vor = _HF.setdefault("vor", LoopVoronoi(cell, 3, circ, -3, int(A * 2160 / cell) + 3))
    sub = _HF.setdefault("sub", LoopVoronoi(cell, 4, circ * 2.3, -4, int((A * 2160 * 2.3 + 77) / cell) + 4))
    f1, f2, cid, cid2 = vor(px, py)
    g1, g2, _, _ = sub(px * 2.3 + 77, py * 2.3 + 13)
    lo, hi = np.minimum(cid, cid2), np.maximum(cid, cid2)
    eid = np.mod(np.sin(lo * 127.1 + hi * 311.7) * 43758.5453, 1.0).astype(F32)
    edge, subd = f2 - f1, g2 - g1
    yr = hermite(X[0], wd["river"]).astype(F32)[None, :]
    river = np.exp(-((Y - yr) / 0.22) ** 2)
    heat = np.clip(river * 0.9 + (F["heat22"] - 0.45) * 0.9, 0, 1)
    heat = heat * (0.55 + 0.45 * F["heat8"])
    w = (0.012 + 0.06 * heat ** 1.5) * (0.4 + 1.3 * eid ** 2)
    crack = np.exp(-edge / w) * heat ** 0.8 * (0.6 + 0.6 * eid)
    crack += np.exp(-subd / (0.012 + 0.02 * heat)) * heat ** 2 * 0.45
    molten = smoothstep(0.62, 0.95, heat) * (1 - smoothstep(0.0, 0.55, f1)) * 0.35
    # green hellfire: panel 1's zone (and its copy one loop over) + this loop's own, kept off panel 1's seams
    gz = np.exp(-(((X - A * 0.72) / 0.5) ** 2 + ((Y - 0.4) / 0.3) ** 2)) + np.exp(-(((X - P - A * 0.72) / 0.5) ** 2 + ((Y - 0.4) / 0.3) ** 2))
    own = sum(np.exp(-(((X - gx_) / r_) ** 2 + ((Y - gy_) / 0.28) ** 2)) for gx_, gy_, r_ in wd["green"])
    gzone = 0.25 + 0.75 * (gz + own * seam_weight(X, A, P, 0.3))
    gmask = (eid < 0.2 * gzone).astype(F32) * smoothstep(0.0, 0.25, 0.25 - edge)
    gmask = cv.blur(gmask, 0.002)
    t_ = np.clip(crack + molten, 0, 2.5)
    lava = _fire_cols(t_) * (1 - gmask[..., None]) + _green_cols(t_) * gmask[..., None] * 1.15
    dome = np.clip(1 - f1 / 0.8, 0, 1)
    tex = np.clip(F["tex"], 0, 1)
    ridged = 1 - np.abs(2 * np.clip(F["ridged"], 0, 1) - 1)
    rock = L("#2c211e") * (0.3 + 0.9 * dome[..., None] ** 0.7) * (0.3 + 1.2 * tex[..., None] ** 1.5) * (0.6 + 0.6 * ridged[..., None] ** 3)
    rock = rock * (0.75 + 0.5 * cid[..., None])
    lip = np.exp(-edge / 0.05) * (1 - np.exp(-edge / 0.012))
    # the glows, held to panel 1's at its seams (panel 1 blurred them with its edge held, so its edge glow only
    # knows its own side; the shift fades over about one blur radius)
    gl = {"light": cv.blur(lava, 0.01), "glow": cv.blur(lava, 0.05)}
    ge = hellfire_p1()["glow_edges"]
    ys = np.linspace(0, 1, len(ge["light"][0]))
    for nm, reach in (("light", 0.012), ("glow", 0.06)):
        eL = np.stack([np.interp(Y[:, 0], ys, ge[nm][0][:, c]) for c in range(3)], -1).astype(F32)
        eR = np.stack([np.interp(Y[:, 0], ys, ge[nm][1][:, c]) for c in range(3)], -1).astype(F32)
        if mL == 0:     # this panel's left edge meets panel 1's right edge
            gl[nm] = gl[nm] + (eR - gl[nm][:, 0])[:, None, :] * np.exp(-np.clip(X - A, 0, None) / reach)[..., None]
        if mR == 0:     # this panel's right edge meets panel 1's left edge
            gl[nm] = gl[nm] + (eL - gl[nm][:, -1])[:, None, :] * np.exp(-np.clip(P - X, 0, None) / reach)[..., None]
    light = np.clip(gl["light"], 0, None)
    img = rock + rock * light * 9.0 + lip[..., None] * light * 1.2 + lava * 1.4 + light * 0.7 + np.clip(gl["glow"], 0, None) * 0.5
    smoke = F["smoke"]
    top = 1 - smoothstep(0.0, 0.55, Y)
    img = img * (1 - 0.65 * top[..., None] * smoke[..., None])
    img = img + (smoke * top)[..., None] * L("#2a0604") * 0.25
    # embers: panel 1's that cross into this panel, then this panel's own (same look, fewer near panel 1's seams)
    em = cv.zeros()
    p1 = hellfire_p1()
    for (x, y, col, b, r0, drift) in p1["embers"]:
        for shift in (A * k, A * k - P):
            lx = x - shift
            if -0.01 < lx < A + 0.01 and (lx < 0.01 or lx > A - 0.01):
                for kk in range(14):
                    disc(cv, em, ox + lx + kk * drift, y + kk * 0.0009, r0 * (1 - kk / 16), L(col) * b * (1 - kk / 14) ** 1.5 * 0.5, soft=0.7, rim=0)
    for i in range(150):
        x, y = rng.random() * A, rng.random() ** 0.8
        col = L("#ff7a1a") if rng.random() < 0.85 else L("#5dff7a")
        b = (0.4 + 1.6 * rng.random() ** 3) * float(seam_weight(np.array(x + k * A), A, P, 0.02))
        r0 = 0.0009 + 0.0012 * rng.random()
        drift = rng.normal(0, 0.0004)
        for kk in range(14):
            disc(cv, em, ox + x + kk * drift, y + kk * 0.0009, r0 * (1 - kk / 16), col * b * (1 - kk / 14) ** 1.5 * 0.5, soft=0.7, rim=0)
    img = img + em + cv.blur(em, 0.004) * 1.2
    img = img[:, mL:mL + fin.w]
    return finish(fin, tonemap(img.astype(F32), 1.1), grain=0.014, vignette=0.55)


# ------------------------------------------------------------------------------------- hellfire (variants)
def _crust(cv, rng, heat, gzone, ember_n=150, seed=3, smoke_top=0.55):
    """hellfire's lava crust for an arbitrary heat field (same look as panel 1): plates, molten cracks,
    green hellfire seams where gzone is high, smoke and embers."""
    A = cv.aspect
    wx = (cv.noise(3, 1, octaves=3) - 0.5) * 0.13 + (cv.noise(7, 13, octaves=2) - 0.5) * 0.05 + (cv.noise(20, 11, octaves=2) - 0.5) * 0.016
    wy = (cv.noise(3, 2, octaves=3) - 0.5) * 0.13 + (cv.noise(7, 14, octaves=2) - 0.5) * 0.05 + (cv.noise(20, 12, octaves=2) - 0.5) * 0.016
    px, py = (cv.x + wx) * cv.h, (cv.y + wy) * cv.h
    f1, f2, cid = W.voronoi(cv, px, py, 0.085 * cv.h, seed)
    cid2 = W.voronoi.id2
    lo, hi = np.minimum(cid, cid2), np.maximum(cid, cid2)
    eid = np.mod(np.sin(lo * 127.1 + hi * 311.7) * 43758.5453, 1.0).astype(F32)
    g1, g2, _ = W.voronoi(cv, px * 2.3 + 77, py * 2.3 + 13, 0.085 * cv.h, seed + 1)
    edge, sub = f2 - f1, g2 - g1
    w = (0.012 + 0.06 * heat ** 1.5) * (0.4 + 1.3 * eid ** 2)
    crack = np.exp(-edge / w) * heat ** 0.8 * (0.6 + 0.6 * eid)
    crack += np.exp(-sub / (0.012 + 0.02 * heat)) * heat ** 2 * 0.45
    molten = smoothstep(0.62, 0.95, heat) * (1 - smoothstep(0.0, 0.55, f1)) * 0.35
    gmask = (eid < 0.2 * gzone).astype(F32) * smoothstep(0.0, 0.25, 0.25 - edge)
    gmask = cv.blur(gmask, 0.002)
    t_ = np.clip(crack + molten, 0, 2.5)
    lava = _fire_cols(t_) * (1 - gmask[..., None]) + _green_cols(t_) * gmask[..., None] * 1.15
    dome = np.clip(1 - f1 / 0.8, 0, 1)
    tex = cv.noise(110, 8, octaves=4)
    ridged = 1 - np.abs(2 * cv.noise(30, 15, octaves=4) - 1)
    rock = L("#2c211e") * (0.3 + 0.9 * dome[..., None] ** 0.7) * (0.3 + 1.2 * tex[..., None] ** 1.5) * (0.6 + 0.6 * ridged[..., None] ** 3)
    rock = rock * (0.75 + 0.5 * cid[..., None])
    lip = np.exp(-edge / 0.05) * (1 - np.exp(-edge / 0.012))
    light = cv.blur(lava, 0.01)
    img = rock + rock * light * 9.0 + lip[..., None] * light * 1.2 + lava * 1.4 + light * 0.7 + cv.blur(lava, 0.05) * 0.5
    smoke = cv.noise(2.0, 9, octaves=5)
    top = 1 - smoothstep(0.0, smoke_top, cv.y)
    img = img * (1 - 0.65 * top[..., None] * smoke[..., None]) + (smoke * top)[..., None] * L("#2a0604") * 0.25
    return img, f1, edge


def _fire_cols(t_):
    return L("#3a0202")[None, None, :] * np.clip(t_ * 3, 0, 1)[..., None] + L("#ff2a06") * np.clip(t_ * 1.6 - 0.15, 0, 1)[..., None] \
        + L("#ff8a1a") * np.clip(t_ * 1.4 - 0.7, 0, 1)[..., None] + L("#ffe08a") * np.clip(t_ - 1.1, 0, 1)[..., None]


def _green_cols(t_):
    return L("#14ff4e")[None, None, :] * np.clip(t_ * 1.5, 0, 1.2)[..., None] + L("#d6ff7a") * np.clip(t_ - 0.9, 0, 1)[..., None]


def _embers(cv, rng, n, green=0.15, origin=None, spread=None):
    em = cv.zeros()
    A = cv.aspect
    for i in range(n):
        if origin is None:
            x, y = rng.random() * A, rng.random() ** 0.8
            vx, vy = rng.normal(0, 0.0004), 0.0009
        else:
            ox, oy = origin(rng)
            ang = rng.random() * 2 * np.pi
            dist = spread * rng.random() ** 0.6
            x, y = ox + np.cos(ang) * dist, oy + np.sin(ang) * dist * 0.8
            sp = 0.0012 + 0.002 * rng.random()
            vx, vy = -np.cos(ang) * sp, -np.sin(ang) * sp * 0.8           # streak points back to the rift
        col = L("#ff7a1a") if rng.random() > green else L("#5dff7a")
        b = (0.4 + 1.6 * rng.random() ** 3)
        r0 = 0.0009 + 0.0014 * rng.random()
        for kk in range(14):
            disc(cv, em, x + kk * vx, y + kk * vy, r0 * (1 - kk / 16), col * b * (1 - kk / 14) ** 1.5 * 0.5, soft=0.7, rim=0)
    return em + cv.blur(em, 0.004) * 1.2


def hellfire_panel(cv: Canvas, k: int, N: int) -> Image.Image:
    """The acts (wallpapers.variants, shipped as act-2.jpg / act-3.jpg): act 2 'eruption': a rift tears the
    crust open, molten core, green hellfire licking its lips, a storm of embers flung outward. Act 3 'the gate':
    a ring of green hellfire around a swirling void."""
    rng = np.random.default_rng(4000 + k)
    A = cv.aspect
    act = "eruption" if (k - 1) % 2 == 0 else "gate"
    if act == "eruption":
        fy = 0.56 + 0.16 * np.sin(cv.x * 2.1 + 0.6) - 0.22 * (cv.x / A - 0.5) + 0.03 * np.sin(cv.x * 9.0)
        dy = cv.y - fy
        heat = np.clip(np.exp(-(dy / 0.24) ** 2) * 1.0 + (cv.noise(2.2, 5, octaves=4) - 0.42) * 0.8, 0, 1)
        heat = heat * (0.6 + 0.4 * cv.noise(8, 6, octaves=2))
        gzone = 0.15 + 1.6 * np.exp(-(dy / 0.07) ** 2)
        img, f1, edge = _crust(cv, rng, heat, gzone, seed=5)
        wid = 0.012 + 0.012 * cv.noise(4, 21, octaves=2)
        core = np.exp(-(np.abs(dy) / wid) ** 2)
        rafts = smoothstep(0.55, 0.62, cv.noise(18, 25, octaves=3)) * smoothstep(0.3, 0.8, core)   # cooling crust floating on it
        flow = 0.5 + 0.5 * np.sin(cv.x * 70 + cv.noise(12, 22, octaves=2) * 9) ** 2
        tcore = (0.75 + 0.55 * flow) * (1 - 0.85 * rafts)
        img = img * (1 - core[..., None]) + core[..., None] * (_fire_cols(tcore) * 1.15 + L("#2c211e") * rafts[..., None] * 0.6)
        lips = np.exp(-((np.abs(dy) - wid * 1.4) / 0.006) ** 2) * (cv.noise(6, 23, octaves=3) > 0.42)
        tongues = np.clip((cv.noise(14, 24, octaves=3) - 0.45) * 3, 0, 1) * np.exp(-np.clip(-dy * np.sign(dy), 0, None)) \
            * np.exp(-(np.abs(dy) / 0.05) ** 2)
        gl = (lips * 0.9 + tongues * 0.35)[..., None] * _green_cols(np.full_like(lips, 1.2))
        img = img + gl * 1.1 + cv.blur(gl, 0.006) * 0.9 + cv.blur(gl, 0.04) * 0.25
        img = img + cv.blur(core[..., None] * L("#ff4a08"), 0.05) * 0.6
        xs = np.linspace(0.1 * A, 0.9 * A, 64)
        fys = 0.56 + 0.16 * np.sin(xs * 2.1 + 0.6) - 0.22 * (xs / A - 0.5) + 0.03 * np.sin(xs * 9.0)
        img = img + _embers(cv, rng, 420, green=0.22, origin=lambda r: (lambda j: (xs[j], fys[j]))(r.integers(len(xs))), spread=0.35)
    else:
        cx, cy, R = A * 0.5, 0.5, 0.29
        dx, dy = cv.x - cx, cv.y - cy
        rr = np.sqrt(dx * dx + dy * dy) + 1e-6
        th = np.arctan2(dy, dx)
        wob = (cv.noise(5, 31, octaves=3) - 0.5) * 0.03
        ring = np.exp(-((rr - R + wob) / 0.06) ** 2)
        spokes = np.abs(np.sin(7 * th + (cv.noise(3, 32, octaves=2) - 0.5) * 3)) ** 6 * np.exp(-np.clip(rr - R, 0, None) / 0.3) * (rr > R)
        heat = np.clip(ring * 1.0 + spokes * 0.9 + (cv.noise(2.2, 5, octaves=4) - 0.4) * 0.8, 0, 1)
        heat = heat * (0.6 + 0.4 * cv.noise(8, 6, octaves=2))
        gzone = 0.1 + 2.0 * ring
        img, f1, edge = _crust(cv, rng, heat, gzone, seed=7)
        inside = 1 - smoothstep(R - 0.05, R - 0.015, rr + wob)
        lr = np.log(rr + 0.015)
        spiral = ((th + 2.4 * lr) / (2 * np.pi)) % 1.0          # arms of a log spiral, periodic in angle
        sw = wnoise(spiral * 7.0, lr * 0.9 + 5, 1.6, 41, period=7.0, octaves=4)
        sw = np.clip((sw - 0.25) * 1.6, 0, 1)
        vortex = (L("#160202") + L("#a0140a") * (sw ** 3)[..., None] * 1.3 + L("#ff5a10") * (np.clip(sw - 0.72, 0, 1) * 3)[..., None]) \
            * (0.25 + 0.75 * smoothstep(0.0, R, rr))[..., None]
        img = img * (1 - inside[..., None]) + vortex * inside[..., None]
        band = np.exp(-((rr - R + wob) / 0.011) ** 2) * (0.75 + 0.25 * np.sin(th * 40 + sw * 6) ** 2)
        gl = band[..., None] * _green_cols(np.full_like(band, 1.6))
        img = img + gl * 1.6 + cv.blur(gl, 0.006) * 1.4 + cv.blur(gl, 0.03) * 0.9 + cv.blur(gl, 0.1) * 0.5
        em = cv.zeros()
        for i in range(260):            # embers spiraling into the void
            a0, r0 = rng.random() * 2 * np.pi, R * (0.25 + 0.85 * rng.random())
            col = L("#ff7a1a") if rng.random() > 0.25 else L("#5dff7a")
            b = 0.5 + 1.5 * rng.random() ** 3
            for kk in range(12):
                a, r = a0 - kk * 0.035, r0 * (1 + kk * 0.012)
                disc(cv, em, cx + np.cos(a) * r, cy + np.sin(a) * r, 0.0013 * (1 - kk / 14), col * b * (1 - kk / 12) ** 1.5 * 0.5,
                     soft=0.7, rim=0)
        img = img + em + cv.blur(em, 0.004) * 1.3
    return finish(cv, tonemap(img.astype(F32), 1.1), grain=0.014, vignette=0.55)


# ------------------------------------------------------------------------------------- root-access (variants)
GLYPHS = [chr(c) for c in range(0xFF66, 0xFF9D)] + list("0123456789Z:・.=*+-<>|")


def root_panel(cv: Canvas, k: int, N: int) -> Image.Image:
    """Act 2 'the floor': the rain lands on a phosphor grid and splashes; act 3 'the tunnel': glyph streams
    rushing out of a vanishing point."""
    rng = np.random.default_rng(5000 + k)
    A = cv.aspect
    act = (k - 1) % 2
    img = np.zeros((cv.h, cv.w, 3), dtype=F32)
    t = cv.y[..., None]
    img += L("#010603") * (1 - t) + L("#02140a") * t
    img += (cv.noise(2, 71, octaves=3) ** 2)[..., None] * L("#03240f") * 0.6
    if act == 0:
        hz = 0.6
        rain = np.zeros_like(img)
        for layer, (size, dens, bright, blur, trail, ground) in enumerate(((0.014, 0.75, 0.22, 0.0012, 16, hz + 0.004),
                                                                           (0.022, 0.42, 0.5, 0.0005, 20, hz + 0.05),
                                                                           (0.034, 0.24, 1.0, 0.0, 24, hz + 0.19))):
            px = max(6, int(size * cv.h))
            font = W._glyph_font(px)
            mask, heads, spl = (Image.new("L", (cv.w, cv.h), 0) for _ in range(3))
            dr, dh, ds = ImageDraw.Draw(mask), ImageDraw.Draw(heads), ImageDraw.Draw(spl)
            for c in range(int(cv.w / (px * 0.95))):
                if rng.random() > dens:
                    continue
                x = int(c * px * 0.95 + rng.normal(0, px * 0.05))
                gy = (ground + rng.normal(0, 0.012 * (layer + 1))) * cv.h
                head = gy - rng.random() * px * trail * 0.6 if rng.random() < 0.55 else rng.random() * gy
                length = int(trail * (0.5 + rng.random()))
                for j in range(length):
                    y = int(head - j * px * 1.05)
                    if y < -px or y > gy - px * 0.6:
                        continue
                    a = (1 - j / length) ** 1.6
                    (dh if j == 0 else dr).text((x, y), GLYPHS[rng.integers(len(GLYPHS))],
                                                fill=int(255 * (1.0 if j == 0 else a * (0.55 + 0.45 * rng.random()))), font=font)
                if head > gy - px * 1.5:   # this stream is hitting the floor right now: a splash ring
                    rw, rh = px * (1.2 + 1.5 * rng.random()), px * 0.22 * (1 + layer * 0.3)
                    ds.ellipse((x + px / 2 - rw, gy - rh, x + px / 2 + rw, gy + rh), outline=200, width=max(1, cv.h // 1080))
            m, h, sp = (np.asarray(im, dtype=F32) / 255 for im in (mask, heads, spl))
            if blur:
                m, h = cv.blur(m, blur), cv.blur(h, blur)
            lay = m[..., None] * L("#00ff55") * bright + h[..., None] * L("#d8ffe6") * bright * 1.6 + sp[..., None] * L("#9dffcb") * bright
            rain += lay
        floor = cv.y > hz
        depth = np.clip(cv.y - hz, 1e-4, None)
        gx = (cv.x - A * 0.5) * 1.6 / depth
        gz = 0.9 / depth

        def gline(u, w):
            fw = np.abs(np.gradient(u, axis=1)) + np.abs(np.gradient(u, axis=0)) + 1e-6
            return np.clip(1 - (np.abs(u - np.round(u)) / fw) / w, 0, 1)
        lines = np.maximum(gline(gx, 1.0), gline(gz, 1.0)) * smoothstep(0.004, 0.08, depth) * (0.25 + 0.75 * smoothstep(0, 0.3, depth))
        src = np.clip(2 * hz - cv.y, 0, hz)
        mirror = cv.sample(rain, cv.x * cv.h, src * cv.h)
        mirror = cv.blur(mirror, 0.004) * np.exp(-depth / 0.18)[..., None] * 0.35
        flo = L("#010a04") + lines[..., None] * L("#00c040") * 0.9 + mirror
        img = np.where(floor[..., None], flo, img)
        img = img + np.exp(-np.abs(cv.y - hz) / 0.002)[..., None] * L("#7dffb0") * 0.6
        img += rain + cv.blur(rain, 0.004) * 0.9 + cv.blur(rain, 0.02) * 0.35
    else:
        cx, cy = A * 0.5, 0.47
        lay = np.zeros_like(img)
        sizes = [0.008, 0.012, 0.018, 0.026, 0.038, 0.055]
        fonts = {s_: W._glyph_font(max(6, int(s_ * cv.h))) for s_ in sizes}
        bufs = {s_: (Image.new("L", (cv.w, cv.h), 0), Image.new("L", (cv.w, cv.h), 0)) for s_ in sizes}
        for ray in range(150):
            ang = rng.random() * 2 * np.pi
            r = 0.02 + 0.05 * rng.random()
            head_r = 0.25 + 0.95 * rng.random()
            first = True
            while r < head_r:
                sz = min(sizes, key=lambda s_: abs(s_ - (0.006 + 0.05 * r)))
                x, y = cx + np.cos(ang) * r * 1.15, cy + np.sin(ang) * r
                if -0.05 < x < A + 0.05 and -0.05 < y < 1.05:
                    m, hh = bufs[sz]
                    is_head = r * 1.12 >= head_r
                    a = min(1.0, (r / head_r) ** 1.4)
                    ImageDraw.Draw(hh if is_head else m).text((int(x * cv.h), int(y * cv.h)), GLYPHS[rng.integers(len(GLYPHS))],
                                                              fill=int(255 * (1.0 if is_head else a * (0.5 + 0.5 * rng.random()))),
                                                              font=fonts[sz])
                r *= 1.12
        for s_, (m, hh) in bufs.items():
            mm, hh2 = np.asarray(m, dtype=F32) / 255, np.asarray(hh, dtype=F32) / 255
            depth_b = min(1.0, s_ / 0.04)
            if s_ < 0.02:
                mm, hh2 = cv.blur(mm, 0.0012), cv.blur(hh2, 0.0012)
            lay += (mm[..., None] * L("#00ff55") * (0.25 + 0.75 * depth_b) + hh2[..., None] * L("#d8ffe6") * 1.5 * depth_b)
        d = np.sqrt(((cv.x - cx) / 1.15) ** 2 + (cv.y - cy) ** 2)
        rings = np.zeros_like(d)
        for q in range(9):
            rq = 0.04 * 1.45 ** q
            rings += np.exp(-((d - rq) / (0.0012 + 0.004 * rq)) ** 2) * min(1.0, rq * 2.2)
        img += rings[..., None] * L("#00c040") * 0.35
        core = np.exp(-d / 0.05)
        img += core[..., None] * L("#7dffb0") * 0.9 + np.exp(-d / 0.012)[..., None] * L("#e8fff0") * 1.2
        img += lay + cv.blur(lay, 0.004) * 0.9 + cv.blur(lay, 0.02) * 0.35
    scan = 1 - 0.12 * (np.sin(cv.y * cv.h * np.pi / 3.0) ** 2)
    return finish(cv, tonemap((img * scan[..., None]).astype(F32), 1.2), grain=0.014, vignette=0.55)


# ------------------------------------------------------------------------------------- business (variants)
def business_panel(cv: Canvas, k: int, N: int) -> Image.Image:
    """Same quiet map, other ground: act 2 a summit massif (tight rings), act 3 a lake basin (still water,
    dotted depth lines). Exact grays (R=G=B)."""
    act = (k - 1) % 2
    A = cv.aspect
    hbase = cv.noise(1.6, 82 + k, octaves=6, gain=0.48)
    if act == 0:
        peaks = [(0.62, 0.42, 0.22, 0.55), (0.95, 0.55, 0.16, 0.35), (1.3, 0.35, 0.2, 0.42)]
        h = hbase * 0.55 + sum(a * np.exp(-(((cv.x - px) / s_) ** 2 + ((cv.y - py) / s_) ** 2) ** 0.85) for px, py, s_, a in peaks)
    else:
        h = hbase * 0.8 + 0.25 * (((cv.x - A * 0.5) / 0.7) ** 2 + ((cv.y - 0.55) / 0.45) ** 2)
    h = cv.blur(h.astype(F32), 0.003)
    Nn = 34.0
    level = None
    if act == 1:
        level = np.quantile(h, 0.3)
        water = h < level
        h = np.where(water, level - (level - h) * 0.5, h)
    u = h * Nn
    gy, gx = np.gradient(u)
    fw = np.sqrt(gx * gx + gy * gy) + 1e-6
    dist = np.abs(u - np.round(u)) / fw
    kk = cv.h / 1080.0
    line = np.clip(1.2 - dist / (0.9 * kk), 0, 1)
    idx = (np.round(u) % 5 == 0)
    line5 = np.clip(1.6 - dist / (1.3 * kk), 0, 1) * idx
    hy, hx = np.gradient(h * 60)
    shade = np.clip(0.5 + (-hx * 0.7 - hy * 0.7) * 0.6, 0, 1)
    base = 0.0095 + 0.004 * shade + 0.003 * (1 - cv.y)
    g = base + line * 0.013 + line5 * 0.026
    if act == 1:
        depthw = np.clip(level - h, 0, None) * Nn * 3.0           # depth rings 3x denser than land contours
        dfw = np.sqrt(sum(np.gradient(depthw)[i] ** 2 for i in range(2))) + 1e-6
        ring = np.clip(1.1 - np.abs(depthw - np.round(depthw)) / dfw / (0.8 * kk), 0, 1) * (depthw > 0.5)
        dash = (np.sin((cv.x * 1.3 + cv.y * 0.4) * cv.h * 0.35) > -0.2).astype(F32)
        hatch = (np.sin(cv.y * cv.h * np.pi / (7 * kk)) ** 2 > 0.93).astype(F32) * smoothstep(0.0, 3.0, depthw)
        shore = np.clip(1.4 - np.abs(u - level * Nn) / fw / (1.2 * kk), 0, 1)
        wet = 0.0105 + 0.002 * (1 - cv.y) + ring * dash * 0.008 + hatch * 0.0035
        g = np.where(water, wet, g) + shore * 0.026
    return finish(cv, g.astype(F32), grain=0.008, vignette=0.25, gray=True)


ACTS = {"hellfire": hellfire_panel}   # variants sets kept next to a continuation (files act-K.jpg)

SETS = {
    "golden-era": ("continuation", golden_panel),
    "sunset-cruise": ("continuation", sunset_panel),
    "brain-freeze": ("continuation", brain_panel),
    "hellfire": ("continuation", hellfire_cont_panel),     # the triptych (round 5)
    "root-access": ("variants", root_panel),
    "business": ("variants", business_panel),
}


# ------------------------------------------------------------------------------------- sheets
def _persp_coeffs(src, dst):
    """PIL perspective coefficients mapping dst quad -> src quad."""
    m = []
    for (x, y), (u, v) in zip(dst, src):
        m.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        m.append([0, 0, 0, x, y, 1, -v * x, -v * y])
    b = np.array([c for p in src for c in p], dtype=np.float64)
    return np.linalg.solve(np.array(m, dtype=np.float64), b).tolist()


def cube_corner(left: Image.Image, right: Image.Image, W_=1600, H_=720, turn=0.5) -> Image.Image:
    """Two faces meeting at a vertical edge, seen from outside the cube (turn 0..1 = how far it rotated)."""
    out = Image.new("RGB", (W_, H_), (8, 9, 14))
    cx = int(W_ * (0.5 - 0.25 * (turn - 0.5) * 2))
    edge_h, top = int(H_ * 0.92), int(H_ * 0.04)
    for img, side in ((left, -1), (right, 1)):
        w, h = img.size
        far = cx + side * int(W_ * (0.46 - 0.18 * (turn if side < 0 else 1 - turn)))
        shrink = int(H_ * (0.07 + 0.05 * (turn if side < 0 else 1 - turn)))
        if side < 0:
            dst = [(far, top + shrink), (cx, top), (cx, top + edge_h), (far, top + edge_h - shrink)]
            src = [(0, 0), (w, 0), (w, h), (0, h)]
        else:
            dst = [(cx, top), (far, top + shrink), (far, top + edge_h - shrink), (cx, top + edge_h)]
            src = [(0, 0), (w, 0), (w, h), (0, h)]
        coeffs = _persp_coeffs(src, dst)
        warped = img.transform((W_, H_), Image.PERSPECTIVE, coeffs, Image.BICUBIC)
        mask = Image.new("L", (W_, H_), 0)
        ImageDraw.Draw(mask).polygon(dst, fill=255 if side > 0 else 215)
        out.paste(warped, (0, 0), mask)
    return out


def panel_files(deck: str) -> list[Path]:
    d = LB / "decks" / deck
    files = [d / "wallpaper.jpg"]
    files += sorted(d.glob("wallpaper-[0-9]*.jpg"), key=lambda p: int(p.stem.split("-")[1]))
    return files


def sheet(deck: str, out_dir: Path, files: list[Path] | None = None) -> list[Path]:
    files = files or panel_files(deck)
    ims = [Image.open(f).convert("RGB").resize((640, 360), Image.LANCZOS) for f in files]
    n = len(ims)
    strip = Image.new("RGB", (640 * n + 6 * (n - 1), 360), (0, 0, 0))
    for i, im in enumerate(ims):
        strip.paste(im, (i * 646, 0))
    out_dir.mkdir(parents=True, exist_ok=True)
    outs = [out_dir / f"set-{deck}-strip.webp"]
    strip.save(outs[0], quality=86)
    corners = Image.new("RGB", (800 * n, 360), (8, 9, 14))
    for i in range(n):
        c = cube_corner(ims[i], ims[(i + 1) % n], 1600, 720).resize((800, 360), Image.LANCZOS)
        corners.paste(c, (i * 800, 0))
    outs.append(out_dir / f"set-{deck}-corners.webp")
    corners.save(outs[1], quality=86)
    return outs


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("deck")
    p.add_argument("target", nargs="?")
    p.add_argument("--panels", type=int, default=3)
    p.add_argument("--size", default="3840x2160")
    p.add_argument("--preview", action="store_true")
    p.add_argument("--only", type=int, help="render only panel K (2..N)")
    p.add_argument("--acts", action="store_true", help="the deck's variants acts (act-K.jpg) instead of its main set")
    a = p.parse_args(argv)
    if a.deck == "sheet":
        for o in sheet(a.target, LB / "shots"):
            print(o)
        return 0
    w, h = (1280, 720) if a.preview else map(int, a.size.lower().split("x"))
    mode, fn = ("variants", ACTS[a.deck]) if a.acts else SETS[a.deck]
    stem = "act" if a.acts else "wallpaper"
    tmp = Path(os.environ.get("TMPDIR", "/tmp")) / "wallset"
    files = [LB / "decks" / a.deck / "wallpaper.jpg"]
    for k in range(1, a.panels):
        if a.only and a.only != k + 1:
            out = (tmp if a.preview else LB / "decks" / a.deck) / f"{a.deck}-{k + 1}.png" if a.preview else \
                LB / "decks" / a.deck / f"{stem}-{k + 1}.jpg"
            files.append(out)
            continue
        cv = Canvas(w, h, 100 + k)
        img = fn(cv, k, a.panels)
        if a.preview:
            out = tmp / f"{a.deck}-{k + 1}.png"
            out.parent.mkdir(parents=True, exist_ok=True)
            img.save(out)
        else:
            out = LB / "decks" / a.deck / f"{stem}-{k + 1}.jpg"
            if img.mode == "L":
                img.save(out, quality=92, optimize=True, progressive=True)
            else:
                img.save(out, quality=92, subsampling=0, optimize=True, progressive=True)
        files.append(out)
        print(f"{a.deck} {mode} panel {k + 1}/{a.panels}: {out}")
    if a.preview:
        for o in sheet(a.deck, tmp, files):
            print(o)
    return 0


if __name__ == "__main__":
    sys.exit(main())
