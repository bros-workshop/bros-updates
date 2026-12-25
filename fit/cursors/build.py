#!/usr/bin/env python3
"""Build the HyprBro-Rainbow cursor theme (Hyprcursor) from shapes.py and the deck palette.

  build.py --out ~/.local/share/icons/HyprBro-Rainbow --variant full
  build.py --sheet shots/cursors-sheet.png            (contact sheet only, nothing installed)

Variants: full (16 frames x 100 ms), chill (8 x 250 ms), still (1 frame). Everything is procedural: the
deck's palette.rainbow drives the gradient, palette.bg the outline, so a deck change recolours the set.
"""
import argparse
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cairo
import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import theme_cache  # noqa: E402
import fitdeck  # noqa: E402
import shapes as S  # noqa: E402

import naming  # noqa: E402
from naming import (GENERATOR_VERSION, STANCES, VARIANTS, Sizes, deck_border_fps,  # noqa: E402,F401
                    deck_cursor_opts, hand_pointer, theme_name, timing)


# ---------------------------------------------------------------------------------------- masks
def _a8(size):
    surf = cairo.ImageSurface(cairo.FORMAT_A8, size, size)
    return surf, cairo.Context(surf)


def _surf_to_np(surf, size):
    surf.flush()
    buf = np.frombuffer(surf.get_data(), dtype=np.uint8).reshape(size, surf.get_stride())
    return buf[:, :size].astype(np.float32) / 255.0


def outline_px(size, style="soft"):
    if style == "sharp":
        return 0.9 + size * 0.016
    return 1.15 + size * 0.021


class Masks(tuple):
    """(layers, outline, supersampling) of one shape at one size. steady() keeps what is the same in every frame
    of its animation, so that is worked out for the first frame only."""

    def steady(self, make):
        kept = self.__dict__.setdefault("kept", {})
        if make.__qualname__ not in kept:
            kept[make.__qualname__] = make()
        return kept[make.__qualname__]


def shape_masks(shape, size, ss=None):
    """-> Masks: layers [(layer, coverage)], outline coverage, supersampling. Sharp shapes render at 2x and are
    box-filtered down at the end so facet borders stay crisp but antialiased."""
    sharp = shape.style == "sharp"
    ss = ss or (2 if sharp else 1)
    N = size * ss
    s = N / S.U
    join = cairo.LINE_JOIN_MITER if sharp else cairo.LINE_JOIN_ROUND
    layers = []
    for layer in shape.layers:
        if size < layer.min_size:
            continue
        surf, cr = _a8(N)
        cr.scale(s, s)
        cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD if layer.evenodd else cairo.FILL_RULE_WINDING)
        layer.draw(cr)
        if layer.stroke:
            cr.set_line_width(layer.stroke)
            cr.set_line_join(join)
            cr.set_miter_limit(6.0)
            cr.set_line_cap(cairo.LINE_CAP_SQUARE if sharp else cairo.LINE_CAP_ROUND)
            cr.stroke()
        else:
            cr.fill()
        layers.append((layer, _surf_to_np(surf, N)))
    surf, cr = _a8(N)
    cr.scale(s, s)
    ow = outline_px(size, shape.style) * ss / s
    cr.set_line_join(join)
    cr.set_miter_limit(6.0)
    for layer in shape.layers:
        if not layer.outline or size < layer.min_size:
            continue
        cr.new_path()
        cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD if layer.evenodd else cairo.FILL_RULE_WINDING)
        layer.draw(cr)
        if layer.stroke:
            cr.set_line_cap(cairo.LINE_CAP_SQUARE if sharp else cairo.LINE_CAP_ROUND)
            cr.set_line_width(layer.stroke + 2 * ow)
            cr.stroke()
        else:
            cr.set_line_width(2 * ow)
            cr.stroke_preserve()
            cr.fill()
    outline = _surf_to_np(surf, N)
    return Masks((layers, outline, ss))


def blur(a, sigma):
    if sigma <= 0.05:
        return a
    r = max(1, int(math.ceil(sigma * 2.6)))
    x = np.arange(-r, r + 1, dtype=np.float32)
    k = np.exp(-(x * x) / (2 * sigma * sigma))
    k /= k.sum()
    h, w = a.shape
    pad = np.pad(a, ((0, 0), (r, r)), mode="constant")
    part = np.empty_like(a)
    tmp = np.zeros((h + 2 * r, w), a.dtype)
    for i, weight in enumerate(k):
        tmp[r:-r] += np.multiply(weight, pad[:, i:i + w], out=part)
    out = np.zeros_like(a)
    for i, weight in enumerate(k):
        out += np.multiply(weight, tmp[i:i + h], out=part)
    return out


# ---------------------------------------------------------------------------------------- color fields
class Palette:
    def __init__(self, deck):
        pal = deck["palette"]
        self.stops = pal["rainbow"]
        self.lut = fitdeck.cyclic_lut(self.stops, 1024).astype(np.float32)
        self.solid = len(self.stops) == 1
        bg = fitdeck.rgb(pal["bg"])
        # outline: the deck background pushed darker, never lighter than ~12 % luminance
        self.ink = np.array(fitdeck.mix(bg, (0.02, 0.02, 0.035), 0.55), dtype=np.float32)
        fg = fitdeck.rgb(pal["fg"])
        self.light = np.array(fitdeck.mix(fg, (1, 1, 1), 0.6), dtype=np.float32)
        # sharp style: the same stops pushed to full saturation (neon), plus facet / edge variants
        self.neon = neon_lut(self.stops)
        self.neon_hi = lut_adjust(self.neon, 0.13, 1.0)
        self.neon_lo = lut_adjust(self.neon, -0.21, 0.92)
        self.neon_edge = lut_adjust(self.neon, 0.27, 0.70)

    def hue(self, h):
        idx = (np.mod(h, 1.0) * 1024).astype(np.int32) % 1024
        return self.lut[idx]

    def idx(self, h):
        return (np.mod(h, 1.0) * 1024).astype(np.int32) % 1024


