"""Props: small procedural drawings attached to a hand or the ground.

draw(ctx, name, pos_px, angle_deg, scale, facing, pal, t, params, pose)
pos is the hand (or ground point) in pixels; angle is the forearm direction
in screen degrees, so held props can follow the wrist. Sizes are rig units
times `scale`.
"""
from __future__ import annotations

from functools import lru_cache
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


def _thumb(ctx, x, y, r):
    ctx.arc(x, y, r, 0, TAU)
    _outlined(ctx, hexrgb("#efe7ff"), r*.78)
    ctx.arc(x-r*.2, y-r*.25, r*.53, 0, TAU)
    ctx.set_source_rgb(1, 1, 1)
    ctx.fill()


def phone(ctx, s, f, pal, t, params, pose):
    s *= params.get("scale", 1)
    if "pocket" in params:
        ctx.scale(1-.73*params["pocket"], 1)
    w, h = 5.0 * s, 8.4 * s
    ctx.rotate(math.radians(params.get("tilt", -12)) * f)
    _rrect(ctx, -w / 2, -h * 0.8, w, h, 1.2 * s)
    _outlined(ctx, hexrgb("#15171f"), max(1.0, 1.4 * s))
    acc = hexrgb(pal["accent"])
    if "thumb" in params:
        # Opaque glass stays legible over the brightest rain or flame.
        ctx.scale(s*f, s)
        _rrect(ctx, -2.05, -6.16, 4.1, 7, .48)
        ctx.set_source_rgb(.82, 1, 1)
        ctx.fill()
        ctx.set_source_rgba(*hexrgb("#34549e"))
        ctx.rectangle(-1.6, -5.7, 3.2, .85)
        ctx.rectangle(-1.6, -4.2-params["_scroll"]%1, 2.3, .45)
        ctx.fill()
        _thumb(ctx, -1.35, .84, 1.36)
        _thumb(ctx, -1.72+.65*params["thumb"], -.3-2.25*params["thumb"], 1.04)
        return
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
    s = s * params.get("scale", 1.0)
    w, h = 6.0 * s, 4.2 * s
    ctx.rotate(math.radians(params.get("tilt", 0)) * f)
    flick = params.get("flick", 0.0)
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
    if 0.0 < flick < 1.0:   # one page lifting over from the right to the left
        k = math.cos(math.pi * flick)
        ctx.move_to(0, -0.6 * s)
        corner = k*(w-.6*s), -h*.25-.3*s-3.2*s*math.sin(math.pi*flick)
        if "hand" in params:
            ctx.curve_to(.42*w, -h, .35*w, -h*1.37, *corner)
        else:
            ctx.line_to(*corner)
        ctx.line_to(k * (w - 0.6 * s), h * 0.7 - 0.4 * s - 3.2 * s * math.sin(math.pi * flick))
        ctx.line_to(0, h - 0.8 * s)
        ctx.close_path()
        _outlined(ctx, hexrgb("#fbf8f0"), max(0.8, 0.9 * s))
    if "hand" in params:
        x, y = params["hand"]
        unit = s/params["scale"]
        _thumb(ctx, f*x*unit, y*unit, 4.1*unit)


def popcorn(ctx, s, f, pal, t, params, pose):
    s *= params.get("scale", 1)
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


AMBER, SHADE, STEEL, METAL = hexrgb("#f2aa45"), hexrgb("#b9651c"), hexrgb("#1c78b4"), hexrgb("#c3c8cf")


