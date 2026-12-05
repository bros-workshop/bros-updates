"""Outfits, feasibility study (round 4): one garment, the hoodie, as pieces attached to the rig's bones.

A garment is drawn in layers interleaved with the body (draw.py calls these hooks in order):
  hood_back   behind the head (hood up) or bunched behind the neck (hood down)
  sleeve f    over the far arm
  body        over the torso (and the tops of the legs: the hem)
  hood_front  the opening's rim, after the head (hood up only)
  sleeve n    over the near arm
Fit is automatic across `chubby`: every piece is sized from the body's own widths plus an ease
allowance, so no per-chubby art. Props held in the hands sit over the sleeves (cuffs stop short of the
mitten). In the tuck-into-head move the garment shrinks with the limbs (sprout) and vanishes into the head.
"""
from __future__ import annotations

import math

import cairo

FABRIC = (0.44, 0.35, 0.66, 1.0)
FABRIC_LIGHT = (0.58, 0.49, 0.82, 1.0)
CUFF = (0.28, 0.21, 0.45, 1.0)
INK = (0.043, 0.035, 0.07, 1.0)


def _stroke(ctx, pts, w, col):
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.move_to(*pts[0])
    for p in pts[1:]:
        ctx.line_to(*p)
    ctx.set_line_width(w)
    ctx.set_source_rgba(*col)
    ctx.stroke()


def _lerp(a, b, u):
    return (a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u)


def ease(scale, limb_w):
    return max(1.0, 1.3 * scale) + 0.18 * limb_w


def sleeve(ctx, sh, el, hand, limb_w, o, scale, trim=None):
    e = ease(scale, limb_w)
    end = _lerp(el, hand, 0.72)
    w = limb_w + 2 * e
    _stroke(ctx, [sh, el, end], w + 2 * o, INK)
    _stroke(ctx, [sh, el, end], w, FABRIC)
    _stroke(ctx, [_lerp(sh, el, 0.15), _lerp(el, end, 0.5)], w * 0.35, FABRIC_LIGHT)
    cuff0 = _lerp(el, end, 0.8)
    _stroke(ctx, [cuff0, end], w * 1.04, CUFF)


def body(ctx, lo, hi, tw, o, scale, trim=None, facing=1):
    e = ease(scale, tw) * 0.6
    w = tw + 2 * e
    dx, dy = lo[0] - hi[0], lo[1] - hi[1]
    L = max(1e-6, math.hypot(dx, dy))
    ux, uy = dx / L, dy / L
    hem = (lo[0] + ux * w * 0.22, lo[1] + uy * w * 0.22)
    top = (hi[0] - ux * w * 0.05, hi[1] - uy * w * 0.05)
    _stroke(ctx, [top, hem], w + 2 * o, INK)
    _stroke(ctx, [top, hem], w, FABRIC)
    # light down the front, a kangaroo pocket, the hem band
    px, py = -uy * facing, ux * facing
    _stroke(ctx, [_lerp(top, hem, 0.1), _lerp(top, hem, 0.7)], w * 0.3, FABRIC_LIGHT)
    pc = _lerp(top, hem, 0.72)
    ctx.save()
    ctx.translate(*pc)
    ctx.rotate(math.atan2(uy, ux) - math.pi / 2)
    ctx.rectangle(-w * 0.32, -w * 0.12, w * 0.64, w * 0.26)
    ctx.restore()
    ctx.set_source_rgba(*CUFF)
    ctx.fill()
    _stroke(ctx, [_lerp(top, hem, 0.94), hem], w * 1.02, CUFF)
    if trim:
        for k, c in enumerate(trim):
            a = _lerp(top, hem, 0.18 + 0.1 * k)
            b = (a[0] + px * w * 0.25, a[1] + py * w * 0.25)
            _stroke(ctx, [a, b], max(0.8, w * 0.05), c)
    # drawstrings
    for s in (-1, 1):
        a = (top[0] + s * w * 0.12 * facing, top[1] + w * 0.06)
        _stroke(ctx, [a, (a[0], a[1] + w * 0.45)], max(0.7, w * 0.045), (0.9, 0.9, 0.95, 1))


