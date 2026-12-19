#!/usr/bin/env python3
"""Render and build the cursor looks (deck, neon, pink, chrome, phosphor, brimstone, ice, crosstalk) and the
look sheets/previews.

The rainbow look is built by build.py. This module reuses its geometry (masks, erosion, glow blur, XCursor and
hyprcursor writers) and only swaps the color treatment:

  deck       two-tone faceted neon from the deck's accent -> accent2 (pushed to full saturation, like the rainbow)
  neon       dark smoked-glass body, electric cyan edge tube, white-hot rim, strong cyan glow
  pink       solid hot pink, faceted, white-hot rim
  chrome     white chrome with a dark horizon band, gray facets, faint cool halo (calm)
  phosphor   green-screen phosphor: a P1-green tube on black-green glass, drawn on an exact pixel grid with hard
             edges (no antialiasing), faint scanlines and a smooth CRT bloom (hackerman)
  brimstone  a molten tube, white-hot at the top through orange to deep red, on charred obsidian (hellfire)
  ice        black ice: a pale frosted body, cold white facets, a cyan chill around it (hyperborea)
  crosstalk  Zalgo's cyan and magenta: two solid faces split along the ridge, each side backed by a hard copy
             of the silhouette in the other color, out of register. The register drifts smoothly (no jumps,
             no flashing: not a glitch effect); the Still variant holds it wide

Every shape of the set is covered (the same 38 shapes and ~150 names as the rainbow). The arrow and pointing hand have a look-specific loop. The busy cursors
keep their LED ring. Still themes preserve the original artwork.

  render_looks.py build --look pink --out DIR [--goofy] [--variant full|chill|still] [--deck FILE] [--force]
  render_looks.py sheet OUT.png [--deck FILE]           every look x key shapes, both stances (contact sheet)
  render_looks.py previews DIR [--deck FILE]            Welcome stills: DIR/cursor-<look>.png (960x540)
"""
import argparse
import hashlib
import json
import math
import os
import shutil
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import build as B  # noqa: E402
import fitdeck  # noqa: E402
import looks as L  # noqa: E402
import naming  # noqa: E402
import shapes as S  # noqa: E402

LOOK_GENERATOR = "1"

# the Zalgo deck's accent, accent2 and bg (longboard/decks/zalgo/deck.json)
CROSSTALK_CYAN, CROSSTALK_MAGENTA, CROSSTALK_NIGHT = "#00e8ff", "#ff2bd6", "#07060b"
FRINGE = 0.052       # how far each copy sits out of register, as a fraction of the cursor size
FRINGE_DRIFT = 0.45  # the animation closes this much of it and opens it again


# ---------------------------------------------------------------------------------------- color helpers
def _hex(c):
    return np.array(fitdeck.rgb(c), dtype=np.float64)


def ramp(stops, n=256):
    """Non-cyclic OKLab ramp through [(pos, color)...] -> (n, 3) float32."""
    pos = np.array([p for p, _ in stops], dtype=np.float64)
    lab = fitdeck.rgb_to_oklab(np.array([_hex(c) for _, c in stops]))
    t = np.linspace(0.0, 1.0, n)
    out = np.stack([np.interp(t, pos, lab[:, k]) for k in range(3)], axis=-1)
    return np.clip(fitdeck.oklab_to_rgb(out), 0, 1).astype(np.float32)


def neonize(rgb, min_L=0.66, sat=True):
    """Pure hue (S = V = 1) lifted to OKLab L >= min_L: the rainbow's 'neon' treatment for any color."""
    import colorsys
    r, g, b = (float(x) for x in rgb)
    h, s, _v = colorsys.rgb_to_hsv(r, g, b)
    if sat and s > 0.12:
        px = B._hsv_pure(np.array([h]))[0].astype(np.float64)
    else:
        px = np.array([r, g, b], dtype=np.float64)
    lab = fitdeck.rgb_to_oklab(px[None, :])
    lab[:, 0] = np.maximum(lab[:, 0], min_L)
    return np.clip(fitdeck.oklab_to_rgb(lab)[0], 0, 1)


def hue_ramp(c1, c2, n=256, min_L=0.66):
    """accent -> accent2 the way the rainbow does it: walk the hue (shortest way round) at full saturation and
    lift dark hues to OKLab L >= min_L. A blend in color space would pass through gray-lilac (pastel); a hue
    walk stays neon. Gray accents keep their own color (a gray deck gets a steel ramp, not a random hue)."""
    import colorsys
    h1, s1, _ = colorsys.rgb_to_hsv(*c1)
    h2, s2, _ = colorsys.rgb_to_hsv(*c2)
    if s1 < 0.12 or s2 < 0.12:
        a, b = neonize(c1, min_L, False), neonize(c2, min_L, False)
        if np.abs(a - b).max() < 0.08:
            b = np.clip(a * 0.72, 0, 1)
        f = np.linspace(0, 1, n)[:, None]
        rgb = a * (1 - f) + b * f
    else:
        dh = (h2 - h1 + 0.5) % 1.0 - 0.5
        if abs(dh) < 0.04:                     # one-hue deck: run a little way round so the facets still read
            dh = 0.08
        rgb = B._hsv_pure(h1 + dh * np.linspace(0, 1, n)).astype(np.float64)
    lab = fitdeck.rgb_to_oklab(np.asarray(rgb, dtype=np.float64))
    lab[:, 0] = np.maximum(lab[:, 0], min_L)
    return np.clip(fitdeck.oklab_to_rgb(lab), 0, 1).astype(np.float32)