def longboard(ctx, s, f, pal, t, params, pose):
    """From the side and a little above: a flat deck slung low between its wheels, a blue plate over each axle."""
    ctx.scale(s*f*.5, s*.5)
    for x in (-41, 41):
        ctx.arc(x+2.2, -3.4, 4.1, 0, TAU)
        _outlined(ctx, SHADE, 1.6)
        ctx.rectangle(x-2, -5, 4, 5)
        _outlined(ctx, STEEL, 1.4)
        ctx.arc(x, 0, 4.3, 0, TAU)
        _outlined(ctx, AMBER, 1.8)
        ctx.arc(x, 0, 2.4, 0, TAU)
        ctx.set_source_rgb(.86, .79, .66)
        ctx.fill()
        ctx.arc(x, 0, .9, 0, TAU)
        ctx.set_source_rgb(.2, .17, .15)
        ctx.fill()
    ctx.move_to(-53, -8.4)
    ctx.line_to(-33, -10)
    ctx.line_to(33, -10)
    ctx.line_to(53, -8.4)
    ctx.line_to(52.5, -6.4)
    ctx.line_to(33, -5.8)
    ctx.line_to(-33, -5.8)
    ctx.line_to(-52.5, -6.4)
    ctx.close_path()
    _outlined(ctx, hexrgb("#e2bf92"), 2)
    ctx.move_to(-50, -8.4)
    ctx.line_to(-32, -9.6)
    ctx.line_to(32, -9.6)
    ctx.line_to(50, -8.4)
    ctx.line_to(33, -7.5)
    ctx.line_to(-33, -7.5)
    ctx.close_path()
    ctx.set_source_rgba(*hexrgb("#373530"))
    ctx.fill()
    for x in (-41, 41):
        # A block of blue metal on the grip: its side, its top, and the cut edge between them.
        ctx.rectangle(x-5.4, -11.2, 10.8, 2.6)
        _outlined(ctx, STEEL, 1.1)
        ctx.move_to(x-5.4, -11.2)
        ctx.line_to(x-4.6, -12.6)
        ctx.line_to(x+4.6, -12.6)
        ctx.line_to(x+5.4, -11.2)
        ctx.close_path()
        _outlined(ctx, hexrgb("#2b93d6"), .8)
        ctx.rectangle(x-5.2, -11.35, 10.4, .75)
        ctx.set_source_rgba(*hexrgb("#8fdcff"))
        ctx.fill()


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
    """A held umbrella. Origin = the hand; the shaft leans by `tilt` and the canopy stays level on its tip.
    params: shaft, radius (units), tilt (deg), open (0..1), dome (canopy height / radius), part ("all",
    "shaft" or "canopy": a clip may draw the shaft behind the head and the canopy in front of it)."""
    rb = pal.get("rainbow", ["#ffffff"])
    part = params.get("part", "all")
    k = max(0.0, min(1.0, params.get("open", 1.0)))
    R0 = params.get("radius", 13.0) * s
    R = R0 * max(0.12, k)
    shaft = params.get("shaft", 15.0) * s
    tilt = math.radians(params.get("tilt", 0.0)) * f
    ctx.rotate(tilt)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    if part in ("all", "shaft"):
        # pos is the hand; the shaft runs up along -y, with a little crook below the hand
        for col, lw in ((OUT, max(2.0, 2.4 * s)), ((0.85, 0.87, 0.92, 1), max(1.0, 1.0 * s))):
            ctx.move_to(0, 2.5 * s)
            ctx.line_to(0, -shaft)
            ctx.set_source_rgba(*col)
            ctx.set_line_width(lw)
            ctx.stroke()
        ctx.arc(-1.4 * s, 2.5 * s, 1.4 * s, 0, math.pi)
        ctx.stroke()
    if part not in ("all", "canopy"):
        return
    # the canopy stays level however the shaft leans (it sits on the shaft's tip)
    ctx.translate(0, -shaft)
    ctx.rotate(-tilt)
    # a dome over scalloped edges, wider than his head; folding makes it slim and tall
    H = R * params.get("dome", 0.62) + R0 * 0.45 * (1.0 - k)
    n = 6
    xs = [-R + 2 * R * i / n for i in range(n + 1)]
    d = (2 * R / n) * 0.3                     # each scallop bows up between two rib tips

    def outline():
        ctx.move_to(-R, 0)
        ctx.curve_to(-R, -H * 0.78, -R * 0.56, -H, 0, -H)
        ctx.curve_to(R * 0.56, -H, R, -H * 0.78, R, 0)
        for i in range(n, 0, -1):
            xa, xb = xs[i], xs[i - 1]
            ctx.curve_to(xa - (xa - xb) * 0.2, -d * 1.33, xb + (xa - xb) * 0.2, -d * 1.33, xb, 0)
        ctx.close_path()

    apex = (0.0, -H)
    ctx.save()
    outline()
    ctx.clip()
    for i in range(n):
        pa = (xs[i], 0.0) if i > 0 else (-3 * R, -3 * H)
        pb = (xs[i + 1], 0.0) if i + 1 < n else (3 * R, -3 * H)
        ctx.move_to(*apex)
        for px, py in (pa, pb):
            ctx.line_to(apex[0] + (px - apex[0]) * 3, apex[1] + (py - apex[1]) * 3)
        ctx.close_path()
        ctx.set_source_rgba(*hexrgb(rb[i % len(rb)]))
        ctx.fill()
    ctx.set_source_rgba(*OUT[:3], 0.55)
    ctx.set_line_width(max(0.7, 0.6 * s))
    for x in xs[1:-1]:
        ctx.move_to(*apex)
        ctx.curve_to(x * 0.55, -H * 0.92, x * 0.95, -H * 0.45, x, 0)
        ctx.stroke()
    ctx.restore()
    outline()
    ctx.set_source_rgba(*OUT)
    ctx.set_line_width(max(1.0, 1.2 * s))
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.stroke()
    # the ferrule: a short tip above the apex
    for col, lw in ((OUT, max(2.0, 2.2 * s)), ((0.85, 0.87, 0.92, 1), max(1.0, 0.9 * s))):
        ctx.move_to(0, -H + 0.5 * s)
        ctx.line_to(0, -H - 3.8 * s)
        ctx.set_source_rgba(*col)
        ctx.set_line_width(lw)
        ctx.stroke()