def hood_back(ctx, head, r, chest, up, o, facing, trim=None):
    if up:
        ctx.save()
        ctx.translate(head[0] - 0.12 * r * facing, head[1] - 0.05 * r)
        ctx.scale(1.24 * r, 1.22 * r)
        ctx.arc(0, 0, 1, 0, 2 * math.pi)
        ctx.restore()
        ctx.set_source_rgba(*INK)
        ctx.set_line_width(2 * o + 0.5)
        ctx.stroke_preserve()
        ctx.set_source_rgba(*FABRIC)
        ctx.fill()
        if trim:
            ctx.set_line_width(max(0.8, 0.06 * r))
            for k, c in enumerate(trim):
                a0 = math.pi * (1.1 + 0.3 * k)
                ctx.arc(head[0] - 0.12 * r * facing, head[1] - 0.05 * r, 1.1 * r, a0, a0 + 0.5)
                ctx.set_source_rgba(*c)
                ctx.stroke()
    else:
        cx = chest[0] - 0.35 * r * facing
        cy = chest[1] - 0.02 * r
        ctx.save()
        ctx.translate(cx, cy)
        ctx.scale(0.62 * r, 0.32 * r)
        ctx.arc(0, 0, 1, 0, 2 * math.pi)
        ctx.restore()
        ctx.set_source_rgba(*INK)
        ctx.set_line_width(2 * o)
        ctx.stroke_preserve()
        ctx.set_source_rgba(*FABRIC)
        ctx.fill()
        ctx.save()
        ctx.translate(cx, cy)
        ctx.scale(0.4 * r, 0.16 * r)
        ctx.arc(0, 0, 1, 0, 2 * math.pi)
        ctx.restore()
        ctx.set_source_rgba(*CUFF)
        ctx.fill()


def hood_front(ctx, head, r, o, facing):
    """The opening's rim: a thick fabric arc framing the face side."""
    cx, cy = head[0] - 0.12 * r * facing, head[1] - 0.05 * r
    a0, a1 = (-math.pi * 0.42, math.pi * 0.5) if facing > 0 else (math.pi * 0.5, math.pi * 1.42)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    for w, c in ((0.3 * r + 2 * o, INK), (0.3 * r, FABRIC), (0.1 * r, FABRIC_LIGHT)):
        ctx.arc(cx, cy, 1.1 * r, a0, a1)
        ctx.set_line_width(w)
        ctx.set_source_rgba(*c)
        ctx.stroke()


# ---------------------------------------------------------------- round 5: the scarf (a skater's knit scarf)

KNIT = (0.86, 0.43, 0.27, 1.0)          # warm coral: mid-tone, reads on dark and light wallpaper
KNIT_STRIPE = (0.96, 0.9, 0.78, 1.0)


def scarf_tails(ctx, neck, r, vel, facing, t, o):
    """Two knit tails hanging from the wrap at his back; they stream back and flutter with speed."""
    sp = min(1.0, abs(vel[0]) / 140.0)
    back = -1 if vel[0] * facing >= 0 else 1          # behind him relative to motion (local)
    for k, (ln, ph) in enumerate(((1.15, 0.0), (0.9, 1.7))):
        x0 = neck[0] - (0.45 - 0.12 * k) * r * facing
        y0 = neck[1] + 0.6 * r
        pts = [(x0, y0)]
        n = 6
        for j in range(1, n + 1):
            u = j / n
            ang = math.radians(8 + 70 * sp * u) * back * facing
            flut = math.sin(t * (6 + 6 * sp) + u * 4 + ph) * 0.06 * r * (0.3 + sp) * u
            px = pts[-1][0] + math.sin(ang) * ln * r / n + flut
            py = pts[-1][1] + math.cos(ang) * ln * r / n
            pts.append((px, py))
        w = 0.3 * r
        _stroke(ctx, pts, w + 2 * o, INK)
        _stroke(ctx, pts, w, KNIT)
        for j in (2, 4):
            _stroke(ctx, [pts[j], pts[j + 1]], w * 1.0, KNIT_STRIPE) if j + 1 < len(pts) else None
        fx, fy = pts[-1]
        for f in (-1, 0, 1):                              # fringe
            _stroke(ctx, [(fx + f * w * 0.3, fy), (fx + f * w * 0.32, fy + 0.12 * r)], max(0.7, w * 0.12), KNIT_STRIPE)


