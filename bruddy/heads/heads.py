"""Deck heads and the face language (round 2).

Every head is the same dark face ball with white eyes. The deck's effect wraps
it like hair or a hood and is about as big again as the face. Each effect reads
the pose's emotion channels in its own vocabulary (BIBLE.md section 9):

  fx_excite  fire flares, ring pulses, aurora brightens and lifts, sun rises, code races
  fx_sleep   fire smolders (1 = pilot light), ring dims, aurora droops, sun sets, code slows
  fx_think   ring orbits turn, terminal types, aurora drifts
  fx_impact  the effect squashes and flares for a moment
  fx_glitch  Zalgo's hiccup (RGB split, displaced slices)

Effects stream behind him along the smoothed head velocity.

A head draws in three parts so the expensive effect can be cached:
  back   effect behind the ball (cacheable per deck, scale and emotion bucket)
  live   ball + eyes (+ the terminal's typed text): always drawn live, they act
  front  effect in front of the ball (cacheable)
All drawing happens in a local frame: origin at the head center, +x = the way he
faces (the dispatcher mirrors), y down (screen).
"""
from __future__ import annotations

import json
import math
import os
import sys

import cairo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REPO = os.path.dirname(ROOT)
DECKS = os.path.join(REPO, "longboard", "decks")
sys.path.insert(0, os.path.join(ROOT, "rig"))
import pixfont  # noqa: E402

TAU = 2 * math.pi

with open(os.path.join(HERE, "heads.json")) as _f:
    HEADS = json.load(_f)

_pal_cache: dict = {}
OUTLINE = (0.043, 0.035, 0.07, 1.0)


def hexrgb(h, a=1.0):
    h = h.lstrip("#")
    if len(h) == 8:
        a = a * int(h[6:8], 16) / 255
    return (int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, a)


def mix(c1, c2, w):
    return tuple(a + (b - a) * w for a, b in zip(c1, c2))


def palette(deck):
    if deck not in _pal_cache:
        with open(os.path.join(DECKS, deck, "deck.json")) as f:
            d = json.load(f)
        p = dict(d["palette"])
        p["_motif"] = d.get("motif", "ring")
        p["_title"] = d.get("title", deck)
        _pal_cache[deck] = p
    return _pal_cache[deck]


def style_for(deck, opts=None):
    if opts and opts.get("style"):
        return {"style": opts["style"]}
    if deck in HEADS["decks"]:
        return HEADS["decks"][deck]
    return HEADS["by_motif"].get(palette(deck)["_motif"], {"style": "ring"})


class Clock:
    """Whole-cycle oscillators so heads loop with the clip."""

    def __init__(self, t, period):
        self.t, self.period = t, max(0.5, period)

    def w(self, hz):
        k = max(1, round(hz * self.period))
        return TAU * k / self.period

    def sin(self, hz, ph=0.0):
        return math.sin(self.w(hz) * self.t + ph)

    def frac(self, hz, ph=0.0):
        k = max(1, round(hz * self.period))
        return (self.t * k / self.period + ph) % 1.0

    def step(self, hz):
        k = max(1, round(hz * self.period))
        return int(math.floor(self.t * k / self.period))


def _hash(i):
    i = (int(i) * 2654435761) & 0xFFFFFFFF
    i ^= i >> 15
    return (i * 2246822519 & 0xFFFFFFFF) / 4294967296.0


def halo(ctx, x, y, r0, r1, col, a):
    if a <= 0.01:
        return
    g = cairo.RadialGradient(x, y, r0, x, y, r1)
    g.add_color_stop_rgba(0, col[0], col[1], col[2], a)
    g.add_color_stop_rgba(1, col[0], col[1], col[2], 0)
    ctx.set_source(g)
    ctx.arc(x, y, r1, 0, TAU)
    ctx.fill()


class G:
    """Everything a head part needs, in the local (mirrored) frame."""

    def __init__(self, r, rot, clk, vel, turn, pose, pal, squash, opts):
        self.r, self.rot, self.clk, self.turn, self.pose, self.pal, self.opts = r, rot, clk, turn, pose, pal, opts
        self.vx, self.vy = vel                     # px/s, local frame (+x forward, +y down)
        self.excite = float(pose.get("fx_excite", 0.0))
        self.sleep = float(pose.get("fx_sleep", 0.0))
        self.think = float(pose.get("fx_think", 0.0))
        self.impact = float(pose.get("fx_impact", 0.0))
        self.glitch = float(pose.get("fx_glitch", 0.0))
        self.sq = squash
        sp = math.hypot(*vel)
        self.speed = sp
        # streaming offset per unit of effect height: lean away from motion
        self.lx = max(-1.6, min(1.6, -self.vx / 160.0))
        self.ly = max(-1.2, min(1.2, -self.vy / 160.0))


# ---------------------------------------------------------------- the face language

EYE_SHAPES = ["open", "half", "suave", "focus", "wide", "happy", "closed", "sleep", "squint", "flat", "dizzy", "dozing"]


def eye_layout(r, turn, gx, gy):
    """Eye centers and size: large tall ovals close together (the boards)."""
    cx = turn * 0.40 * r + gx * 0.22 * r
    cy = 0.04 * r - gy * 0.15 * r
    sp = 0.52 * r * (1 - 0.42 * turn)
    w, h = 0.3 * r, 0.58 * r
    return cx, cy, sp, w, h


def draw_face(ctx, r, pose, turn, col, block=False, fringe=None, pixel=0.0):
    eyes = pose.get("eyes", "open")
    lid = float(pose.get("lid", 0.0))
    sl = float(pose.get("fx_sleep", 0.0))
    if eyes in ("open", "half", "wide", "focus", "suave", "happy") and sl > 0.1:   # round 6: sleepy = lids in stages
        lid = max(lid, min(0.9, (sl - 0.1) * 1.15))
        eyes = "open" if eyes == "happy" else eyes
    if sl > 0.95:
        eyes = "closed"
    gx, gy = float(pose.get("gaze_x", 0.0)), float(pose.get("gaze_y", 0.0))
    cx, cy, sp, w, h = eye_layout(r, turn, gx, gy)
    lw = max(0.12 * r, 1.3)
    passes = [(0, col)]
    if fringe:
        passes = [(-fringe[0], fringe[1]), (fringe[0], fringe[2]), (0, col)]
    for off, c in passes:
        for side in (1, -1):
            k = 1.0 if side == 1 else 1 - 0.3 * turn
            ex, ey = cx + side * sp / 2 + off, cy
            _eye(ctx, eyes, ex, ey, w * k, h * (1 if side == 1 else 1 - 0.08 * turn), lid, lw, c, block, side, pixel)
    mouth = pose.get("mouth", "none")
    if mouth != "none":
        mx, my = cx + 0.02 * r, cy + 0.44 * r
        ctx.set_source_rgba(*col)
        ctx.set_line_width(lw * 0.85)
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        if mouth in ("o", "yawn"):
            ctx.save()
            ctx.translate(mx, my + 0.04 * r)
            ctx.scale(0.10 * r if mouth == "o" else 0.13 * r, 0.13 * r if mouth == "o" else 0.2 * r)
            ctx.arc(0, 0, 1, 0, TAU)
            ctx.restore()
            ctx.fill()
        elif mouth == "smile":
            ctx.arc(mx, my - 0.12 * r, 0.15 * r, math.radians(30), math.radians(150))
            ctx.stroke()
        elif mouth == "flat":
            ctx.move_to(mx - 0.09 * r, my)
            ctx.line_to(mx + 0.09 * r, my)
            ctx.stroke()