class Paint:
    """The color treatment of one look for one deck: four facet LUTs over a 0..1 projection, glow, ink."""

    def __init__(self, look, deck):
        self.look = look
        pal = deck["palette"]
        bg = fitdeck.rgb(pal["bg"])
        self.ink = np.array(fitdeck.mix(bg, (0.02, 0.02, 0.035), 0.55), dtype=np.float32)
        self.angle = 60.0                # projection direction of the ramp (degrees, 90 = top -> bottom)
        self.glass = None                # neon: (rgb, alpha) of the smoked body inside the edge tube
        self.haze, self.tight = 0.30, 1.05
        self.glow_rgb = None             # None: the base color
        self.light = np.array([1.0, 1.0, 1.0], np.float32)
        self.band = 0.042                # bevel band width (fraction of the supersampled size)
        self.pixel = False               # phosphor: drawn on a coarse pixel grid, hard edges, no antialiasing
        self.scan = 0.0                  # CRT scanlines: how much every scanline row is dimmed
        self.bloom = None                # (rgb, strength): a smooth full-resolution CRT bloom under the pixels
        self.rim = np.array([0.92, 1.0, 1.0], np.float32)   # glass looks: the 1 px hot rim
        self.split = None                # crosstalk: its two colors (render_split_frame)
        key = [look, LOOK_GENERATOR]
        if look == "pink":
            base = ramp([(0.0, "#ff63b8"), (0.5, "#ff2a93"), (1.0, "#e8007f")])
        elif look == "deck":
            base = hue_ramp(fitdeck.rgb(pal["accent"]), fitdeck.rgb(pal["accent2"]))
            self.angle = 45.0
            key += [pal["accent"], pal["accent2"]]
        elif look == "chrome":
            base = ramp([(0.0, "#ffffff"), (0.36, "#e3e7ee"), (0.49, "#a3aab7"), (0.53, "#5f6673"),
                         (0.64, "#c5cbd6"), (1.0, "#f5f7fb")])
            self.angle = 90.0
            self.haze, self.tight = 0.10, 0.45
            self.glow_rgb = np.array([0.80, 0.88, 1.0], np.float32)
        elif look == "neon":
            cyan = neonize(fitdeck.rgb("#00f0ff"), 0.80)
            base = ramp([(0.0, "#%02x%02x%02x" % tuple(int(x * 255) for x in cyan)), (1.0, "#00c8f0")])
            self.glass = (np.array([0.030, 0.040, 0.065], np.float32), 0.80)
            self.haze, self.tight = 0.45, 1.20
            self.band = 0.055
            self.light = np.array([0.86, 1.0, 1.0], np.float32)
        elif look == "phosphor":
            # green-screen phosphor: P1-green tube on black-green glass, pixel-stepped, scanlines, CRT bloom
            base = ramp([(0.0, "#7dffa6"), (0.35, "#19ff5a"), (1.0, "#00c43c")])
            self.angle = 90.0
            self.glass = (np.array([0.004, 0.030, 0.010], np.float32), 0.88)
            self.haze, self.tight = 0.0, 0.0
            self.band = 0.085
            self.light = np.array([0.80, 1.0, 0.86], np.float32)
            self.rim = np.array([0.82, 1.0, 0.88], np.float32)
            self.pixel, self.scan = True, 0.20
            self.bloom = (np.array([0.10, 1.0, 0.35], np.float32), 0.85)
        elif look == "brimstone":
            # brimstone: a molten tube (white-hot at the top, through orange, to deep red) on charred obsidian
            base = ramp([(0.0, "#ffe9a0"), (0.28, "#ff9f1c"), (0.62, "#ff3b1f"), (1.0, "#b0000f")])
            self.angle = 90.0
            self.glass = (np.array([0.055, 0.016, 0.012], np.float32), 0.90)
            self.haze, self.tight = 0.50, 1.15
            self.band = 0.060
            self.glow_rgb = np.array([1.0, 0.30, 0.06], np.float32)
            self.light = np.array([1.0, 0.92, 0.70], np.float32)
            self.rim = np.array([1.0, 0.95, 0.75], np.float32)
        elif look == "ice":
            # black ice: a pale frosted-ice body, cold white facets, a cyan-blue chill around it
            base = ramp([(0.0, "#ffffff"), (0.4, "#c8f4ff"), (1.0, "#6fd6ff")])
            self.angle = 60.0
            self.haze, self.tight = 0.35, 0.80
            self.glow_rgb = np.array([0.42, 0.80, 1.0], np.float32)
            self.light = np.array([1.0, 1.0, 1.0], np.float32)
        elif look == "crosstalk":
            base = ramp([(0.0, CROSSTALK_CYAN), (1.0, CROSSTALK_MAGENTA)])
            self.split = (_hex(CROSSTALK_CYAN).astype(np.float32), _hex(CROSSTALK_MAGENTA).astype(np.float32))
            self.ink = _hex(CROSSTALK_NIGHT).astype(np.float32)
        else:
            raise ValueError("unknown look: %s" % look)
        if self.split is None:           # crosstalk carries its own colors: the same set serves every deck
            key.append(json.dumps(pal["bg"]))
        self.base = base
        self.hi = B.lut_adjust(base, 0.13, 1.0)
        self.lo = B.lut_adjust(base, -0.21, 0.92)
        self.edge = B.lut_adjust(base, 0.27, 0.70)
        if look == "chrome":
            self.hi = B.lut_adjust(base, 0.10, 1.0)
            self.lo = B.lut_adjust(base, -0.24, 1.0)
            self.edge = np.clip(B.lut_adjust(base, 0.30, 1.0), 0, 1)
        self.key = hashlib.sha1(json.dumps(key).encode()).hexdigest()[:12]

    def idx(self, u):
        return (np.clip(u, 0.0, 1.0) * (len(self.base) - 1) + 0.5).astype(np.int32)


