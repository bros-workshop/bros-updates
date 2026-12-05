"""Props: small procedural drawings attached to a hand or the ground.

draw(ctx, name, pos_px, angle_deg, scale, facing, pal, t, params, pose)
pos is the hand (or ground point) in pixels; angle is the forearm direction
in screen degrees, so held props can follow the wrist. Sizes are rig units
times `scale`.
"""
from __future__ import annotations

import math

import cairo

TAU = 2 * math.pi
OUT = (0.043, 0.051, 0.078, 1.0)


def hexrgb(h, a=1.0):
    h = h.lstrip("#")
    return (int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, a)


def _rrect(ctx, x, y, w, h, r):
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    ctx.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    ctx.close_path()


def _outlined(ctx, fill, lw):
    ctx.set_source_rgba(*OUT)
    ctx.set_line_width(lw)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.stroke_preserve()
    ctx.set_source_rgba(*fill)
    ctx.fill()


def phone(ctx, s, f, pal, t, params, pose):
    w, h = 5.0 * s, 8.4 * s
    ctx.rotate(math.radians(params.get("tilt", -12)) * f)
    _rrect(ctx, -w / 2, -h * 0.8, w, h, 1.2 * s)
    _outlined(ctx, hexrgb("#15171f"), max(1.0, 1.4 * s))
    acc = hexrgb(pal["accent"])
    if params.get("screen", True):
        ctx.save()
        _rrect(ctx, -w / 2 + 0.7 * s, -h * 0.8 + 0.9 * s, w - 1.4 * s, h - 1.8 * s, 0.6 * s)
        ctx.clip_preserve()
        ctx.set_source_rgba(acc[0] * 0.35, acc[1] * 0.35, acc[2] * 0.35, 1)
        ctx.fill()
        # a feed scrolling by (scroll param 0..n, in rows)
        sc = params.get("_scroll", 0.0)
        row = 1.7 * s
        y0 = -h * 0.8 + 0.9 * s - (sc % 1.0) * row
        for i in range(7):
            y = y0 + i * row
            ln = 0.45 + 0.5 * ((int(sc) + i) * 0.618 % 1.0)
            ctx.rectangle(-w / 2 + 1.2 * s, y + 0.3 * s, (w - 2.4 * s) * ln, 0.55 * s)
        ctx.set_source_rgba(acc[0], acc[1], acc[2], 0.95)
        ctx.fill()
        ctx.restore()


def book(ctx, s, f, pal, t, params, pose):
    acc = hexrgb(pal["accent2"])
    w, h = 6.0 * s, 4.2 * s
    ctx.rotate(math.radians(params.get("tilt", 0)) * f)
    # open book: two pages in a shallow V, cover peeking under
    for side in (-1, 1):
        ctx.move_to(0, 0)
        ctx.line_to(side * w, -h * 0.25)
        ctx.line_to(side * w, h * 0.75)
        ctx.line_to(0, h)
        ctx.close_path()
        _outlined(ctx, acc, max(1.0, 1.3 * s))
        ctx.move_to(0, -0.6 * s)
        ctx.line_to(side * (w - 0.6 * s), -h * 0.25 - 0.3 * s)
        ctx.line_to(side * (w - 0.6 * s), h * 0.7 - 0.4 * s)
        ctx.line_to(0, h - 0.8 * s)
        ctx.close_path()
        ctx.set_source_rgba(*hexrgb("#f4f1ea"))
        ctx.fill()
        ctx.set_source_rgba(0.4, 0.42, 0.5, 0.7)
        ctx.set_line_width(max(0.5, 0.45 * s))
        for k in range(3):
            y = 0.6 * s + k * 0.9 * s
            ctx.move_to(side * 1.0 * s, y)
            ctx.line_to(side * (w - 1.6 * s), y - 0.5 * s)
        ctx.stroke()


def popcorn(ctx, s, f, pal, t, params, pose):
    w0, w1, h = 4.4 * s, 6.0 * s, 6.5 * s
    ctx.move_to(-w0 / 2, 0)
    ctx.line_to(w0 / 2, 0)
    ctx.line_to(w1 / 2, -h)
    ctx.line_to(-w1 / 2, -h)
    ctx.close_path()
    _outlined(ctx, hexrgb("#f7f3ea"), max(1.0, 1.3 * s))
    ctx.save()
    ctx.move_to(-w0 / 2, 0)
    ctx.line_to(w0 / 2, 0)
    ctx.line_to(w1 / 2, -h)
    ctx.line_to(-w1 / 2, -h)
    ctx.close_path()
    ctx.clip()
    for k in (-1, 1):
        ctx.move_to(k * 0.6 * s, 0)
        ctx.line_to(k * 1.6 * s, 0)
        ctx.line_to(k * 2.3 * s, -h)
        ctx.line_to(k * 0.9 * s, -h)
        ctx.close_path()
    ctx.set_source_rgba(*hexrgb("#ff3b4a"))
    ctx.fill()
    ctx.restore()
    for i, (x, y) in enumerate(((-2, -7.2), (0, -7.8), (2, -7.1), (-1, -8.6), (1.1, -8.5))):
        ctx.arc(x * s, y * s, 1.2 * s, 0, TAU)
        _outlined(ctx, hexrgb("#fff2b8"), max(0.8, 0.9 * s))


