"""The pictures of the startup menu: the dial, the dated list and the signs after a failed start.

The BrOS loader (bros-limine, common/look.c) lays the three screens out and draws them. Everything it cannot
make itself is made here, once per screen size, and put in one compressed file on the boot partition: light,
glass, marks, keys and letters. The loader draws the text menu when that file is missing, altered, made for
another loader or larger than the screen, so a problem here never costs a start.

Positions are in units of 1/1080 of a full HD screen's height; `unit()` turns them into pixels. A file made
for a small screen also fits every larger one.
"""
import functools
import gzip
import json
import math
import os
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

import cairo  # noqa: E402
import numpy as np  # noqa: E402
from PIL import ImageFont  # noqa: E402

import brandart  # noqa: E402
import ringart as ra  # noqa: E402
from dropin_common import cyclic_gradient, hex_rgb, rgb_hex  # noqa: E402

INTER = "/usr/share/fonts/inter/InterVariable.ttf"
LETTERS = [chr(c) for c in range(32, 127)] + list("·…’")
# size, weight, horizontal positions per pixel; same order as `enum look_font` in look.c
FONTS = ((46, 700, 2), (26, 600, 4), (24, 500, 4), (22, 400, 4))
# below this the letters get thin: the smallest size of each font in pixels
SMALLEST = (24.0, 15.0, 14.0, 14.0)
WHITE, LIGHT, SOFT, DIM = hex_rgb("#ffffff"), hex_rgb("#f3f6ff"), hex_rgb("#b9c4d9"), hex_rgb("#8792a8")
HOT, LINE = (0.93, 0.97, 1.0), (0.62, 0.68, 0.80)
RING, LIST_RING, SIGN_RING = 140, 59.4, 108
ORBIT, HEXAGON, TICKS = 296, 84, 178
ROWS = 6
CUT = 16
FORMAT = 1


def unit(w, h):
    """Pixels per unit. Every screen fits a 1280 x 960 unit box, so it fits every screen a PC starts with."""
    # At 720 and 900 the next size up would push the keys below the screen.
    fit = min(w / 1280.0, h / 960.0)
    for below, u in ((900, 0.78), (1200, 1.0), (1440, 1.25), (1600, 1.35), (2000, 1.5)):
        if h < below:
            return min(u, fit)
    return min(2.0, fit)


# ---- drawing

def pre8(rgb, a):
    a = np.clip(a, 0, 1)
    return (np.dstack([np.minimum(np.clip(rgb, 0, 1), a[..., None]), a]) * 255 + 0.5).astype(np.uint8)


def cover8(a):
    return (np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8)


def premultiply(rgba8):
    a = rgba8[..., 3:].astype(np.float64) / 255
    return np.dstack([(rgba8[..., :3] * a + 0.5).astype(np.uint8), rgba8[..., 3]])