def _projection(xs, ys, M, angle):
    a = math.radians(angle)
    p = xs * math.cos(a) + ys * math.sin(a)
    if M.any():
        lo, hi = float(p[M].min()), float(p[M].max())
    else:
        lo, hi = float(p.min()), float(p.max())
    return (p - lo) / max(1e-3, hi - lo)


# ---------------------------------------------------------------------------------------- one frame
def motion_material(P, body, bevel, u, x, y, phase):
    """Light the existing facets and tubes without moving their silhouette."""
    if P.look == "crosstalk":
        return body                  # its motion is the register of the fringes (render_split_frame)
    cycle = math.tau * phase
    weight = bevel[..., None]
    if P.look == "neon":
        # Three colored ribbons move through the smoked glass. Only a little of
        # their light reaches the cyan tube, so the outline stays recognizable.
        aurora = np.zeros_like(body)
        colors = ((0.04, 0.85, 1.0), (0.91, 0.15, 0.95), (0.10, 0.94, 0.49))
        for i, rgb in enumerate(colors):
            drift = 0.22 * np.sin(cycle - i * 2.1 + x * 5.0)
            center = 0.20 + i * 0.27 + drift
            ribbon = np.exp(-((u - center) / 0.11) ** 2)
            aurora += np.asarray(rgb, dtype=np.float32) * ribbon[..., None]
        flicker = 1 - 0.09 * max(0, math.cos(cycle + 0.7)) ** 18
        return np.where(weight, body * flicker + aurora * 0.10, body + aurora * 0.45)
    if P.look == "brimstone":
        # A broad breath plus small hot pockets that travel from the tail to the tip.
        ember = (0.5 + 0.5 * np.cos(cycle + u * 13 + 0.65 * np.sin(x * 18))) ** 7
        orange = np.array([1.0, 0.50, 0.07], dtype=np.float32)
        breath = 0.94 + 0.06 * math.cos(cycle)
        return np.where(weight, body * breath + orange * (ember * 0.29)[..., None],
                        body + orange * (ember * 0.11)[..., None])
    if P.look == "deck":
        flow = 0.5 + 0.5 * np.cos(cycle - u * 6)
        tint = P.base[P.idx(flow)]
        return body * 0.72 + tint * 0.28
    if P.look == "pink":
        sheen = (0.5 + 0.5 * np.cos(cycle - u * 5)) ** 8
        return body * (0.93 + 0.07 * math.cos(cycle)) + (sheen * 0.22)[..., None]
    if P.look == "chrome":
        travel = phase * 2.6 - 0.25
        reflection = np.exp(-((u - travel) / 0.10) ** 2)
        return body + (reflection * 0.38)[..., None]
    if P.look == "ice":
        glint = (0.5 + 0.5 * np.cos(cycle - u * 5)) ** 16
        frost = (0.5 + 0.5 * np.cos(cycle + 0.8)) * np.clip(3 * u - 2, 0, 1)
        crystal = np.maximum(0, np.cos(x * 96 + y * 61)) ** 5
        return body + (0.30 * glint + 0.19 * frost * crystal)[..., None]
    # Phosphor persistence. Scanline motion is added on the final pixel grid.
    trail = (0.5 + 0.5 * np.cos(cycle - u * math.tau)) ** 5
    return body * (0.88 + 0.12 * math.cos(cycle)) + (trail * 0.12)[..., None] * P.rim


def _shift(a, dx, dy):
    """a moved by (dx, dy) pixels, bilinear, zeros coming in."""
    h, w = a.shape
    pad = int(math.ceil(max(abs(dx), abs(dy)))) + 2
    p = np.pad(a, pad)
    ix, iy = math.floor(dx), math.floor(dy)
    fx, fy = dx - ix, dy - iy

    def at(ox, oy):
        return p[pad - oy:pad - oy + h, pad - ox:pad - ox + w]

    return (at(ix, iy) * (1 - fx) * (1 - fy) + at(ix + 1, iy) * fx * (1 - fy)
            + at(ix, iy + 1) * (1 - fx) * fy + at(ix + 1, iy + 1) * fx * fy).astype(np.float32)