def _eye(ctx, shape, x, y, w, h, lid, lw, col, block, side, pixel):
    ctx.set_source_rgba(*col)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND if not block else cairo.LINE_CAP_SQUARE)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND if not block else cairo.LINE_JOIN_MITER)
    ctx.set_line_width(lw)
    if shape == "happy":
        # round 6: a full eye with a cheek pushing up into it from below (not a thin arc); slightly bigger
        ww, hh = w * 1.12, h * 1.02
        ctx.save()
        cy_ = y + hh * 0.62
        cr = hh * 0.58
        ctx.rectangle(x - ww * 2, y - hh * 2, ww * 4, hh * 4)
        ctx.new_sub_path()
        ctx.arc_negative(x, cy_, cr * 1.15, 0, -2 * math.pi)
        ctx.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
        ctx.clip()
        ctx.set_fill_rule(cairo.FILL_RULE_WINDING)
        if block:
            ctx.rectangle(x - ww / 2, y - hh / 2, ww, hh)
        else:
            ctx.save()
            ctx.translate(x, y)
            ctx.scale(ww / 2, hh / 2)
            ctx.arc(0, 0, 1, 0, TAU)
            ctx.restore()
        ctx.fill()
        ctx.restore()
        return
    if shape == "dozing":
        # dozing: a soft downward lid arc about as wide as the open eye, where the open eye sits, so a
        # sleeping face still reads at desktop size (the closed slivers vanish there)
        ctx.set_line_width(lw * 1.15)
        ctx.arc(x + side * w * 0.04, y - h * 0.12, w * 0.45, math.radians(20), math.radians(160))
        ctx.stroke()
        return
    if shape in ("closed", "sleep"):
        # round 6: the lid is down: the eye covered from above, a sliver left, drooping at the outer corner
        lid = max(lid, 0.82 if shape == "closed" else 0.9)
        shape = "lidded"
    if shape in ("squint", "flat", "dizzy"):
        if False:
            pass
        elif shape == "flat":       # the magnificently flat look: a narrow slot
            ctx.rectangle(x - w * 0.5, y - h * 0.02, w * 1.0, h * 0.15)
            ctx.fill()
            return
        elif shape == "dizzy":      # a little spiral
            for k in range(12):
                a = k * 0.75
                rr = w * 0.08 + w * 0.06 * k
                px, py = x + math.cos(a) * rr, y + math.sin(a) * rr
                (ctx.move_to if k == 0 else ctx.line_to)(px, py)
        else:                        # squint > <
            d = side
            ctx.move_to(x + d * w * 0.45, y - h * 0.28)
            ctx.line_to(x - d * w * 0.4, y)
            ctx.line_to(x + d * w * 0.45, y + h * 0.28)
        ctx.stroke()
        return
    if shape == "wide":
        w, h = w * 1.25, h * 1.1
    top_lid, bot_lid, slant = lid, 0.0, 0.0
    if shape == "half":
        top_lid = max(lid, 0.5)
    elif shape == "suave":
        top_lid = max(lid, 0.46)
        slant = -0.18 * side
    elif shape == "focus":
        top_lid = max(lid, 0.3)
        bot_lid = 0.2
    if shape == "lidded":
        slant = 0.06 * side
    if top_lid > 0.95:
        ctx.move_to(x - w * 0.6, y + h * 0.3)
        ctx.line_to(x + w * 0.6, y + h * 0.3)
        ctx.stroke()
        return
    ctx.save()
    ytop = y - h / 2 + top_lid * h
    ybot = y + h / 2 - bot_lid * h
    if top_lid > 0 or bot_lid > 0:
        ctx.move_to(x - w, ytop - slant * h)
        ctx.line_to(x + w, ytop + slant * h)
        ctx.line_to(x + w, ybot)
        ctx.line_to(x - w, ybot)
        ctx.close_path()
        ctx.clip()
    if pixel > 0:   # Zalgo: a chunky pixel eye (a block with its corners knocked off)
        q = pixel
        bw, bh = max(2 * q, round(w * 0.95 / q) * q), max(3 * q, round(h * 0.9 / q) * q)
        x0, y0 = round((x - bw / 2) / q) * q, round((y - bh / 2) / q) * q
        ctx.rectangle(x0 + q, y0, bw - 2 * q, bh)
        ctx.rectangle(x0, y0 + q, bw, bh - 2 * q)
    elif block:
        ctx.rectangle(x - w / 2, y - h / 2, w, h)
    else:
        ctx.save()
        ctx.translate(x, y)
        ctx.scale(w / 2, h / 2)
        ctx.arc(0, 0, 1, 0, TAU)
        ctx.restore()
    ctx.fill()
    ctx.restore()


# ---------------------------------------------------------------- shared pieces

def flame_lick(ctx, root_ang, root_r, half_w, height, tip_dx, tip_dy, curl):
    """One lick rooted on the ball (angle in degrees from up, positive forward),
    its tip displaced by (tip_dx, tip_dy) from straight up-out. Path only."""
    a0 = math.radians(root_ang - half_w)
    a1 = math.radians(root_ang + half_w)
    am = math.radians(root_ang)
    p0 = (math.sin(a0) * root_r, -math.cos(a0) * root_r)
    p1 = (math.sin(a1) * root_r, -math.cos(a1) * root_r)
    m = (math.sin(am) * root_r, -math.cos(am) * root_r)
    nx, ny = math.sin(am), -math.cos(am)
    tip = (m[0] + nx * height * 0.55 + tip_dx, m[1] + ny * height * 0.55 - height * 0.45 + tip_dy)
    ctx.move_to(*p0)
    ctx.curve_to(p0[0] + nx * height * 0.35 - curl, p0[1] + ny * height * 0.35,
                 tip[0] - curl * 0.8, tip[1] + height * 0.32, tip[0], tip[1])
    ctx.curve_to(tip[0] + curl * 0.2, tip[1] + height * 0.42,
                 p1[0] + nx * height * 0.25, p1[1] + ny * height * 0.25, p1[0], p1[1])
    ctx.close_path()


def ball(ctx, g, rim, rim_a=0.9, spec=True, sq=1.0, shade=None):
    r = g.r
    ctx.save()
    ctx.scale(1.0 / math.sqrt(sq), sq)
    ctx.arc(0, 0, r + max(0.09 * r, 1.2), 0, TAU)
    ctx.set_source_rgba(*OUTLINE)
    ctx.fill()
    gr = cairo.RadialGradient(-0.3 * r, -0.35 * r, 0.1 * r, 0, 0, r)
    top = shade or (0.13, 0.11, 0.2)
    gr.add_color_stop_rgba(0, top[0], top[1], top[2], 1)
    gr.add_color_stop_rgba(1, 0.02, 0.016, 0.04, 1)
    ctx.arc(0, 0, r, 0, TAU)
    ctx.set_source(gr)
    ctx.fill()
    if rim_a > 0:
        ctx.arc(0, 0, r - max(0.04 * r, 0.5), 0, TAU)
        ctx.set_line_width(max(0.07 * r, 1.0))
        ctx.set_source_rgba(rim[0], rim[1], rim[2], rim_a)
        ctx.stroke()
    if spec:
        ctx.arc(0, 0, r * 0.82, math.radians(200), math.radians(245))
        ctx.set_line_width(max(0.06 * r, 0.8))
        ctx.set_source_rgba(1, 1, 1, 0.22)
        ctx.stroke()
    ctx.restore()


def trail_particles(ctx, g, col, n=5, size=0.09, square=False, life=0.9, spread=0.5):
    """Closed-form trail: particles strung out behind the head along -velocity,
    only while moving. Cheap: n tiny fills."""
    if g.speed < 25:
        return
    a = min(1.0, (g.speed - 25) / 120.0)
    ux, uy = -g.vx / g.speed, -g.vy / g.speed
    r = g.r
    for i in range(n):
        u = g.clk.frac(1.6, i / n)
        dist = r * (0.6 + 2.2 * u)
        jx = (_hash(i * 7 + g.clk.step(1.6)) - 0.5) * r * spread
        jy = (_hash(i * 13 + 5 + g.clk.step(1.6)) - 0.5) * r * spread
        x, y = ux * dist + jx - uy * jx * 0.3, uy * dist + jy - 0.4 * r
        s = r * size * (1 - 0.6 * u)
        ctx.set_source_rgba(col[0], col[1], col[2], a * (1 - u) * life)
        if square:
            ctx.rectangle(x - s, y - s, 2 * s, 2 * s)
        else:
            ctx.arc(x, y, s, 0, TAU)
        ctx.fill()


# ---------------------------------------------------------------- fire (Hellfire)