def plank(ctx, s, f, pal, t, params, pose):
    """A short deck-colored board he conjures to sit on. Origin = the middle of its top face."""
    L, h = params.get("length", 30.0) * s, params.get("thickness", 3.2) * s
    _rrect(ctx, -L / 2, 0, L, h, h * 0.45)
    _outlined(ctx, hexrgb(pal["accent"]), max(1.0, 1.3 * s))
    ctx.set_source_rgba(1, 1, 1, 0.28)
    ctx.rectangle(-L / 2 + h * 0.5, h * 0.22, L - h, max(0.6, 0.5 * s))
    ctx.fill()


def petal(ctx, s, f, pal, t, params, pose):
    """One cherry petal: a soft pink teardrop with a notch, turning slowly as it drifts."""
    ctx.rotate(math.radians(params.get("spin", 0.0) + 40 * math.sin(t * 2.3)))
    w, h = 5.6 * s, 3.5 * s
    ctx.move_to(-w, 0)
    ctx.curve_to(-w * 0.4, -h * 1.3, w * 0.7, -h, w, -h * 0.25)
    ctx.line_to(w * 0.62, 0)
    ctx.line_to(w, h * 0.25)
    ctx.curve_to(w * 0.7, h, -w * 0.4, h * 1.3, -w, 0)
    ctx.close_path()
    _outlined(ctx, hexrgb("#f7b9d2"), max(0.8, 0.8 * s))


def letter(ctx, s, f, pal, t, params, pose):
    """A postal envelope held by its lower corner, angled up and out. tilt turns it (degrees, clockwise when
    facing right); flip puts the envelope on the other side of its held edge, so a steep negative tilt
    stands it up on the side away from his head."""
    ctx.rotate(math.radians(params.get("tilt", 45.0)) * f)
    if params.get("flip"):
        ctx.scale(1, -1)
    s = s * params.get("scale", 1.0)
    w, h = 14.0 * s, 10.0 * s
    x0, y0 = -w * params.get("grip", 0.15), -h - 1.0 * s          # the hand pinches the lower corner
    _rrect(ctx, x0, y0, w, h, 1.2 * s)
    _outlined(ctx, hexrgb("#f6f2e8"), max(1.0, 1.3 * s))
    ctx.move_to(x0 + 0.8 * s, y0 + 0.8 * s)
    ctx.line_to(x0 + w / 2, y0 + h * 0.55)
    ctx.line_to(x0 + w - 0.8 * s, y0 + 0.8 * s)
    ctx.set_source_rgba(0.45, 0.42, 0.52, 1)
    ctx.set_line_width(max(0.8, 0.9 * s))
    ctx.stroke()
    ctx.arc(x0 + w / 2, y0 + h * 0.55, 1.3 * s, 0, TAU)          # a small wax seal in the deck's accent
    ctx.set_source_rgba(*hexrgb(pal["accent"]))
    ctx.fill()