def render_split_frame(shape, size, masks, P, t, motion=False):
    """Crosstalk. Behind the cursor: its silhouette twice, cyan pulled left and magenta pulled right and a little
    down (never up: arrow tips touch the top of the artboard). Where the copies cross, cyan is on top: there is
    no third color. In front: the dark outline, then two solid faces split along the ridge, magenta beside the cyan
    copy and cyan beside the magenta one. The hotspot belongs to the front copy and never moves."""
    layers, outline, ss = masks
    n, N = size, size * ss
    s = N / S.U
    ys, xs = np.mgrid[0:N, 0:N].astype(np.float32) + 0.5
    cyan, magenta = P.split
    rb = np.zeros((N, N), np.float32)
    for layer, cov in layers:
        if layer.kind in ("rb", "spin"):
            rb = np.maximum(rb, cov)
    M = rb > 0.5
    if shape.ridge:
        x0, y0, x1, y1 = (v * s for v in shape.ridge)
        side = (x1 - x0) * (ys - y0) - (y1 - y0) * (xs - x0)
        lit = side > 0 if (x1 - x0) * -0.866 - (y1 - y0) * -0.5 > 0 else side < 0
    else:                            # equal areas of each color, split a little off vertical
        u = _projection(xs, ys, M, 20.0)
        lit = u >= (float(np.median(u[M])) if M.any() else 0.5)
    face = np.where(lit[..., None], cyan, magenta)
    rim = M & ~B._erode(M, ss)
    body = np.where(rim[..., None], face * 0.70 + 0.30, face)

    drift = FRINGE_DRIFT * (0.5 - 0.5 * math.cos(math.tau * t)) if motion else 0.0
    off = FRINGE * (1 - drift) * N
    left = _shift(outline, -off, 0.0)
    right = _shift(outline, off, off * 0.55)
    out = np.zeros((N, N, 4), np.float32)

    def over(rgb, alpha):
        nonlocal out
        a_ = alpha[..., None]
        out[..., :3] = rgb * a_ + out[..., :3] * (1 - a_)
        out[..., 3:4] = a_ + out[..., 3:4] * (1 - a_)

    def solid(rgb):
        return np.broadcast_to(rgb, (N, N, 3))

    for copy, color in ((left, cyan), (right, magenta)):
        over(solid(color), np.clip(B.blur(copy, n * 0.035 * ss) * 0.75, 0, 1))
    over(solid(cyan), left)
    over(solid(magenta), right * (1 - left))
    over(solid(P.ink), outline * 0.98)
    for layer, cov in layers:
        if layer.kind == "rb":
            over(body, cov)
        elif layer.kind == "spin":
            sx, sy, _sr = (v * s for v in shape.spinner)
            nseg = B.SPIN_SEGMENTS.get(shape.name, 10)
            theta = np.mod(np.arctan2(xs - sx, -(ys - sy)) / (2 * math.pi), 1.0)
            seg = np.floor(theta * nseg)
            head = math.floor(t * nseg + 1e-6)
            rel = np.mod(head - seg, nseg) / nseg
            color = np.where((np.mod(seg, 2) == 0)[..., None], cyan, magenta)
            fade = (rel ** 0.8)[..., None]
            color = color * (1 - 0.6 * fade) + P.ink * (0.6 * fade)
            color = np.where((rel == 0)[..., None], color * 0.45 + 0.55, color)
            over(color, cov * (1.0 - 0.35 * rel))
        elif layer.kind == "dark":
            over(solid(P.ink), cov * 0.95)
        elif layer.kind == "track":
            over(solid(P.ink), cov * 0.55)
        elif layer.kind == "light":
            over(solid(P.light), cov)
    if ss > 1:
        out = out.reshape(n, ss, n, ss, 4).mean(axis=(1, 3))
    alpha = out[..., 3]
    rgb = np.where(alpha[..., None] > 1e-4, out[..., :3] / np.maximum(alpha[..., None], 1e-4), 0)
    img = np.dstack([np.clip(rgb, 0, 1), np.clip(alpha, 0, 1)])
    return (img * 255 + 0.5).astype(np.uint8)