def hacky_sack(ctx, s, f, pal, t, params, pose):
    r = 2.6 * s
    ctx.arc(0, 0, r, 0, TAU)
    _outlined(ctx, hexrgb(pal["accent"]), max(1.0, 1.3 * s))
    ctx.set_source_rgba(1, 1, 1, 0.6)
    ctx.set_line_width(max(0.6, 0.5 * s))
    for a in (0.3, 1.9, 3.6):
        ctx.move_to(0, 0)
        ctx.line_to(math.cos(a + t * 3) * r, math.sin(a + t * 3) * r)
    ctx.stroke()


def longboard(ctx, s, f, pal, t, params, pose):
    L = 24.0 * s
    ctx.move_to(-L / 2, -1.2 * s)
    ctx.curve_to(-L / 2 - 1.5 * s, -3.0 * s, -L / 2 + 1 * s, -2.6 * s, -L / 2 + 2 * s, -2.4 * s)
    ctx.line_to(L / 2 - 2 * s, -2.4 * s)
    ctx.curve_to(L / 2 - 1 * s, -2.6 * s, L / 2 + 1.5 * s, -3.0 * s, L / 2, -1.2 * s)
    ctx.close_path()
    _outlined(ctx, hexrgb(pal["accent"]), max(1.0, 1.3 * s))
    for x in (-L * 0.32, L * 0.32):
        ctx.arc(x, 0.4 * s, 1.5 * s, 0, TAU)
        _outlined(ctx, hexrgb(pal["accent2"]), max(1.0, 1.1 * s))


def campfire(ctx, s, f, pal, t, params, pose):
    for a in (-18, 18):
        ctx.save()
        ctx.rotate(math.radians(a))
        _rrect(ctx, -6 * s, -1.1 * s, 12 * s, 2.2 * s, 1.0 * s)
        _outlined(ctx, hexrgb("#7a4a2a"), max(1.0, 1.2 * s))
        ctx.restore()
    for k, (col, sc) in enumerate((("#ff4a1c", 1.0), ("#ff9f1c", 0.7), ("#ffe08a", 0.4))):
        h = 9 * s * sc * (1 + 0.12 * math.sin(t * 9 + k))
        w = 4.2 * s * sc
        sw = 0.8 * s * math.sin(t * 5 + k)
        ctx.move_to(-w, -1 * s)
        ctx.curve_to(-w, -h * 0.5, sw - w * 0.2, -h * 0.75, sw, -h)
        ctx.curve_to(sw + w * 0.2, -h * 0.75, w, -h * 0.5, w, -1 * s)
        ctx.close_path()
        if k == 0:
            _outlined(ctx, hexrgb(col), max(1.0, 1.1 * s))
        else:
            ctx.set_source_rgba(*hexrgb(col))
            ctx.fill()


def tent(ctx, s, f, pal, t, params, pose):
    acc = hexrgb(pal["accent"])
    w, h = 26 * s, 18 * s
    ctx.move_to(-w / 2, 0)
    ctx.line_to(0, -h)
    ctx.line_to(w / 2, 0)
    ctx.close_path()
    _outlined(ctx, hexrgb(pal["surface"]), max(1.2, 1.5 * s))
    ctx.move_to(-w / 2, 0)
    ctx.line_to(0, -h)
    ctx.line_to(w / 2, 0)
    ctx.set_source_rgba(*acc)
    ctx.set_line_width(max(1.0, 1.2 * s))
    ctx.stroke()
    ctx.move_to(-4 * s, 0)
    ctx.line_to(0, -h * 0.62)
    ctx.line_to(4 * s, 0)
    ctx.close_path()
    ctx.set_source_rgba(acc[0] * 0.3, acc[1] * 0.3, acc[2] * 0.3, 1)
    ctx.fill()


def umbrella(ctx, s, f, pal, t, params, pose):
    rb = pal.get("rainbow", ["#ffffff"])
    R = 13 * s
    shaft = 15 * s
    # pos is the hand; canopy above along -y
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.move_to(0, 2.5 * s)
    ctx.line_to(0, -shaft)
    ctx.set_source_rgba(*OUT)
    ctx.set_line_width(max(2.0, 2.4 * s))
    ctx.stroke()
    ctx.move_to(0, 2.5 * s)
    ctx.line_to(0, -shaft)
    ctx.set_source_rgba(0.85, 0.87, 0.92, 1)
    ctx.set_line_width(max(1.0, 1.0 * s))
    ctx.stroke()
    ctx.arc(-1.4 * s, 2.5 * s, 1.4 * s, 0, math.pi)
    ctx.stroke()
    n = 6
    apex = (0, -shaft - R * 0.55)
    rim = []
    for i in range(n + 1):
        th = math.pi - math.pi * i / n
        rim.append((R * math.cos(th), -shaft + R * 0.1 - R * 0.12 * math.sin(th)))
    for i in range(n):
        ctx.move_to(*apex)
        ctx.line_to(*rim[i])
        ctx.line_to(*rim[i + 1])
        ctx.close_path()
        c = hexrgb(rb[i % len(rb)])
        _outlined(ctx, c, max(1.0, 1.2 * s))


PROPS = {
    "phone": phone, "book": book, "popcorn": popcorn, "hacky_sack": hacky_sack,
    "longboard": longboard, "campfire": campfire, "tent": tent, "umbrella": umbrella,
}


def draw(ctx, name, pos, angle, scale, facing, pal, t, params, pose):
    if scale <= 0.02:
        return
    ctx.save()
    ctx.translate(*pos)
    pop = params.get("_pop", 1.0)  # 0..1 scale-in for props that "were not there a moment ago"
    if pop < 1.0:
        ctx.scale(max(pop, 0.001), max(pop, 0.001))
    PROPS[name](ctx, scale, facing, pal, t, params, pose)
    ctx.restore()