def portal(ctx, s, f, pal, t, params, pose):
    """A small upright portal: a glowing oval ring with a dark center. Origin = its bottom on the floor."""
    k = max(0.0, min(1.0, params.get("open", 1.0)))
    if k <= 0.01:
        return
    w, h = 15.0 * s * k, 24.0 * s * (0.35 + 0.65 * k)
    col = hexrgb(params.get("color", "#ff9b2f"))
    for grow, alpha in ((1.9, 0.18), (1.35, 0.35)):
        ctx.save()
        ctx.translate(0, -h)
        ctx.scale(w + grow * s, h + grow * s)
        ctx.arc(0, 0, 1, 0, TAU)
        ctx.restore()
        ctx.set_source_rgba(col[0], col[1], col[2], alpha)
        ctx.fill()
    ctx.save()
    ctx.translate(0, -h)
    ctx.scale(w, h)
    ctx.arc(0, 0, 1, 0, TAU)
    ctx.restore()
    ctx.set_source_rgba(col[0], col[1], col[2], 1)
    ctx.fill()
    ctx.save()
    ctx.translate(0, -h)
    ctx.scale(w * 0.72, h * 0.8)
    ctx.arc(0, 0, 1, 0, TAU)
    ctx.restore()
    ctx.set_source_rgba(0.05, 0.04, 0.08, 1)
    ctx.fill()


def stool(ctx, s, f, pal, t, params, pose):
    ctx.scale(s*f, s)
    for side in (-1, 1):
        x = side*20
        _rrect(ctx, x-3.7, 1, 7.4, 24, 2)
        _outlined(ctx, hexrgb("#987052"), 3)
        ctx.rectangle(x-2, 6, 1.5, 16)
        ctx.set_source_rgba(*hexrgb("#edc894"))
        ctx.fill()
    _rrect(ctx, -29, -2, 58, 8, 3)
    _outlined(ctx, hexrgb(pal["accent2"]), 3)
    _rrect(ctx, -28, -2, 56, 3.5, 1.5)
    ctx.set_source_rgba(*hexrgb("#ffe0a5"))
    ctx.fill()


def hover_shadow(ctx, s, f, pal, t, params, pose):
    h = params["height"]
    ctx.scale(s*(24-.65*h), s*2.5)
    ctx.arc(0, 0, 1, 0, TAU)
    ctx.set_source_rgba(.02, .01, .07, min(1, h/10)*(.88-.031*h))
    ctx.fill()


def chin(ctx, s, f, pal, t, params, pose):
    ctx.scale(s*f, s)
    tip = params.get("tip", 0)
    if tip:
        _rrect(ctx, -4, -5-10*tip, 5, 6+10*tip, 2.5)
        _outlined(ctx, hexrgb("#efe7ff"), 2)
    _thumb(ctx, 0, 0, 4.9)
    _thumb(ctx, -2.5, -3, 2.8)


def handheld(ctx, s, f, pal, t, params, pose):
    ctx.scale(s*f, s)
    ctx.rotate(params["tilt"])
    _rrect(ctx, -18, -8, 36, 17, 5)
    _outlined(ctx, hexrgb("#27233f"), 3)
    for side, color in ((-1, "accent2"), (1, "accent")):
        _rrect(ctx, 13*side-4, -7, 8, 14, 3)
        _outlined(ctx, hexrgb(pal[color]), 1.3)
    # Sunken screen, a single jumping pixel and a pair of thumb controls.
    _rrect(ctx, -8, -6, 16, 12, 1.6)
    _outlined(ctx, hexrgb("#0c1633"), 1.4)
    ctx.set_source_rgba(*hexrgb("#a3f6ee"))
    ctx.rectangle(-7, 3, 14, 1)
    ctx.rectangle(-3, -1-5*params["jump"], 3, 4)
    ctx.fill()
    ctx.set_source_rgba(*OUT)
    ctx.rectangle(-16, -2, 6, 2)
    ctx.rectangle(-14, -4, 2, 6)
    ctx.fill()
    for x, y in ((11.5, 1), (14.5, -2)):
        ctx.arc(x, y, 1.65, 0, TAU)
        ctx.fill()
    ctx.set_source_rgba(1, 1, 1, .7)
    ctx.rectangle(-13, -7, 26, 1)
    ctx.fill()
    _thumb(ctx, -15-9*params["tilt"], 1+6*params["tilt"], 3.4)
    _thumb(ctx, 16-4*params["press"], 2-4*params["press"], 3.4)