def _hsv_pure(h):
    """vectorized HSV->RGB with S = V = 1 (pure hues)"""
    h6 = (np.asarray(h, dtype=np.float32) % 1.0) * 6.0
    i = np.floor(h6).astype(np.int32) % 6
    f = h6 - np.floor(h6)
    one, zero, q, t = np.ones_like(f), np.zeros_like(f), 1 - f, f
    r = np.choose(i, [one, q, zero, zero, t, one])
    g = np.choose(i, [t, one, one, q, zero, zero])
    b = np.choose(i, [zero, zero, t, one, one, q])
    return np.stack([r, g, b], axis=-1)


def neon_lut(stops, n=1024):
    """Cyclic LUT through the stops' hues at full saturation, lifted so dark hues (blue) still glow."""
    import colorsys
    hs = [colorsys.rgb_to_hsv(*fitdeck.rgb(c))[0] for c in stops]
    if len(hs) == 1:
        rgb = _hsv_pure(np.full(n, hs[0]))
    else:
        k = len(hs)
        tt = np.arange(n) / n * k
        i0 = np.floor(tt).astype(int) % k
        i1 = (i0 + 1) % k
        f = tt - np.floor(tt)
        h0, h1 = np.array(hs)[i0], np.array(hs)[i1]
        dh = (h1 - h0 + 0.5) % 1.0 - 0.5
        rgb = _hsv_pure(h0 + dh * f)
    lab = fitdeck.rgb_to_oklab(rgb.astype(np.float64))
    lab[:, 0] = np.maximum(lab[:, 0], 0.66)
    return np.clip(fitdeck.oklab_to_rgb(lab), 0, 1).astype(np.float32)


def lut_adjust(lut, dL, kC):
    lab = fitdeck.rgb_to_oklab(lut.astype(np.float64))
    lab[:, 0] = np.clip(lab[:, 0] + dL, 0, 1)
    lab[:, 1:] *= kC
    return np.clip(fitdeck.oklab_to_rgb(lab), 0, 1).astype(np.float32)


def lay_over(out, rgb, alpha):
    """Paint RGB at ALPHA over the premultiplied picture OUT, in place."""
    a = alpha[..., None]
    if a.dtype == out.dtype:
        out *= 1 - a
        out[..., :3] += rgb * a
        out[..., 3:4] += a
    else:       # a float64 mask: round once, at the end
        out[..., :3] = rgb * a + out[..., :3] * (1 - a)
        out[..., 3:4] = a + out[..., 3:4] * (1 - a)


def coverage_centroid(cov):
    tot = cov.sum()
    if tot <= 0:
        n = cov.shape[0]
        return n / 2, n / 2
    ys, xs = np.mgrid[0:cov.shape[0], 0:cov.shape[1]]
    return float((xs * cov).sum() / tot), float((ys * cov).sum() / tot)


def render_frame(shape, size, masks, pal, t):
    if shape.style == "sharp":
        return orient_frame(shape, render_frame_sharp(shape, size, masks, pal, t))
    layers, outline = masks[0], masks[1]
    n = size
    s = n / S.U
    ys, xs = np.mgrid[0:n, 0:n].astype(np.float32) + 0.5
    rb_cov = np.zeros((n, n), np.float32)
    for layer, cov in layers:
        if layer.kind in ("rb", "spin"):
            rb_cov = np.maximum(rb_cov, cov)

    # --- rainbow field (defined everywhere so the glow can reuse it)
    if shape.fill == "linear":
        a = math.radians(shape.linear_angle)
        proj = ((xs - n / 2) * math.cos(a) + (ys - n / 2) * math.sin(a)) / n
        hue = proj * 0.85 - t
    else:
        cx, cy = (shape.spin[0] * s, shape.spin[1] * s) if shape.spin else coverage_centroid(rb_cov)
        ang = np.arctan2(ys - cy, xs - cx) / (2 * math.pi)
        r = np.hypot(xs - cx, ys - cy) / n
        hue = ang + shape.twist * r * 2.0 - t
    field = pal.hue(hue)

    # --- glossy shading of the rainbow body: brighter top, soft specular band, darker foot
    if rb_cov.any():
        rows = np.where(rb_cov.max(axis=1) > 0.3)[0]
        y0, y1 = (rows[0], rows[-1] + 1) if len(rows) else (0, n)
        ny = np.clip((ys - y0) / max(1, y1 - y0), 0, 1)
        shade = 1.06 - 0.16 * ny + 0.16 * np.exp(-((ny - 0.20) / 0.13) ** 2)
        body = np.clip(field * shade[..., None], 0, 1)
        # rim light along top edges (1 px at 32, scales with size)
        k = max(1, int(round(n / 32)))
        shifted = np.zeros_like(rb_cov)
        shifted[k:, :] = rb_cov[:-k, :]
        rim = np.clip(rb_cov - shifted, 0, 1) * 0.42
        body = body + (1 - body) * rim[..., None]
    else:
        body = field

    out = np.zeros((n, n, 4), np.float32)  # premultiplied

    def over(rgb, alpha):
        nonlocal out
        a = alpha[..., None]
        out[..., :3] = rgb * a + out[..., :3] * (1 - a)
        out[..., 3:4] = a + out[..., 3:4] * (1 - a)

    # glow: soft rainbow halo from the silhouette
    sig = max(0.9, n * 0.055)
    glow = np.clip(blur(outline, sig) * 0.62, 0, 1)
    over(field, glow)
    # outline
    over(np.broadcast_to(pal.ink, (n, n, 3)), outline * 0.96)

    for layer, cov in layers:
        if layer.kind == "rb":
            over(body, cov)
        elif layer.kind == "spin":
            sx, sy, sr = (v * s for v in shape.spinner)
            theta = np.mod(np.arctan2(xs - sx, -(ys - sy)) / (2 * math.pi), 1.0)  # 0 at 12 o'clock, clockwise
            rel = np.mod(t - theta, 1.0)            # 0 at the head, grows behind it
            # the whole ring is a conic rainbow turning with the head; a short gap opens just ahead of
            # the head so the direction of motion reads even at 24 px
            gap = np.clip((rel - 0.80) / 0.20, 0, 1)
            tail = 1.0 - 0.80 * gap * gap * (3 - 2 * gap)
            col = pal.hue(theta - t)
            col = col * (0.80 + 0.20 * (1 - rel))[..., None]
            col = col + (1 - col) * (np.exp(-(rel / 0.05) ** 2) * 0.50)[..., None]   # hot head
            over(col, cov * np.maximum(tail, 0.0))
        elif layer.kind == "dark":
            over(np.broadcast_to(pal.ink, (n, n, 3)), cov * 0.97)
        elif layer.kind == "track":
            over(np.broadcast_to(pal.ink, (n, n, 3)), cov * 0.42)
        elif layer.kind == "light":
            over(np.broadcast_to(pal.light, (n, n, 3)), cov)

    alpha = out[..., 3]
    rgb = np.where(alpha[..., None] > 1e-4, out[..., :3] / np.maximum(alpha[..., None], 1e-4), 0)
    img = np.dstack([np.clip(rgb, 0, 1), np.clip(alpha, 0, 1)])
    return orient_frame(shape, (img * 255 + 0.5).astype(np.uint8))