class Fire:
    """A big flame swept back and up from the crown, as big again as the face."""

    def back(self, ctx, g):
        rb = [hexrgb(c) for c in g.pal["rainbow"]]
        r = g.r
        e, s = g.excite, g.sleep
        size = (1.0 + 0.28 * e) * (1.0 - 0.62 * s) * (1.0 - 0.35 * g.impact)
        wide = 1.0 + 0.4 * g.impact
        if s >= 0.97:
            self._pilot(ctx, g)
            return
        glow = mix(rb[2], rb[4], 0.3 + 0.4 * e)
        halo(ctx, -0.25 * r, -0.55 * r, 0.5 * r, (1.8 + 0.3 * e) * r * max(0.5, size), glow, 0.32 + 0.12 * e - 0.22 * s)
        hz = 1.6 + 1.6 * e - 0.9 * s
        # licks: root angle, half width, height (r), phase. Swept back (negative = back).
        # few broad licks, one big swept mass (the boards), not a comb of spikes
        licks = [(-105, 40, 0.75, 0.0), (-62, 46, 1.35, 1.1), (-18, 46, 1.75, 2.0),
                 (22, 38, 1.15, 3.1), (52, 28, 0.6, 4.0)]
        if e > 0.3:
            licks.append((-40, 30, 1.2 + 0.9 * (e - 0.3) / 0.7, 0.6))
        sweep = 0.5 + 0.2 * (1 - e)            # how far licks bend back
        cols = [mix(rb[0], rb[1], 0.5 + 0.5 * e), rb[3], mix(rb[4], (1, 1, 1, 1), 0.25 + 0.3 * e)]
        if s > 0:
            cols = [mix(c, mix(rb[0], (0.25, 0.05, 0.05, 1), 0.5), s * 0.6) for c in cols]
        for li, (col, kscale) in enumerate(zip(cols, (1.0, 0.72, 0.45))):
            ctx.new_path()
            for ang, hw, hgt, ph in licks:
                h = r * hgt * size * kscale * (1 + (0.12 + 0.1 * e) * g.clk.sin(hz, ph) + 0.05 * g.clk.sin(hz * 2.3, ph * 1.7))
                back = -h * sweep + h * g.lx * 0.9
                lift = h * g.ly * 0.4
                flick = r * 0.12 * g.clk.sin(hz * 0.7, ph + 1.3)
                flame_lick(ctx, ang, r * (0.9 - 0.14 * li), hw * wide * (1 - 0.2 * li), h, back + flick, lift, curl=h * 0.3)
            if li == 0:
                ctx.set_source_rgba(*OUTLINE[:3], 0.85)
                ctx.set_line_width(max(0.11 * r, 1.3))
                ctx.set_line_join(cairo.LINE_JOIN_ROUND)
                ctx.stroke_preserve()
            ctx.set_source_rgba(*col)
            ctx.fill()
        # sparks when excited, embers when moving
        if e > 0.2:
            for i in range(3):
                u = g.clk.frac(1.1, i / 3)
                x = -r * 0.4 + r * 0.9 * (_hash(i + 3) - 0.5) - u * r * 0.6
                y = -r * 1.4 - u * r * 1.5
                ctx.arc(x, y, max(0.07 * r, 0.9), 0, TAU)
                c = rb[4]
                ctx.set_source_rgba(c[0], c[1], c[2], (1 - u) * e)
                ctx.fill()
        trail_particles(ctx, g, rb[3], n=5, size=0.08)
        if s > 0.4:
            self._smoke(ctx, g, (s - 0.4) / 0.6, -r * 0.3, -r * (1.2 * size + 0.5))

    def _pilot(self, ctx, g):
        r = g.r
        h = r * (0.42 + 0.04 * g.clk.sin(0.8))
        ctx.new_path()
        flame_lick(ctx, -8, r * 0.95, 16, h, -h * 0.2, 0, curl=h * 0.1)
        ctx.set_source_rgba(*OUTLINE[:3], 0.7)
        ctx.set_line_width(max(0.08 * r, 1.0))
        ctx.stroke_preserve()
        ctx.set_source_rgba(0.35, 0.6, 1.0, 0.95)
        ctx.fill()
        ctx.new_path()
        flame_lick(ctx, -8, r * 0.95, 9, h * 0.55, -h * 0.1, 0, curl=0)
        ctx.set_source_rgba(0.9, 0.95, 1.0, 0.95)
        ctx.fill()
        self._smoke(ctx, g, 0.6, -r * 0.15, -r * 1.45)

    def _smoke(self, ctx, g, a, x0, y0):
        r = g.r
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        ctx.set_line_width(max(0.1 * r, 1.2))
        ctx.move_to(x0, y0)
        for k in range(1, 6):
            y = y0 - k * r * 0.22
            x = x0 + math.sin(k * 1.1 + g.clk.w(0.4) * g.clk.t) * r * 0.15 - k * r * 0.05
            ctx.line_to(x, y)
        ctx.set_source_rgba(0.62, 0.6, 0.66, 0.45 * a)
        ctx.stroke()

    def live(self, ctx, g):
        rb = [hexrgb(c) for c in g.pal["rainbow"]]
        ball(ctx, g, mix(rb[2], rb[4], 0.4), 0.85 - 0.5 * g.sleep, sq=g.sq)
        draw_face(ctx, g.r, g.pose, g.turn, hexrgb("#fff6ee"))

    def front(self, ctx, g):
        pass


# ---------------------------------------------------------------- ring (Golden Era)

def _rainbow_linear(rb, ang, r, a=1.0):
    dx, dy = math.cos(ang) * r, math.sin(ang) * r
    gr = cairo.LinearGradient(-dx, -dy, dx, dy)
    n = len(rb)
    for i, c in enumerate(rb):
        gr.add_color_stop_rgba(i / (n - 1), c[0], c[1], c[2], a)
    return gr


class Ring:
    """A bright rainbow band around the face with orbit accents. Orbits turn
    when he thinks, the band pulses when excited, squashes on impact."""

    def _orbits(self, ctx, g, back):
        rb = [hexrgb(c) for c in g.pal["rainbow"]]
        r = g.r
        dim = 1.0 - 0.55 * g.sleep
        spin = g.clk.frac(0.08 + 0.35 * g.think)
        orbits = [(-14, 1.6, 0.34, 0.0), (20, 1.45, 0.28, 0.5)]
        for k, (tilt, rx, ry, ph) in enumerate(orbits):
            if not back and k == 1:
                continue          # only one accent crosses in front, and below the eyes
            ctx.save()
            ctx.translate(-g.lx * r * 0.35 * (k + 1), (0.42 if k == 0 else -0.2) * r + g.ly * r * 0.2)
            ctx.rotate(math.radians(tilt + 6 * g.clk.sin(0.15, ph * 6)))
            # each orbit is a partial arc (accent, not a full hoop) that travels around
            start = TAU * ((spin + ph) % 1.0)
            span = TAU * 0.36
            segs = ((start, start + span),)
            for a0, a1 in segs:
                # split into the part behind the ball (sin<0 => upper half) and in front
                for lo, hi in ((a0, a1),):
                    n = 10
                    pts = []
                    for i in range(n + 1):
                        a = lo + (hi - lo) * i / n
                        if (math.sin(a) < 0) == back:
                            pts.append((rx * r * math.cos(a), ry * r * math.sin(a), i / n))
                    if len(pts) < 2:
                        continue
                    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
                    ctx.move_to(pts[0][0], pts[0][1])
                    for p in pts[1:]:
                        ctx.line_to(p[0], p[1])
                    ctx.set_source_rgba(*OUTLINE[:3], 0.6 * dim)
                    ctx.set_line_width(max(0.17 * r, 2.0))
                    ctx.stroke_preserve()
                    ctx.set_source(_rainbow_linear(rb, start, rx * r, dim))
                    ctx.set_line_width(max(0.08 * r, 1.0))
                    ctx.stroke()
            # a spark at the leading end
            a = start + span
            if (math.sin(a) < 0) == back:
                sx, sy = rx * r * math.cos(a), ry * r * math.sin(a)
                ctx.arc(sx, sy, max(0.08 * r, 1.0), 0, TAU)
                ctx.set_source_rgba(1, 1, 1, dim)
                ctx.fill()
            ctx.restore()

    def back(self, ctx, g):
        rb = [hexrgb(c) for c in g.pal["rainbow"]]
        r = g.r
        pulse = g.excite * (0.5 + 0.5 * g.clk.sin(2.0))
        halo(ctx, 0, 0, r * 0.9, r * (1.7 + 0.5 * pulse), mix(hexrgb(g.pal["accent"]), (1, 1, 1, 1), 0.3),
             0.34 + 0.25 * pulse - 0.22 * g.sleep)
        self._orbits(ctx, g, True)

    def live(self, ctx, g):
        rb = [hexrgb(c) for c in g.pal["rainbow"]]
        r = g.r
        sq = g.sq * (1 - 0.22 * g.impact)
        ball(ctx, g, (1, 1, 1, 1), 0.0, sq=sq)
        # the band: a thick rainbow ring hugging the face; it IS the hair here
        pulse = g.excite * (0.5 + 0.5 * g.clk.sin(2.0))
        dim = 1.0 - 0.5 * g.sleep
        ang = TAU * g.clk.frac(0.12 + 0.3 * g.think)
        ctx.save()
        ctx.scale(1.0 / math.sqrt(sq), sq)
        rr = r * (1.04 + 0.04 * pulse)
        ctx.arc(0, 0, rr, 0, TAU)
        ctx.set_line_width(max(0.44 * r, 4.4))
        ctx.set_source_rgba(*OUTLINE)
        ctx.stroke_preserve()
        ctx.set_line_width(max((0.28 + 0.07 * pulse) * r, 2.8))
        ctx.set_source(_rainbow_linear(rb, ang, rr, dim))
        ctx.stroke_preserve()
        ctx.set_line_width(max(0.06 * r, 0.7))
        ctx.set_source_rgba(1, 1, 1, 0.55 * dim + 0.3 * pulse)
        ctx.stroke()
        ctx.restore()
        draw_face(ctx, r, g.pose, g.turn, (1, 1, 1, 1))

    def front(self, ctx, g):
        self._orbits(ctx, g, False)


