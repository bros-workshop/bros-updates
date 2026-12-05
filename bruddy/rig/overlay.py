"""Punctuation marks and the RPG speech bubble (BIBLE.md sections 10 and 12).

Marks are timed overlay events in a clip: {"t", "len", "kind", "at", "dx", "dy"}.
They are punctuation, not decoration: small, white, brief, in the boards' style.
Positions are in head radii from the anchor ("head" = head center, "feet" =
between the feet on the ground, "hand_n" ...), +dx = in front of him.
"""
from __future__ import annotations

import math

import cairo

import pixfont

TAU = 2 * math.pi
WHITE = (1, 1, 1, 1)
INK = (0.043, 0.035, 0.07, 1)


def _pop(u):
    """0..1 life -> scale: quick pop in, hold, shrink out."""
    if u < 0.15:
        v = u / 0.15
        return 1 + (v - 1) ** 2 * ((2.2) * (v - 1) + 1.2) if v < 1 else 1
    if u > 0.82:
        return max(0.0, 1 - (u - 0.82) / 0.18)
    return 1.0


def _alpha(u):
    if u < 0.08:
        return u / 0.08
    if u > 0.8:
        return max(0.0, 1 - (u - 0.8) / 0.2)
    return 1.0


def _glow_stroke(ctx, lw, col=WHITE, a=1.0):
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.set_source_rgba(INK[0], INK[1], INK[2], 0.8 * a)
    ctx.set_line_width(lw * 2.4)
    ctx.stroke_preserve()
    ctx.set_source_rgba(col[0], col[1], col[2], a)
    ctx.set_line_width(lw)
    ctx.stroke()


def _star(ctx, x, y, s, points=4, inner=0.3):
    ctx.move_to(x, y - s)
    n = points * 2
    for j in range(1, n):
        rr = s if j % 2 == 0 else s * inner
        a = j * math.pi / points
        ctx.line_to(x + math.sin(a) * rr, y - math.cos(a) * rr)
    ctx.close_path()