def _erode(m, k):
    """binary erosion with a 4-neighbor cross, k times (L1 distance: corners become 45-degree chamfers)"""
    e = m.copy()
    for _ in range(k):
        e2 = e.copy()
        e2[1:, :] &= e[:-1, :]
        e2[:-1, :] &= e[1:, :]
        e2[:, 1:] &= e[:, :-1]
        e2[:, :-1] &= e[:, 1:]
        e2[0, :] = e2[-1, :] = False
        e2[:, 0] = e2[:, -1] = False
        e = e2
    return e


SPIN_SEGMENTS = {"wait": 12, "progress": 8}


def render_frame_sharp(shape, size, masks, pal, t):
    """Faceted neon: full-saturation conic/linear rainbow face, chamfer bevel lit from the top-left in
    three crisp levels, blade ridge, 1 px hot inner edge line, crisp dark outline, tight neon glow."""
    layers, outline, ss = masks
    n, N = size, size * ss
    s = N / S.U

    def sharp_geometry():
        ys, xs = np.mgrid[0:N, 0:N].astype(np.float32) + 0.5
        rb_cov = np.zeros((N, N), np.float32)
        for layer, cov in layers:
            if layer.kind in ("rb", "spin"):
                rb_cov = np.maximum(rb_cov, cov)
        if shape.fill == "linear":
            a = math.radians(shape.linear_angle)
            hue = ((xs - N / 2) * math.cos(a) + (ys - N / 2) * math.sin(a)) / N * 0.85
        else:
            cx, cy = (shape.spin[0] * s, shape.spin[1] * s) if shape.spin else coverage_centroid(rb_cov)
            hue = np.arctan2(ys - cy, xs - cx) / (2 * math.pi) + shape.twist * np.hypot(xs - cx, ys - cy) / N * 2.0
        M = rb_cov > 0.5
        bw = max(2, int(round(N * 0.042)))
        B = M & ~_erode(M, bw)
        g = blur(rb_cov, max(1.0, N * 0.012))
        gy, gx = np.gradient(g)
        mag = np.hypot(gx, gy) + 1e-6
        d = (-gx / mag) * -0.5 + (-gy / mag) * -0.866          # outward normal . light (from top-left)
        lit = None
        if shape.ridge:
            x0, y0, x1, y1 = (v * s for v in shape.ridge)
            side = (x1 - x0) * (ys - y0) - (y1 - y0) * (xs - x0)
            lit = (side > 0 if (x1 - x0) * -0.866 - (y1 - y0) * -0.5 > 0 else side < 0)[..., None]
        R = M & ~_erode(M, ss)
        k = np.where(d > -0.2, 0.85, 0.35)[..., None] * R[..., None]
        haze = np.clip(blur(outline, n * 0.065 * ss) * 0.30, 0, 1)
        tight = np.clip(blur(outline, max(0.7, n * 0.02) * ss) * 1.05, 0, 1)
        # the body is only ever seen where the shape is, so only that box of it is colored
        rows, cols = np.where(rb_cov.any(axis=1))[0], np.where(rb_cov.any(axis=0))[0]
        box = np.s_[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1] if len(rows) else np.s_[:0, :0]
        parts = B[..., None], (d > 0.3)[..., None], (d < -0.3)[..., None], lit, k
        return ys, xs, hue, haze, tight, box, *(p if p is None else p[box] for p in parts)

    ys, xs, hue, haze, tight, box, B, bright, dim, lit, k = masks.steady(sharp_geometry)
    ix = pal.idx(hue - t)
    halo = pal.neon[ix]
    ix = ix[box]
    base, hi, lo, edge = halo[box], pal.neon_hi[ix], pal.neon_lo[ix], pal.neon_edge[ix]
    bevel = np.where(bright, hi, np.where(dim, lo, base * 0.82 + lo * 0.18))
    face = base if lit is None else np.where(lit, base * 0.7 + hi * 0.3, base * 0.85 + lo * 0.15)
    body = np.where(B, bevel, face)
    body = body * (1 - k) + edge * k

    out = np.zeros((N, N, 4), np.float32)

    def over(rgb, alpha):
        lay_over(out, rgb, alpha)

    over(halo, haze)       # faint and wide
    over(halo, tight)      # neon glow
    over(np.broadcast_to(pal.ink, (N, N, 3)), outline * 0.97)
    for layer, cov in layers:
        if layer.kind == "rb":
            lay_over(out[box], body, cov[box])
        elif layer.kind == "spin":
            sx, sy, _sr = (v * s for v in shape.spinner)
            nseg = SPIN_SEGMENTS.get(shape.name, 10)
            theta = np.mod(np.arctan2(xs - sx, -(ys - sy)) / (2 * math.pi), 1.0)
            seg = np.floor(theta * nseg)
            head = math.floor(t * nseg + 1e-6)
            rel = np.mod(head - seg, nseg) / nseg                 # 0 = head segment, grows behind it
            si = pal.idx((seg + 0.5) / nseg - t)
            # LED ring: head segment white-hot, the trail stays saturated and fades towards the lo facet
            # color and a little transparency (never towards black mud)
            fade = (rel ** 0.8)[..., None]
            col = pal.neon[si] * (1 - 0.6 * fade) + pal.neon_lo[si] * (0.6 * fade)
            col = np.where((rel == 0)[..., None], pal.neon_edge[si], col)
            over(col, cov * (1.0 - 0.45 * rel))
        elif layer.kind == "dark":
            over(np.broadcast_to(pal.ink, (N, N, 3)), cov * 0.95)
        elif layer.kind == "track":
            over(np.broadcast_to(pal.ink, (N, N, 3)), cov * 0.55)
        elif layer.kind == "light":
            over(np.broadcast_to(np.array([1.0, 1.0, 1.0], np.float32), (N, N, 3)), cov)
    if ss > 1:
        out = out.reshape(n, ss, n, ss, 4).mean(axis=(1, 3))
    alpha = out[..., 3]
    rgb = np.where(alpha[..., None] > 1e-4, out[..., :3] / np.maximum(alpha[..., None], 1e-4), 0)
    img = np.dstack([np.clip(rgb, 0, 1), np.clip(alpha, 0, 1)])
    return (img * 255 + 0.5).astype(np.uint8)