@lru_cache(maxsize=1)
def _painted():
    from figure import board_art
    return board_art.outline(), board_art.picture(512)


def trucks(ctx, s, f, pal, t, params, pose):
    """His board on its rail with the painted side toward us: two trucks, four amber wheels. The top right one spins."""
    outline, art = _painted()
    ctx.scale(s*f, s)
    ctx.translate(-14, -13)
    ctx.rotate(params.get("tilt", 0)-.05)
    for i, point in enumerate(outline):
        (ctx.line_to if i else ctx.move_to)(*point)
    ctx.close_path()
    ctx.set_source_rgba(*OUT)
    ctx.set_line_width(3)
    ctx.stroke_preserve()
    ctx.save()
    ctx.clip()
    w, h = art.get_width(), art.get_height()/2
    ctx.scale(110/w, -28/h)         # from below, its right rail is up
    ctx.translate(0, -h/2)
    ctx.set_source_surface(art, -w/2, -h)
    ctx.paint()
    ctx.restore()
    for x in (-41, 41):
        _rrect(ctx, x-2.6, -4, 5.2, 8, 2)
        _outlined(ctx, STEEL, 1.2)
        ctx.rectangle(x-1.4, -11, 2.8, 22)
        _outlined(ctx, STEEL, 1.2)
        ctx.rectangle(x-.5, -6, 1, 12)
        ctx.set_source_rgba(*METAL)
        ctx.fill()
        for side in (-1, 1):
            box = x-4.3, side*13.5-3.3, 8.6, 6.6, 1.5
            _rrect(ctx, *box)
            _outlined(ctx, AMBER, 1.8)
            ctx.save()
            _rrect(ctx, *box)
            ctx.clip()
            turn = params["spin"] if x > 0 > side else .6
            for k in range(3):
                # A scuff rides over the tread and round the back.
                a = turn+k*TAU/3
                if math.cos(a) > 0:
                    ctx.rectangle(x+4.3*math.sin(a)-.8, box[1], 1.6*max(.3, math.cos(a)), 6.6)
            ctx.set_source_rgba(*SHADE[:3], .55)
            ctx.fill()
            ctx.restore()


def kernel(ctx, s, f, pal, t, params, pose):
    if params.get("held"):
        _thumb(ctx, f*3*s, 3*s, 4*s)
    ctx.arc(0, 0, 3.2*s, 0, TAU)
    _outlined(ctx, hexrgb("#ffda81"), 1.6*s)
    ctx.arc(-s, -s, 1.7*s, 0, TAU)
    ctx.set_source_rgb(1, 1, .92)
    ctx.fill()


PROPS = {
    "stool": stool, "hover_shadow": hover_shadow, "chin": chin,
    "trucks": trucks, "handheld": handheld, "kernel": kernel,
    "letter": letter,
    "portal": portal,
    "petal": petal,
    "plank": plank,
    "phone": phone, "book": book, "popcorn": popcorn, "hacky_sack": hacky_sack,
    "longboard": longboard, "campfire": campfire, "tent": tent, "umbrella": umbrella,
}


def draw(ctx, name, pos, angle, scale, facing, pal, t, params, pose):
    if scale <= 0.02:
        return
    ctx.save()
    ctx.translate(*pos)
    if "_lip" in params:
        ctx.rectangle(-96*scale, -140*scale, 192*scale, (140+params["_lip"])*scale)
        ctx.clip()
    pop = params.get("_pop", 1.0)  # 0..1 scale-in for props that "were not there a moment ago"
    if pop < 1.0:
        ctx.scale(max(pop, 0.001), max(pop, 0.001))
    PROPS[name](ctx, scale, facing, pal, t, params, pose)
    ctx.restore()