def draw_mark(ctx, m, u, x, y, r, facing, t):
    """u = 0..1 through the mark's life; (x, y) its pixel position; r = head radius px."""
    kind = m["kind"]
    a = _alpha(u)
    k = _pop(u)
    lw = max(1.1, r * 0.075)
    ctx.save()
    ctx.translate(x, y)
    ctx.scale(facing, 1)
    if kind == "ticks":          # the "notice" lines, radiating up and forward
        grow = min(1.0, u / 0.12)
        for i, ang in enumerate((-30, 0, 30)):
            aa = math.radians(ang - 35)
            r0, r1 = r * 0.15, r * (0.15 + 0.42 * grow)
            ctx.move_to(math.cos(aa) * r0, math.sin(aa) * r0)
            ctx.line_to(math.cos(aa) * r1, math.sin(aa) * r1)
        _glow_stroke(ctx, lw, a=a)
    elif kind == "note":         # a little eighth note, bobbing
        bob = math.sin(t * 6) * r * 0.06
        ctx.translate(0, bob)
        ctx.scale(k, k)
        ctx.save()
        ctx.translate(0, r * 0.25)
        ctx.rotate(-0.4)
        ctx.scale(r * 0.13, r * 0.09)
        ctx.arc(0, 0, 1, 0, TAU)
        ctx.restore()
        ctx.set_source_rgba(1, 1, 1, a)
        ctx.fill()
        ctx.move_to(r * 0.11, r * 0.23)
        ctx.line_to(r * 0.11, -r * 0.3)
        ctx.curve_to(r * 0.2, -r * 0.18, r * 0.36, -r * 0.16, r * 0.3, r * 0.02)
        _glow_stroke(ctx, lw * 0.9, a=a)
    elif kind == "dots":         # "..." appearing one dot at a time
        n = min(3, int(u / 0.12) + 1)
        for i in range(n):
            ctx.arc(i * r * 0.28, 0, max(1.2, r * 0.07), 0, TAU)
            ctx.set_source_rgba(INK[0], INK[1], INK[2], 0.8 * a)
            ctx.set_line_width(lw)
            ctx.stroke_preserve()
            ctx.set_source_rgba(1, 1, 1, a)
            ctx.fill()
    elif kind in ("question", "bang"):
        ctx.scale(k, k)
        txt = "?" if kind == "question" else "!"
        px = max(1.0, r * 0.11)
        ctx.save()
        ctx.scale(facing, 1)   # never mirror the glyph
        ctx.translate(-2.5 * px, -3.5 * px)
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            pixfont.draw(ctx, txt, dx * px * 0.6, dy * px * 0.6, px, (INK[0], INK[1], INK[2], 0.8 * a))
        pixfont.draw(ctx, txt, 0, 0, px, (1, 1, 1, a))
        ctx.restore()
    elif kind == "stars":        # impact stars, a little burst
        for i in range(m.get("n", 3)):
            ang = math.radians(-70 + i * 70 + 20 * math.sin(i * 3.1))
            d = r * (0.25 + 0.5 * min(1.0, u * 2.5))
            s = r * 0.16 * (1 - 0.5 * u) * (1.0 if i % 2 == 0 else 0.7)
            _star(ctx, math.sin(ang) * d, -math.cos(ang) * d, s, 4, 0.32)
            ctx.set_source_rgba(INK[0], INK[1], INK[2], 0.7 * a)
            ctx.set_line_width(lw)
            ctx.stroke_preserve()
            ctx.set_source_rgba(1.0, 0.86, 0.35, a)
            ctx.fill()
    elif kind == "dizzy":        # stars orbiting the head (shaken)
        for i in range(3):
            ang = t * 5 + i * TAU / 3
            sx, sy = math.cos(ang) * r * 0.9, math.sin(ang) * r * 0.25
            _star(ctx, sx, sy, r * 0.13, 5, 0.45)
            ctx.set_source_rgba(1.0, 0.86, 0.35, a)
            ctx.fill()
    elif kind == "sweat":
        ctx.translate(0, r * 0.3 * u)
        s = r * 0.16 * k
        ctx.move_to(0, -s * 1.4)
        ctx.curve_to(s * 0.9, -s * 0.2, s * 0.8, s, 0, s)
        ctx.curve_to(-s * 0.8, s, -s * 0.9, -s * 0.2, 0, -s * 1.4)
        ctx.close_path()
        ctx.set_source_rgba(INK[0], INK[1], INK[2], 0.8 * a)
        ctx.set_line_width(lw)
        ctx.stroke_preserve()
        ctx.set_source_rgba(0.65, 0.88, 1.0, a)
        ctx.fill()
    elif kind == "zzz":
        px = max(1.0, r * 0.07)
        for i in range(3):
            v = (u * 2 + i * 0.33) % 1.0
            ctx.save()
            ctx.scale(facing, 1)
            pixfont.draw(ctx, "z" if i < 2 else "Z", i * r * 0.25, -v * r * 0.6, px * (1 + 0.3 * i), (1, 1, 1, a * (1 - v)))
            ctx.restore()
    elif kind == "heart":
        ctx.scale(k * r * 0.018, k * r * 0.018)
        ctx.move_to(0, 6)
        ctx.curve_to(-10, -2, -6, -10, 0, -4)
        ctx.curve_to(6, -10, 10, -2, 0, 6)
        ctx.close_path()
        ctx.set_source_rgba(1.0, 0.45, 0.7, a)
        ctx.fill()
    elif kind == "puff":         # dust puffs, drifting out and fading
        for i in range(m.get("n", 3)):
            side = -1 if i % 2 else 1
            d = r * (0.2 + 0.5 * u) * (1 + 0.3 * i)
            px, py = side * d, -r * 0.1 * i - r * 0.25 * u
            rr = r * (0.12 + 0.1 * u) * (1 - 0.15 * i)
            ctx.arc(px, py, rr, 0, TAU)
            ctx.set_source_rgba(0.9, 0.88, 0.96, 0.75 * (1 - u))
            ctx.fill()
    elif kind == "motion":       # speed lines; dir "up" (falling) or "back" (moving)
        d = m.get("dir", "up")
        for i, off in enumerate((-0.45, 0.0, 0.45)):
            ln = r * (0.5 + 0.35 * ((i + int(t * 20)) % 2))
            if d == "up":
                ctx.move_to(off * r, -r * 0.2)
                ctx.line_to(off * r, -r * 0.2 - ln)
            else:
                ctx.move_to(-r * 0.2, off * r * 0.6)
                ctx.line_to(-r * 0.2 - ln, off * r * 0.6)
        _glow_stroke(ctx, lw * 0.8, a=a * 0.85)
    elif kind == "swish":        # a curved arc behind a fast limb
        ctx.arc(0, 0, r * 0.55, math.radians(200), math.radians(300))
        _glow_stroke(ctx, lw * 0.8, a=a * 0.8)
    ctx.restore()


def draw_bubble(ctx, text, u, hx, top_y, r, accent=(0.6, 0.9, 1.0, 1), bounds=None):
    """A small RPG-style speech bubble above the head: pixel border, dark fill,
    stepped tail, text typed on. (hx, top_y) = head center x and the top of the head effect."""
    a = _alpha(u)
    if a <= 0:
        return
    px = max(1.0, round(r * 0.09))
    chars = min(len(text), int(len(text) * min(1.0, u / 0.35)) + 1)
    shown = text[:chars]
    tw = pixfont.width(text, px)
    pad = 3 * px
    w = tw + 2 * pad
    h = 7 * px + 2 * pad
    x0 = round(hx - w * 0.35)
    if bounds:
        x0 = max(bounds[0] + 2, min(bounds[1] - w - 2, x0))
    y0 = round(top_y - h - 4 * px)
    k = px
    ctx.save()
    # stepped-corner box (pixel style): body + border drawn as filled rects
    def box(x, y, ww, hh, col):
        ctx.set_source_rgba(*col)
        ctx.rectangle(x + k, y, ww - 2 * k, hh)
        ctx.rectangle(x, y + k, ww, hh - 2 * k)
        ctx.fill()
    box(x0 - k, y0 - k, w + 2 * k, h + 2 * k, (INK[0], INK[1], INK[2], a))
    box(x0, y0, w, h, (1, 1, 1, a))
    box(x0 + k, y0 + k, w - 2 * k, h - 2 * k, (0.06, 0.05, 0.1, 0.94 * a))
    # tail: three stepped rows pointing at the head
    tx = round(hx - 1.5 * k)
    for i in range(3):
        ctx.set_source_rgba(1, 1, 1, a)
        ctx.rectangle(tx + i * k * 0.0, y0 + h + i * k - k, (3 - i) * k, k)
        ctx.fill()
    pixfont.draw(ctx, shown, x0 + pad, y0 + pad, px, (1, 1, 1, a))
    ctx.restore()