def phases(variant, border_fps=15):
    f, _delay = timing(variant, border_fps)
    if f == 1:
        return [0.08]
    return [i / f for i in range(f)]


def orient_frame(shape, rgba):
    return rgba[:, ::-1] if shape.flipped else rgba


def hotspot_px(shape, size):
    s = size / S.U
    x = int(round(shape.hotspot[0] * s - 0.5))
    y = int(round(shape.hotspot[1] * s - 0.5))
    x = max(0, min(size - 1, x))
    if shape.flipped:
        x = size - 1 - x
    return x, max(0, min(size - 1, y))


# ---------------------------------------------------------------------------------------- workers
def as_sizes(sizes):
    """A plain list means every frame of each size."""
    return sizes if isinstance(sizes, Sizes) else Sizes(min(sizes), list(sizes), [])


def rainbow_moments(solid, variant, border_fps=15):
    """-> [(phase, delay)] of every shape of the rainbow."""
    ph = phases("still" if solid else variant, border_fps)
    _frames, delay = timing(variant, border_fps)
    return [(t, delay if len(ph) > 1 else 0) for t in ph]


class Donor:
    """Frames of one shape in a theme that is already on disk and shares this one's art (naming.art)."""

    def __init__(self, folder, name, moments):
        self.record = naming.read_record(folder)
        self.phases = [t for t, _delay in moments(self.record["variant"])]
        self.frames = zipfile.ZipFile(io.BytesIO(Path(folder, "hyprcursors", name + ".hlc").read_bytes()))

    def frame(self, size, t):
        """-> PNG bytes, None when this theme has no such frame."""
        if t not in self.phases:
            return None
        i, r = self.phases.index(t), self.record
        if size in r["moving"] or (size in r["first"] and i == 0):
            return self.frames.read("s%d_f%02d.png" % (size, i))
        return None


def draw_shape(name, shape, sizes, workdir, moments, variant, donors, masks_for, frame_for):
    """Write one shape's frames as PNG files -> (name, [(size, hotspot x, hotspot y, file, delay)]). A frame an
    earlier theme already has is taken from there instead of being drawn."""
    sizes = as_sizes(sizes)
    os.makedirs(os.path.join(workdir, name), exist_ok=True)
    given = []
    for folder in donors:
        try:
            given.append(Donor(folder, name, moments))
        except (OSError, ValueError, KeyError, zipfile.BadZipFile):
            continue   # a ride moved it
    out, moving = [], moments(variant)
    for size in sorted({*sizes.moving, *sizes.first}):
        masks = None
        hx, hy = hotspot_px(shape, size)
        for i, (t, delay) in enumerate(moving if size in sizes.moving else moving[:1]):
            img = next((got for d in given if (got := d.frame(size, t)) is not None), None)
            if img is None:
                masks = masks or masks_for(size)
                img = frame_for(size, masks, t, len(moving) > 1)
            fn = "s%d_f%02d.png" % (size, i)
            path = os.path.join(workdir, name, fn)
            if isinstance(img, bytes):
                Path(path).write_bytes(img)
            else:
                Image.fromarray(img, "RGBA").save(path)
            out.append((size, hx, hy, fn, delay if size in sizes.moving else 0))
    return name, out