# ---------------------------------------------------------------- terminal (Hackerman)

class Terminal:
    """A dark glass sphere wrapped in a hood of falling green code. Types his
    thoughts across his face (fx_text / fx_type) with a blinking cursor."""

    def back(self, ctx, g):
        r = g.r
        green = hexrgb(g.pal["accent"])
        rain = hexrgb(g.pal["rainbow"][0])
        phos = hexrgb(g.pal["fg"])
        dim = 1.0 - 0.6 * g.sleep
        halo(ctx, -0.15 * r, -0.3 * r, 0.7 * r, (1.85 + 0.4 * g.excite) * r, green, (0.3 + 0.15 * g.excite) * dim)
        # the hood of code: columns of glyphs in an egg behind and above the ball, streaming back
        ox = -0.28 * r + g.lx * r * 0.45
        oy = -0.42 * r + g.ly * r * 0.3
        ew, eh = 1.45 * r, 1.55 * r
        ctx.push_group()
        ctx.save()
        ctx.translate(ox, oy)
        cols = 9
        cell = r * 0.24
        gw = 2 * ew / cols
        speed = 0.5 + 0.8 * g.excite - 0.35 * g.sleep
        heads = []
        for c in range(cols):
            sp = speed * (0.7 + 0.6 * _hash(c + 3))
            u = g.clk.frac(sp, _hash(c + 11))
            heads.append(-eh - cell * 4 + u * (2 * eh + cell * 6))
        for k in range(6):
            a = (1.0 - k / 6.0) * 0.8 * dim
            colr = phos if k == 0 else rain
            ctx.set_source_rgba(colr[0], colr[1], colr[2], a)
            for c in range(cols):
                y = heads[c] - k * cell
                gx = -ew + (c + 0.5) * gw
                v = _hash(c * 31 + k * 7 + g.clk.step(4.0))
                bw = gw * 0.55
                if v < 0.4:
                    ctx.rectangle(gx - bw / 2, y, bw, cell * 0.6)
                elif v < 0.75:
                    ctx.rectangle(gx - bw / 2, y, bw * 0.35, cell * 0.65)
                    ctx.rectangle(gx + bw * 0.1, y + cell * 0.2, bw * 0.4, cell * 0.45)
                else:
                    ctx.rectangle(gx - bw / 2, y + cell * 0.25, bw, cell * 0.25)
            ctx.fill()
        ctx.restore()
        pat = ctx.pop_group()
        m = cairo.RadialGradient(ox, oy, 0, ox, oy, max(ew, eh))
        m.add_color_stop_rgba(0, 0, 0, 0, 1)
        m.add_color_stop_rgba(0.6, 0, 0, 0, 0.85)
        m.add_color_stop_rgba(1, 0, 0, 0, 0)
        ctx.save()
        ctx.translate(0, 0)
        ctx.set_source(pat)
        ctx.mask(m)
        ctx.restore()
        trail_particles(ctx, g, rain, n=6, size=0.08, square=True)

    def live(self, ctx, g):
        r = g.r
        green = hexrgb(g.pal["accent"])
        phos = hexrgb(g.pal["fg"])
        ball(ctx, g, green, 0.95, sq=g.sq * (1 - 0.15 * g.impact), shade=(0.04, 0.12, 0.07))
        # subtle scanlines on the glass
        ctx.save()
        ctx.arc(0, 0, r * 0.97, 0, TAU)
        ctx.clip()
        step = max(2.0, r * 0.13)
        yy = -r
        while yy < r:
            ctx.rectangle(-r, yy, 2 * r, step * 0.4)
            yy += step
        ctx.set_source_rgba(0, 0, 0, 0.25)
        ctx.fill()
        ctx.restore()
        text = g.pose.get("fx_text", "")
        if text:
            n = int(round(len(text) * min(1.0, max(0.0, float(g.pose.get("fx_type", 1.0))))))
            shown = "> " + text[:n]
            px = max(1.0, r * 0.1)
            wpx = pixfont.width(shown + "_", px)
            if wpx > r * 1.8:   # shrink to fit the face
                px = max(1.0, px * r * 1.8 / wpx)
                wpx = pixfont.width(shown + "_", px)
            x0, y0 = -wpx / 2, -3.5 * px
            pixfont.draw(ctx, shown, x0, y0, px, green)
            if g.clk.frac(1.6) < 0.55 or n < len(text):
                ctx.rectangle(x0 + pixfont.width(shown, px) + px, y0 + 6 * px, 5 * px, px)
                ctx.set_source_rgba(*phos)
                ctx.fill()
        else:
            draw_face(ctx, r, g.pose, g.turn, phos)

    def front(self, ctx, g):
        pass


# ---------------------------------------------------------------- aurora (Hyperborea)