def render_look_frame(shape, size, masks, P, t, motion=False):
    """Same geometry and lighting as build.render_frame_sharp (bevel lit from the top-left, ridge, 1 px hot
    rim, crisp dark outline, tight + wide glow), colored by the look's Paint instead of the conic rainbow."""
    if P.split is not None:
        return render_split_frame(shape, size, masks, P, t, motion)
    layers, outline, ss = masks
    n, N = size, size * ss
    s = N / S.U
    ys, xs = np.mgrid[0:N, 0:N].astype(np.float32) + 0.5
    rb_cov = np.zeros((N, N), np.float32)
    for layer, cov in layers:
        if layer.kind in ("rb", "spin"):
            rb_cov = np.maximum(rb_cov, cov)
    M = rb_cov > 0.5
    u = _projection(xs, ys, M, P.angle)
    ix = P.idx(u)
    base, hi, lo, edge = P.base[ix], P.hi[ix], P.lo[ix], P.edge[ix]

    bw = max(2, int(round(N * P.band)))
    Bd = M & ~B._erode(M, bw)
    g = B.blur(rb_cov, max(1.0, N * 0.012))
    gy, gx = np.gradient(g)
    mag = np.hypot(gx, gy) + 1e-6
    d = (-gx / mag) * -0.5 + (-gy / mag) * -0.866
    bevel = np.where((d > 0.3)[..., None], hi, np.where((d < -0.3)[..., None], lo, base * 0.82 + lo * 0.18))
    if shape.ridge and P.glass is None:
        x0, y0, x1, y1 = (v * s for v in shape.ridge)
        side = (x1 - x0) * (ys - y0) - (y1 - y0) * (xs - x0)
        lit = side > 0 if (x1 - x0) * -0.866 - (y1 - y0) * -0.5 > 0 else side < 0
        face = np.where(lit[..., None], base * 0.7 + hi * 0.3, base * 0.85 + lo * 0.15)
    else:
        face = base
    R = M & ~B._erode(M, ss)
    k = np.where(d > -0.2, 0.85, 0.35)[..., None] * R[..., None]
    body_alpha = np.ones((N, N), np.float32)
    if P.glass is not None:
        # neon: the face is smoked glass (a soft top sheen), the bevel band is the lit tube
        grgb, galpha = P.glass
        ny = _projection(xs, ys, M, 90.0)
        sheen = (0.10 * np.exp(-((ny - 0.16) / 0.12) ** 2))[..., None]
        glass = np.broadcast_to(grgb, (N, N, 3)) + sheen
        tube = np.where((d > -0.3)[..., None], base * 0.75 + hi * 0.25, base * 0.92 + lo * 0.08)
        body = np.where(Bd[..., None], tube, glass)
        body_alpha = np.where(Bd | R, 1.0, galpha).astype(np.float32)
        body = body * (1 - k) + np.broadcast_to(P.rim, (N, N, 3)) * k
    else:
        body = np.where(Bd[..., None], bevel, face)
        body = body * (1 - k) + edge * k

    if motion:
        body = motion_material(P, body, Bd, u, xs / N, ys / N, t)
    out = np.zeros((N, N, 4), np.float32)

    def over(rgb, alpha):
        nonlocal out
        a_ = alpha[..., None]
        out[..., :3] = rgb * a_ + out[..., :3] * (1 - a_)
        out[..., 3:4] = a_ + out[..., 3:4] * (1 - a_)

    glow = base if P.glow_rgb is None else np.broadcast_to(P.glow_rgb, (N, N, 3))
    breath = 1 + 0.21 * math.cos(math.tau * t) if motion and P.look == "brimstone" else 1
    over(glow, np.clip(B.blur(outline, n * 0.065 * ss) * P.haze * breath, 0, 1))
    over(glow, np.clip(B.blur(outline, max(0.7, n * 0.02) * ss) * P.tight, 0, 1))
    over(np.broadcast_to(P.ink, (N, N, 3)), outline * 0.97)
    for layer, cov in layers:
        if layer.kind == "rb":
            over(body, cov * body_alpha)
        elif layer.kind == "spin":
            sx, sy, _sr = (v * s for v in shape.spinner)
            nseg = B.SPIN_SEGMENTS.get(shape.name, 10)
            theta = np.mod(np.arctan2(xs - sx, -(ys - sy)) / (2 * math.pi), 1.0)
            seg = np.floor(theta * nseg)
            head = math.floor(t * nseg + 1e-6)
            rel = np.mod(head - seg, nseg) / nseg
            si = P.idx((seg + 0.5) / nseg)
            fade = (rel ** 0.8)[..., None]
            col = P.base[si] * (1 - 0.6 * fade) + P.lo[si] * (0.6 * fade)
            col = np.where((rel == 0)[..., None], P.edge[si], col)
            over(col, cov * (1.0 - 0.45 * rel))
        elif layer.kind == "dark":
            over(np.broadcast_to(P.ink, (N, N, 3)), cov * 0.95)
        elif layer.kind == "track":
            over(np.broadcast_to(P.ink, (N, N, 3)), cov * 0.55)
        elif layer.kind == "light":
            over(np.broadcast_to(P.light, (N, N, 3)), cov)
    if motion and P.look == "brimstone" and shape.name == "default" and 0.20 < t < 0.56:
        life = (t - 0.20) / 0.36
        hx, hy = shape.hotspot
        # The arrow tip sits near the edge of the artboard. Lift diagonally out
        # of it while keeping the entire trail within six output pixels.
        dx = xs / ss - hx * size / S.U - life * 3
        dy = ys / ss - hy * size / S.U + life * 4
        spark = np.exp(-(dx * dx + dy * dy) / (1.05 - 0.50 * life))
        over(np.array([1.0, 0.57, 0.16]), spark * math.sin(math.pi * life) ** 2)
    if ss > 1:
        out = out.reshape(n, ss, n, ss, 4).mean(axis=(1, 3))
    alpha = out[..., 3]
    rgb = np.where(alpha[..., None] > 1e-4, out[..., :3] / np.maximum(alpha[..., None], 1e-4), 0)
    img = np.dstack([np.clip(rgb, 0, 1), np.clip(alpha, 0, 1)])
    return (img * 255 + 0.5).astype(np.uint8)