def _render_shape_job(args):
    name, sizes, variant, deck_path, workdir, lean, goofy, style, border_fps, donors = args
    pal = Palette(fitdeck.load(deck_path))
    shape = S.by_name(S.make_set(style, lean, goofy))[name]
    return draw_shape(name, shape, sizes, workdir, lambda v: rainbow_moments(pal.solid, v, border_fps), variant,
                      donors, lambda size: shape_masks(shape, size),
                      lambda size, masks, t, _moving: render_frame(shape, size, masks, pal, t))


def run_jobs(job, jobs_args, jobs):
    if jobs <= 1:
        return dict(job(a) for a in jobs_args)
    with ProcessPoolExecutor(max_workers=jobs) as ex:
        return dict(ex.map(job, jobs_args))


def donors_for(record, out_dir):
    """Folders of themes with the same art, installed or parked. `default` differs between arrow and hand."""
    icons = Path(out_dir).parent
    parked = theme_cache.parked("cursors")
    return [str(d) for d in [*icons.glob("HyprBro-*"), *parked]
            if (r := naming.read_record(d)) and r["art"] == record["art"]]


# ---------------------------------------------------------------------------------------- outputs
def use_open_hand(rendered, workdir, shapes):
    """Reuse grab's artwork. Aim just inside the index fingertip beside the thumb."""
    default = S.by_name(shapes)["default"]
    # The rounded Rainbow cap extends higher than the flat, chamfered one.
    # Both packers mirror this point with the artwork in goofy stance.
    default.hotspot = (18.5, 8.5) if default.style == "soft" else (18.1, 11.0)
    os.symlink("grab", os.path.join(workdir, "default"))
    rendered["default"] = [(size, *hotspot_px(default, size), fn, delay)
                           for size, _, _, fn, delay in rendered["grab"]]