class Aurora:
    """Flowing ribbons of light swept back from the crown like hair: teal at the
    roots through green and cyan to violet. Ripples when calm; brighter and
    livelier with interest; droops when sleepy."""

    def back(self, ctx, g):
        r = g.r
        rb = [hexrgb(c) for c in g.pal["rainbow"]]
        good = hexrgb(g.pal["good"])
        violet = hexrgb(g.pal["accent2"])
        e, s = g.excite, g.sleep
        bright = min(1.0, 0.9 + 0.1 * e - 0.4 * s)
        halo(ctx, -0.6 * r, -0.5 * r, 0.5 * r, (2.1 + 0.4 * e) * r, mix(good, rb[1], 0.5), 0.36 * bright + 0.12 * e)
        lift = 0.5 + 0.3 * e - 0.35 * s
        ripple_hz = 0.35 + 0.6 * e - 0.15 * g.think
        # a cap of light hugging the crown, so the ribbons grow out of the head like hair
        ctx.save()
        ctx.arc(0, 0, r * 1.18, math.radians(160), math.radians(330))
        ctx.arc_negative(0, 0, r * 0.7, math.radians(330), math.radians(160))
        ctx.close_path()
        cg = cairo.RadialGradient(0, 0, r * 0.8, 0, 0, r * 1.2)
        cg.add_color_stop_rgba(0, good[0], good[1], good[2], 0.9 * bright)
        cg.add_color_stop_rgba(1, rb[1][0], rb[1][1], rb[1][2], 0.0)
        ctx.set_source(cg)
        ctx.fill()
        ctx.restore()
        ribbons = [(-100, 1.9, 1.05, 4.6), (-62, 2.5, 1.25, 1.7), (-25, 2.8, 1.3, 0.0), (10, 2.1, 1.0, 3.3)]
        for k, (ang, length, width, ph) in enumerate(ribbons):
            L = r * length * (1 + 0.15 * e)
            n = 10
            left, right = [], []
            a0 = math.radians(ang)
            bx, by = math.sin(a0) * r * 0.8, -math.cos(a0) * r * 0.8
            for i in range(n + 1):
                u = i / n
                # the spine of the ribbon: up out of the crown, then flowing back
                x = bx - u * L * (0.8 - 0.3 * lift) + g.lx * L * 0.6 * u * u
                y = by - u * L * (0.35 + 0.6 * lift) + u * u * L * (0.45 - 0.25 * lift) + g.ly * L * 0.4 * u * u
                wave = math.sin(u * 4.2 - g.clk.w(ripple_hz) * g.clk.t + ph) * r * 0.16 * u
                x += wave * 0.4
                y += wave
                wd = r * width * (1 - 0.8 * u) * (1 + 0.3 * math.sin(u * 6 + ph + g.clk.w(0.2) * g.clk.t))
                left.append((x, y - wd / 2))
                right.append((x, y + wd / 2))
            ctx.move_to(*left[0])
            for p in left[1:]:
                ctx.line_to(*p)
            for p in reversed(right):
                ctx.line_to(*p)
            ctx.close_path()
            gx0, gy0 = left[0]
            gx1, gy1 = left[-1]
            gr = cairo.LinearGradient(gx0, gy0, gx1, gy1)
            gr.add_color_stop_rgba(0, 0.85, 1.0, 0.95, 1.0 * bright)
            gr.add_color_stop_rgba(0.35, rb[1][0], rb[1][1], rb[1][2], 0.9 * bright)
            gr.add_color_stop_rgba(0.68, violet[0] * 0.6 + rb[3][0] * 0.4, violet[1] * 0.6 + rb[3][1] * 0.4, violet[2] * 0.6 + rb[3][2] * 0.4, 0.8 * bright)
            gr.add_color_stop_rgba(1, violet[0], violet[1], violet[2], 0.0)
            ctx.set_source(gr)
            ctx.fill()
        trail_particles(ctx, g, rb[1], n=5, size=0.07)

    def live(self, ctx, g):
        good = hexrgb(g.pal["good"])
        ball(ctx, g, mix(good, hexrgb(g.pal["accent"]), 0.5), 0.8 - 0.4 * g.sleep, sq=g.sq * (1 - 0.15 * g.impact),
             shade=(0.07, 0.12, 0.18))
        draw_face(ctx, g.r, g.pose, g.turn, hexrgb("#f2fcff"))

    def front(self, ctx, g):
        # a star twinkle (the deck motif), only when calm-to-interested
        tw = max(0.0, g.clk.sin(0.35, 0.6)) * (1 - g.sleep)
        if tw > 0.05:
            r = g.r
            sx, sy = r * 0.9, -r * 1.1
            s = r * (0.1 + 0.18 * tw)
            ctx.move_to(sx, sy - s)
            for k in range(1, 8):
                rr = s if k % 2 == 0 else s * 0.22
                a = k * math.pi / 4
                ctx.line_to(sx + math.sin(a) * rr, sy - math.cos(a) * rr)
            ctx.close_path()
            ctx.set_source_rgba(1, 1, 1, tw)
            ctx.fill()


# ---------------------------------------------------------------- sun (Vaporwave)

class Sun:
    """A sliced synthwave sun hanging behind his head like a halo. It rises and
    brightens with excitement and sets behind him when he gets sleepy."""

    def back(self, ctx, g):
        r = g.r
        rb = [hexrgb(c) for c in g.pal["rainbow"]]
        e, s = g.excite, g.sleep
        R = r * (1.18 + 0.12 * e)
        cx = -0.42 * r + g.lx * r * 0.35
        cy = -0.42 * r - 0.25 * r * e + 0.9 * r * s + g.ly * r * 0.2
        bright = 1.0 - 0.45 * s
        halo(ctx, cx, cy, R * 0.8, R * (1.6 + 0.3 * e), rb[1], 0.45 * bright)
        ctx.save()
        ctx.arc(cx, cy, R, 0, TAU)
        ctx.clip()
        gr = cairo.LinearGradient(0, cy - R, 0, cy + R)
        gr.add_color_stop_rgba(0, *mix(hexrgb("#fff1a8"), rb[0], 0.2)[:3], bright)
        gr.add_color_stop_rgba(0.35, *rb[0][:3], bright)
        gr.add_color_stop_rgba(0.7, *rb[1][:3], bright)
        gr.add_color_stop_rgba(1, *rb[2][:3], bright)
        ctx.set_source(gr)
        y0 = cy + R * 0.05
        ctx.rectangle(cx - R, cy - R, 2 * R, y0 - (cy - R))
        u = g.clk.frac(0.3)
        pitch = R * 0.2
        y = y0 - pitch * (1 - u)
        while y < cy + R:
            k = (y - y0) / R
            gap = pitch * (0.15 + 0.55 * max(0.0, k)) * (1 + 0.6 * s)
            top = max(y, y0)
            bot = y + pitch - gap
            if bot > top:
                ctx.rectangle(cx - R, top, 2 * R, bot - top)
            y += pitch
        ctx.fill()
        ctx.restore()
        trail_particles(ctx, g, rb[1], n=5, size=0.08)

    def live(self, ctx, g):
        rb = [hexrgb(c) for c in g.pal["rainbow"]]
        ball(ctx, g, rb[1], 0.85 - 0.4 * g.sleep, sq=g.sq * (1 - 0.15 * g.impact), shade=(0.16, 0.08, 0.2))
        # chrome glint across the ball every few seconds
        gu = g.clk.frac(1 / 4.8)
        if gu < 0.2:
            r = g.r
            x = -r * 1.3 + (gu / 0.2) * r * 2.6
            ctx.save()
            ctx.arc(0, 0, r * 0.96, 0, TAU)
            ctx.clip()
            lg = cairo.LinearGradient(x - r * 0.25, -r, x + r * 0.25, -r * 0.3)
            lg.add_color_stop_rgba(0, 1, 1, 1, 0)
            lg.add_color_stop_rgba(0.5, 1, 1, 1, 0.22)
            lg.add_color_stop_rgba(1, 1, 1, 1, 0)
            ctx.set_source(lg)
            ctx.paint()
            ctx.restore()
        draw_face(ctx, g.r, g.pose, g.turn, (1, 1, 1, 1))

    def front(self, ctx, g):
        pass


# ---------------------------------------------------------------- mullet (Business in the Front)

class Mullet:
    """Business in the front (a neat side part), party in the back (a chunky
    mullet to the shoulders that flicks up when he is excited). Color-neutral."""

    def back(self, ctx, g):
        r = g.r
        hair = hexrgb("#a6a6a6")
        e, s = g.excite, g.sleep
        flick = 0.25 * e - 0.25 * s + 0.4 * g.impact + 0.08 * g.clk.sin(0.25)
        sway = g.lx * 0.5
        ctx.new_path()
        # one chunky silhouette: from the crown, down the back of the head, out in three points
        ctx.move_to(-0.15 * r, -1.02 * r)
        ctx.curve_to(-0.9 * r, -1.0 * r, -1.15 * r, -0.4 * r, -1.08 * r, 0.1 * r)
        tips = [(-1.45, 0.75), (-1.18, 1.02), (-0.82, 1.08)]
        prev = (-1.08 * r, 0.1 * r)
        for i, (tx, ty) in enumerate(tips):
            x = tx * r + sway * r * (0.6 + 0.2 * i) - flick * r * 0.5
            y = ty * r - flick * r * (1.0 - 0.25 * i)
            ctx.line_to(x, y)
            ctx.line_to(prev[0] + 0.12 * r * (i + 1), prev[1] + 0.35 * r)
            prev = (prev[0] + 0.12 * r * (i + 1), prev[1] + 0.35 * r)
        ctx.line_to(-0.35 * r, 0.75 * r)
        ctx.line_to(-0.2 * r, 0.0)
        ctx.close_path()
        ctx.set_source_rgba(*OUTLINE)
        ctx.set_line_width(max(0.16 * r, 1.8))
        ctx.set_line_join(cairo.LINE_JOIN_MITER)
        ctx.stroke_preserve()
        ctx.set_source_rgba(*hair)
        ctx.fill()

    def live(self, ctx, g):
        r = g.r
        rim = hexrgb(g.pal["accent"])
        ball(ctx, g, rim, 0.6, sq=g.sq * (1 - 0.15 * g.impact), shade=(0.16, 0.16, 0.17))
        # the front: a neat side-parted cap, crisp edges
        ctx.save()
        ctx.arc(0, 0, r * 0.98, 0, TAU)
        ctx.clip()
        px = 0.1 * r + g.turn * 0.15 * r
        ctx.move_to(-r, -0.05 * r)
        ctx.line_to(-0.55 * r, -0.5 * r)
        ctx.line_to(px, -0.62 * r)
        ctx.line_to(r, -0.3 * r)
        ctx.line_to(r, -r)
        ctx.line_to(-r, -r)
        ctx.close_path()
        ctx.set_source_rgba(*hexrgb("#a6a6a6"))
        ctx.fill()
        ctx.move_to(px, -0.62 * r)
        ctx.line_to(px - 0.1 * r, -r)
        ctx.set_source_rgba(*hexrgb("#6a6a6a"))
        ctx.set_line_width(max(0.08 * r, 1.0))
        ctx.stroke()
        ctx.restore()
        draw_face(ctx, r, g.pose, g.turn, hexrgb("#f2f2f2"))

    def front(self, ctx, g):
        pass   # round 6: the earpiece is drawn by draw.py in screen space (it is fixed to one ear in 3D)