def scarf_wrap(ctx, neck, chest, r, tw, o, facing):
    """The wrap around his neck: a thick knit band with two stripes, sitting on his shoulders under the head."""
    cx, cy = chest[0], chest[1] + 0.02 * r
    w = max(tw * 2.2, 1.15 * r)
    h = 0.42 * r
    for (ww, hh, col) in ((w + 2 * o, h + 2 * o, INK), (w, h, KNIT)):
        ctx.save()
        ctx.translate(cx, cy)
        ctx.scale(ww / 2, hh / 2)
        ctx.arc(0, 0, 1, 0, 2 * math.pi)
        ctx.restore()
        ctx.set_source_rgba(*col)
        ctx.fill()
    for k in (-1, 1):
        ctx.save()
        ctx.translate(cx + k * w * 0.18, cy)
        ctx.scale(w * 0.05, h * 0.5)
        ctx.arc(0, 0, 1, 0, 2 * math.pi)
        ctx.restore()
        ctx.set_source_rgba(*KNIT_STRIPE)
        ctx.fill()


# ---------------------------------------------------------------- round 6: the scarf's cloth (Verlet strip)
#
# Written for Bruddy (no third-party code). Method: position-based Verlet with distance constraints, after
# Jakobsen, "Advanced Character Physics" (GDC 2001), and Mueller et al., "Position Based Dynamics" (2006).
# Each tail is a strip of N particles pinned at the neck: gravity, air drag relative to moving air (loops
# hand their travel to the engine, so the air streams past him), a little flutter, stretch constraints,
# skip-one bending constraints for stiffness (so it is cloth, not string), and collision with his head
# (circle) and torso (capsule). State lives per stage (`key`) and resets when time jumps.

_SIMS: dict = {}


class Tail:
    def __init__(self, anchor, n, seg):
        self.n, self.seg = n, seg
        self.p = [(anchor[0], anchor[1] + seg * i) for i in range(n)]
        self.q = list(self.p)


def _collide(x, y, head, torso, pad):
    hx, hy, hr = head
    dx, dy = x - hx, y - hy
    d = math.hypot(dx, dy)
    if d < hr + pad and d > 1e-6:
        k = (hr + pad) / d
        x, y = hx + dx * k, hy + dy * k
    (ax, ay), (bx, by), tr = torso
    vx, vy = bx - ax, by - ay
    L2 = vx * vx + vy * vy or 1e-6
    u = max(0.0, min(1.0, ((x - ax) * vx + (y - ay) * vy) / L2))
    cx, cy = ax + vx * u, ay + vy * u
    dx, dy = x - cx, y - cy
    d = math.hypot(dx, dy)
    if d < tr + pad and d > 1e-6:
        k = (tr + pad) / d
        x, y = cx + dx * k, cy + dy * k
    return x, y