def quarter(v):
    h, w = v.shape[0] // 4 * 4, v.shape[1] // 4 * 4
    return v[:h, :w].reshape(h // 4, 4, w // 4, 4, *v.shape[2:]).mean(axis=(1, 3))


def four(v):
    return (int(math.ceil(v)) + 3) // 4 * 4


def mask(w, h, draw, ss=3):
    """Coverage of what draw(context, in pixels) paints."""
    s = cairo.ImageSurface(cairo.FORMAT_A8, w * ss, h * ss)
    c = cairo.Context(s)
    c.set_antialias(cairo.ANTIALIAS_BEST)
    c.scale(ss, ss)
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    c.set_line_join(cairo.LINE_JOIN_ROUND)
    draw(c)
    s.flush()
    a = np.frombuffer(s.get_data(), np.uint8).reshape(h * ss, s.get_stride())[:, :w * ss] / 255.0
    return a.reshape(h, ss, w, ss).mean(axis=(1, 3))


def chamfer(c, x, y, w, h, cut):
    c.new_path()
    for p in ((x + cut, y), (x + w - cut, y), (x + w, y + cut), (x + w, y + h - cut), (x + w - cut, y + h),
              (x + cut, y + h), (x, y + h - cut), (x, y + cut)):
        c.line_to(*p)
    c.close_path()


def hexagon(c, m, r):
    points = [(m + r * math.cos(math.radians(60 * k)), m + r * math.sin(math.radians(60 * k))) for k in range(6)]
    c.new_path()
    for k, p in enumerate(points):
        near, far = points[k - 1], points[(k + 1) % 6]
        s, e = [(p[0] + (q[0] - p[0]) * 0.12, p[1] + (q[1] - p[1]) * 0.12) for q in (near, far)]
        c.line_to(*s)
        c.curve_to(*p, *p, *e)
    c.close_path()


def hues(w, h, colors, pal):
    """A color per pixel: one color, the rainbow around the middle, or a ramp across or down."""
    if colors == "wheel":
        yy, xx = np.mgrid[0:h, 0:w]
        t = np.mod(np.arctan2((xx - w / 2 + .5) / w, -(yy - h / 2 + .5) / h) / (2 * np.pi), 1.0)
        return cyclic_gradient(pal["rainbow"], t)
    if colors in ("across", "down"):
        stops = np.array([hex_rgb(c) for c in pal["rainbow"]])
        n = w if colors == "across" else h
        p = (np.arange(n) + .5) / n * (len(stops) - 1)
        i = np.clip(p.astype(int), 0, max(0, len(stops) - 2))
        f = (p - i)[:, None]
        line = stops[i] * (1 - f) + stops[np.minimum(i + 1, len(stops) - 1)] * f
        return np.broadcast_to(line[None] if colors == "across" else line[:, None], (h, w, 3))
    return np.broadcast_to(np.array(colors), (h, w, 3))


def panel(w, h, cut, fill, edge, edge_a, line, pal, sheen=0.0, inner=0.0):
    """Smoked glass with cut corners and a line of light around it."""
    o = line / 2.0

    def around(c):
        c.set_line_width(line)
        c.set_line_join(cairo.LINE_JOIN_MITER)
        chamfer(c, o, o, w - line, h - line, cut)
        c.stroke()
    body = mask(w, h, lambda c: (chamfer(c, 0, 0, w, h, cut), c.fill()))
    rim = mask(w, h, around)
    col = np.broadcast_to(np.array(fill), (h, w, 3)).copy()
    if sheen:
        col += (sheen * np.clip(1 - np.mgrid[0:h, 0:w][0] / (0.62 * h), 0, 1) ** 2)[..., None]
    hue = hues(w, h, edge, pal)
    a, rgb = body, col * body[..., None]
    if inner:
        g = np.clip(ra._blur(rim, 7 * line) * 2.6, 0, 1) * body * inner
        rgb = rgb * (1 - g[..., None]) + hue * g[..., None]
        a = a + (1 - a) * g
    r = rim * edge_a
    rgb = rgb * (1 - r[..., None]) + (hue * 0.86 + 0.14) * r[..., None]
    return rgb, a * (1 - r) + r


def panel_glow(w, h, cut, sigma, amount, line, pal):
    pad = int(math.ceil(sigma * 4))
    W, H = four(w + 2 * pad), four(h + 2 * pad)

    def around(c):
        c.set_line_width(line * 1.6)
        chamfer(c, (W - w) / 2.0, (H - h) / 2.0, w, h, cut)
        c.stroke()
    rim = mask(W, H, around)
    g = np.clip(amount * (ra._blur(rim, sigma) * 2.0 + ra._blur(rim, sigma / 3) * 0.9), 0, 0.9)
    return hues(W, H, "wheel", pal) * g[..., None], g


# ---- the marks, each in a 100 x 100 box

def mark_entry(c):
    """An open door for House settings and the way into Other systems."""
    c.move_to(7, 43)
    c.line_to(50, 9)
    c.line_to(93, 43)
    # The front edge of the open door reaches out past the threshold.
    c.move_to(20, 33)
    c.line_to(20, 81)
    c.line_to(54, 92)
    c.line_to(54, 46)
    c.close_path()
    c.move_to(80, 33)
    c.line_to(80, 81)
    c.line_to(71, 81)
    c.stroke()


def mark_back(c):
    """A clock turned back."""
    start = math.radians(-150)
    c.arc(52, 50, 37, start, math.radians(150))
    x, y = 52 + 37 * math.cos(start), 50 + 37 * math.sin(start)
    for line in (((x - 9, y - 19), (x - 1, y + 1), (x + 20, y - 1)), ((52, 30), (52, 52), (67, 61))):
        c.move_to(*line[0])
        for p in line[1:]:
            c.line_to(*p)
    c.stroke()


def mark_wheel(c, bolts=False):
    """A spare skateboard wheel."""
    for r in (40, 17):
        c.new_sub_path()
        c.arc(50, 50, r, 0, 2 * math.pi)
    for k in range(5 if bolts else 0):
        t = 2 * math.pi * k / 5 - math.pi / 2
        c.new_sub_path()
        c.arc(50 + 28.5 * math.cos(t), 50 + 28.5 * math.sin(t), 1.2, 0, 2 * math.pi)
    c.stroke()


def mark_ring(c):
    c.arc(50, 50, 38, 0, 2 * math.pi)
    c.stroke()


# The loader calls the shared right-hand slot "window". Keep the file format.
MARKS = {"window": mark_entry, "back": mark_back, "wheel": mark_wheel,
         "bolts": functools.partial(mark_wheel, bolts=True), "ring": mark_ring}


def tube(draw, box, width, sigma=None, glow=1.0):
    """A bent neon tube: its coverage, the hot middle and the light around it."""
    n = four(box * 2.1)

    def bent(k):
        def paint(c):
            c.translate((n - box) / 2.0, (n - box) / 2.0)
            c.scale(box / 100.0, box / 100.0)
            c.set_line_width(max(1.0 if k < 1 else 0.0, width * k) * 100.0 / box)
            draw(c)
        return mask(n, n, paint)
    core = bent(1)
    inner = np.clip(ra._blur(bent(0.42), max(0.6, width * 0.12)), 0, 1) * core
    s = sigma or width * 2.4
    light = glow * (1.05 * ra._blur(core, s) + 0.55 * ra._blur(core, s / 3.2) + 0.55 * ra._blur(core, s * 3.0))
    return core, inner, np.clip(light, 0, 0.92)


def dark_tube(core, inner, width, color):
    """The same glass with its light off."""
    hue = np.array(color)
    glass = (hue * 0.45 + hue.mean() * 0.55) * 0.58 * (1 - 0.40 * inner[..., None])
    soft = ra._blur(core, width * 0.30)
    shine = np.clip(soft - np.roll(soft, int(max(1, width * 0.3)), 0), 0, 1)
    return np.clip(glass + shine[..., None] * 0.55, 0, 1) * core[..., None], core


# ---- the file

class Pack:
    def __init__(self, w, h, pal):
        self.w, self.h, self.pal, self.u = w, h, pal, unit(w, h)
        self.names, self.table, self.data = [], [], []
        self.at = 0

    def px(self, v):
        return max(1, int(round(v * self.u)))

    def store(self, raw):
        at = self.at
        raw += b"\0" * (-len(raw) % 4)
        self.data.append(raw)
        self.at += len(raw)
        return at

    def add(self, name, a, scale=1, at=None, rgb=WHITE, keep=False):
        """`a` is coverage (h, w) or premultiplied color (h, w, 4). `at` is where its top left corner goes,
        measured from the point the loader places; without it the picture is centered there."""
        h, w = a.shape[:2]
        dx, dy = at if at is not None else (-(w // 2) * scale, -(h // 2) * scale)
        if not keep:
            seen = a if a.ndim == 2 else a[..., 3]
            ys, xs = np.flatnonzero(seen.any(1)), np.flatnonzero(seen.any(0))
            assert len(ys), name
            # one clear pixel around what gets enlarged, so its edge stays soft
            y0, y1, x0, x1 = max(0, ys[0] - 1), min(h, ys[-1] + 2), max(0, xs[0] - 1), min(w, xs[-1] + 2)
            a, dx, dy = a[y0:y1, x0:x1], dx + int(x0) * scale, dy + int(y0) * scale
        self.names.append(name)
        self.table.append((self.store(np.ascontiguousarray(a).tobytes()), a.shape[1], a.shape[0], dx, dy,
                           1 if a.ndim == 2 else 4, scale, *(int(round(c * 255)) for c in rgb)))

    def color(self, name, rgb, a, **kw):
        self.add(name, pre8(rgb, a), **kw)

    def glow(self, name, rgb, a):
        self.add(name, pre8(quarter(rgb), quarter(a)), scale=4)

    def light(self, name, a):
        self.add(name, cover8(quarter(a)), scale=4)


def ring_tube(S, pal, n, f, lit=1.0):
    """The ring without its light, by the splash's own drawing. Only the blocks it runs through: most are empty."""
    rgb, a = np.zeros((n, n, 3)), np.zeros((n, n))
    R, reach = f * S, ra.geometry(S, f)["w"] / 2 + 1
    for y in range(0, n, 32):
        for x in range(0, n, 32):
            part = (x, y, min(n, x + 32), min(n, y + 32))
            near = [(max(lo - n / 2.0, 0, n / 2.0 - hi), max(abs(lo - n / 2.0), abs(hi - n / 2.0)))
                    for lo, hi in ((part[0], part[2]), (part[1], part[3]))]
            if math.hypot(near[0][0], near[1][0]) < R + reach and math.hypot(near[0][1], near[1][1]) > R - reach:
                box = np.s_[part[1]:part[3], part[0]:part[2]]
                rgb[box], a[box] = ra.ring_layers(S, pal, n=n, lit=lit, glow=0.0, radius_f=f, part=part)
    return rgb, a


def ring_art(p, name, radius, thin=1.0, dark=False):
    """The house ring, exactly as the startup splash draws it. `thin` narrows tube and light for a small one."""
    S = 1080 * p.u * thin
    f = radius * p.u / S
    g = ra.geometry(S, f)
    n, R, sg = four(g["size"]), g["R"], g["sigma"]
    p.color(name, *ring_tube(S, p.pal, n, f))
    if dark:
        p.color(name + "_dark", *ring_tube(S, p.pal, n, f, lit=0.12))
    wide = ra.BLOOM_SIGMA * S * (f / ra.RING_R) ** 0.5
    m = 4 * int(math.ceil(2 * (R + 3.4 * wide) / 4))
    rows = []
    for top in range(0, m, 64):
        r = np.hypot(*ra._grid(m, part=(0, top, m, min(m, top + 64))))
        d = r - R
        a = np.clip(0.50 * np.exp(-d * d / (2 * sg * sg)) + 0.38 * np.exp(-d * d / (2 * (sg / 3.5) ** 2)), 0, 1)
        b = ra.KEY_BLOOM * np.clip(0.62 * np.exp(-d * d / (2 * wide * wide)) + 0.10 * np.clip(1 - r / R, 0, 1) ** 1.5, 0, 1)
        rows.append(quarter((a + (1 - a) * b) * np.clip((m / 2.0 - r) / (0.10 * m), 0, 1)))
    a = np.concatenate(rows)
    hue = cyclic_gradient(p.pal["rainbow"], ra._hue_t(*ra._grid(m // 4)))
    p.add(name + "_glow", pre8(hue * a[..., None], a), scale=4)


def dial_art(p):
    u, pal = p.u, p.pal
    ring_art(p, "ring", RING)

    # the orbit, open where the names under the side choices stand; each opening closes when nothing is there
    line, R = max(1.0, 1.3 * u), ORBIT * u
    n = four(2 * R + 4 * line)
    top = math.degrees(math.asin((HEXAGON + 12) / ORBIT))
    end = math.degrees(math.asin((HEXAGON + 54) / ORBIT))

    def arcs(*parts):
        def draw(c):
            c.set_line_width(line)
            for a, b in parts:
                c.new_sub_path()
                c.arc(n / 2.0, n / 2.0, R, math.radians(a), math.radians(b))
            c.stroke()
        return cover8(mask(n, n, draw))
    p.add("orbit", arcs((end, 180 - end), (180 - top, 360 + top)))
    p.add("orbit_right", arcs((top, end)))
    p.add("orbit_left", arcs((180 - end, 180 - top)))

    for k in range(72):
        long = k % 6 == 0
        length, width = int((11 if long else 7) * u), max(1.5, (2.6 if long else 1.8) * u)
        a = math.radians(5 * k - 90)
        x, y, m = TICKS * u * math.cos(a), TICKS * u * math.sin(a), int(length + width + 5)
        x0, y0 = int(math.floor(x - m / 2.0)), int(math.floor(y - m / 2.0))

        def draw(c):
            c.set_line_width(width)
            for s in (-0.5, 0.5):
                c.line_to(x - x0 + s * length * math.cos(a), y - y0 + s * length * math.sin(a))
            c.stroke()
        hue = tuple(float(v) for v in cyclic_gradient(pal["rainbow"], np.array(k / 72.0)))
        p.add("tick%d" % k, cover8(mask(m, m, draw)), at=(x0, y0), rgb=hue)

    r, thin, wide = HEXAGON * u, max(1.6, 2.0 * u), max(1.6, 3.0 * u)

    def shape(n, radius, width=0):
        def draw(c):
            hexagon(c, n / 2.0, radius)
            c.set_line_width(width)
            c.stroke() if width else c.fill()
        return mask(n, n, draw)
    n = four(2 * r * 1.2)
    body = shape(n, r)
    rim = shape(n, r - wide / 2, wide)
    p.add("hexagon", cover8(body))
    p.add("hexagon_rim", cover8(shape(n, r - thin / 2, thin)))
    p.add("hexagon_lit", cover8(rim))
    p.add("hexagon_inner", cover8(np.clip(ra._blur(rim, r * 0.10) * 1.5, 0, 0.75) * body))
    p.add("hexagon_outer", cover8(shape(n, r * 1.14, max(1.0, wide * 0.55))))
    n = four(r * 4.4)
    rim = shape(n, r, wide * 2)
    p.light("hexagon_glow", np.clip(ra._blur(rim, r * 0.16) * 1.9 + ra._blur(rim, r * 0.42) * 1.7, 0, 0.9))

    # light from the ring to the lit choice: up, right, down, left
    for i, (dx, dy) in enumerate(((0, -1), (1, 0), (0, 1), (-1, 0))):
        length, thick = (ORBIT - HEXAGON * (0.90 if dy else 1.02) - RING - 4) * 1.18 * u, 3.6 * u
        x, y = ra._grid(four(length * 1.5))
        along, off = x * dx + y * dy, y * dx - x * dy
        fade = np.clip((length / 2 - np.abs(along)) / (0.18 * length), 0, 1)
        core = np.exp(-(off / (thick * 0.55)) ** 2) * fade
        halo = np.exp(-(off / (thick * 2.6)) ** 2) * fade * 0.55 * (1 - 0.35 * np.clip(along / length + 0.5, 0, 1))
        p.add("beam%d" % i, cover8(core))
        p.add("beam%d_halo" % i, cover8(halo))

    for name in ("window", "back", "wheel"):
        core, inner, light = tube(MARKS[name], p.px(66), max(2.0, 5.2 * u), glow=0.8)
        p.add("mark_" + name, cover8(core))
        p.add("mark_%s_hot" % name, cover8(inner))
        p.light("mark_%s_glow" % name, light)
    core, inner, light = tube(MARKS["ring"], p.px(66), max(2.0, 5.2 * u), glow=0.8)
    hue = hues(*core.shape, "wheel", pal)
    p.color("mark_ring", hue * (core - 0.62 * inner)[..., None] + 0.62 * inner[..., None], core)
    p.glow("mark_ring_glow", hue * light[..., None], light)


def list_art(p):
    u, pal = p.u, p.pal
    ring_art(p, "list_ring", LIST_RING, thin=0.55)
    w, h, cut, line = p.px(860), p.px(78), CUT * u, max(1.6, 2.2 * u)
    p.color("row", *panel(w, h, cut, (0.095, 0.11, 0.145), "wheel", 1.0, line, pal, sheen=0.05, inner=0.10))
    p.glow("row_glow", *panel_glow(w, h, cut, 13 * u, 0.5, 2 * u, pal))
    h = p.px(88 * (ROWS - 1))
    line = np.broadcast_to(hues(max(2, p.px(3)), h, "down", pal), (h, max(2, p.px(3)), 3))
    p.color("thread", line, np.ones(line.shape[:2]), at=(-(line.shape[1] // 2), 0), keep=True)
    for i in range(ROWS):
        c = hues(1, 5 * 6 + 1, "down", pal)[i * 6, 0]
        for name, size, white in (("bead%d", 6, 0.5), ("bead%d_lit", 9, 0.9)):
            n = 4 * int(size * u)
            p.add(name % i, premultiply(ra.glow_dot(n, n * 0.055, n * 0.16, tuple(c), white, 0.75)))


def sign_art(p):
    u, pal = p.u, p.pal
    ring_art(p, "sign_ring", SIGN_RING, dark=True)
    p.add("word", premultiply(brandart.keyframe_text(1080 * u, pal)))
    w, h, cut, glass = p.px(430), p.px(420), CUT * u, (0.052, 0.061, 0.083)
    p.color("pane", *panel(w, h, cut, glass, (0.33, 0.37, 0.46), 0.42, max(1.4, 1.5 * u), pal, sheen=0.035))
    rgb, a = panel(w, h, cut, glass, "wheel", 1.0, max(1.4, 2.4 * u), pal, sheen=0.035, inner=0.16)
    yy, xx = np.mgrid[0:h, 0:w]
    x, y = (xx - w / 2.0) / w, yy / h
    pool = np.exp(-((x / 0.46) ** 2 + ((y - 0.40) / 0.36) ** 2)) * 0.15 + np.exp(-((x / 0.40) ** 2 + ((y - 1) / 0.13) ** 2)) * 0.12
    # the colors meet in the middle, so the light there is white
    out = np.clip(np.hypot(x / 0.62, (y - 0.5) / 0.62), 0, 1)[..., None] ** 1.3
    p.color("pane_lit", rgb + (hues(w, h, "wheel", pal) * out + 0.62 * (1 - out)) * (pool * a * 0.8)[..., None], a)
    p.glow("pane_glow", *panel_glow(w, h, cut, 20 * u, 0.42, 2 * u, pal))
    rainbow = [hex_rgb(c) for c in pal["rainbow"]]
    violet, green = rainbow[min(6, len(rainbow) - 1)], rainbow[min(3, len(rainbow) - 1)]
    width = max(2.6, 7.6 * u)
    for name, mark, color in (("back", "back", violet), ("wheel", "bolts", green)):
        core, inner, light = tube(MARKS[mark], p.px(178), width, sigma=width * 2.3, glow=0.72)
        p.add("sign_" + name, cover8(core))
        p.add("sign_%s_hot" % name, cover8(inner))
        p.light("sign_%s_glow" % name, light)
        p.color("sign_%s_dark" % name, *dark_tube(core, inner, width, color))
    p.add("chevron", cover8(arrow(p.px(34), "right")))
    n = p.px(340)
    line = hues(n, max(2, p.px(4)), "across", pal)
    p.color("drain", line, np.ones(line.shape[:2]), keep=True)

    w, h, cut = p.px(300), p.px(76), CUT * u
    p.color("card", *panel(w, h, cut, (0.060, 0.070, 0.094), (0.30, 0.34, 0.42), 0.55, max(1.0, 1.4 * u), pal, sheen=0.02))
    p.color("card_lit", *panel(w, h, cut, (0.095, 0.11, 0.145), "wheel", 1.0, max(1.6, 2.2 * u), pal, sheen=0.05, inner=0.10))
    p.glow("card_glow", *panel_glow(w, h, cut, 13 * u, 0.55, 2 * u, pal))
    for name in ("window", "back", "wheel"):
        core, inner, _ = tube(MARKS[name], p.px(40), max(1.8, 3.4 * u))
        p.add("small_" + name, cover8(core))
        p.add("small_%s_hot" % name, cover8(inner))


def arrow(px, which):
    m, r = px / 2.0, px * 0.22
    points = {"left": [(r, -r), (-r * .5, 0), (r, r)], "right": [(-r, -r), (r * .5, 0), (-r, r)],
              "up": [(-r, r * .6), (0, -r * .8), (r, r * .6)], "down": [(-r, -r * .6), (0, r * .8), (r, -r * .6)]}[which]

    def draw(c):
        c.set_line_width(max(1.4, px * 0.11))
        for x, y in points:
            c.line_to(m + x, m + y)
        c.stroke()
    return mask(px, px, draw)


def key_art(p, light):
    size = max(21 * p.u, 14.0)
    h = int(round(size * 1.55))
    face = font_face(max(1, int(round(size * 0.86))), 600)
    for name in ("left", "up", "right", "down", "Enter", "Esc", "S"):
        sign = name in ("left", "up", "right", "down")
        w = h if sign else max(h, int(face.getlength(name) + size * 0.95))
        rgb, a = panel(w, h, max(3, h * 0.2), (0.16, 0.18, 0.23), (0.42, 0.47, 0.58), 0.75, max(1.0, h / 26.0), p.pal)
        if sign:
            ink = arrow(h, name)
        else:
            ink = np.zeros((h, w))
            cap = -face.getbbox("H", anchor="ls")[1]
            got, off = face.getmask2(name, mode="L", anchor="ls", start=((w - face.getlength(name)) / 2.0 % 1, 0))
            gw, gh = got.size
            x, y = int((w - face.getlength(name)) // 2) + off[0], (h + cap) // 2 + off[1]
            ink[y:y + gh, x:x + gw] = np.array(got, np.uint8).reshape(gh, gw) / 255.0
        rgb = rgb * (1 - ink[..., None]) + np.array(light) * ink[..., None]
        p.color("key_" + name.lower(), rgb, a + (1 - a) * ink, at=(0, -(h // 2)), keep=True)


def font_face(px, weight, size=None):
    face = ImageFont.truetype(INTER, size or px)
    face.set_variation_by_axes([max(14, min(32, px)), weight])
    return face


def letter(large, c, shift):
    """One letter `shift` pixels to the right, from one four times as large: made at its own size, a small
    letter is fitted to whole pixels and the gaps around it come out uneven. Where it goes from the pen, too."""
    got, (x, y) = large.getmask2(c, mode="L", anchor="ls")
    w, h = got.size
    if not w or not h:
        return np.zeros((0, 0), np.uint8), 0, 0
    x += int(round(shift * 4))
    left, top, right, bottom = x // 4, y // 4, -(-(x + w) // 4), -(-(y + h) // 4)
    a = np.zeros(((bottom - top) * 4, (right - left) * 4))
    a[y - top * 4:y - top * 4 + h, x - left * 4:x - left * 4 + w] = np.array(got, np.uint8).reshape(h, w)
    return (quarter(a) + 0.5).astype(np.uint8), left, top


def meet(a, b):
    """Whether names, dates and our own lines put these two side by side. Asking the font about one pair takes a
    tenth of a millisecond, and there are ten thousand."""
    if a.islower() and b.isupper():
        return b in "OS"
    if a.isdigit() != b.isdigit() and a.isalnum() and b.isalnum():
        return False
    return a.isalnum() and (b.isalnum() or b in " .,:’…") or b.isalnum() and a in " .’" or a + b == ", "


def font_table(p, start, size, weight, phases, smallest):
    """Letters at every horizontal position, how far each moves on, and how pairs close up (1/64 pixels)."""
    px = int(round(max(size * p.u, smallest)))
    face, large, ref = font_face(px, weight), font_face(px, weight, px * 4), font_face(px, weight, 1024)
    k = px / 1024.0 * 64
    alone = [ref.getlength(c) for c in LETTERS]
    pairs = [[ref.getlength(a + b) - alone[i] - alone[j] if meet(a, b) else 0 for j, b in enumerate(LETTERS)]
             for i, a in enumerate(LETTERS)]
    glyphs = b""
    for c in LETTERS:
        for phase in range(phases):
            a, x, y = letter(large, c, phase / phases)
            glyphs += struct.pack("<IBBbb", start + p.store(a.tobytes()), a.shape[1], a.shape[0], x, y)
    whole = lambda v: np.round(np.array(v) * k).astype("<i2").tobytes()  # noqa: E731
    return struct.pack("<HHIII", -face.getbbox("H", anchor="ls")[1], phases,
                       *(start + p.store(raw) for raw in (whole(alone), whole(pairs), glyphs)))


def colors(pal):
    """The colors the loader uses itself, in the order of `enum look_color`."""
    rainbow = [hex_rgb(c) for c in pal["rainbow"]]
    pick = lambda i: rainbow[min(i, len(rainbow) - 1)]  # noqa: E731
    bg = hex_rgb(pal["bg"])
    light = sum(bg) / 3 > 0.45
    fg = hex_rgb(pal["fg"])
    text = [fg, tuple(f * 0.8 + b * 0.2 for f, b in zip(fg, bg)), tuple(f * 0.6 + b * 0.4 for f, b in zip(fg, bg))] if light else [LIGHT, SOFT, DIM]
    return [bg, *text, HOT, LINE, pick(4), pick(5), pick(3), pick(6), (0.052, 0.062, 0.085), (0.06, 0.075, 0.11)]


def build(w, h, pal):
    """The file for a screen of w x h pixels, before compression, and the names of its pictures in order."""
    p = Pack(w, h, pal)
    own = colors(pal)
    dial_art(p)
    list_art(p)
    sign_art(p)
    key_art(p, own[1])
    start = 92 + 20 * len(p.table) + 16 * len(FONTS)
    fonts = [font_table(p, start, *f, s) for f, s in zip(FONTS, SMALLEST)]
    table = b"".join(struct.pack("<IHHhhBBBBBxxx", start + t[0], *t[1:]) for t in p.table)
    body = table + b"".join(fonts) + b"".join(p.data)
    own = [int(rgb_hex(c), 16) for c in own]
    out = struct.pack("<8sIIHHIHH16I", b"BrOSlook", mark(p.names), 92 + len(body), w, h, int(p.u * 65536 + 0.5),
                      len(p.table), len(fonts), *(own + [0] * (16 - len(own)))) + body
    assert len(out) == start + p.at
    return out, p.names


def mark(names):
    """One number for the order and meaning of everything above. The loader refuses any other."""
    return zlib.crc32(("%d %d %s" % (FORMAT, len(LETTERS), " ".join(names))).encode())


def write(path, w, h, pal):
    raw, _ = build(w, h, pal)
    with open(path, "wb") as f:
        f.write(gzip.compress(raw, 9, mtime=0))
    return len(raw)


def sizes(w, h):
    """The files a PC gets: its own screen, a full HD one for a plugged-in screen, and the smallest."""
    return [(w, h)] + [s for s in ((1920, 1080), (800, 600)) if s[0] <= w and s[1] <= h and s != (w, h)]


if __name__ == "__main__":  # limlook.py OUT WxH [-]   "-" reads the palette as JSON
    out, size = sys.argv[1], tuple(int(v) for v in sys.argv[2].split("x"))
    if sys.argv[3:] == ["-"]:
        pal = json.load(sys.stdin)
    else:
        from dropin_common import load_deck
        pal = load_deck(None, include_local=False)["palette"]
    raw = write(out, *size, pal)
    print("%s: %d bytes, %d unpacked" % (out, os.path.getsize(out), raw))