def draw_headset(ctx, r, turn, pose, facing_unused=1, rot=0.0, palette_accent=(0.82, 0.82, 0.82, 1)):
    """A call-center headset in head-local space (origin = head center, +x forward, y down): a headband over the
    crown, an ear cup on the near side (both cups when he faces us), and a boom mic curving round to the mouth.
    Sober graphite with a thin light edge. Used by Business by default and by the drip demo on any head."""
    band = (0.5, 0.5, 0.53, 1)
    edge = (0.92, 0.92, 0.94, 1)
    ink = OUTLINE
    gx, gy = float(pose.get("gaze_x", 0.0)), float(pose.get("gaze_y", 0.0))
    cx, cy, sp, w, h = eye_layout(r, turn, gx * 0.3, gy * 0.3)
    ex = -r * (0.15 + 0.78 * (1 - turn))
    ey = 0.06 * r
    a0 = math.atan2(ey, ex)                       # near ear's angle on the head (y down)
    if a0 < 0:
        a0 += TAU
    a1 = 1.5 * math.pi + (1.5 * math.pi - a0) * (1 - turn)
    ctx.save()
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    # headband over the top (a hoop: seen edge-on in profile, as an arch from the front)
    for wdt, c in ((0.2 * r + 2.2, ink), (0.2 * r, band), (0.05 * r, edge)):
        ctx.arc(0, 0, 1.04 * r, a0, a1)
        ctx.set_line_width(max(wdt, 1.0))
        ctx.set_source_rgba(*c)
        ctx.stroke()

    def cup(x, y, k=1.0):
        ctx.save()
        ctx.translate(x, y)
        ctx.scale(0.2 * r * k, 0.27 * r * k)
        ctx.arc(0, 0, 1, 0, TAU)
        ctx.restore()
        ctx.set_source_rgba(*ink)
        ctx.set_line_width(max(1.0, 0.07 * r))
        ctx.stroke_preserve()
        ctx.set_source_rgba(*band)
        ctx.fill()
        ctx.save()
        ctx.translate(x, y)
        ctx.scale(0.1 * r * k, 0.15 * r * k)
        ctx.arc(0, 0, 1, 0, TAU)
        ctx.restore()
        ctx.set_source_rgba(0.24, 0.24, 0.26, 1)
        ctx.fill()

    if turn < 0.25:
        cup(-ex, ey, 0.9)
    cup(ex, ey)
    # the boom: from the cup, round under the cheek, to the mouth
    mx, my = cx + 0.08 * r, cy + 0.5 * r
    sx, sy = ex + 0.12 * r, ey + 0.18 * r
    for wdt, c in ((0.07 * r + 2.0, ink), (0.07 * r, band)):
        ctx.move_to(sx, sy)
        ctx.curve_to(sx + 0.05 * r, sy + 0.5 * r, mx - 0.35 * r, my + 0.18 * r, mx - 0.06 * r, my + 0.02 * r)
        ctx.set_line_width(max(wdt, 1.0))
        ctx.set_source_rgba(*c)
        ctx.stroke()
    ctx.arc(mx, my, 0.1 * r, 0, TAU)
    ctx.set_source_rgba(*ink)
    ctx.set_line_width(max(1.0, 0.06 * r))
    ctx.stroke_preserve()
    ctx.set_source_rgba(0.3, 0.3, 0.32, 1)
    ctx.fill()
    ctx.arc(mx - 0.03 * r, my - 0.03 * r, 0.04 * r, 0, TAU)
    ctx.set_source_rgba(*edge)
    ctx.fill()
    ctx.restore()
    return (mx, my)


def earpiece_geom(r, yaw_deg, roll_deg):
    """Where the earpiece is, in screen space relative to the head center (y down), for a head yawed by
    yaw_deg (positive = facing screen right) and rolled by roll_deg. It sits on his RIGHT ear, a little back
    and up, so facing right it is on the near (back-of-head) side and facing left it is behind the head.
    Returns (ear_x, ear_y, depth, boom_dx, boom_dy, mouth_x, mouth_y): depth > 0 = toward the viewer."""
    y = math.radians(yaw_deg)
    # his right ear, pushed back toward the hair: azimuth -100 deg from forward (forward = +z at yaw 0)
    az = y - math.radians(92)
    ex, ez = math.sin(az), math.cos(az)
    ey = -0.08
    fx, fz = math.sin(y), math.cos(y)                    # forward
    mx, mz, my = fx * 0.7, fz * 0.7, 0.72               # toward the mouth, low on the front of the head
    ro = math.radians(roll_deg)

    def rot(x, yy):
        return x * math.cos(ro) - yy * math.sin(ro), x * math.sin(ro) + yy * math.cos(ro)
    exs, eys = rot(ex * 1.0 * r, ey * r)
    mxs, mys = rot(mx * r, my * r)
    return exs, eys, ez, mxs, mys, mz


def draw_earpiece(ctx, H, r, yaw_deg, roll_deg, part, light=(0.35, 1.0, 0.65)):
    """A sleek over-one-ear bluetooth piece (round 6): a slim graphite pod hooked over the ear, a short
    tapered boom angled toward the mouth that stops well short of it, a highlight and a tiny status light.
    No headband. part: "back" (draw only when on the far side, peeking past the head) or "front"."""
    ex, ey, ez, mx, my, mz = earpiece_geom(r, yaw_deg, roll_deg)
    if part == "front" and ez < -0.22:
        return
    if part == "back" and ez >= -0.22:
        return
    if part == "back" and ez < -0.55:
        return                                            # fully behind the head
    cx, cy = H[0] + ex, H[1] + ey
    side = 1.0 if ex >= 0 else -1.0
    fs = 0.3 + 0.7 * min(1.0, abs(ez) + 0.25)            # foreshortening of the pod's width
    L, W = 0.6 * r, 0.19 * r * fs
    tilt = math.radians(-14) * side                      # leaning back along the head's curve
    graphite, edge, ink = (0.72, 0.74, 0.78, 1), (1.0, 1.0, 1.0, 1), (0.04, 0.035, 0.06, 1)
    ctx.save()
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    # the ear hook: a thin arc over the top of the ear, behind the pod
    ctx.save()
    ctx.translate(cx, cy)
    ctx.rotate(tilt)
    for w_, c in ((max(1.6, 0.07 * r) + 1.6, ink), (max(1.0, 0.045 * r), (0.7, 0.72, 0.76, 1))):
        ctx.new_path()
        ctx.arc(-side * 0.06 * r, -0.12 * r, 0.2 * r, math.pi * (1.05 if side > 0 else 1.55), math.pi * (1.45 if side > 0 else 1.95))
        ctx.set_line_width(w_)
        ctx.set_source_rgba(*c)
        ctx.stroke()
    ctx.restore()
    # the boom: tapered, from the pod's lower front toward the mouth, about 45% of the way, never over it
    bx0, by0 = cx + side * 0.0 + 0.0, cy + L * 0.32
    tx, ty = H[0] + mx, H[1] + my
    k = 0.36
    bx1, by1 = bx0 + (tx - bx0) * k, by0 + (ty - by0) * k
    if part == "front" or ez > -0.3:
        for w0, w1, c in ((0.075 * r + 1.4, 0.05 * r + 1.4, ink), (0.075 * r, 0.05 * r, graphite)):
            dx, dy = bx1 - bx0, by1 - by0
            d = max(1e-6, math.hypot(dx, dy))
            nx, ny = -dy / d, dx / d
            ctx.new_path()
            ctx.move_to(bx0 + nx * w0 / 2, by0 + ny * w0 / 2)
            ctx.line_to(bx1 + nx * w1 / 2, by1 + ny * w1 / 2)
            ctx.arc(bx1, by1, w1 / 2, math.atan2(ny, nx), math.atan2(ny, nx) + math.pi)
            ctx.line_to(bx0 - nx * w0 / 2, by0 - ny * w0 / 2)
            ctx.close_path()
            ctx.set_source_rgba(*c)
            ctx.fill()
        ctx.arc(bx1, by1, max(0.8, 0.032 * r), 0, TAU)     # the mic grille tip
        ctx.set_source_rgba(0.55, 0.57, 0.6, 1)
        ctx.fill()
    # the pod: a slim rounded capsule with a highlight and a status light
    ctx.translate(cx, cy)
    ctx.rotate(tilt)

    def capsule(ww, ll):
        ctx.new_path()
        ctx.arc(0, -ll / 2 + ww / 2, ww / 2, math.pi, 0)
        ctx.arc(0, ll / 2 - ww / 2, ww / 2, 0, math.pi)
        ctx.close_path()
    capsule(W + 2.0, L + 2.0)
    ctx.set_source_rgba(*ink)
    ctx.fill()
    capsule(W, L)
    gr = cairo.LinearGradient(-W / 2, 0, W / 2, 0)
    gr.add_color_stop_rgba(0, 0.96, 0.97, 0.98, 1)      # pale brushed silver: it reads on the dark head
    gr.add_color_stop_rgba(0.55, 0.78, 0.8, 0.83, 1)
    gr.add_color_stop_rgba(1, 0.55, 0.57, 0.6, 1)
    ctx.set_source(gr)
    ctx.fill()
    ctx.new_path()
    ctx.move_to(-W * 0.18, -L * 0.36)
    ctx.line_to(-W * 0.18, L * 0.22)
    ctx.set_line_width(max(0.6, W * 0.16))
    ctx.set_source_rgba(edge[0], edge[1], edge[2], 0.8)
    ctx.stroke()
    if ez > -0.1:
        ctx.arc(W * 0.08, -L * 0.28, max(0.7, 0.035 * r), 0, TAU)
        ctx.set_source_rgba(light[0], light[1], light[2], 1)
        ctx.fill()
    ctx.restore()


