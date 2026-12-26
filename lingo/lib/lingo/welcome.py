"""The welcome: a piece of terminal art the HyprBro terminal opens on, composed for the exact window it got.

The art fills every row above the prompt (the shell says how tall its prompt is), so the prompt lands on the
last line. Pieces are procedural, drawn in half-block pixels (two per cell, ▀/▄) in the deck's palette with
the house scanlines (every lower pixel a touch darker); cells with nothing drawn keep the terminal's glass.
Tiny windows (< 40 columns or < 6 free rows) get a one- or two-line rainbow wordmark instead.

Pieces: neon (the wordmark, big, with a glow and a floor reflection), motif (the deck's shape: ring, star,
flame, grid, blossom, eclipse or moth), sunset (a striped sun over a perspective grid), cube (Kickflip's cube in a starfield).

Fast path: the shells `cat` a pre-drawn file (no python before the prompt); after the prompt the next piece
for this window size is drawn in the background. Cache: ~/.cache/hyprbro/lingo/welcome/, cleared when the
deck or level changes.
"""
import math
import os
import random
import re
import sys
import time

from . import env, term

PIECES = ("bros", "neon", "motif", "sunset", "cube")
CHOICES = PIECES + ("random", "daily", "off")
VERSION = "1"

# ------------------------------------------------------------------------------------------- color helpers