def scarf_sim(key, t, anchors, head, torso, air, scale, r):
    """Advance the two tails to time t; anchors: [(x, y), (x, y)] in px; head (x, y, r) px; torso ((ax, ay),
    (bx, by), radius) px; air (vx, vy) px/s. Returns the tails' point lists."""
    st = _SIMS.get(key)
    lens = (1.2 * r, 0.95 * r)
    N = 9
    if st is None or t < st["t"] - 1e-6 or t - st["t"] > 0.4:
        st = {"t": t, "tails": [Tail(a, N, L / (N - 1)) for a, L in zip(anchors, lens)]}
        _SIMS[key] = st
        warm = 90                                        # settle the cloth before the first frame
    else:
        warm = 0
    steps = max(1, int(round((t - st["t"]) * 240))) + warm
    dt = 1 / 240
    g = 600.0 * scale                                    # px/s^2 at this scale
    drag = 9.0
    for k in range(steps):
        tt = st["t"] + (k - warm) * dt if k >= warm else st["t"]
        for ti, tl in enumerate(st["tails"]):
            ax, ay = anchors[ti]
            for i in range(1, tl.n):
                x, y = tl.p[i]
                px, py = tl.q[i]
                vx, vy = (x - px) / dt, (y - py) / dt
                fl = math.sin(tt * 11.0 + i * 0.9 + ti * 2.1) * (0.25 + 0.75 * min(1.0, math.hypot(*air) / (60 * scale)))
                axc = -drag * (vx - air[0]) + fl * 140 * scale * (i / tl.n)
                ayc = g - drag * (vy - air[1]) + fl * 60 * scale * (i / tl.n)
                nx, ny = x + (x - px) * 0.995 + axc * dt * dt, y + (y - py) * 0.995 + ayc * dt * dt
                tl.q[i] = (x, y)
                tl.p[i] = (nx, ny)
            tl.p[0] = tl.q[0] = (ax, ay)
            for _ in range(4):
                for i in range(tl.n - 1):                # stretch
                    (x0, y0), (x1, y1) = tl.p[i], tl.p[i + 1]
                    dx, dy = x1 - x0, y1 - y0
                    d = math.hypot(dx, dy) or 1e-6
                    c = (d - tl.seg) / d
                    if i == 0:
                        tl.p[1] = (x1 - dx * c, y1 - dy * c)
                    else:
                        tl.p[i] = (x0 + dx * c * 0.5, y0 + dy * c * 0.5)
                        tl.p[i + 1] = (x1 - dx * c * 0.5, y1 - dy * c * 0.5)
                for i in range(tl.n - 2):                # bending: keep every other particle near 2 segments apart
                    (x0, y0), (x2, y2) = tl.p[i], tl.p[i + 2]
                    dx, dy = x2 - x0, y2 - y0
                    d = math.hypot(dx, dy) or 1e-6
                    if d < tl.seg * 1.85:
                        c = (d - tl.seg * 1.85) / d * 0.25
                        if i > 0:
                            tl.p[i] = (x0 + dx * c, y0 + dy * c)
                        tl.p[i + 2] = (x2 - dx * c, y2 - dy * c)
                for i in range(1, tl.n):
                    tl.p[i] = _collide(tl.p[i][0], tl.p[i][1], head, torso, 0.06 * r)
    st["t"] = t
    return [tl.p for tl in st["tails"]]


def draw_tail(ctx, pts, r, o):
    w = 0.3 * r
    _stroke(ctx, pts, w + 2 * o, INK)
    _stroke(ctx, pts, w, KNIT)
    n = len(pts)
    for j in (n // 3, 2 * n // 3):
        if j + 1 < n:
            _stroke(ctx, [pts[j], pts[j + 1]], w, KNIT_STRIPE)
    fx, fy = pts[-1]
    px, py = pts[-2]
    dx, dy = fx - px, fy - py
    d = math.hypot(dx, dy) or 1e-6
    ux, uy = dx / d, dy / d
    for f in (-1, 0, 1):
        bx, by = fx - uy * f * w * 0.3, fy + ux * f * w * 0.3
        _stroke(ctx, [(bx, by), (bx + ux * 0.13 * r, by + uy * 0.13 * r)], max(0.7, w * 0.12), KNIT_STRIPE)