class Tie(Mullet):
    """Alternative for Business: no mullet; side part up front, and the body
    wears a gray necktie (drawn by draw.py when the style asks for it)."""

    def back(self, ctx, g):
        pass


# ---------------------------------------------------------------- glitch (Zalgo)

class Glitch:
    """Hooded, with cyan-magenta circuitry and pixel-quantized eyes (b21).
    A hiccup (fx_glitch) splits the color and shoves a slice sideways; he then
    reconstitutes. Never frightening: no extra eyes, no warping, no darkness."""

    def back(self, ctx, g):
        r = g.r
        cyan = hexrgb(g.pal["accent"])
        mag = hexrgb(g.pal["accent2"])
        halo(ctx, -0.1 * r, -0.2 * r, 0.8 * r, 1.75 * r, mix(cyan, mag, 0.5), 0.26 + 0.2 * g.excite)
        # the hood: a soft dome over the head, peaked a little at the back, open at the face
        lx = g.lx * r * 0.3
        ctx.new_path()
        ctx.move_to(0.75 * r, -0.6 * r)
        ctx.curve_to(0.55 * r, -1.45 * r, -0.85 * r, -1.55 * r, -1.25 * r + lx, -0.75 * r)
        ctx.curve_to(-1.5 * r + lx, -0.2 * r, -1.35 * r + lx, 0.55 * r, -0.85 * r, 0.95 * r)
        ctx.line_to(0.3 * r, 0.95 * r)
        ctx.close_path()
        ctx.set_source_rgba(*OUTLINE)
        ctx.set_line_width(max(0.16 * r, 1.8))
        ctx.stroke_preserve()
        ctx.set_source_rgba(0.17, 0.12, 0.3, 1)
        ctx.fill()
        # circuitry: traces with nodes, in the two deck colors
        ctx.set_line_width(max(0.07 * r, 0.9))
        traces = [((-0.2, -1.25), (-0.6, -1.15), (-0.75, -0.85), cyan),
                  ((-1.1, -0.6), (-0.95, -0.35), (-1.15, -0.05), mag),
                  ((-0.9, 0.4), (-1.15, 0.6), (-1.05, 0.8), cyan),
                  ((0.2, -1.3), (0.45, -1.15), (0.5, -0.95), mag)]
        for a, b, c, col in traces:
            ctx.move_to(a[0] * r, a[1] * r)
            ctx.line_to(b[0] * r, b[1] * r)
            ctx.line_to(c[0] * r, c[1] * r)
            ctx.set_source_rgba(col[0], col[1], col[2], 0.95)
            ctx.stroke()
            ctx.arc(c[0] * r, c[1] * r, max(0.06 * r, 0.8), 0, TAU)
            ctx.fill()
        # hood rim glow
        ctx.move_to(0.75 * r, -0.6 * r)
        ctx.curve_to(0.55 * r, -1.45 * r, -0.85 * r, -1.55 * r, -1.25 * r + lx, -0.75 * r)
        ctx.set_source_rgba(cyan[0], cyan[1], cyan[2], 0.95)
        ctx.set_line_width(max(0.09 * r, 1.1))
        ctx.stroke()
        trail_particles(ctx, g, mag, n=6, size=0.09, square=True)

    def live(self, ctx, g):
        r = g.r
        cyan = hexrgb(g.pal["accent"])
        mag = hexrgb(g.pal["accent2"])
        gl = g.glitch
        off = r * (0.03 + 0.12 * gl)
        ball(ctx, g, cyan, 0.0, sq=g.sq * (1 - 0.15 * g.impact), shade=(0.08, 0.06, 0.14))
        ctx.set_line_width(max(0.08 * r, 1.0))
        for dx, c in ((-off, cyan), (off, mag)):
            ctx.arc(dx, 0, r * 0.97, 0, TAU)
            ctx.set_source_rgba(c[0], c[1], c[2], 0.85)
            ctx.stroke()
        draw_face(ctx, r, g.pose, g.turn, (1, 1, 1, 1), fringe=(off * 0.8, cyan, mag), pixel=max(1.0, r * 0.09))
        if g.opts.get("shades"):
            self._shades(ctx, g)

    def _shades(self, ctx, g):
        r = g.r
        cx, cy, sp, w, h = eye_layout(r, g.turn, 0, 0)
        q = max(1.0, r * 0.1)
        ctx.set_source_rgba(0.02, 0.02, 0.04, 1)
        ctx.rectangle(cx - sp / 2 - w * 0.9, cy - h * 0.3, sp + w * 1.8, q * 1.2)
        for side in (1, -1):
            x = cx + side * sp / 2
            ctx.rectangle(x - w * 0.9, cy - h * 0.3, w * 1.8, q * 3)
            ctx.rectangle(x - w * 0.6, cy - h * 0.3 + q * 3, w * 1.2, q)
        ctx.fill()
        c = hexrgb(g.pal["accent"])
        ctx.set_source_rgba(c[0], c[1], c[2], 1)
        for side in (1, -1):
            x = cx + side * sp / 2
            ctx.rectangle(x - w * 0.7, cy - h * 0.3 + q * 0.4, q, q)
            ctx.rectangle(x - w * 0.7 + q * 1.4, cy - h * 0.3 + q * 1.2, q, q)
        ctx.fill()

    def front(self, ctx, g):
        pass