def write_hyprcursor(theme_dir, theme_name, rendered, workdir, description, shape_list):
    src = os.path.join(workdir, "_hypr", theme_name)
    if os.path.exists(src):
        shutil.rmtree(src)
    os.makedirs(os.path.join(src, "hyprcursors"))
    with open(os.path.join(src, "manifest.hl"), "w") as f:
        f.write("name = %s\ndescription = %s\nversion = %s\ncursors_directory = hyprcursors\n"
                % (theme_name, description, GENERATOR_VERSION))
    shapes = S.by_name(shape_list)
    for name, frames in rendered.items():
        sd = os.path.join(src, "hyprcursors", name)
        os.makedirs(sd)
        shape = shapes[name]
        # hyprcursor stores one normalized hotspot per shape and rounds it at load time.
        # Shift the reflection by one pixel at 64 px to account for pixel indexing.
        x = shape.hotspot[0] if not shape.flipped else S.U - 1 - shape.hotspot[0]
        lines = ["resize_algorithm = bilinear",
                 "hotspot_x = %.6f" % (x / S.U),
                 "hotspot_y = %.4f" % (shape.hotspot[1] / S.U)]
        for al in shape.aliases:
            if al not in rendered:
                lines.append("define_override = %s" % al)
        for size, hx, hy in sorted({f[:3] for f in frames}):   # for X11: x11.py and pointer-libs/ read these comments
            lines.append("# xcursor %d %d %d" % (size, hx, hy))
        for size, _hx, _hy, fn, delay in frames:
            shutil.copyfile(os.path.join(workdir, name, fn), os.path.join(sd, fn))
            lines.append("define_size = %d, %s%s" % (size, fn, (", %d" % delay) if delay else ""))
        with open(os.path.join(sd, "meta.hl"), "w") as f:
            f.write("\n".join(lines) + "\n")
    outp = os.path.join(workdir, "_hyprout")
    if os.path.exists(outp):
        shutil.rmtree(outp)
    os.makedirs(outp)
    r = subprocess.run(["hyprcursor-util", "--create", src, "--output", outp], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("hyprcursor-util failed: %s %s" % (r.stdout, r.stderr))
    # hyprcursor-util writes <out>/theme_<name>/{manifest.hl,hyprcursors/*.hlc}
    made = [os.path.join(outp, d) for d in os.listdir(outp)]
    made = [d for d in made if os.path.isdir(d)]
    if len(made) != 1:
        raise RuntimeError("unexpected hyprcursor-util output: %s" % os.listdir(outp))
    shutil.copyfile(os.path.join(made[0], "manifest.hl"), os.path.join(theme_dir, "manifest.hl"))
    hd = os.path.join(theme_dir, "hyprcursors")
    if os.path.exists(hd):
        shutil.rmtree(hd)
    shutil.copytree(os.path.join(made[0], "hyprcursors"), hd)


def write_index(theme_dir, theme_name, comment):
    with open(os.path.join(theme_dir, "index.theme"), "w") as f:
        f.write("[Icon Theme]\nName=%s\nComment=%s\nInherits=%s\n" % (theme_name, comment, naming.X11_THEME))


def publish_theme(out_dir, theme_name, look, variant, sizes, deck_path, jobs, force, lean, goofy, style, job,
                  about, description):
    """Build one theme. Stamped: unchanged inputs = no-op (returns False)."""
    deck = fitdeck.load(deck_path)
    sizes, border_fps = as_sizes(sizes), deck_border_fps(deck)
    record = naming.record_for(deck, look, variant, sizes, lean, goofy, style, border_fps)
    stamp = naming.stamp(record)
    sf = os.path.join(out_dir, ".hyprbro-fit-stamp")
    if not force and os.path.isfile(sf) and open(sf).read().strip() == stamp:
        return False
    if not force and theme_cache.restore(out_dir, stamp, "cursors"):
        return True
    tmp_root = os.environ.get("TMPDIR") or tempfile.gettempdir()
    os.makedirs(tmp_root, exist_ok=True)
    work = tempfile.mkdtemp(prefix="fit-cursors-", dir=tmp_root)
    try:
        shape_list = S.make_set(style, lean, goofy)
        donors = [] if force else donors_for(record, out_dir)
        rendered = run_jobs(job, [(s.name, sizes, variant, deck_path, work, lean, goofy, look if look != "rainbow" else style,
                                   border_fps, [d for d in donors if s.name != "default" or not naming.read_record(d).get("hand")])
                                  for s in shape_list if not (hand_pointer(deck) and s.name == "default")], jobs)
        if hand_pointer(deck):
            use_open_hand(rendered, work, shape_list)
        stage = out_dir.rstrip("/") + ".hyprbro-new"
        if os.path.exists(stage):
            shutil.rmtree(stage)
        os.makedirs(stage)
        write_hyprcursor(stage, theme_name, rendered, work, description, shape_list)
        write_index(stage, theme_name, description)
        with open(os.path.join(stage, ".hyprbro-fit-stamp"), "w") as f:
            f.write(stamp + "\n")
        with open(os.path.join(stage, ".hyprbro-fit-theme"), "w") as f:
            json.dump(dict(record, name=theme_name), f)
        with open(os.path.join(stage, "LICENSE"), "w") as f:
            f.write(about)
        # swap in atomically-ish: old -> .old, new -> out, drop old
        theme_cache.publish(out_dir, stage, "cursors")
        return True
    finally:
        shutil.rmtree(work, ignore_errors=True)


def build_theme(out_dir, theme_name, variant, sizes, deck_path, jobs=3, force=False,
                lean=S.DEFAULT_LEAN, goofy=False, style="sharp"):
    return publish_theme(
        out_dir, theme_name, "rainbow", variant, sizes, deck_path, jobs, force, lean, goofy, style, _render_shape_job,
        "HyprBro-Rainbow cursors: generated by HyprBro Fit (fit/cursors/build.py), MIT license.\n"
        "Original artwork, no third-party images.\n",
        "HyprBro rainbow cursors (%s, %s, %s stance): procedural, deck-colored" % (
            style, variant, "goofy" if goofy else "regular"))


# ---------------------------------------------------------------------------------------- contact sheets
def _font(px):
    for p in ("/usr/share/fonts/TTF/DejaVuSans.ttf", "/usr/share/fonts/noto/NotoSans-Regular.ttf",
              "/usr/share/fonts/Adwaita/AdwaitaSans-Regular.ttf"):
        if os.path.exists(p):
            return ImageFont.truetype(p, px)
    return ImageFont.load_default()


def _cell(img, bg, w, h, hot=None, zoom=1):
    """img on a background (RGB tuple or a PIL image to crop from) centered in a w x h box."""
    if isinstance(bg, Image.Image):
        box = bg.crop((0, 0, w, h)).convert("RGB")
    else:
        box = Image.new("RGB", (w, h), bg)
    if zoom != 1:
        img = img.resize((img.width * zoom, img.height * zoom), Image.NEAREST)
    ox, oy = (w - img.width) // 2, (h - img.height) // 2
    box.paste(img, (ox, oy), img)
    if hot is not None:
        d = ImageDraw.Draw(box)
        hx, hy = ox + hot[0] * zoom + zoom // 2, oy + hot[1] * zoom + zoom // 2
        d.line([(hx - 6, hy), (hx + 6, hy)], fill=(255, 0, 200))
        d.line([(hx, hy - 6), (hx, hy + 6)], fill=(255, 0, 200))
    return box


DARK, LIGHT, MID, WALL = (24, 26, 33), (242, 243, 247), (128, 132, 142), (38, 30, 48)
_BUSY = {}


def busy_bg(w, h, seed=7):
    """A loud procedural 'wallpaper + UI text' background for legibility checks."""
    key = (w, h, seed)
    if key in _BUSY:
        return _BUSY[key]
    rng = np.random.default_rng(seed)
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    img = np.zeros((h, w, 3), np.float32) + 0.35
    for _ in range(9):
        cx, cy, r = rng.uniform(0, w), rng.uniform(0, h), rng.uniform(20, 70)
        col = rng.uniform(0, 1, 3)
        m = np.exp(-(((xs - cx) ** 2 + (ys - cy) ** 2) / (r * r)))
        img = img * (1 - m[..., None]) + col * m[..., None]
    for y in range(6, h, 11):                                   # 'text' lines
        x0 = int(rng.uniform(0, w * 0.3))
        x1 = int(min(w, x0 + rng.uniform(w * 0.3, w)))
        img[y:y + 3, x0:x1] = 0.95 if (y // 11) % 2 else 0.05
    im = Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8), "RGB")
    _BUSY[key] = im
    return im


def _frames(shape, size, pal, ts):
    m = shape_masks(shape, size)
    return [Image.fromarray(render_frame(shape, size, m, pal, t), "RGBA") for t in ts]