def _rgb(h: str) -> tuple:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _lerp(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def _scale(c, k):
    return (c[0] * k, c[1] * k, c[2] * k)


class Ramp:
    """A gradient through the deck's colors, sampled at t in [0, 1] (cyclic=True wraps around)."""

    def __init__(self, hexes, cyclic=False):
        self.c = [_rgb(h) for h in hexes] or [(255, 255, 255)]
        if cyclic and len(self.c) > 1:
            self.c = self.c + [self.c[0]]
        self.n = len(self.c)

    def at(self, t):
        if self.n == 1:
            return self.c[0]
        t = min(max(t, 0.0), 1.0) * (self.n - 1)
        i = min(int(t), self.n - 2)
        return _lerp(self.c[i], self.c[i + 1], t - i)


# ------------------------------------------------------------------------------------------- canvas
class Canvas:
    """Pixels (r, g, b) or None (glass). Height in pixels = 2 × cell rows."""

    def __init__(self, w, h, aspect=0.85):
        self.w, self.h = w, h
        self.a = aspect  # pixel width / pixel height (a terminal cell is ~1:2, so a half-block pixel ~0.85:1)
        self.px = [[None] * w for _ in range(h)]
        self.hi = {}     # (x, row) -> (octant bits, color): crisp shapes at 2×4 per cell
        self.text = {}   # (x, row) -> (char, color): real text over the art
        self.img = None  # (x, row, escape): a kitty graphics placement (zero width)

    def line(self, x0, y0, x1, y1, c, a=1.0):
        steps = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
        for k in range(steps + 1):
            t = k / steps
            self.add(int(round(x0 + (x1 - x0) * t)), int(round(y0 + (y1 - y0) * t)), c, a)

    def set(self, x, y, c):
        if 0 <= x < self.w and 0 <= y < self.h:
            self.px[y][x] = c

    def add(self, x, y, c, a=1.0):
        """Blend c over what's there (glass counts as black: glows add light)."""
        if 0 <= x < self.w and 0 <= y < self.h:
            o = self.px[y][x]
            if o is None:
                self.px[y][x] = _scale(c, a)
            else:
                self.px[y][x] = (min(255, o[0] + c[0] * a), min(255, o[1] + c[1] * a), min(255, o[2] + c[2] * a))

    def cells(self, scanline=0.80, floor=14):
        """ANSI rows: ▀ with fg = upper pixel, bg = lower (or default when the lower one is glass)."""
        out = []
        for r in range(self.h // 2):
            top, bot = self.px[2 * r], self.px[2 * r + 1]
            parts, last = [], None
            for x in range(self.w):
                if self.img and self.img[1] == r and self.img[0] == x:
                    parts.append("\033[0m" + self.img[2])
                    last = None
                t = self.text.get((x, r))
                if t is not None:
                    parts.append("\033[0;1;38;2;%d;%d;%dm" % _q(t[1]) + t[0])
                    last = None
                    continue
                o = self.hi.get((x, r))
                if o is not None:
                    # crisp edges: the part of the cell the letter doesn't cover stays glass (a glow color
                    # there would draw a dark square around every edge cell)
                    bits, fc = o
                    parts.append("\033[0;38;2;%d;%d;%dm" % _q(fc) + OCT[bits])
                    last = None
                    continue
                a, b = top[x], bot[x]
                a = None if a is None or max(a) < floor else a
                b = None if b is None or max(b) < floor else _scale(b, scanline)
                if a is None and b is None:
                    key = ("sp",)
                    seq, ch = "\033[0m", " "
                elif b is None:
                    key = ("t", _q(a))
                    seq, ch = "\033[0;38;2;%d;%d;%dm" % _q(a), "▀"
                elif a is None:
                    key = ("b", _q(b))
                    seq, ch = "\033[0;38;2;%d;%d;%dm" % _q(b), "▄"
                else:
                    key = ("tb", _q(a), _q(b))
                    seq, ch = "\033[0;38;2;%d;%d;%d;48;2;%d;%d;%dm" % (_q(a) + _q(b)), "▀"
                if key != last:
                    parts.append(seq)
                    last = key
                parts.append(ch)
            line = "".join(parts).rstrip(" ")
            out.append(re.sub(r"(\033\[0m)+$", "", line) + "\033[0m")
        return out


def _q(c):
    return (max(0, min(255, int(c[0]))), max(0, min(255, int(c[1]))), max(0, min(255, int(c[2]))))


def _blur(mask, w, h, r, passes=2):
    """Box blur (separable, running sums) — a cheap gaussian for glows. Only the box around what's lit is
    blurred (most of a canvas is empty)."""
    if r < 1:
        return mask
    ys = [y for y in range(h) if any(mask[y])]
    if not ys:
        return mask
    xs = [x for x in range(w) if any(mask[y][x] for y in ys)]
    m0 = r * passes + 1
    y0, y1 = max(0, ys[0] - m0), min(h, ys[-1] + m0 + 1)
    x0, x1 = max(0, xs[0] - m0), min(w, xs[-1] + m0 + 1)
    sub = _blur_full([row[x0:x1] for row in mask[y0:y1]], x1 - x0, y1 - y0, r, passes)
    out = [[0.0] * w for _ in range(h)]
    for y in range(y0, y1):
        out[y][x0:x1] = sub[y - y0]
    return out


def _blur_full(mask, w, h, r, passes=2):
    m = [row[:] for row in mask]
    k = 2 * r + 1
    for _ in range(passes):
        for y in range(h):
            row = m[y]
            acc = sum(row[0:r + 1]) + row[0] * r
            new = [0.0] * w
            for x in range(w):
                new[x] = acc / k
                acc += row[min(w - 1, x + r + 1)] - row[max(0, x - r)]
            m[y] = new
        for x in range(w):
            acc = sum(m[y][x] for y in range(0, min(h, r + 1))) + m[0][x] * r
            col = [0.0] * h
            for y in range(h):
                col[y] = acc / k
                acc += m[min(h - 1, y + r + 1)][x] - m[max(0, y - r)][x]
            for y in range(h):
                m[y][x] = col[y]
    return m


# ------------------------------------------------------------------------------------------- the wordmark font
_FONT = {
    "H": ["X...X", "X...X", "XXXXX", "X...X", "X...X", "X...X"],
    "Y": ["X...X", "X...X", ".X.X.", "..X..", "..X..", "..X.."],
    "P": ["XXXX.", "X...X", "XXXX.", "X....", "X....", "X...."],
    "R": ["XXXX.", "X...X", "XXXX.", "X.X..", "X..X.", "X...X"],
    "B": ["XXXX.", "X...X", "XXXX.", "X...X", "X...X", "XXXX."],
    "O": [".XXX.", "X...X", "X...X", "X...X", "X...X", ".XXX."],
}


def _word_mask(s, sx=None):
    """(mask rows, width, height) of HYPR BRO at scale s (pixels; sx: horizontal scale)."""
    word = "HYPRBRO"
    sx = sx or s
    gw, gh = 5 * sx, 6 * s
    gap, wgap = sx, 3 * sx
    width = len(word) * gw + (len(word) - 2) * gap + wgap
    m = [[0] * width for _ in range(gh)]
    x0 = 0
    for i, ch in enumerate(word):
        g = _FONT[ch]
        for gy in range(6):
            for gx in range(5):
                if g[gy][gx] == "X":
                    for yy in range(s):
                        for xx in range(sx):
                            m[gy * s + yy][x0 + gx * sx + xx] = 1
        x0 += gw + (wgap if i == 3 else gap)
    return m, width, gh


def _sx(s, a):
    return max(1, round(s / a)) if a < 0.95 else s


def _word_scale(max_w, max_h, a=1.0):
    s = 1
    while True:
        _m, w, h = _word_mask(s + 1, _sx(s + 1, a))
        if w > max_w or h > max_h:
            return s
        s += 1


def draw_word(cv, ramp, cx, top, s, glow=True, reflect=True, white=0.25):
    """The wordmark centered on cx, top edge at pixel row `top`: rainbow across, lit from above, neon glow, a
    fading floor reflection."""
    m, w, h = _word_mask(s, _sx(s, cv.a))
    x0 = cx - w // 2
    if glow and s > 1:  # at one pixel per dot a glow is a dark plate, not light
        R = max(2, s + 1)
        pad = R * 2
        gw, gh = w + 2 * pad, h + 2 * pad
        mask = [[0.0] * gw for _ in range(gh)]
        for y in range(h):
            for x in range(w):
                if m[y][x]:
                    mask[y + pad][x + pad] = 1.0
        g = _blur(mask, gw, gh, R)
        for y in range(gh):
            for x in range(gw):
                v = g[y][x]
                if v > 0.02:
                    px, py = x0 - pad + x, top - pad + y
                    c = ramp.at((px - x0) / max(1, w - 1))
                    cv.add(px, py, c, min(1.0, v * 1.6) * 0.55)
    for y in range(h):
        lit = white * (1 - y / max(1, h - 1))
        for x in range(w):
            if m[y][x]:
                c = ramp.at(x / max(1, w - 1))
                cv.set(x0 + x, top + y, _lerp(c, (255, 255, 255), lit))
    if reflect:
        for y in range(h // 2):
            fade = 0.30 * (1 - y / max(1, h // 2))
            for x in range(w):
                if m[h - 1 - y][x]:
                    c = ramp.at(x / max(1, w - 1))
                    cv.add(x0 + x, top + h + 1 + y, c, fade)
    return w, h


# ------------------------------------------------------------------------------------------- pieces
def piece_motif(cv, pal, rng):
    motif = pal.get("motif") or "ring"
    # a moth is made of its Deck's own light
    ramp = Ramp(pal["rainbow"] if motif == "moth" else pal["art"], cyclic=True)
    room_word = cv.h >= 40
    sh = cv.h - (18 if room_word else 2)
    cx, cy = cv.w // 2, sh // 2 + 1
    A = cv.a
    R = max(4, min(int((cv.w // 2 - 4) * A), int(sh / 2 * 0.86) - 2))
    T = max(1.5, R * 0.10)
    mask = [[0.0] * cv.w for _ in range(cv.h)]
    color = [[None] * cv.w for _ in range(cv.h)]
    spin = rng.random() * math.tau

    def hue(x, y):
        return ramp.at(((math.atan2(y - cy, (x - cx) * A) + spin) % math.tau) / math.tau)
    if motif == "blossom":
        for y in range(cv.h):
            for x in range(cv.w):
                dx, dy = (x - cx) * A, y - cy
                petal = (1 + math.cos(5 * math.atan2(dx, -dy))) * .5
                edge = R * (.52 + .54 * petal - .11 * petal**20)
                if abs(math.hypot(dx, dy) - edge) < T * .6:
                    mask[y][x] = 1.0
                    color[y][x] = hue(x, y)
    elif motif == "eclipse":
        # A black sun: a gold crown with long wings, a crimson edge here and there, and the last bead of light. Its colors
        # are the Deck's own, whatever gradient the words wear.
        gold = Ramp(pal["rainbow"])
        lean = -0.26
        r0 = R * 0.62
        for y in range(cv.h):
            for x in range(cv.w):
                dx, dy = (x - cx) * A, y - cy
                d, a = math.hypot(dx, dy), math.atan2(dx, -dy) - lean
                if d < r0 - 0.5:
                    cv.set(x, y, (0, 0, 0))
                    continue
                wing = abs(math.sin(a)) ** 1.6
                strand = 0.62 + 0.38 * math.sin(a * 17 + 2.2 * math.sin(a * 3 + spin)) * math.sin(a * 5 + spin)
                far = (d - r0) / (R * (0.24 + 0.86 * wing) * strand)
                v = 1.0 if d < r0 + 1.2 else math.exp(-max(0.0, far) * 1.35)
                if v > 0.24:  # fainter than this is a dark plate on the glass, not light
                    v = (v - 0.24) / 0.76
                    c = _lerp(gold.at(0.80), gold.at(0.42), min(1.0, v * 1.9)) if v < 0.62 else _lerp(gold.at(0.42), gold.at(0.06), (v - 0.62) / 0.38)
                    cv.set(x, y, _scale(c, 0.34 + 0.66 * v))
        bx, by = cx - r0 * 0.72 / A, cy - r0 * 0.70
        for y in range(cv.h):
            for x in range(cv.w):
                d = math.hypot((x - bx) * A, y - by)
                v = math.exp(-(d / max(1.0, R * 0.075)) ** 2) + 0.45 * math.exp(-d / max(1.0, R * 0.13))
                if v > (0.03 if cv.px[y][x] else 0.4):
                    cv.add(x, y, (255, 250, 235), min(1.0, v))
    elif motif == "moth":
        # wings of folded light: a bright margin, pleats that fade toward the body, an eye in each fore wing
        for y in range(cv.h):
            for x in range(cv.w):
                dx, dy = abs(x - cx) * A, cy - y
                a, far = math.atan2(dy, max(dx, 1e-6)), math.hypot(dx, dy)
                fore = 1.06 * max(math.cos((a - .46) * 1.75), 0) ** .62
                hind = .66 * max(math.cos((a + .72) * 1.8), 0) ** .6 + .36 * math.exp(-((a + 1.12) / .13) ** 2)
                edge = R * max(fore, hind, .10)
                eye = math.hypot(dx - .50 * R, dy - .24 * R)
                lit = 1.0 if abs(far - edge) < T * .5 or abs(eye - .11 * R) < T * .35 else 0.0
                if far < edge and eye > .11 * R:
                    pleat = (.5 + .5 * math.cos(a * (21 if fore > hind else 18))) ** 6
                    lit = max(lit, .75 * pleat * (far / edge) ** 1.5)
                if dx < T * .55 and -.30 * R < dy < .24 * R or abs(dx - .05 * R - .55 * max(dy - .2 * R, 0)) < T * .3 and .2 * R < dy < .66 * R:
                    lit = 1.0
                if lit > .08:
                    mask[y][x] = lit
                    color[y][x] = _lerp(ramp.at(.5 * min(far / R, 1)), (255, 246, 222), .35 * lit)
    elif motif == "star":
        pts = []
        for k in range(10):
            a = -math.pi / 2 + k * math.pi / 5
            rr = R if k % 2 == 0 else R * 0.42
            pts.append((cx + rr * math.cos(a) / A, cy + rr * math.sin(a)))
        segs = list(zip(pts, pts[1:] + pts[:1]))
        for y in range(cv.h):
            for x in range(cv.w):
                d = min(_seg_dist(x * A, y, a[0] * A, a[1], b[0] * A, b[1]) for a, b in segs)
                if d < T * 0.6:
                    mask[y][x] = 1.0
                    color[y][x] = hue(x, y)
    elif motif == "flame":
        # a teardrop: round at the base, a pointed, swaying tip; three tongues of fire, outer to core
        base = cy + R * 0.55
        for layer, (k, col_t, lift) in enumerate(((1.0, 0.0, 0.0), (0.68, 0.45, 0.10), (0.40, 0.85, 0.16))):
            r0 = R * 0.52 * k
            height = R * 1.55 * k
            c0 = base - r0 - lift * R  # center of the round base
            for y in range(cv.h):
                if y > c0 + r0:
                    continue
                if y >= c0:
                    half = math.sqrt(max(0.0, r0 * r0 - (y - c0) ** 2))
                else:
                    v = (c0 - y) / height
                    if v > 1:
                        continue
                    half = r0 * (1 - v) ** 1.7 * (1 + 0.18 * math.sin(v * 9 + spin))
                sway = R * 0.16 * math.sin((c0 - y) / max(1, height) * 3.2 + spin) * max(0.0, (c0 - y) / max(1, height))
                lo, hi = int(cx + (sway - half) / A), int(cx + (sway + half) / A)
                for x in range(max(0, lo), min(cv.w, hi + 1)):
                    mask[y][x] = 1.0
                    color[y][x] = _lerp(ramp.at(col_t * 0.5), (255, 236, 180), 0.25 * layer)
    elif motif == "grid":
        hz = cy - R // 3
        for y in range(hz, cv.h):
            d = y - hz + 1
            for x in range(cv.w):
                xv = (x - cx) / d
                on = abs(xv * 6 - round(xv * 6)) < 0.5 * 6 / max(6, d) * 1.4
                zl = (1.0 / d) * R * 1.2
                on = on or abs(zl - round(zl)) < 0.03 * (1 + 2.0 / d)
                if on:
                    mask[y][x] = max(0.35, 1 - (y - hz) / max(1, cv.h - hz))
                    color[y][x] = ramp.at((x / max(1, cv.w - 1)))
        for x in range(cv.w):
            mask[hz][x] = 1.0
            color[hz][x] = ramp.at(x / max(1, cv.w - 1))
    else:  # ring
        for y in range(cv.h):
            dy = y - cy
            for x in range(cv.w):
                d = abs(math.hypot((x - cx) * A, dy) - R)
                if d < T:
                    mask[y][x] = 1.0 if d < T - 1 else T - d
                    color[y][x] = hue(x, y)
    g = _blur(mask, cv.w, cv.h, max(2, int(R * 0.12)))
    for y in range(cv.h):
        for x in range(cv.w):
            v = g[y][x]
            if v > 0.02 and mask[y][x] < 0.99:
                c = color[y][x] or hue(x, y)
                cv.add(x, y, c, min(1.0, v * 1.4) * 0.5)
    for y in range(cv.h):
        for x in range(cv.w):
            if mask[y][x] > 0:
                c = color[y][x]
                cv.set(x, y, _lerp(cv.px[y][x] or (0, 0, 0), _lerp(c, (255, 255, 255), 0.18), mask[y][x]))
    if room_word:
        s = _word_scale(cv.w - 8, 10, cv.a)
        draw_word(cv, Ramp(pal["art"]), cx, cv.h - 12, s, reflect=False)


def _seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy or 1)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def piece_sunset(cv, pal, rng):
    ramp = Ramp(pal["art"])
    A = cv.a
    hz = int(cv.h * 0.60)
    cx = cv.w // 2
    R = max(4, min(int(cv.w * 0.20 * A), int(hz * 0.72)))
    cy = hz
    for _ in range(int(cv.w * hz / 110)):
        x, y = rng.randrange(cv.w), rng.randrange(max(1, hz - 2))
        if math.hypot((x - cx) * A, y - cy) > R + 4:
            cv.set(x, y, _scale((255, 255, 255), 0.2 + rng.random() ** 2 * 0.7))
    # glow, then the sun: a vertical gradient with the classic stripes cut through its lower half
    mask = [[0.0] * cv.w for _ in range(cv.h)]
    for y in range(max(0, cy - R), hz):
        for x in range(cv.w):
            if math.hypot((x - cx) * A, y - cy) <= R:
                mask[y][x] = 1.0
    g = _blur(mask, cv.w, cv.h, max(2, R // 5))
    warm = ramp.at(0.12)
    for y in range(hz):
        for x in range(cv.w):
            if g[y][x] > 0.03 and not mask[y][x]:
                cv.add(x, y, warm, min(1.0, g[y][x] * 1.5) * 0.5)
    gap = max(2, R // 6)
    for y in range(max(0, cy - R), hz):
        t = (y - (cy - R)) / max(1, R)
        cut = t > 0.5 and (hz - y) % gap < max(1, int((t - 0.45) * gap * 1.4))
        if cut:
            continue
        for x in range(cv.w):
            if mask[y][x]:
                cv.set(x, y, _lerp(ramp.at(t * 0.85), (255, 250, 230), 0.22 * (1 - t)))
    # horizon and the grid floor (one-pixel lines, perspective-correct)
    acc = _rgb(pal.get("accent2") or pal["rainbow"][-1])
    for x in range(cv.w):
        cv.set(x, hz, _lerp(ramp.at(x / max(1, cv.w - 1)), (255, 255, 255), 0.35))
    depth = cv.h - hz
    k, prev = 1, cv.h + 9
    while True:
        y = hz + int(depth * 1.6 / k)
        if y >= cv.h:  # in front of the screen
            k += 1
            continue
        if y <= hz + 1 or prev - y < 7:  # lines closer than 7 px read as a band: stop there
            break
        prev = y
        if y < cv.h:
            f = 0.3 + 0.7 * (y - hz) / depth
            for x in range(cv.w):
                cv.set(x, y, _scale(acc, f))
        k += 1
    spread = cv.w * 0.09
    t_min = max(0.0, (5 * A - 0.6) / max(0.1, spread - 0.6))  # where neighbors are 5 px apart
    for i in range(-24, 25):
        x0, y0 = cx + i * 0.6 / A, hz + 1
        x1, y1 = cx + i * spread / A, cv.h - 1
        steps = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
        for st in range(steps + 1):
            t = st / steps
            if t < t_min and i:
                continue
            x, y = int(round(x0 + (x1 - x0) * t)), int(round(y0 + (y1 - y0) * t))
            if 0 <= x < cv.w and hz < y < cv.h:
                cv.set(x, y, _scale(acc, 0.3 + 0.7 * (y - hz) / depth))
    room = cy - R - 3
    if room >= 8:
        s = _word_scale(cv.w - 8, room, cv.a)
        _m, _w, h = _word_mask(s, _sx(s, cv.a))
        draw_word(cv, Ramp(pal["art"]), cx, max(1, (cy - R - h) // 2), s, reflect=False)


def piece_cube(cv, pal, rng):
    ramp = Ramp(pal["art"], cyclic=True)
    for _ in range(int(cv.w * cv.h / 70)):
        x, y = rng.randrange(cv.w), rng.randrange(cv.h)
        b = rng.random()
        cv.set(x, y, _scale(_lerp((255, 255, 255), ramp.at(rng.random()), 0.3), 0.15 + b * b * 0.8))
    room_word = cv.h >= 40
    sh = cv.h - (16 if room_word else 0)
    cx, cy = cv.w / 2, sh / 2
    A = cv.a
    S = max(4.0, min(cv.w * 0.16 * A, sh * 0.24))
    a, b = math.radians(30 + rng.random() * 15), math.radians(24)
    verts = []
    for X in (-1, 1):
        for Y in (-1, 1):
            for Z in (-1, 1):
                x1 = X * math.cos(a) + Z * math.sin(a)
                z1 = -X * math.sin(a) + Z * math.cos(a)
                y1 = Y * math.cos(b) - z1 * math.sin(b)
                z2 = Y * math.sin(b) + z1 * math.cos(b)
                k = 7.0 / (7.0 + z2)
                verts.append((cx + x1 * S * k / A, cy + y1 * S * k, z2))
    edges = [(i, j) for i in range(8) for j in range(i + 1, 8) if bin(i ^ j).count("1") == 1]
    mask = [[0.0] * cv.w for _ in range(cv.h)]
    color = [[None] * cv.w for _ in range(cv.h)]
    for n, (i, j) in enumerate(edges):
        (x0, y0, z0), (x1, y1, z1) = verts[i], verts[j]
        steps = int(max(abs(x1 - x0), abs(y1 - y0)) * 2) + 1
        back = (z0 + z1) / 2 > 0.3
        for k in range(steps + 1):
            t = k / steps
            x, y = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
            xi, yi = int(round(x)), int(round(y))
            if 0 <= xi < cv.w and 0 <= yi < cv.h:
                mask[yi][xi] = max(mask[yi][xi], 0.45 if back else 1.0)
                color[yi][xi] = ramp.at((n / len(edges) + t / len(edges)) % 1.0)
    g = _blur(mask, cv.w, cv.h, max(2, int(S * 0.08)))
    for y in range(cv.h):
        for x in range(cv.w):
            if g[y][x] > 0.02 and mask[y][x] == 0:
                cv.add(x, y, ramp.at(((math.atan2(y - cy, x - cx) / math.tau) + 0.5) % 1.0), min(1.0, g[y][x] * 2) * 0.5)
    for y in range(cv.h):
        for x in range(cv.w):
            if mask[y][x]:
                cv.set(x, y, _scale(_lerp(color[y][x], (255, 255, 255), 0.2), mask[y][x]))
    for vx, vy, vz in verts:
        if vz < 0.4:
            for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
                cv.set(int(round(vx)) + dx, int(round(vy)) + dy, (255, 255, 255) if dx == dy == 0 else (200, 200, 220))
    if room_word:
        s = _word_scale(cv.w - 8, 10, cv.a)
        draw_word(cv, Ramp(pal["art"]), cv.w // 2, cv.h - 12, s, reflect=False)


# ------------------------------------------------------------------------------------------- octants (crisp)
def _octants():
    """bits (1 = top-left, 2 = top-right, 4, 8 = 2nd row, … 128 = bottom-right) -> the character. Unicode 16
    octants, plus the 26 patterns encoded elsewhere; kitty draws all of them itself (pixel-exact)."""
    import unicodedata
    t = {0: " ", 255: "█"}
    for cp in range(0x1CD00, 0x1CDE6):
        try:
            name = unicodedata.name(chr(cp))
        except ValueError:
            continue
        m = 0
        for ch in name.rsplit("-", 1)[1]:
            m |= 1 << (int(ch) - 1)
        t[m] = chr(cp)
    extra = {"1": 0x1CEA8, "2": 0x1CEAB, "7": 0x1CEA3, "8": 0x1CEA0, "35": 0x1FBE6, "46": 0x1FBE7,
             "12": 0x1FB82, "13": 0x2598, "24": 0x259D, "1234": 0x2580, "123456": 0x1FB85, "57": 0x2596,
             "1357": 0x258C, "2457": 0x259E, "123457": 0x259B, "68": 0x2597, "1368": 0x259A, "2468": 0x2590,
             "123468": 0x259C, "78": 0x2582, "5678": 0x2584, "135678": 0x2599, "245678": 0x259F,
             "345678": 0x2586}
    for k, cp in extra.items():
        m = 0
        for ch in k:
            m |= 1 << (int(ch) - 1)
        t[m] = chr(cp)
    return t


OCT = _octants()

# a sharp wordmark: straight strokes, 45° chamfers (house geometry), on a 10 × 14 design grid; outer contour
# plus holes, filled even-odd
SHARP = {
    "H": [[(0, 0), (3, 0), (3, 5.5), (7, 5.5), (7, 0), (10, 0), (10, 14), (7, 14), (7, 8.5), (3, 8.5), (3, 14), (0, 14)]],
    "Y": [[(0, 0), (3.1, 0), (5, 4.4), (6.9, 0), (10, 0), (6.5, 8.2), (6.5, 14), (3.5, 14), (3.5, 8.2)]],
    "P": [[(0, 0), (8, 0), (10, 2), (10, 6.5), (8, 8.5), (3, 8.5), (3, 14), (0, 14)],
          [(3, 3), (7, 3), (7, 5.5), (3, 5.5)]],
    "R": [[(0, 0), (8, 0), (10, 2), (10, 6.5), (8.6, 7.9), (10, 14), (6.9, 14), (5.6, 8.5), (3, 8.5), (3, 14), (0, 14)],
          [(3, 3), (7, 3), (7, 5.5), (3, 5.5)]],
    "B": [[(0, 0), (8, 0), (10, 2), (10, 5.6), (8.8, 7), (10, 8.4), (10, 12), (8, 14), (0, 14)],
          [(3, 3), (7, 3), (7, 5.6), (3, 5.6)], [(3, 8.4), (7, 8.4), (7, 11), (3, 11)]],
    "O": [[(2, 0), (8, 0), (10, 2), (10, 12), (8, 14), (2, 14), (0, 12), (0, 2)],
          [(4, 3), (6, 3), (7, 4), (7, 10), (6, 11), (4, 11), (3, 10), (3, 4)]],
}


def _sharp_layout(word="HYPRBRO", gap_after=3):
    """[(x offset, contours)] in design units, and the total width."""
    out, x = [], 0.0
    for i, ch in enumerate(word):
        out.append((x, SHARP[ch]))
        x += 10 + (5 if i == gap_after else 2)
    return out, x - 2


def _fill_rows(contours, ox, sy, sx, x0, y0, H, W, mask):
    """Even-odd scanline fill of one glyph into mask (subpixels; design unit = sy tall, sx wide)."""
    edges = []
    for c in contours:
        for i in range(len(c)):
            (ax, ay), (bx, by) = c[i], c[(i + 1) % len(c)]
            if ay != by:
                edges.append((ax + ox, ay, bx + ox, by))
    for y in range(H):
        dy = (y + 0.5) / sy
        xs = sorted(ax + (dy - ay) * (bx - ax) / (by - ay) for ax, ay, bx, by in edges
                    if min(ay, by) <= dy < max(ay, by))
        for k in range(0, len(xs) - 1, 2):
            a, b = int(round(xs[k] * sx)), int(round(xs[k + 1] * sx))
            row = mask[y0 + y] if 0 <= y0 + y < len(mask) else None
            if row is None:
                continue
            for x in range(max(0, x0 + a), min(len(row), x0 + b)):
                row[x] = 1


def draw_sharp(cv, ramp, cx_cell, top_row, rows_tall, reflect=True, glow=True):
    """The wordmark in octants: rows_tall cells high, centered on cell column cx_cell, top at cell row
    top_row. Glow in the half-block layer underneath. Returns (left cell, right cell, bottom cell row)."""
    H = rows_tall * 4                       # subpixel rows
    sy = H / 14.0
    sx = sy / cv.a                          # subpixels have the half-block pixel's aspect
    layout, width_u = _sharp_layout()
    W = int(width_u * sx) + 2
    x0 = cx_cell * 2 - W // 2
    y0 = top_row * 4
    SW, SH = cv.w * 2, (cv.h // 2) * 4
    mask = [[0] * SW for _ in range(SH)]
    for ox, contours in layout:
        _fill_rows(contours, ox, sy, sx, x0, y0, H, SW, mask)
    if glow:
        g = [[0.0] * cv.w for _ in range(cv.h)]
        for y in range(y0, min(SH, y0 + H)):
            row = mask[y]
            for x in range(max(0, x0), min(SW, x0 + W)):
                if row[x]:
                    g[y // 2][x // 2] += 0.25
        gb = _blur(g, cv.w, cv.h, max(1, rows_tall // 5), passes=2)
        for y in range(cv.h):
            for x in range(cv.w):
                v = gb[y][x]
                # a tight, bright rim: a faint wide halo is opaque and darker than the glass around it (it
                # reads as a dark box), so only the light close to the tube is drawn
                if v > 0.22:
                    cv.add(x, y, ramp.at((x * 2 - x0) / max(1, W)), min(0.62, 0.20 + 0.75 * (v - 0.22)))
    last = top_row + rows_tall
    for r in range(top_row, min(cv.h // 2, last)):
        lit = 0.16 * (1 - (r - top_row) / max(1, rows_tall - 1))  # lit from above, gently
        dim = 0.96 if (r - top_row) % 2 else 1.0                  # the house scanlines, subtle
        for x in range(max(0, x0 // 2), min(cv.w, (x0 + W) // 2 + 1)):
            bits = 0
            for j in range(4):
                yy = r * 4 + j
                if yy < SH:
                    if x * 2 < SW and mask[yy][x * 2]:
                        bits |= 1 << (2 * j)
                    if x * 2 + 1 < SW and mask[yy][x * 2 + 1]:
                        bits |= 1 << (2 * j + 1)
            if bits:
                c = ramp.at((x * 2 - x0) / max(1, W))
                cv.hi[(x, r)] = (bits, _scale(_lerp(c, (255, 255, 255), lit), dim))
    if reflect:
        n = max(1, rows_tall // 3)
        for i in range(n):
            r = last + i
            if r >= cv.h // 2:
                break
            fade = 0.20 * (1 - i / n)
            for x in range(max(0, x0 // 2), min(cv.w, (x0 + W) // 2 + 1)):
                bits = 0
                for j in range(4):
                    src = (y0 + H - 1) - (i * 4 + j)       # mirror around the baseline
                    if y0 <= src < SH:
                        if x * 2 < SW and mask[src][x * 2]:
                            bits |= 1 << (2 * j)
                        if x * 2 + 1 < SW and mask[src][x * 2 + 1]:
                            bits |= 1 << (2 * j + 1)
                if bits:
                    cv.hi[(x, r)] = (bits, _scale(ramp.at((x * 2 - x0) / max(1, W)), fade))
    return x0 // 2, (x0 + W) // 2, last


def put_text(cv, x, row, s, ramp=None, color=(200, 200, 210)):
    for i, ch in enumerate(s):
        if 0 <= x + i < cv.w and 0 <= row < cv.h // 2:
            cv.text[(x + i, row)] = (ch, ramp.at(i / max(1, len(s) - 1)) if ramp else color)


def cell_px(aspect):
    """A cell's size in pixels (kitty reports it), else a JetBrains Mono 11.5 guess."""
    import fcntl
    import struct
    import termios
    for fd in (1, 0, 2):
        try:
            r, c, xp, yp = struct.unpack("HHHH", fcntl.ioctl(fd, termios.TIOCGWINSZ, b"\0" * 8))
            if r and c and xp and yp:
                return xp / c, yp / r
        except OSError:
            continue
    ch = 24.0
    return ch * aspect / 2, ch


def neon_png(colors, W, H, tall_px, cell=None):
    """The HyprBro wordmark as a PNG (Pillow): the chamfered letters anti-aliased, the text gradient across, lit
    from above, a soft glow and a floor reflection in real alpha (so they blend with the glass), the house
    scanlines at 6 %. Cached by size and colors. None without Pillow."""
    import hashlib
    try:
        from PIL import Image, ImageDraw, ImageFilter
    except ImportError:
        # lingo runs python with -S (fast start, no site-packages); Pillow lives there — only this import needs it
        import sysconfig
        for k in ("platlib", "purelib"):
            p = sysconfig.get_paths().get(k)
            if p and p not in sys.path:
                sys.path.append(p)
        try:
            from PIL import Image, ImageDraw, ImageFilter
        except ImportError:
            return None
    key = hashlib.sha1(repr((VERSION, "neon5", colors, W, H, tall_px, cell)).encode()).hexdigest()[:16]
    out = cache_dir() / f"neon-{key}.png"
    meta = out.with_suffix(".cells")
    if out.exists() and meta.exists():
        return out, tuple(int(v) for v in meta.read_text().split())
    SS = 3
    layout, width_u = _sharp_layout()
    u = tall_px / 14.0
    word_w = width_u * u
    x0 = (W - word_w) / 2
    y0 = max(2.0, (H - tall_px * 1.42) / 2)
    mask = Image.new("L", (W * SS, H * SS), 0)
    d = ImageDraw.Draw(mask)
    for ox, contours in layout:
        for i, c in enumerate(contours):
            pts = [((x0 + (ox + px) * u) * SS, (y0 + py * u) * SS) for px, py in c]
            d.polygon(pts, fill=255 if i == 0 else 0)
    mask = mask.resize((W, H), Image.LANCZOS)
    ramp = Ramp(colors)
    row = Image.new("RGB", (W, 1))
    row.putdata([_q(ramp.at((x - x0) / max(1.0, word_w))) for x in range(W)])   # clamped outside the word
    fill = row.resize((W, H))
    sheen = Image.new("L", (1, H))
    sheen.putdata([int(255 * max(0.0, 0.28 * (1 - (y - y0) / max(1, tall_px)))) if y0 <= y <= y0 + tall_px else 0
                   for y in range(H)])
    fill = Image.composite(Image.new("RGB", (W, H), (255, 255, 255)), fill, sheen.resize((W, H)))
    lines = Image.new("L", (1, H))
    lines.putdata([240 if (y // 2) % 2 else 255 for y in range(H)])   # the house scanlines, subtle
    from PIL import ImageChops
    alpha = ImageChops.multiply(mask, lines.resize((W, H)))
    letters = fill.convert("RGBA")
    letters.putalpha(alpha)
    # the neon tube: a bright rim inside each letter's edge. Only opaque pixels: on a translucent kitty window an
    # image's half-transparent pixels (an outer glow, a fading reflection) come out darker than the glass.
    edge = max(2, int(tall_px * 0.028))
    inner = mask.filter(ImageFilter.MinFilter(edge * 2 + 1))
    rim = ImageChops.subtract(mask, inner)
    bright = Image.blend(fill, Image.new("RGB", (W, H), (255, 255, 255)), 0.45)
    tube = Image.composite(bright, fill, rim)
    letters = tube.convert("RGBA")
    letters.putalpha(ImageChops.multiply(mask, lines.resize((W, H))).point(lambda v: 255 if v > 200 else (0 if v < 60 else v)))
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    img.alpha_composite(letters)
    # crop to the cells that hold something: kitty composites an image's rectangle darker than the glass around
    # it on a translucent window, so the rectangle should be no bigger than the light in it
    cells = (0, 0, max(1, round(W / (cell[0] if cell else 1))), max(1, round(H / (cell[1] if cell else 1))))
    bb = img.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
    if bb and cell:
        cw, chh = cell
        c0, r0 = int(bb[0] // cw), int(bb[1] // chh)
        c1, r1 = int(-(-bb[2] // cw)), int(-(-bb[3] // chh))
        img = img.crop((round(c0 * cw), round(r0 * chh), round(c1 * cw), round(r1 * chh)))
        cells = (c0, r0, c1 - c0, r1 - r0)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    img.save(tmp, "PNG")
    os.replace(tmp, out)
    meta.write_text(" ".join(str(v) for v in cells))
    return out, cells


def piece_neon(cv, pal, rng):
    """HYPR BRO, sharp. In kitty, a pixel-exact image (Pillow) through kitty's graphics; elsewhere octant
    lettering. The text gradient, a glow, a floor reflection; "on BrOS" under it."""
    ramp = Ramp(pal["art"])
    rows = cv.h // 2
    if os.environ.get("TERM", "xterm-kitty") == "xterm-kitty" and os.environ.get("LINGO_NO_IMAGES") != "1":
        cw, chh = cell_px(cv.a)
        cols_img = max(20, int(cv.w * 0.92))
        tall_px = min(int(rows * chh * 0.42), int(cols_img * cw * 0.95 * 14 / 85))
        rows_img = max(3, min(rows - 2, int(tall_px * 1.55 / chh) + 2))
        W, H = int(cols_img * cw), int(rows_img * chh)
        if tall_px >= 24:
            try:
                res = neon_png(list(pal["art"]), W, H, tall_px, (cw, chh))
            except Exception:  # noqa: BLE001 — a picture must never cost the welcome
                res = None
            if res:
                png, (c0, r0, cc, rr) = res
                top = max(0, (rows - rows_img - 1) // 2)
                cv.img = ((cv.w - cols_img) // 2 + c0, top + r0, kitty_image(png, cc, rr))
                cap = "on " + OS_NAME
                row = min(rows - 1, top + r0 + rr)
                put_text(cv, (cv.w - cols_img) // 2 + c0 + cc - len(cap) - 1, row, cap,
                         Ramp([_hex3(_scale(ramp.at(0.0), 0.95)), _hex3(_scale(ramp.at(0.25), 0.95))]))
                return
    tall = max(2, min(int(rows * 0.40), int((cv.w - 6) * 2 * cv.a * 14 / 85 / 4)))
    top = max(0, (rows - tall - tall // 2 - 2) // 2)
    left, right, bottom = draw_sharp(cv, ramp, cv.w // 2, top, tall)
    y = min(cv.h - 2, (bottom + tall // 2) * 2 + 1)
    for x in range(cv.w):
        d = abs(x - cv.w / 2) / (cv.w / 2)
        cv.add(x, y, ramp.at(x / max(1, cv.w - 1)), max(0.0, 1 - d) ** 1.5 * 0.8)
    cap = "on " + OS_NAME
    row = y // 2 + 1
    if row < rows and right - left > len(cap) + 2:
        put_text(cv, right - len(cap), row, cap, Ramp([_hex3(_scale(ramp.at(0.0), 0.95)), _hex3(_scale(ramp.at(0.25), 0.95))]))


def _hex3(c):
    return "#%02x%02x%02x" % _q(c)


OS_NAME = "BrOS"


# ------------------------------------------------------------------------------------------- the BrOS mark
def _kit_dirs():
    """The logo kit: the deck-colored render (`bro dropin brand`) if there is one, else the house set."""
    return [env.cache_home() / "hyprbro" / "dropin" / "brand", env.ROOT / "dropin" / "brand" / "house"]


def kit_file(kind: str, size_hint: int = 128):
    """A kit PNG by kind (wordmark | badge | ring), whatever the kit names its files (it says the OS name)."""
    import glob
    for d in _kit_dirs():
        if kind == "wordmark":
            cands = glob.glob(str(d / "*-wordmark-cap*.png"))
            key = lambda f: int(re.search(r"cap(\d+)", f).group(1))  # noqa: E731
        else:
            cands = [f for f in glob.glob(str(d / f"*-{kind}-*.png")) if re.search(rf"-{kind}-(\d+)\.png$", f)]
            key = lambda f: int(re.search(r"-(\d+)\.png$", f).group(1))  # noqa: E731
        if cands:
            big = [f for f in cands if key(f) >= size_hint]
            return min(big, key=key) if big else max(cands, key=key)
    return None


def kit_ansi():
    import glob
    for d in _kit_dirs():
        f = glob.glob(str(d / "*-badge.ansi"))
        if f:
            return f[0]
    return None


def _png_size(path):
    import struct
    with open(path, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", head[16:24])


# lingo's one image on the screen: every placement carries this image id and placement id, so sending it again
# moves/replaces the one picture instead of adding a second, and a redraw can delete exactly it
IMG_ID = 0x62726F73  # "bros"
GFX_DELETE = f"\033_Ga=d,d=I,i={IMG_ID},q=2\033\\"
GFX_RE = re.compile(r"\033_G[^\033]*\033\\")


def kitty_image(path, cols, rows) -> str:
    """A kitty graphics placement of a PNG file (kitty reads the file itself), scaled into cols×rows cells, the
    cursor left where it was; q=2: no reply on the tty. Always lingo's image id + placement 1 (see IMG_ID)."""
    import base64
    p = base64.standard_b64encode(str(path).encode()).decode()
    return f"\033_Ga=T,t=f,f=100,i={IMG_ID},p=1,c={cols},r={rows},C=1,q=2;{p}\033\\"


def piece_bros(cv, pal, rng):
    """The BrOS mark (the logo kit's wordmark: the rainbow ring is the O), pixel-exact through kitty's graphics,
    "HyprBro" under it. Without kitty graphics, the kit, or room for a picture: the same mark as word art in
    text (draw_bros_word)."""
    ramp = Ramp(pal["art"])
    rows = cv.h // 2
    f = kit_file("wordmark", 128)
    if f and _kitty_graphics():
        wh = _png_size(f)
        if wh:
            iw, ih = wh
            cell_ratio = cv.a / 2  # cell width / cell height
            cols = max(10, min(int(cv.w * 0.72), int((rows - 4) * iw / ih / cell_ratio)))
            r = max(2, round(cols * cell_ratio * ih / iw))
            if cols >= 24 and r >= 4 and r + 2 <= rows:
                x = (cv.w - cols) // 2
                top = max(0, (rows - r - 2) // 2)
                cv.img = (x, top, kitty_image(f, cols, r))
                cap = "HyprBro"
                put_text(cv, (cv.w - len(cap)) // 2, min(rows - 1, top + r + 1), cap, ramp)
                return
    tall = max(2, min(int(rows * 0.46), int(min(cv.w - 6, cv.w * 0.78) * 2 * cv.a * 14 / BROS_W / 4)))
    top = max(0, (rows - tall - 2) // 2)
    left, right, bottom = draw_bros_word(cv, pal, cv.w // 2, top, tall)
    cap = "HyprBro"
    if bottom + 1 < rows:
        put_text(cv, (cv.w - len(cap)) // 2, bottom + 1, cap, ramp)


def _kitty_graphics() -> bool:
    return os.environ.get("TERM", "xterm-kitty") == "xterm-kitty" and os.environ.get("LINGO_NO_IMAGES") != "1"


# the BrOS mark as word art: B and r in near-white, the O a ring in the rainbow, S — on the sharp wordmark's
# 14-unit cap height, house chamfers (the kit's own letterforms are a font; these are drawn for octants)
BROS_GLYPHS = {
    "B": SHARP["B"],
    "r": [[(0, 4), (3, 4), (3, 5.6), (4.6, 4), (8, 4), (8, 7), (5, 7), (3, 9), (3, 14), (0, 14)]],
    "S": [[(3, 0), (10, 0), (10, 3), (4, 3), (3, 4), (3, 5.5), (7.5, 5.5), (10, 8), (10, 11), (7, 14), (0, 14),
           (0, 11), (6, 11), (7, 10), (7, 9.5), (6, 8.5), (2.5, 8.5), (0, 6), (0, 3)]],
}
BROS_LAYOUT = (("B", 0.0, 10), ("r", 12.5, 8), ("O", 22.5, 14), ("S", 39.0, 10))
BROS_W = 49.0
LETTER = (236, 239, 246)


def draw_bros_word(cv, pal, cx_cell, top_row, rows_tall):
    """BrOS in octants, rows_tall cells high, centered on cell column cx_cell: the letters near-white, lit from
    above, the O a rainbow ring (the kit's look). Returns (left, right, bottom row)."""
    H = rows_tall * 4
    sy = H / 14.0
    sx = sy / cv.a
    W = int(BROS_W * sx) + 2
    x0 = cx_cell * 2 - W // 2
    y0 = top_row * 4
    SW, SH = cv.w * 2, (cv.h // 2) * 4
    mask = [[0] * SW for _ in range(SH)]   # 1 = letter, 2 = ring
    ring = Ramp(pal.get("rainbow") or pal["art"], cyclic=True)
    for ch, ox, w in BROS_LAYOUT:
        if ch != "O":
            _fill_rows(BROS_GLYPHS[ch], ox, sy, sx, x0, y0, H, SW, mask)
            continue
        cxs, cys = x0 + (ox + w / 2) * sx, y0 + 7 * sy
        ro, ri = 7.0, 4.4
        for y in range(max(0, y0), min(SH, y0 + H)):
            dy = (y + 0.5 - cys) / sy
            for x in range(max(0, int(cxs - ro * sx) - 1), min(SW, int(cxs + ro * sx) + 2)):
                dx = (x + 0.5 - cxs) / sx
                if ri * ri <= dx * dx + dy * dy <= ro * ro:
                    mask[y][x] = 2
    oc = (x0 + (BROS_LAYOUT[2][1] + 7) * sx, y0 + 7 * sy)

    def ring_color(x, y):  # red at the top, clockwise through the rainbow, like the kit's ring
        a = math.atan2((x - oc[0]) / sx, -(y - oc[1]) / sy)
        return ring.at((a / (2 * math.pi)) % 1.0)
    # no glow layer: in a terminal a glow is opaque cells darker than the glass around them (dark patches)
    for r in range(top_row, min(cv.h // 2, top_row + rows_tall)):
        lit = 0.10 * (1 - (r - top_row) / max(1, rows_tall - 1))
        dim = 0.96 if (r - top_row) % 2 else 1.0
        for x in range(max(0, x0 // 2), min(cv.w, (x0 + W) // 2 + 1)):
            bits, nring, nlet = 0, 0, 0
            for j in range(4):
                yy = r * 4 + j
                if yy >= SH:
                    continue
                for k in (0, 1):
                    xx = x * 2 + k
                    if xx < SW and mask[yy][xx]:
                        bits |= 1 << (2 * j + k)
                        if mask[yy][xx] == 2:
                            nring += 1
                        else:
                            nlet += 1
            if bits:
                c = ring_color(x * 2 + 1, r * 4 + 2) if nring > nlet else _lerp(LETTER, (255, 255, 255), lit)
                cv.hi[(x, r)] = (bits, _scale(c, dim))
    return x0 // 2, (x0 + W) // 2, top_row + rows_tall


DRAW = {"bros": piece_bros, "neon": piece_neon, "motif": piece_motif, "sunset": piece_sunset, "cube": piece_cube}


# ------------------------------------------------------------------------------------------- composition
def palette() -> dict:
    pal = term.load_palette()
    pal["art"] = pal.get("text") or pal["rainbow"]
    try:
        import json
        d = json.loads(env.deck_file().read_text())
        pal["motif"] = d.get("motif") or "ring"
    except (OSError, ValueError):
        pal["motif"] = "ring"
    if pal.get("neutral"):
        pal["rainbow"] = [pal["muted"], pal["fg"]]
    return pal


def _tips_file():
    return cache_dir() / "sentences.txt"


def _tip_sentence(rng, cheap=False) -> str:
    """A sentence from the phrasebook to try. `cheap`: only from the list a background render left behind."""
    try:
        lines = [x for x in _tips_file().read_text().splitlines() if x and x != "bro go to windows"]
        if lines:
            return rng.choice(lines)
    except OSError:
        pass
    if cheap:
        return "bro what can i say"
    try:
        from . import catalog, grammar
        phs = [ph for ph in grammar.phrases(catalog.load()) if ph.theme not in ("help", "system") and ph.run != "peace windows"
               and "{" not in ph.patterns[0].text]
        # "set the glitch's glitch the cursor too to on" works, but the written sentences teach better
        out = sorted({"bro " + s for s in (grammar.surface(ph.patterns[0]) for ph in phs)
                      if not (s.startswith("set the ") and "'s " in s)})
        if env.env_sane()[0]:
            env.atomic_write(_tips_file(), "\n".join(out) + "\n")
        return rng.choice(out)
    except Exception:  # noqa: BLE001
        return "bro what can i say"


def status_line(p, cols, rng, lvl, cheap=False) -> str:
    """One sentence to try (the prompt already shows deck ▶ level)."""
    t = _tip_sentence(rng, cheap)
    if len(t) + 7 > cols:
        t = t[: max(0, cols - 8)] + "…"
    return " " + p.dim("try: ") + p.fg(p.fgc, t)


def tiny(p, cols, avail, rng, lvl, cheap=False, piece=None) -> list[str]:
    if piece == "bros":
        word = "B r O S" if cols >= 22 else "BrOS"
    else:
        word = "H Y P R B R O" if cols >= 22 else "HYPRBRO"
    lines = [" " + p.gradient(word, bold=True)]
    if avail >= 2:
        lines.append(status_line(p, cols, rng, lvl, cheap) if cols >= 24 else "")
    return lines[:avail]


def cell_aspect(default=0.85) -> float:
    """Half-block pixel width/height from the tty's pixel size (kitty reports it), else a typical 0.85."""
    import fcntl
    import struct
    import termios
    for fd in (1, 0, 2):
        try:
            r, c, xp, yp = struct.unpack("HHHH", fcntl.ioctl(fd, termios.TIOCGWINSZ, b"\0" * 8))
            if r and c and xp and yp:
                return max(0.4, min(1.6, (xp / c) / (yp / r / 2)))
        except OSError:
            continue
    return default


def compose(piece: str, cols: int, rows: int, reserve: int = 1, seed=None, aspect=None,
            cheap=False) -> tuple[str, str]:
    """(text, piece used): the welcome for a cols×rows window whose prompt takes `reserve` lines.
    The text starts at the top-left and leaves the cursor at the start of the first prompt line."""
    from .brot import level
    if seed is None and os.environ.get("LINGO_WELCOME_SEED", "").isdigit():
        seed = int(os.environ["LINGO_WELCOME_SEED"])  # tests: the same art twice
    rng = random.Random(seed if seed is not None else time.time_ns())
    avail = max(0, rows - max(1, reserve))
    os.environ["LINGO_WIDTH"] = str(cols)
    if os.environ.get("NO_COLOR") is None:
        os.environ["FORCE_COLOR"] = "3"  # drawn for the HyprBro terminal (kitty, truecolor) even from a pipe
    p = term.Paint()
    lvl = level()
    if not p.color or not p.unicode or lvl == "bailed" or avail < 1:
        return "", "off"
    if cols < 40 or avail < 6:
        lines = tiny(p, cols, avail, rng, lvl, cheap, piece)
        used = "tiny"
    else:
        art_rows = avail - 1
        if piece in ("motif", "cube", "sunset") and art_rows < 8:
            piece = "neon"
        cv = Canvas(cols, art_rows * 2, aspect or cell_aspect())
        DRAW[piece](cv, palette(), rng)
        lines = cv.cells() + [status_line(p, cols, rng, lvl, cheap)]
        used = piece
    pad = avail - len(lines)
    head = HEAD + "\n" * pad
    if _kitty_graphics():
        head = GFX_DELETE + head  # a redraw takes lingo's picture away first (kitty keeps images across a clear)
    return head + "\n".join(lines) + "\n", used


HEAD = "\033[H\033[2J"
HEAD_RE = re.compile(r"^(?:\033_G[^\033]*\033\\)?\033\[H\033\[2J")


def degenerate(cols, rows) -> bool:
    """A size no terminal is opened at, only passed through while a window opens (tiling, the open animation,
    a scale change): drawn for if it is all there is, never kept in the cache."""
    return cols < 20 or rows < 5


def trace(event: str, **kw) -> None:
    """LINGO_WELCOME_TRACE=FILE: one line per welcome write (tests, bug reports). Never fails."""
    f = os.environ.get("LINGO_WELCOME_TRACE")
    if not f:
        return
    try:
        with open(f, "a") as fh:
            fh.write("%.6f pid=%d ev=%s %s\n" % (time.time(), os.getpid(), event,
                                                 " ".join(f"{k}={v}" for k, v in kw.items())))
    except OSError:
        pass


def gfx_info(text: str) -> dict:
    """How many kitty graphics commands a text sends, and the image ids they carry (for the trace)."""
    cmds = GFX_RE.findall(text)
    ids = sorted({m.group(1) for c in cmds if (m := re.search(r"[,_G]i=(\d+)", c))})
    puts = [c for c in cmds if "a=T" in c or "a=p" in c]
    return {"gfx": len(puts), "ids": ",".join(ids) if puts else "none"}


# ------------------------------------------------------------------------------------------- choice + cache
def pref_file():
    return env.lingo_config() / "welcome"


DEFAULT = "neon"          # the HyprBro wordmark
DECK_DEFAULT = "deck-default"   # `bro term art deck-default`: drop your pick, the deck's (or the default) applies


def pref() -> str:
    try:
        from . import prefs
        v = prefs.value("welcome")
    except Exception:  # noqa: BLE001
        v = DEFAULT
    return v if v in CHOICES else DEFAULT


def motion() -> bool:
    try:
        from . import prefs
        return bool(prefs.value("motion")) and os.environ.get("LINGO_NO_ANIM") != "1"
    except Exception:  # noqa: BLE001
        return os.environ.get("LINGO_NO_ANIM") != "1"


def pick(last: str | None = None) -> str:
    """random features the HyprBro wordmark: it comes up twice as often as each other piece."""
    v = pref()
    if v in PIECES:
        return v
    if v == "daily":
        return PIECES[int(time.strftime("%j")) % len(PIECES)]
    opts = [x for x in PIECES if x != last] or list(PIECES)
    weights = [2 if x == DEFAULT else 1 for x in opts]
    return random.choices(opts, weights)[0]


def cache_dir():
    return env.lingo_cache() / "welcome"


def cache_file(cols, rows, reserve):
    return cache_dir() / f"next-{cols}x{rows}-{reserve}.ans"


def clear_cache() -> None:
    try:
        for f in list(cache_dir().glob("*.ans")) + list(cache_dir().glob("neon-*.*")):
            f.unlink()
    except OSError:
        pass


def refresh() -> None:
    """Deck or level changed: the pre-drawn pieces show the old ones. Redraw every size there was, detached
    and niced, so the next terminal still opens without python before its prompt."""
    import subprocess
    keys = []
    try:
        for f in cache_dir().glob("next-*.ans"):
            m = re.fullmatch(r"next-(\d+)x(\d+)-(\d+)\.ans", f.name)
            if m:
                keys.append(m.groups())
    except OSError:
        pass
    clear_cache()
    if not keys or not env.env_sane()[0]:
        return
    args = [sys.executable, "-I", "-S", "-c",
            "import sys; sys.path.insert(0, %r); from lingo import welcome; welcome._refresh(%r)"
            % (str(env.LINGO / "lib"), keys[:12])]
    try:
        subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, preexec_fn=lambda: os.nice(10))
    except OSError:
        pass


def _refresh(keys) -> None:
    for c, r, n in keys:
        try:
            prerender(int(c), int(r), int(n))
        except Exception:  # noqa: BLE001
            pass


def prerender(cols, rows, reserve, last=None) -> str:
    """Draw the piece the next terminal of this size opens on, into the cache (never for a degenerate size)."""
    piece = pick(last)
    text, used = compose(piece, cols, rows, reserve)
    keep(cols, rows, reserve, text, used)
    return used


CACHE_KEEP = 16


def keep(cols, rows, reserve, text, used) -> bool:
    """Into the cache, unless the size is degenerate; only the CACHE_KEEP most recent sizes stay."""
    if degenerate(cols, rows) or not env.env_sane()[0]:
        return False
    env.atomic_write(cache_file(cols, rows, reserve), text)
    env.atomic_write(cache_dir() / f"next-{cols}x{rows}-{reserve}.piece", used)
    trace("cache", cols=cols, rows=rows, reserve=reserve, piece=used)
    try:
        olds = sorted(cache_dir().glob("next-*.ans"), key=lambda f: f.stat().st_mtime, reverse=True)[CACHE_KEEP:]
        for f in olds:
            f.unlink(missing_ok=True)
            f.with_suffix(".piece").unlink(missing_ok=True)
        for f in cache_dir().glob("next-*.piece"):
            m = re.fullmatch(r"next-(\d+)x(\d+)-\d+\.piece", f.name)
            if (m and degenerate(int(m[1]), int(m[2]))) or not f.with_suffix(".ans").exists():
                f.unlink(missing_ok=True)
    except OSError:
        pass
    return True


# ------------------------------------------------------------------------------------------- the sweep
def _brighten(line: str, k: float) -> str:
    def up(m):
        r, g, b = (int(m.group(i)) for i in (2, 3, 4))
        return "%s;2;%d;%d;%d" % (m.group(1), r + (255 - r) * k, g + (255 - g) * k, b + (255 - b) * k)
    return re.sub(r"(38|48);2;(\d+);(\d+);(\d+)", up, line)


def _tty_size():
    import fcntl
    import struct
    import termios
    try:
        r, c = struct.unpack("HHHH", fcntl.ioctl(1, termios.TIOCGWINSZ, b"\0" * 8))[:2]
        return c, r
    except OSError:
        return None


def drawn(text):
    """(blank rows above, the art's lines) of a welcome, without the tip and without pictures."""
    m = HEAD_RE.match(text)
    if not m:
        return 0, []
    body = text[m.end():]
    return (len(body) - len(body.lstrip("\n")),
            [GFX_RE.sub("", x) for x in body.lstrip("\n").rstrip("\n").split("\n")[:-1]])


def lit_row(pad: int, lines, y: int, bright: bool) -> str:
    """Row `y` of the art put where it is, in the light or out of it; the cursor stays."""
    return "\0337\033[%d;1H%s\033[0m\0338" % (pad + y + 1, _brighten(lines[y], 0.55) if bright else lines[y])


def inked(line: str) -> bool:
    return bool(re.sub(r"\033\[[0-9;]*m", "", line).strip())  # blank rows (glass, a picture) stay as they are


def sweep(path, ms: int = 360, size=None, mtime=None) -> int:
    """full-send, after the prompt: one band of light runs down the art already on screen (each row is drawn
    brighter, then put back). Absolute rows, so it only runs while the screen provably shows this drawing: the
    window is still the size it was drawn for (checked before every row), the file is the one the shell drew
    (`mtime`), and the shell kills this before a command can scroll or when the window changes size. Graphics
    are never re-sent (a row's picture stays where it is; only text gets the light). On SIGTERM the current row
    is put back first."""
    import signal
    try:
        st = os.stat(path)
        text = open(path).read()
    except OSError:
        return 1
    if mtime is not None and int(st.st_mtime) != int(mtime):
        trace("sweep", skipped="redrawn-since")
        return 1
    if not HEAD_RE.match(text):
        return 1
    pad, lines = drawn(text)
    if not lines:
        return 0
    out = sys.stdout
    cur = [None]

    def same():
        return size is None or _tty_size() == tuple(size)

    def put(y, bright):
        out.write(lit_row(pad, lines, y, bright))
        out.flush()

    stopped = [False]

    def stop(*_a):
        stopped[0] = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)
    if not same():
        trace("sweep", skipped="resized")
        return 1
    trace("sweep", rows=len(lines), pad=pad, gfx=gfx_info("".join(lines))["gfx"])
    dt = ms / 1000 / len(lines)
    for y in range(len(lines)):
        if stopped[0] or not same():
            break
        lit = inked(lines[y])
        if lit:
            put(y, True)
        if cur[0] is not None:
            put(cur[0], False)
        cur[0] = y if lit else None
        time.sleep(dt)
    if cur[0] is not None and same():
        put(cur[0], False)
    return 0


def after(cols, rows, reserve, sweep_ok=True, mtime=None, shell=None) -> int:
    """The shell's background job after its welcome: full-send's light band (only over the drawing the shell
    made, at the size it made it), the next piece for this size; meanwhile, if the window turns out to have
    changed size and the shell missed it (fish runs no handler for a signal that arrives during one), signal
    the shell so it redraws. Killed by the shell when a command starts."""
    import signal
    from .brot import level
    t0 = time.monotonic()

    def resized() -> bool:
        now = _tty_size()
        if now is None or now == (cols, rows):
            return False
        trace("after", resized=f"{cols}x{rows}->{now[0]}x{now[1]}", signaled=shell or 0)
        if shell:
            try:
                os.kill(shell, signal.SIGWINCH)
            except OSError:
                pass
        return True
    f = cache_file(cols, rows, reserve)
    time.sleep(0.05)  # let the prompt land first
    if resized():
        return 0
    if sweep_ok and level() == "full-send" and motion() and sys.stdout.isatty() and f.exists():
        sweep(f, size=(cols, rows), mtime=mtime)
        if resized():
            return 0
    if env.env_sane()[0] and not degenerate(cols, rows):
        try:
            last = (cache_dir() / f"next-{cols}x{rows}-{reserve}.piece").read_text().strip()
        except OSError:
            last = None
        prerender(cols, rows, reserve, last)
    # a window still settling (the open animation) can change size a little later: watch for a moment
    while time.monotonic() - t0 < 0.8:
        if resized():
            return 0
        time.sleep(0.1)
    return 0


# ------------------------------------------------------------------------------------------- CLI
def cli(argv) -> int:
    """bro lingo welcome [--cols C --rows R --reserve N] [--piece P] [--prerender] [--last P]"""
    def opt(name, default=None):
        if name in argv:
            i = argv.index(name)
            return argv[i + 1] if i + 1 < len(argv) else default
        return default
    try:
        sz = os.get_terminal_size(sys.stdout.fileno())
        dc, dr = sz.columns, sz.lines
    except OSError:
        dc, dr = 80, 24
    cols, rows = int(opt("--cols", dc)), int(opt("--rows", dr))
    reserve = int(opt("--reserve", 1))
    if "--sweep" in argv:
        return sweep(opt("--sweep"))
    if "--show" in argv:  # the shell had nothing pre-drawn for this size: draw it now (and keep it for --after)
        if pref() == "off":
            return 0
        text, used = compose(pick(), cols, rows, reserve, cheap=True)
        try:
            kept = keep(cols, rows, reserve, text, used)
        except OSError:
            kept = False
        trace("show", why=opt("--why", "greeting"), cols=cols, rows=rows, reserve=reserve, piece=used,
              bytes=len(text), kept=int(kept), **gfx_info(text))
        sys.stdout.write(text)
        sys.stdout.flush()
        return 0
    if "--after" in argv:  # after the prompt, in the background: full-send's sweep, then the next piece
        return after(cols, rows, reserve, sweep_ok="--no-sweep" not in argv, mtime=opt("--mtime"),
                     shell=int(opt("--shell")) if (opt("--shell") or "").isdigit() else None)
    if "--prerender" in argv:
        if not env.env_sane()[0]:
            return 78
        if degenerate(cols, rows):
            return 0
        prerender(cols, rows, reserve, opt("--last"))
        return 0
    piece = opt("--piece") or pick()
    if piece == "off":
        return 0
    text, used = compose(piece if piece in PIECES else pick(), cols, rows, reserve,
                         seed=int(opt("--seed")) if opt("--seed") else None,
                         aspect=float(opt("--aspect")) if opt("--aspect") else None)
    sys.stdout.write(text)
    sys.stdout.flush()
    return 0


ABOUT = {"bros": "the BrOS mark from the logo kit (the rainbow ring is the O), pixel-sharp",
         "neon": "the HyprBro wordmark, sharp, glowing, with a floor reflection (the default)",
         "motif": "the deck's shape (ring, star, flame, grid, blossom, eclipse or moth) in its rainbow",
         "sunset": "a striped sun over a perspective grid",
         "cube": "Kickflip's cube in a starfield",
         "random": "a different piece every time (the wordmark comes up most)",
         "daily": "one piece a day",
         "off": "no welcome art, just the prompt"}


def cli_art(argv) -> int:
    """bro term art [NAME|random|daily|off|deck-default]"""
    from . import prefs
    p = term.Paint()
    if not argv:
        cur = pref()
        _v, where = prefs.get("welcome")
        whose = {"yours": "your pick", "deck": "this deck's pick", "default": "the default"}.get(where, where)
        print(p.markup(f"  The HyprBro terminal opens on: **{cur}** ({whose})"))
        for k in CHOICES:
            print("   " + (p.accent if k == cur else p.dim)(f"{k:<8}") + "  " + p.dim(ABOUT[k]))
        tail = " · `bro term art deck-default` lets each deck pick" if where == "yours" else ""
        print(p.markup("  `bro term art cube` picks one · try it here: `bro lingo welcome --piece cube`" + tail))
        return 0
    v = argv[0].lower()
    if v in (DECK_DEFAULT, "deck", "default"):
        ok, why = env.env_sane()
        if not ok:
            print(f"bro term art: refusing to write outside HOME ({why})", file=sys.stderr)
            return 78
        prefs.unset("welcome")
        clear_cache()
        cur = pref()
        _v, where = prefs.get("welcome")
        whose = "this deck's pick" if where == "deck" else "the default"
        print(p.markup(f"  The next HyprBro terminal opens on **{cur}** ({whose}) — every deck brings its own now."))
        return 0
    if v not in CHOICES:
        print(f"bro term art: {v!r}? one of: {', '.join(CHOICES)}", file=sys.stderr)
        return 64
    ok, why = env.env_sane()
    if not ok:
        print(f"bro term art: refusing to write outside HOME ({why})", file=sys.stderr)
        return 78
    prefs.put("welcome", v)
    clear_cache()
    print(p.markup(f"  The next HyprBro terminal opens on **{v}** — {ABOUT[v]}."))
    return 0