class CatHeadset:
    """A rose headset worn over the ordinary face, in the head's local frame."""

    def back(self, ctx, g):
        r = g.r
        accent = hexrgb(g.pal["accent"])
        if r >= 28:
            glow = .075 + .10*g.excite - .060*g.sleep
            halo(ctx, 0, -r*.32, r*.62, r*1.55, accent, glow)

    def live(self, ctx, g):
        r = g.r
        accent = hexrgb(g.pal["accent"])
        blush = hexrgb(g.pal["accent2"])
        face = hexrgb(g.pal["fg"])
        dark = hexrgb(g.pal["surface"])
        muted = mix(accent, hexrgb("#BB6A9D"), .56*g.sleep)
        small = r < 27
        ball(ctx, g, muted, rim_a=.30, shade=(.18,.075,.13))

        ctx.save()
        ctx.scale(r, r)
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        ctx.set_line_join(cairo.LINE_JOIN_ROUND)

        def tube(width, col):
            ctx.set_source_rgba(*OUTLINE)
            ctx.set_line_width(width+.085)
            ctx.stroke_preserve()
            ctx.set_source_rgba(*col)
            ctx.set_line_width(width)
            ctx.stroke()

        for side in (-1, 1):
            ctx.save()
            ctx.translate(.09 * g.turn, 0)
            if side < 0:
                ctx.scale(1 - .12 * g.turn, 1 - .08 * g.turn)
            ctx.move_to(side*.75,-.77)
            ctx.curve_to(side*.72,-.92,side*.82,-1.22,side*.82,-1.53)
            ctx.curve_to(side*.81,-1.58,side*.77,-1.59,side*.73,-1.55)
            ctx.line_to(side*.25,-1.03)
            ctx.close_path()
            if small:
                ctx.set_source_rgba(*muted)
                ctx.fill()
                ctx.restore()
                continue
            ctx.set_source_rgba(*dark)
            ctx.fill_preserve()
            tube(.12, muted)
            ctx.move_to(side*.69,-.94)
            ctx.line_to(side*.70,-1.27)
            ctx.line_to(side*.48,-.98)
            ctx.close_path()
            inner = cairo.LinearGradient(0,-1.28,0,-.92)
            inner.add_color_stop_rgba(0,*blush)
            inner.add_color_stop_rgba(1,*muted)
            ctx.set_source(inner)
            ctx.fill()
            ctx.restore()
        ctx.move_to(-.97,.02)
        ctx.curve_to(-1.11,-.61,-.72,-1.12,0,-1.12)
        ctx.curve_to(.72,-1.12,1.11,-.61,.97,.02)
        tube(.125 if small else .083, blush)

        for side in (-1,1):
            far = g.turn if side < 0 else 0
            x = side * (.937 - .14 * far)
            ctx.save()
            ctx.translate(x, .04 - .055 * far)
            ctx.scale(.17 * (1 - .51*far), .284 * (1 - .32*far))
            ctx.arc(0,0,1,0,TAU)
            ctx.restore()
            if small:
                ctx.set_source_rgba(*muted)
                ctx.fill()
                continue
            ctx.set_source_rgba(*dark)
            ctx.fill_preserve()
            tube(.075, muted)
            ctx.move_to(x+.055*side,-.09)
            ctx.line_to(x+.067*side,.14)
            tube(.061, blush)

        # The mic follows the head but stays just beyond the expressive eye and mouth area.
        if not small:
            ctx.move_to(.978,.25)
            ctx.curve_to(.965,.42,.85,.55,.74,.59)
            tube(.063, blush)
            ctx.move_to(.70,.60)
            ctx.line_to(.79,.57)
            tube(.10, muted)
        ctx.restore()
        if g.sleep > .95:
            # Relaxed lids match across the face, even when viewed obliquely.
            x,y,spread,_,_ = eye_layout(r,g.turn,0,0)
            ctx.set_source_rgba(*face)
            ctx.set_line_cap(cairo.LINE_CAP_ROUND)
            ctx.set_line_width(max(.076*r,1.15))
            for side in (-1,1):
                c = x+side*spread*.54
                ctx.move_to(c-r*.133,y+r*.10)
                ctx.curve_to(c-r*.048,y+r*.173,c+r*.048,y+r*.173,c+r*.133,y+r*.10)
                ctx.stroke()
        else:
            draw_face(ctx,r,g.pose,g.turn,face)

    def front(self, ctx, g):
        pass

STYLES = {"ring": Ring(), "fire": Fire(), "aurora": Aurora(), "terminal": Terminal(),
          "sun": Sun(), "mullet": Mullet(), "tie": Tie(), "glitch": Glitch(), "cat_headset": CatHeadset()}


# ---------------------------------------------------------------- dispatcher

def make_g(deck, r, rot, t, vel, facing, turn, pose, period, squash, opts):
    pal = palette(deck)
    vloc = (vel[0] * facing, vel[1])
    return G(r, rot, Clock(t, period), vloc, turn, pose, pal, squash, opts or {})


def draw(ctx, deck, center, r, rot, t, vel, facing, turn, pose, period=4.8, squash=1.0, opts=None,
         parts=("back", "live", "front")):
    """rot: head rotation in degrees in his own frame (positive = nod forward)."""
    st = style_for(deck, opts)
    g = make_g(deck, r, rot, t, vel, facing, turn, pose, period, squash, dict(st, **(opts or {})))
    import fxheads
    if st["style"] in fxheads.FX_STYLES:
        # effect heads draw everything (effect, then face) in the live slot: after the torso, before the near arm
        if "live" in parts:
            ctx.save()
            ctx.translate(*center)
            ctx.scale(facing, 1)
            ctx.rotate(math.radians(rot) * 0.3)
            fxheads.FX_STYLES[st["style"]].draw(ctx, g)
            ctx.restore()
        return
    style = STYLES[st["style"]]
    glitch = g.glitch if st["style"] == "glitch" else 0.0
    if glitch > 0.05:
        ctx.push_group()
    ctx.save()
    ctx.translate(*center)
    ctx.scale(facing, 1)
    for part in parts:
        ctx.save()
        if part == "live":
            ctx.rotate(math.radians(rot))
        else:
            ctx.rotate(math.radians(rot) * 0.35)   # effects follow the head only partly (they stream)
        getattr(style, part)(ctx, g)
        ctx.restore()
    ctx.restore()
    if glitch > 0.05:
        pat = ctx.pop_group()
        band = center[1] + (-0.25 + 0.45 * _hash(int(t * 9))) * r
        bh = r * 0.35
        shove = r * 0.35 * glitch * (1 if _hash(int(t * 9) + 1) > 0.5 else -1)
        ctx.save()
        ctx.rectangle(center[0] - r * 4, center[1] - r * 4, r * 8, band - (center[1] - r * 4))
        ctx.rectangle(center[0] - r * 4, band + bh, r * 8, r * 8)
        ctx.clip()
        ctx.set_source(pat)
        ctx.paint()
        ctx.restore()
        ctx.save()
        ctx.rectangle(center[0] - r * 4, band, r * 8, bh)
        ctx.clip()
        ctx.translate(shove, 0)
        ctx.set_source(pat)
        ctx.paint()
        ctx.restore()


# ---------------------------------------------------------------- the cheap runtime path

class HeadCache:
    """Pre-render a head's back and front effect layers for one animation cycle
    per emotion bucket, then blit. The ball and eyes stay live (they act).

    Buckets: calm, excited, sleepy, asleep (and thinking for ring/terminal/aurora).
    Between buckets the engine crossfades two cached frames (two blits).
    fx_impact and streaming are applied at blit time as a squash/skew of the
    cached layer; the Zalgo hiccup is a slice-offset blit. Embers/trails come
    from the 'moving' variant of each bucket (or are skipped below 30 fps).
    Memory: frames x buckets x 2 layers x (4.2r)^2 x 4 bytes; at r=19, 24 frames,
    4 buckets: about 24*4*2*80*80*4 = 4.9 MB per deck at 1x."""

    BUCKETS = {"calm": {}, "excited": {"fx_excite": 1.0}, "sleepy": {"fx_sleep": 0.6},
               "asleep": {"fx_sleep": 1.0}, "thinking": {"fx_think": 1.0}}

    def __init__(self, deck, r, frames=24, period=2.4, facing=1, turn=0.5):
        self.deck, self.r, self.frames, self.period = deck, r, frames, period
        self.size = int(math.ceil(r * 4.4))
        self.c = self.size / 2
        self.cache = {}
        for name, fx in self.BUCKETS.items():
            for part in ("back", "front"):
                seq = []
                for i in range(frames):
                    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, self.size, self.size)
                    cx = cairo.Context(s)
                    pose = {"eyes": "open", **fx}
                    draw(cx, deck, (self.c, self.c), r, 0, i * period / frames, (0, 0), facing, turn, pose,
                         period=period, parts=(part,))
                    seq.append(s)
                self.cache[(name, part)] = seq

    def blit(self, ctx, part, bucket, t, x, y, alpha=1.0):
        i = int((t % self.period) / self.period * self.frames) % self.frames
        ctx.set_source_surface(self.cache[(bucket, part)][i], x - self.c, y - self.c)
        if alpha >= 1.0:
            ctx.paint()
        else:
            ctx.paint_with_alpha(alpha)