def pixel_step(size):
    """Phosphor's pixel size in device pixels: an exact grid of at least 32 cells (64 -> 2, 72 -> 2, 96 -> 3,
    128 -> 4); 24-48 px stay 1:1 (hard, unantialiased edges, no visible stepping)."""
    p = max(1, size // 32)
    while p > 1 and size % p:
        p -= 1
    return p


def look_masks(shape, size, P):
    """Coverage masks for a look. Pixel looks: hard (binary) masks on the coarse grid, no supersampling."""
    if not getattr(P, "pixel", False):
        return B.shape_masks(shape, size)
    n = size // pixel_step(size)
    layers, outline, _ss = B.shape_masks(shape, n, ss=1)
    hard = [(layer, (cov > 0.5).astype(np.float32)) for layer, cov in layers]
    return hard, (outline > 0.5).astype(np.float32), 1


def render_look(shape, size, masks, P, t, motion=False):
    """One frame (RGBA uint8) of a look; pixel looks are drawn small, blown up nearest-neighbor, then
    get a smooth full-resolution bloom and scanlines on top."""
    if not getattr(P, "pixel", False):
        return B.orient_frame(shape, render_look_frame(shape, size, masks, P, t, motion))
    p = pixel_step(size)
    small = render_look_frame(shape, size // p, masks, P, t, motion)
    big = np.repeat(np.repeat(small, p, axis=0), p, axis=1).astype(np.float32) / 255.0
    a = big[..., 3]
    out_rgb, out_a = big[..., :3] * a[..., None], a.copy()
    if P.bloom is not None:
        brgb, k = P.bloom
        bl = np.clip(B.blur(a, size * 0.035) * k * 0.9 + B.blur(a, size * 0.065) * k * 0.30, 0, 1)
        out_rgb = out_rgb + brgb * (bl * (1 - out_a))[..., None]
        out_a = out_a + bl * (1 - out_a)
    if P.scan > 0:
        rows = np.arange(size)
        dim = ((rows % 2) == 1) if p <= 2 else ((rows % p) == p - 1)
        if motion:
            roll = (0.5 + 0.5 * np.cos(math.tau * (rows / size - t))) ** 4
            out_rgb *= (1 - roll[:, None, None] * 0.13)
        out_rgb[dim] *= (1 - P.scan)
    rgb = np.where(out_a[..., None] > 1e-4, out_rgb / np.maximum(out_a[..., None], 1e-4), 0)
    img = np.dstack([np.clip(rgb, 0, 1), np.clip(out_a, 0, 1)])
    return B.orient_frame(shape, (img * 255 + 0.5).astype(np.uint8))


def frame(shape, size, P, t=0.08, motion=False):
    """One RGBA PIL image of a shape in a look (any look, rainbow included)."""
    if isinstance(P, B.Palette):
        return Image.fromarray(B.render_frame(shape, size, B.shape_masks(shape, size), P, t), "RGBA")
    return Image.fromarray(render_look(shape, size, look_masks(shape, size, P), P, t, motion), "RGBA")


def paint_for(look, deck):
    return B.Palette(deck) if look == "rainbow" else Paint(look, deck)


# ---------------------------------------------------------------------------------------- timing
LOOP_SECONDS = {"deck": 3.2, "neon": 4.8, "pink": 3.2, "chrome": 5.6,
                "phosphor": 3.2, "brimstone": 3.2, "ice": 4.0,
                "crosstalk": 4.8}
MOTION_SHAPES = {"default", "right_ptr", "pointer"}


def look_timing(look, shape_name, variant, border_fps=15):
    """Frame phases and delays on the deck's border ticks."""
    spin = B.SPIN_SEGMENTS.get(shape_name)
    if variant == "still" or (not spin and shape_name not in MOTION_SHAPES):
        return [(0.08, 0)]
    step = 1 if variant == "full" else 2
    count = (spin or 24) // step
    tick = 1000.0 / max(2, min(60, int(border_fps or 15)))
    seconds = naming.LOOP_S if spin else LOOP_SECONDS[look]
    delay = step * round(max(1, round(seconds * 1000 / (count * step * tick))) * tick)
    return [((i + 0.5) / count, delay) for i in range(count)]


# ---------------------------------------------------------------------------------------- build
def _job(args):
    name, sizes, variant, deck_path, workdir, lean, goofy, look, border_fps = args
    deck = fitdeck.load(deck_path)
    P = Paint(look, deck)
    shape = S.by_name(S.make_set("sharp", lean, goofy))[name]
    ph = look_timing(look, name, variant, border_fps)
    motion = len(ph) > 1 and name in MOTION_SHAPES
    out = []
    d = os.path.join(workdir, name)
    os.makedirs(d, exist_ok=True)
    for size in sizes:
        masks = look_masks(shape, size, P)
        hx, hy = B.hotspot_px(shape, size)
        for i, (t, delay) in enumerate(ph):
            img = render_look(shape, size, masks, P, t, motion)
            fn = "s%d_f%02d.png" % (size, i)
            Image.fromarray(img, "RGBA").save(os.path.join(d, fn), compress_level=1)
            out.append((size, hx, hy, fn, delay if len(ph) > 1 else 0))
    return name, out


def stamp_for(deck, look, variant, sizes, lean, goofy, border_fps):
    P = Paint(look, deck)
    h = hashlib.sha1()
    for p in ("shapes.py", "shapes_sharp.py", "naming.py", "build.py", "looks.py", "render_looks.py",
              os.path.join("..", "lib", "fitdeck.py")):
        with open(os.path.join(HERE, p), "rb") as f:
            h.update(f.read())
    h.update(json.dumps([P.key, look, variant, sizes, round(lean, 2), bool(goofy), border_fps,
                         B.XCURSOR_SIZES, naming.hand_pointer(deck)]).encode())
    return h.hexdigest()[:16]


def build_look_theme(out_dir, theme_name, look, variant, sizes, deck_path, jobs=3, force=False,
                     lean=S.DEFAULT_LEAN, goofy=False):
    """Build one theme (XCursor + hyprcursor). Stamped: unchanged inputs = no-op (returns False)."""
    deck = fitdeck.load(deck_path)
    border_fps = naming.deck_border_fps(deck)
    stamp = stamp_for(deck, look, variant, sizes, lean, goofy, border_fps)
    sf = os.path.join(out_dir, ".hyprbro-fit-stamp")
    if not force and os.path.isfile(sf) and open(sf).read().strip() == stamp:
        return False
    tmp_root = os.environ.get("TMPDIR") or tempfile.gettempdir()
    os.makedirs(tmp_root, exist_ok=True)
    work = tempfile.mkdtemp(prefix="fit-looks-", dir=tmp_root)
    try:
        shape_list = S.make_set("sharp", lean, goofy)
        args = [(s.name, sizes, variant, deck_path, work, lean, goofy, look, border_fps)
                for s in shape_list if not (naming.hand_pointer(deck) and s.name == "default")]
        rendered = {}
        if jobs <= 1:
            for a in args:
                n, o = _job(a)
                rendered[n] = o
        else:
            with ProcessPoolExecutor(max_workers=jobs) as ex:
                for n, o in ex.map(_job, args):
                    rendered[n] = o
        if naming.hand_pointer(deck):
            B.use_open_hand(rendered, work, shape_list)
        stage = out_dir.rstrip("/") + ".hyprbro-new"
        if os.path.exists(stage):
            shutil.rmtree(stage)
        os.makedirs(stage)
        desc = "HyprBro %s cursors (%s, %s stance): procedural%s" % (
            L.LOOKS[look]["title"], variant, "goofy" if goofy else "regular",
            ", deck-colored" if look == "deck" else "")
        B.write_xcursor(stage, rendered, work, shape_list)
        B.write_hyprcursor(stage, theme_name, rendered, work, desc, shape_list)
        B.write_index(stage, theme_name, desc)
        with open(os.path.join(stage, ".hyprbro-fit-stamp"), "w") as f:
            f.write(stamp + "\n")
        with open(os.path.join(stage, "LICENSE"), "w") as f:
            f.write("HyprBro %s cursors: generated by HyprBro Fit (fit/cursors/render_looks.py), MIT license.\n"
                    "Original artwork, no third-party images.\n" % L.LOOKS[look]["title"])
        old = out_dir.rstrip("/") + ".hyprbro-old"
        if os.path.exists(old):
            shutil.rmtree(old)
        if os.path.exists(out_dir):
            os.rename(out_dir, old)
        os.rename(stage, out_dir)
        if os.path.exists(old):
            shutil.rmtree(old)
        return True
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------------------------------- sheets
SHEET_SHAPES = ["default", "pointer", "text", "wait", "help", "grab", "ew-resize", "nwse-resize", "not-allowed",
                "crosshair", "zoom-in"]
GLASS = (14, 16, 24)


def _glass_bg(w, h, seed=0):
    """Dark smoked glass: a cool vertical gradient, a soft diagonal sheen and very faint scanlines."""
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    top, bot = np.array([22, 25, 38], np.float32), np.array([9, 10, 16], np.float32)
    img = top + (bot - top) * (ys / max(1, h - 1))[..., None]
    sheen = np.exp(-(((xs - ys * 1.4 - w * 0.15) / (w * 0.18)) ** 2)) * 10.0
    img = img + sheen[..., None] * np.array([0.7, 0.8, 1.0], np.float32)
    img[::3, :, :] *= 0.94
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB")


def looks_sheet(path, deck_path=None, lean=S.DEFAULT_LEAN):
    """Contact sheet: one row per look; the key shapes at 72 px (= 48 on a 1.5x panel) on glass, the goofy
    arrow, 48/32 on light and busy backgrounds, and a size strip 32/48/64."""
    deck = fitdeck.load(deck_path)
    f, fb = B._font(14), B._font(20)
    reg = S.by_name(S.make_set("sharp", lean, False))
    goof = S.by_name(S.make_set("sharp", lean, True))
    cw, rh, lw = 92, 118, 210
    extra = [("goofy", 92), ("48 light", 70), ("48 busy", 70), ("32 / 48 / 64", 170)]
    W = lw + cw * len(SHEET_SHAPES) + sum(w for _, w in extra) + 20
    H = 62 + rh * len(L.ORDER)
    sheet = Image.new("RGB", (W, H), (10, 11, 16))
    dr = ImageDraw.Draw(sheet)
    dr.text((12, 10), "HyprBro cursors: %d looks x 2 stances x any size (deck: %s)" % (len(L.ORDER), deck["name"]),
            fill=(236, 239, 247), font=fb)
    x = lw
    for nme in SHEET_SHAPES:
        dr.text((x + 6, 40), nme, fill=(140, 146, 162), font=B._font(11))
        x += cw
    for lab, w in extra:
        dr.text((x + 6, 40), lab, fill=(200, 204, 214), font=B._font(11))
        x += w
    busy = B.busy_bg(70, rh - 8, seed=5)
    for r, look in enumerate(L.ORDER):
        y = 62 + r * rh
        P = paint_for(look, deck)
        band = _glass_bg(W - lw, rh - 8, seed=r)
        sheet.paste(band, (lw, y))
        dr.text((12, y + 26), L.LOOKS[look]["title"], fill=(240, 242, 250), font=fb)
        dr.text((12, y + 54), L.theme_name(look), fill=(150, 156, 172), font=f)
        dr.text((12, y + 74), ("animated" if L.LOOKS[look]["animated"] else "static, busy ring spins"),
                fill=(110, 116, 132), font=B._font(11))
        x = lw
        for k, nme in enumerate(SHEET_SHAPES):
            im = frame(reg[nme], 72, P, 0.08 + 0.07 * k)
            sheet.paste(im, (x + (cw - 72) // 2, y + (rh - 8 - 72) // 2), im)
            x += cw
        im = frame(goof["default"], 72, P)
        sheet.paste(im, (x + (92 - 72) // 2, y + (rh - 8 - 72) // 2), im)
        x += 92
        im = frame(reg["default"], 48, P)
        sheet.paste(B._cell(im, B.LIGHT, 70, rh - 8), (x, y))
        x += 70
        sheet.paste(B._cell(im, busy, 70, rh - 8), (x, y))
        x += 70
        ox = x + 6
        for sz in (32, 48, 64):
            im = frame(reg["default"], sz, P)
            sheet.paste(im, (ox, y + (rh - 8) - sz - 14), im)
            ox += sz + 8
    sheet.save(path, quality=90) if path.endswith(".webp") else sheet.save(path)
    return path


def welcome_preview(path, look, deck_path=None, lean=S.DEFAULT_LEAN):
    """A 960x540 still for Welcome (16:9, 2x of its 480x270 cards): the arrow big (128 px native frame), both
    stances of the arrow and hand, the text beam and the busy ring, on dark glass."""
    deck = fitdeck.load(deck_path)
    P = paint_for(look, deck)
    W, H = 960, 540
    img = _glass_bg(W, H)
    reg = S.by_name(S.make_set("sharp", lean, False))
    goof = S.by_name(S.make_set("sharp", lean, True))
    d = ImageDraw.Draw(img)
    big = frame(reg["default"], 128, P)
    img.paste(big, (96, 112), big)
    g = frame(goof["default"], 128, P)
    img.paste(g, (268, 112), g)
    d.text((112, 262), "regular", fill=(120, 126, 142), font=B._font(16))
    d.text((300, 262), "goofy", fill=(120, 126, 142), font=B._font(16))
    for x, y, sh in ((112, 292, reg["pointer"]), (284, 292, goof["pointer"]),
                     (560, 128, reg["text"]), (692, 128, reg["wait"])):
        im = frame(sh, 96, P, 0.3)
        img.paste(im, (x, y), im)
    d.text((44, 420), L.LOOKS[look]["title"], fill=(240, 242, 250), font=B._font(44))
    d.text((46, 476), L.LOOKS[look]["blurb"], fill=(150, 156, 172), font=B._font(20))
    if os.fspath(path).endswith(".jpg"):
        img.resize((480, 270), Image.Resampling.LANCZOS).save(path, quality=93)
    else:
        img.save(path)
    return path


def stance_preview(path, goofy, deck_path=None):
    """A Rainbow arrow and pointing hand for the shared stance choices."""
    deck = fitdeck.load(deck_path)
    paint = paint_for("rainbow", deck)
    cursors = S.by_name(S.make_set(goofy=goofy))
    image = _glass_bg(480, 240)
    for x, name in ((100, "default"), (268, "pointer")):
        cursor = frame(cursors[name], 112, paint, 0.08)
        image.paste(cursor, (x, 60), cursor)
    image.save(path, quality=93)


def motion_previews(directory, deck_path=None):
    """Generate the chooser loops and eight 96 px specimens of each Full look."""
    os.makedirs(directory, exist_ok=True)
    deck = fitdeck.load(deck_path)
    arrow = S.by_name(S.make_set("sharp"))["default"]
    fps = naming.deck_border_fps(deck)
    for look in L.ORDER:
        paint = paint_for(look, deck)
        for variant in L.ANIMS if look == "rainbow" else ("full",):
            if look == "rainbow":
                phases = B.phases(variant, fps)
                delay = naming.timing(variant, fps)[1]
            else:
                phases, delays = zip(*look_timing(look, arrow.name, variant, fps))
                delay = delays[0]
            frames = []
            background = _glass_bg(384, 216)
            for phase in phases:
                art = frame(arrow, 192, paint, phase, motion=True)
                shot = background.copy()
                shot.paste(art, (96, 12), art)
                frames.append(shot)
            suffix = "" if variant == "full" else "-" + variant
            poster = os.path.join(directory, "loop-" + look + suffix + ".webp")
            frames[0].save(poster, "WEBP", save_all=True, append_images=frames[1:],
                           duration=delay, loop=0, quality=86)
            if variant == "full":
                strip = _glass_bg(96 * 8, 96)
                for index in range(8):
                    art = frame(arrow, 96, paint, phases[index * len(phases) // 8], motion=True)
                    strip.paste(art, (96 * index, 0), art)
                strip.save(os.path.join(directory, "anim-" + look + ".webp"), quality=91)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    b = sp.add_parser("build")
    b.add_argument("--look", required=True, choices=[k for k in L.ORDER if k != "rainbow"])
    b.add_argument("--out", required=True)
    b.add_argument("--name", default=None)
    b.add_argument("--variant", default="full", choices=L.ANIMS)
    b.add_argument("--sizes", default=",".join(map(str, L.SIZES)))
    b.add_argument("--deck", default=os.environ.get("HYPRBRO_DECK"))
    b.add_argument("--lean", type=float, default=None)
    st = b.add_mutually_exclusive_group()
    st.add_argument("--goofy", action="store_true")
    st.add_argument("--regular", action="store_true")
    b.add_argument("--jobs", type=int, default=3)
    b.add_argument("--force", action="store_true")
    s = sp.add_parser("sheet")
    s.add_argument("out")
    s.add_argument("--deck", default=os.environ.get("HYPRBRO_DECK"))
    p = sp.add_parser("previews")
    p.add_argument("dir")
    p.add_argument("--deck", default=os.environ.get("HYPRBRO_DECK"))
    m = sp.add_parser("motion-previews")
    m.add_argument("dir")
    m.add_argument("--deck", default=os.environ.get("HYPRBRO_DECK"))
    a = ap.parse_args()
    if a.cmd == "build":
        deck = fitdeck.load(a.deck)
        stance, lean, _style = naming.deck_cursor_opts(deck)
        if a.goofy:
            stance = "goofy"
        elif a.regular:
            stance = "regular"
        if a.lean is not None:
            lean = a.lean
        sizes = [int(x) for x in a.sizes.split(",") if x]
        name = a.name or os.path.basename(a.out.rstrip("/"))
        built = build_look_theme(a.out, name, a.look, a.variant, sizes, a.deck, a.jobs, a.force, lean,
                                 stance == "goofy")
        print(("built " if built else "up to date ") + a.out)
    elif a.cmd == "sheet":
        print(looks_sheet(a.out, a.deck))
    elif a.cmd == "motion-previews":
        motion_previews(a.dir, a.deck)
    elif a.cmd == "previews":
        os.makedirs(a.dir, exist_ok=True)
        for look in L.ORDER:
            print(welcome_preview(os.path.join(a.dir, "cursor-%s.png" % look), look, a.deck))
        for stance in naming.STANCES:
            path = os.path.join(a.dir, f"stance-{stance}.jpg")
            stance_preview(path, stance == "goofy", a.deck)
            print(path)


if __name__ == "__main__":
    main()