def stance_sheet(path, deck_path, goofy):
    """The handed rainbow cursors at native 48 px, with their XCursor hotspots."""
    pal = Palette(fitdeck.load(deck_path))
    shapes = [shape for shape in S.make_set(goofy=goofy) if shape.handed]
    cols, cell_w, cell_h = 5, 128, 99
    rows = math.ceil(len(shapes) / cols)
    sheet = Image.new("RGB", (cols * cell_w, 40 + rows * cell_h), DARK)
    draw = ImageDraw.Draw(sheet)
    stance = "Goofy" if goofy else "Regular"
    draw.text((16, 12), f"Rainbow · {stance} · 48 px", fill=(242, 243, 247), font=_font(17))
    for i, shape in enumerate(shapes):
        x, y = (i % cols) * cell_w + 40, 49 + (i // cols) * cell_h
        img = _frames(shape, 48, pal, [0.08])[0]
        sheet.paste(img, (x, y), img)
        hx, hy = hotspot_px(shape, 48)
        hx, hy = x + hx, y + hy
        draw.line((hx - 3, hy, hx + 3, hy), fill=(255, 40, 40))
        draw.line((hx, hy - 3, hx, hy + 3), fill=(255, 40, 40))
        draw.text((x + 24, y + 60), shape.name, anchor="mt", fill=(221, 225, 234), font=_font(13))
    sheet.save(path)
    return path


def contact_sheet(path, deck_path, names=None, variant="full", lean=S.DEFAULT_LEAN, goofy=False, style="sharp"):
    """Every shape, big sizes first at true scale: 96 on dark/light/busy, 72 (= 48 on a 1.5x panel, native),
    48 dark/busy, then 32 and 24, three animation frames at 72, and the 48 px image with its hotspot."""
    deck = fitdeck.load(deck_path)
    pal = Palette(deck)
    shapes = [x for x in S.make_set(style, lean, goofy) if not names or x.name in names]
    ph = phases(variant)
    pick = [ph[0], ph[len(ph) // 3], ph[2 * len(ph) // 3]] if len(ph) >= 3 else ph
    cols = [("shape", 128), ("96 dark", 112), ("96 light", 112), ("96 busy", 112), ("72 dark", 88), ("72 light", 88),
            ("48 dark", 64), ("48 busy", 64), ("32", 44), ("24", 36), ("72 frame", 88), ("72 frame", 88),
            ("48 + hotspot", 64)]
    rowh = 112
    W = sum(w for _, w in cols) + 6 * len(cols) + 6
    H = 58 + rowh * len(shapes)
    sheet = Image.new("RGB", (W, H), (12, 13, 18))
    dr = ImageDraw.Draw(sheet)
    f = _font(13)
    dr.text((6, 6), "HyprBro-Rainbow  style=%s  stance=%s  lean=%.0f  variant=%s  (true scale, nothing resampled)"
            % (style, "goofy" if goofy else "regular", lean, variant), fill=(150, 156, 170), font=f)
    x = 6
    for h_, w in cols:
        dr.text((x, 32), h_, fill=(200, 204, 214), font=f)
        x += w + 6
    busy = busy_bg(120, rowh)
    for r, shape in enumerate(shapes):
        y = 58 + r * rowh
        f96 = _frames(shape, 96, pal, pick[:1])[0]
        f72 = _frames(shape, 72, pal, pick)
        f48 = _frames(shape, 48, pal, pick[:1])[0]
        f32 = _frames(shape, 32, pal, pick[:1])[0]
        f24 = _frames(shape, 24, pal, pick[:1])[0]
        dr.text((6, y + 44), shape.name, fill=(230, 232, 240), font=f)
        cells = [(f96, DARK), (f96, LIGHT), (f96, busy), (f72[0], DARK), (f72[0], LIGHT), (f48, DARK), (f48, busy),
                 (f32, DARK), (f24, DARK), (f72[min(1, len(f72) - 1)], WALL), (f72[min(2, len(f72) - 1)], WALL)]
        x = 6 + cols[0][1] + 6
        for (img, bg), (_h, w) in zip(cells, cols[1:]):
            sheet.paste(_cell(img, bg, w, rowh - 8), (x, y))
            x += w + 6
        sheet.paste(_cell(f48, MID, cols[-1][1], rowh - 8, hot=hotspot_px(shape, 48)), (x, y))
    sheet.save(path, quality=90) if path.endswith(".webp") else sheet.save(path)
    return path


HERO = ["default", "pointer", "text", "wait", "progress", "help", "grab", "ew-resize", "nwse-resize", "not-allowed",
        "crosshair", "zoom-in"]


def big_sheet(path, deck_path, style="sharp", goofy=False, lean=S.DEFAULT_LEAN, names=HERO):
    """The hero sheet: key shapes at true 96 px on dark, light and busy bands, then 72 and 48 on dark."""
    deck = fitdeck.load(deck_path)
    pal = Palette(deck)
    sh = S.by_name(S.make_set(style, lean, goofy))
    shapes = [sh[n] for n in names if n in sh]
    cw = 112
    W = 16 + cw * len(shapes)
    bands = [("96 px", 96, DARK, 120), ("96 px", 96, LIGHT, 120), ("96 px", 96, None, 120), ("72 px = 48 @1.5x", 72, DARK, 96),
             ("48 px", 48, DARK, 72)]
    H = 44 + sum(b[3] + 22 for b in bands)
    sheet = Image.new("RGB", (W, H), (12, 13, 18))
    dr = ImageDraw.Draw(sheet)
    f = _font(14)
    dr.text((10, 10), "HyprBro-Rainbow — %s%s — true scale" % (style, " goofy" if goofy else ""),
            fill=(235, 238, 246), font=_font(18))
    y = 44
    for label, size, bg, bh in bands:
        dr.text((10, y), label, fill=(160, 166, 180), font=f)
        y += 20
        band = busy_bg(W, bh, seed=3) if bg is None else Image.new("RGB", (W, bh), bg)
        for k, shape in enumerate(shapes):
            im = _frames(shape, size, pal, [0.08 + 0.07 * k])[0]
            band.paste(im, (8 + k * cw + (cw - size) // 2, (bh - size) // 2), im)
        sheet.paste(band, (0, y))
        y += bh + 2
    sheet.save(path, quality=92) if path.endswith(".webp") else sheet.save(path)
    return path


def compare_sheet(path, deck_path, names=("default", "pointer", "text", "wait", "help", "grab", "ew-resize",
                                          "not-allowed", "zoom-in"), lean=S.DEFAULT_LEAN):
    """Round 1 (soft) next to the house style (sharp) at 96 px on dark/light and 48 px on busy."""
    deck = fitdeck.load(deck_path)
    pal = Palette(deck)
    soft, sharp = S.by_name(S.make_set("soft", lean)), S.by_name(S.make_set("sharp", lean))
    cols = [("soft 96", DARK), ("SHARP 96", DARK), ("soft 96", LIGHT), ("SHARP 96", LIGHT), ("soft 48", None),
            ("SHARP 48", None)]
    cw, rh = 116, 112
    W, H = 120 + cw * len(cols), 40 + rh * len(names)
    sheet = Image.new("RGB", (W, H), (12, 13, 18))
    dr = ImageDraw.Draw(sheet)
    f = _font(14)
    for j, (lab, _bg) in enumerate(cols):
        dr.text((120 + j * cw + 18, 12), lab, fill=(240, 240, 250) if "SHARP" in lab else (150, 156, 170), font=f)
    busy = busy_bg(cw - 6, rh - 6, seed=5)
    for i, n in enumerate(names):
        y = 40 + i * rh
        dr.text((8, y + 46), n, fill=(220, 224, 234), font=f)
        for j, (lab, bg) in enumerate(cols):
            src = sharp if "SHARP" in lab else soft
            size = 96 if "96" in lab else 48
            im = _frames(src[n], size, pal, [0.08])[0]
            sheet.paste(_cell(im, busy if bg is None else bg, cw - 6, rh - 6), (120 + j * cw, y))
    sheet.save(path, quality=92) if path.endswith(".webp") else sheet.save(path)
    return path


ARROW_FAMILY = ["default", "help", "copy", "progress", "context-menu", "no-drop", "pointer"]


def lean_sheet(path, deck_path, leans=(23.4, 28, 32, 36, 40), names=ARROW_FAMILY, style="sharp"):
    """Arrow-family shapes at several leans (columns), regular and goofy, 72 px on dark and light + 32 px."""
    deck = fitdeck.load(deck_path)
    pal = Palette(deck)
    f = _font(13)
    cw, rh = 196, 84
    rows = [(g, n) for g in (False, True) for n in names]
    sheet = Image.new("RGB", (150 + cw * len(leans), 40 + rh * len(rows)), (14, 15, 20))
    dr = ImageDraw.Draw(sheet)
    for j, lean in enumerate(leans):
        dr.text((150 + j * cw + 10, 12), "lean %.1f deg" % lean, fill=(220, 224, 234), font=f)
    for i, (goofy, name) in enumerate(rows):
        y = 40 + i * rh
        dr.text((6, y + 32), ("goofy " if goofy else "") + name, fill=(220, 224, 234), font=f)
        for j, lean in enumerate(leans):
            sh = S.by_name(S.make_set(style, lean, goofy))[name]
            im72 = _frames(sh, 72, pal, [0.08])[0]
            im32 = _frames(sh, 32, pal, [0.08])[0]
            x = 150 + j * cw
            sheet.paste(_cell(im72, DARK, 78, rh - 6, hot=hotspot_px(sh, 72)), (x, y))
            sheet.paste(_cell(im72, LIGHT, 78, rh - 6), (x + 80, y))
            sheet.paste(_cell(im32, MID, 34, rh - 6), (x + 160, y))
    sheet.save(path, quality=90) if path.endswith(".webp") else sheet.save(path)
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", help="theme directory to (re)build")
    ap.add_argument("--name", default=None, help="theme name (default: dir basename)")
    ap.add_argument("--variant", default="full", choices=sorted(VARIANTS))
    ap.add_argument("--sizes", default=None, help="default: what this machine's screens need")
    ap.add_argument("--deck", default=os.environ.get("HYPRBRO_DECK"))
    ap.add_argument("--lean", type=float, default=None, help="arrow lean, degrees off vertical (deck cursor.lean)")
    ap.add_argument("--style", choices=["sharp", "soft"], default=None, help="house style (deck cursor.style)")
    st = ap.add_mutually_exclusive_group()
    st.add_argument("--goofy", action="store_true", help="left-handed stance (deck cursor.stance)")
    st.add_argument("--regular", action="store_true")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--stance-sheet", help="write a 48 px contact sheet of handed cursors")
    ap.add_argument("--sheet", help="write the full contact sheet")
    ap.add_argument("--big-sheet", help="write the hero sheet (key shapes, true scale)")
    ap.add_argument("--compare-sheet", help="write the soft vs sharp comparison")
    ap.add_argument("--lean-sheet", help="write the lean comparison sheet")
    ap.add_argument("--only", help="comma list of shapes (sheet only)")
    a = ap.parse_args()
    deck = fitdeck.load(a.deck)
    stance, lean, style = deck_cursor_opts(deck)
    if a.goofy:
        stance = "goofy"
    elif a.regular:
        stance = "regular"
    if a.lean is not None:
        lean = a.lean
    if a.style:
        style = a.style
    goofy = stance == "goofy"
    sizes = [int(x) for x in a.sizes.split(",") if x] if a.sizes else naming.sizes(deck)
    if a.lean_sheet:
        print(lean_sheet(a.lean_sheet, a.deck, style=style))
    if a.big_sheet:
        print(big_sheet(a.big_sheet, a.deck, style, goofy, lean))
    if a.compare_sheet:
        print(compare_sheet(a.compare_sheet, a.deck, lean=lean))
    if a.stance_sheet:
        print(stance_sheet(a.stance_sheet, a.deck, goofy))
    if a.sheet:
        print(contact_sheet(a.sheet, a.deck, a.only.split(",") if a.only else None, a.variant, lean, goofy, style))
    if a.out:
        name = a.name or os.path.basename(a.out.rstrip("/"))
        built = build_theme(a.out, name, a.variant, sizes, a.deck, a.jobs, a.force, lean=lean, goofy=goofy,
                            style=style)
        print(("built " if built else "up to date ") + a.out)


if __name__ == "__main__":
    main()
