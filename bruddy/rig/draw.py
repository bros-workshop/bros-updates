"""Reference renderer for Bruddy (pycairo), round 2: the soft, rounded body.

draw_bruddy(ctx, pose, deck, ox, oy, scale, facing) paints one frame with the
clip anchor at pixel (ox, oy). scale = px per rig unit (1.0 = default size).
Limbs are thick round-capped strokes (outline, lavender shade, white light),
hands are mittens, feet are rounded ovals, the torso is a capsule that
squashes and stretches. The same primitives port to Cairo-in-C or a GPU.
"""
from __future__ import annotations

import math
import os
import sys

import cairo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "heads"))

import rig  # noqa: E402
import heads  # noqa: E402
import props  # noqa: E402
import overlay  # noqa: E402


def hexrgb(h, a=1.0):
    h = h.lstrip("#")
    if len(h) == 8:
        a = a * int(h[6:8], 16) / 255
    return (int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, a)


class Frame:
    """Maps rig units to pixels. `pf` (the pose's facing channel) mirrors about
    the pelvis x `rx`, so turning around does not teleport him."""

    def __init__(self, ox, oy, scale, facing, pf=1.0, rx=0.0):
        self.ox, self.oy, self.s, self.f, self.pf, self.rx = ox, oy, scale, facing, pf, rx

    def __call__(self, p):
        x = p[0] if self.pf > 0 else 2 * self.rx - p[0]
        return (self.ox + self.f * x * self.s, self.oy - p[1] * self.s)


def _seg(ctx, a, b):
    ctx.move_to(*a)
    ctx.line_to(*b)


class Pen:
    """Stroke widths for the current body at the current scale (with floors so
    he stays solid when drawn small)."""

    def __init__(self, bp, scale, sprout):
        W = bp["widths"]
        k = max(0.0, min(1.0, sprout)) ** 0.6
        self.k = k
        self.o = max(W["outline"] * scale, 1.0) * (0.4 + 0.6 * k)

        def w(name, floor=2.0):
            return max(W[name] * scale, floor) * k
        self.torso = w("torso", 3.0)
        self.uarm, self.farm = w("upper_arm"), w("forearm")
        self.thigh, self.shin = w("thigh"), w("shin")
        self.hand = max(W["hand_r"] * scale, 1.6) * k
        self.foot = max(W["foot_w"] * scale, 2.0) * k
        self.foot_len = bp["lengths"]["foot"] * scale * k


def _limb_pass(ctx, segs, which, cols, o, light_off):
    """segs: [(a, b, width)]. which: 'outline' | 'shade' | 'light'."""
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    for a, b, w in segs:
        if which == "outline":
            ctx.set_line_width(w + 2 * o)
            ctx.set_source_rgba(*cols["outline"])
            _seg(ctx, a, b)
        elif which == "shade":
            ctx.set_line_width(w)
            ctx.set_source_rgba(*cols["shade"])
            _seg(ctx, a, b)
        else:
            ctx.set_line_width(w * 0.62)
            ctx.set_source_rgba(*cols["light"])
            dx, dy = light_off(w)
            _seg(ctx, (a[0] + dx, a[1] + dy), (b[0] + dx, b[1] + dy))
        ctx.stroke()


def _blob(ctx, c, rx, ry, ang, cols, o, which, light_off):
    ctx.save()
    ctx.translate(*c)
    ctx.rotate(ang)
    if which == "outline":
        ctx.scale(rx + o, ry + o)
        ctx.arc(0, 0, 1, 0, 2 * math.pi)
        ctx.restore()
        ctx.set_source_rgba(*cols["outline"])
        ctx.fill()
        return
    if which == "shade":
        ctx.scale(rx, ry)
        ctx.arc(0, 0, 1, 0, 2 * math.pi)
        ctx.restore()
        ctx.set_source_rgba(*cols["shade"])
        ctx.fill()
        return
    ctx.restore()
    dx, dy = light_off(min(rx, ry) * 2)
    ctx.save()
    ctx.translate(c[0] + dx * 0.7, c[1] + dy * 0.7)
    ctx.rotate(ang)
    ctx.scale(rx * 0.7, ry * 0.66)
    ctx.arc(0, 0, 1, 0, 2 * math.pi)
    ctx.restore()
    ctx.set_source_rgba(*cols["light"])
    ctx.fill()


def draw_bruddy(ctx, pose, deck, ox, oy, scale=1.0, facing=1, t=None, period=4.8,
                head_opts=None, clip=None, clip_t=0.0, trail=None, bp=None, bounds=None, outfit=None,
                figure=None, solved=None):
    """outfit: None or {"kind": "hoodie", "hood": "up" | "down", "trim": [rgba, ...]} (feasibility study)."""
    bp = bp or rig.body()
    C = rig.SKELETON["colors"]
    B = solved or rig.solve(pose, bp)
    pf = 1.0 if pose.get("facing", 1.0) >= 0 else -1.0
    F = Frame(ox, oy, scale, facing, pf, B.pelvis[0])
    facing = facing * pf
    pen = Pen(bp, scale, B.sprout)
    near = {"outline": hexrgb(C["outline"]), "shade": hexrgb(C["shade"]), "light": hexrgb(C["body"])}
    farc = {"outline": hexrgb(C["outline"]), "shade": hexrgb(C["far_shade"]), "light": hexrgb(C["far_body"])}
    t = pose.get("_time", 0.0) if t is None else t
    vel = pose.get("_vel", (0.0, 0.0))
    vel_px = (vel[0] * scale * facing, -vel[1] * scale)
    pal = heads.palette(deck)
    st = heads.style_for(deck, head_opts)

    # the light comes from up and slightly in front of him
    def light_off(w):
        return (0.09 * w * facing, -0.17 * w)

    active = clip.props_at(clip_t) if clip else []
    held = {"hand_n": [], "hand_f": [], "ground": []}
    for pr in active:
        held.setdefault(pr.get("attach", "hand_n"), []).append(pr)

    if trail:
        _trail(ctx, trail, pal)

    body_on = B.sprout > 0.05
    projected = pose.get("body_turn") is not None
    frontal = projected and pose["body_turn"] < .10
    near_side, far_side = ("f", "n") if projected else ("n", "f")


    def arm_segs(side):
        s, e, h = F(getattr(B, "shoulder_" + side)), F(getattr(B, "elbow_" + side)), F(getattr(B, "hand_" + side))
        return [(s, e, pen.uarm), (e, h, pen.farm)], h, e

    def leg_segs(side):
        hp, k, a = F(getattr(B, "hip_" + side)), F(getattr(B, "knee_" + side)), F(getattr(B, "ankle_" + side))
        toe = F(getattr(B, "toe_" + side))
        return [(hp, k, pen.thigh), (k, a, pen.shin)], a, toe

    def foot_geom(a, toe):
        ang = math.atan2(toe[1] - a[1], toe[0] - a[0])
        L = math.hypot(toe[0] - a[0], toe[1] - a[1])
        c = (a[0] + (toe[0] - a[0]) * 0.55, a[1] + (toe[1] - a[1]) * 0.55 - pen.foot * 0.08)
        return c, max(pen.foot * 0.62, L * 0.62 + pen.foot * 0.3), pen.foot * 0.5, ang

    def draw_arm(side, cols):
        segs, h, e = arm_segs(side)
        ang = math.atan2(h[1] - e[1], h[0] - e[0])
        for which in ("outline", "shade", "light"):
            _limb_pass(ctx, segs, which, cols, pen.o, light_off)
            if projected:
                thumb = (h[0] + facing * (1 if side == "f" else -1) * pen.hand * .66,
                         h[1] - pen.hand * .26)
                _blob(ctx, thumb, pen.hand * .58, pen.hand * .48, ang, cols, pen.o, which, light_off)
            _blob(ctx, h, pen.hand, pen.hand * 0.92, ang, cols, pen.o, which, light_off)

    def draw_leg(side, cols, passes=("outline", "shade", "light")):
        segs, a, toe = leg_segs(side)
        fc, frx, fry, fang = foot_geom(a, toe)
        for which in passes:
            _limb_pass(ctx, segs, which, cols, pen.o, light_off)
            _blob(ctx, fc, frx, fry, fang, cols, pen.o, which, light_off)

    def torso_pts():
        P, Ct = B.pelvis, B.chest
        dx, dy = Ct[0] - P[0], Ct[1] - P[1]
        L = max(1e-6, math.hypot(dx, dy))
        ux, uy = dx / L, dy / L
        tw = B.torso_w
        lo = (P[0] + ux * tw * 0.42, P[1] + uy * tw * 0.42)
        hi = (Ct[0] - ux * tw * 0.3, Ct[1] - uy * tw * 0.3)
        if L < tw * 0.75:   # very squashed: keep a little capsule
            m = ((P[0] + Ct[0]) / 2, (P[1] + Ct[1]) / 2)
            lo, hi = (m[0] - ux * 0.5, m[1] - uy * 0.5), (m[0] + ux * 0.5, m[1] + uy * 0.5)
        return F(lo), F(hi), max(pen.torso, B.torso_w * scale * pen.k)

    def props_for(slot, layer):
        for pr in held.get(slot, []):
            if pr.get("layer", "front") != layer:
                continue
            if slot == "ground":
                pos = F(tuple(pr.get("at", (0, 0))))
                ang = 0.0
            else:
                side = slot[-1]
                pos = F(getattr(B, "hand_" + side))
                he = F(getattr(B, "elbow_" + side))
                ang = math.degrees(math.atan2(pos[1] - he[1], pos[0] - he[0]))
            params = dict(pr.get("params", {}))
            for pk, keys in pr.get("params_keys", {}).items():
                params[pk] = _keyed(keys, clip_t)
            # a held prop tucks away with his body; a prop standing on the ground stays its own size
            k = 1.0 if slot == "ground" else min(1.0, max(B.sprout, 0.0))
            props.draw(ctx, pr["prop"], pos, ang, scale * k, facing, pal, t, params, pose)

    props_for("ground", "back")
    r_px = B.head_r * scale
    H = F(B.head)
    head_args = (deck, H, r_px, B.head_rot, t, vel_px, facing, B.turn, pose)
    head_kw = dict(period=period, squash=pose.get("squash", 1.0), opts=head_opts or {})
    def decorations(mic):
        if clip:
            for ev in clip.events:
                age = clip_t - ev["t"]
                if 0 <= age <= ev.get("len", 0.5):
                    fx(ctx, ev, age / ev.get("len", 0.5), F, B, scale, pal)
            for m in clip.marks:
                age = clip_t - m["t"]
                if 0 <= age <= m.get("len", 0.6):
                    x, y = mark_pos(m, F, B, scale, facing)
                    overlay.draw_mark(ctx, m, age / m.get("len", 0.6), x, y, r_px, facing, clip_t)
            for sp in clip.speech:
                age = clip_t - sp["t"]
                if 0 <= age <= sp.get("len", 2.0):
                    top = H[1] - r_px * 1.15
                    # on a headset deck the bubble's tail comes from the mic
                    overlay.draw_bubble(ctx, sp["text"], age / sp.get("len", 2.0), mic if mic is not None else H[0], top, r_px,
                                        hexrgb(pal["accent"]), bounds)

    if figure is not None:
        for slot in ("hand_f", "hand_n"):
            props_for(slot, "back")
        ctx.set_source_surface(figure)
        ctx.paint()
        for slot in ("hand_f", "hand_n", "ground"):
            props_for(slot, "front")
        decorations(None)
        return B

    # the effect behind everything (it streams behind him)
    heads.draw(ctx, *head_args, parts=("back",), **head_kw)
    ofit = outfit if (outfit and B.sprout > 0.6) else None
    kind = ofit.get("kind", "hoodie") if ofit else None
    up = False
    if ofit:
        import outfit as OF
        trim = ofit.get("trim")
        up = kind == "hoodie" and ofit.get("hood", "down") == "up"
        if up:
            OF.hood_back(ctx, H, r_px, F(B.chest), True, pen.o, facing, trim)

        def sleeve(side):
            OF.sleeve(ctx, F(getattr(B, "shoulder_" + side)), F(getattr(B, "elbow_" + side)), F(getattr(B, "hand_" + side)),
                      pen.uarm, pen.o, scale, trim)
    if body_on:
        props_for("hand_f", "back")
        if kind == "scarf":
            lo_, hi_, tw_ = torso_pts()
            # round 6: cloth. Tails hang from two points at the back of the wrap; the air streams past him on
            # in-place loops (the engine moves him by the clip's travel)
            nk = F(B.neck)
            back = -facing
            anchors = [(nk[0] + back * 0.42 * r_px, nk[1] + 0.55 * r_px), (nk[0] + back * 0.28 * r_px, nk[1] + 0.6 * r_px)]
            air = (0.0, 0.0)
            if clip is not None and clip.loop and clip.travel[0]:
                air = (-clip.travel[0] / clip.duration * rig.body_k()[0] * scale * facing, 0.0)
            key = (id(clip) if clip is not None else "still", round(ox), round(oy))
            tails = OF.scarf_sim(key, t if clip is None else clip_t,
                                 anchors, (H[0], H[1], r_px * 0.98), (lo_, hi_, tw_ * 0.5), air, scale, r_px)
            for tp in reversed(tails):
                OF.draw_tail(ctx, tp, r_px, pen.o)
        if kind == "hoodie" and not up:
            OF.hood_back(ctx, H, r_px, F(B.chest), False, pen.o, facing, trim)
        if not frontal:
            draw_arm(far_side, farc)
        if kind == "hoodie":
            sleeve("f")
        props_for("hand_f", "front")
        draw_leg(far_side, near if frontal else farc)
        lo, hi, tw = torso_pts()
        # torso outline, near leg, then torso fill over the leg's root: a clean join
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        ctx.set_line_width(tw + 2 * pen.o)
        ctx.set_source_rgba(*near["outline"])
        _seg(ctx, lo, hi)
        ctx.stroke()
        draw_leg(near_side, near)
        _limb_pass(ctx, [(lo, hi, tw)], "shade", near, pen.o, light_off)
        _limb_pass(ctx, [(lo, hi, tw)], "light", near, pen.o, light_off)
        if projected:
            shoulders = [(F(B.shoulder_f), F(B.shoulder_n), tw * .73)]
            for which in ("outline", "shade", "light"):
                _limb_pass(ctx, shoulders, which, near, pen.o, light_off)
            if frontal:
                draw_arm(far_side, near)
            draw_arm(near_side, near)
        if kind == "hoodie":
            OF.body(ctx, lo, hi, tw, pen.o, scale, trim, facing)

        props_for("hand_n", "back")
    ear = (st["style"] in ("mullet",) and not (head_opts or {}).get("no_earpiece")) or kind == "headset"
    yaw = facing * B.turn * 90.0
    roll = facing * (B.head_rot)
    if ear:
        heads.draw_earpiece(ctx, H, r_px, yaw, roll, "back")
    heads.draw(ctx, *head_args, parts=("live", "front"), **head_kw)
    if ear:
        heads.draw_earpiece(ctx, H, r_px, yaw, roll, "front")
    if ofit and up:
        OF.hood_front(ctx, H, r_px, pen.o, facing)
    if kind == "scarf" and body_on:
        # tails first (they hang off his back, past the torso), then the wrap on his shoulders, in front of the
        # head's lower edge (big effect heads cover the neck)
        lo_, hi_, tw_ = torso_pts()
        OF.scarf_wrap(ctx, F(B.neck), hi_, r_px, tw_, pen.o, facing)
    mic = None
    if ear:
        g_ = heads.earpiece_geom(r_px, yaw, roll)
        mic = H[0] + g_[0] * 0.6 + g_[3] * 0.4
    # phone light on the face
    for slot in ("hand_n", "hand_f"):
        for pr in held.get(slot, []):
            if pr["prop"] == "phone" and pr.get("params", {}).get("light_face", True):
                hp = F(getattr(B, "hand_" + slot[-1]))
                g = cairo.RadialGradient(hp[0], hp[1], 0, hp[0], hp[1], r_px * 1.5)
                c = hexrgb(pal["accent"])
                g.add_color_stop_rgba(0, c[0], c[1], c[2], 0.32)
                g.add_color_stop_rgba(1, c[0], c[1], c[2], 0.0)
                ctx.save()
                ctx.arc(H[0], H[1], r_px * 0.98, 0, 2 * math.pi)
                ctx.clip()
                ctx.set_source(g)
                ctx.paint()
                ctx.restore()
    if body_on:
        if not projected:
            draw_arm(near_side, near)
        if kind == "hoodie":
            sleeve("n")
        if st["style"] == "tie":
            lo, hi, tw = torso_pts()
            _necktie(ctx, lo, hi, tw, pen.o)
        props_for("hand_n", "front")
    props_for("ground", "front")
    decorations(mic)
    return B


def mark_pos(m, F, B, scale, facing):
    at = m.get("at", "head")
    r = B.head_r
    if at == "head":
        base = B.head
    elif at == "feet":
        base = ((B.ankle_n[0] + B.ankle_f[0]) / 2, 0.0)
    elif at in ("hand_n", "hand_f", "pelvis", "chest"):
        base = getattr(B, at)
    else:
        base = tuple(at)
    return F((base[0] + m.get("dx", 0.0) * r, base[1] + m.get("dy", 0.0) * r))


def _necktie(ctx, lo, hi, tw, o):
    # a small gray tie down the front of the capsule (Business alternative)
    top = (hi[0] + (lo[0] - hi[0]) * 0.02, hi[1] + (lo[1] - hi[1]) * 0.02)
    bot = (hi[0] + (lo[0] - hi[0]) * 0.75, hi[1] + (lo[1] - hi[1]) * 0.75)
    w = tw * 0.24
    ctx.move_to(top[0] - w * 0.6, top[1])
    ctx.line_to(top[0] + w * 0.6, top[1])
    ctx.line_to(bot[0] + w, bot[1] - w)
    ctx.line_to(bot[0], bot[1] + w * 0.6)
    ctx.line_to(bot[0] - w, bot[1] - w)
    ctx.close_path()
    ctx.set_source_rgba(0.04, 0.04, 0.05, 1)
    ctx.set_line_width(o * 1.2)
    ctx.stroke_preserve()
    ctx.set_source_rgba(*hexrgb("#7a7a7a"))
    ctx.fill()


def _keyed(keys, t):
    if t <= keys[0][0]:
        return keys[0][1]
    for (t0, v0), (t1, v1) in zip(keys, keys[1:]):
        if t0 <= t <= t1:
            return v0 + (v1 - v0) * ((t - t0) / max(1e-6, t1 - t0))
    return keys[-1][1]


def _trail(ctx, trail, pal):
    """Fading copies of the head's glow along its recent path (the tucked flight)."""
    rb = pal.get("rainbow", ["#ffffff"])
    n = len(trail)
    for i, (x, y, r) in enumerate(trail):
        a = 0.05 + 0.2 * (i + 1) / n
        c = hexrgb(rb[i % len(rb)])
        ctx.arc(x, y, r * (0.45 + 0.45 * (i + 1) / n), 0, 2 * math.pi)
        ctx.set_source_rgba(c[0], c[1], c[2], a)
        ctx.fill()


def fx(ctx, ev, u, F, B, scale, pal):
    """One-shot flourishes: 'sparkle' (stars pop around the head), 'ring' (a neon ring on the ground)."""
    kind = ev["fx"]
    rb = [hexrgb(c) for c in pal.get("rainbow", [pal["accent"]])]
    if kind == "sparkle":
        H = F(B.head)
        r = B.head_r * scale
        for i, (ang, dist, sz) in enumerate(((-60, 1.6, 0.4), (40, 1.75, 0.3))):
            a = math.radians(ang)
            k = math.sin(min(1.0, u * 1.15) * math.pi)
            x = H[0] + math.sin(a) * r * dist * (0.85 + 0.25 * u)
            y = H[1] - math.cos(a) * r * dist * (0.85 + 0.25 * u)
            s = r * sz * k
            if s <= 0.2:
                continue
            overlay._star(ctx, x, y, s, 4, 0.25)
            c = rb[(i * 2) % len(rb)]
            ctx.set_source_rgba(*tuple(a_ + (1 - a_) * 0.45 for a_ in c[:3]), 1)
            ctx.fill()
    elif kind == "ring":
        at = ev.get("at", [0, 0])
        x, y = F((B.pelvis[0], at[1]))
        rr = (6 + 24 * (1 - (1 - u) ** 2)) * scale
        a = (1 - u) ** 1.5
        n = len(rb)
        ctx.set_line_width(max(1.2, 1.5 * scale))
        for i in range(n):
            ctx.save()
            ctx.translate(x, y)
            ctx.scale(rr, rr * 0.22)
            ctx.arc(0, 0, 1, 2 * math.pi * i / n, 2 * math.pi * (i + 1) / n + 0.02)
            ctx.restore()
            c = rb[i]
            ctx.set_source_rgba(c[0], c[1], c[2], a)
            ctx.stroke()


# ---------------------------------------------------------------- helpers for tools

def new_surface(w, h):
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    return s, cairo.Context(s)


def surface_to_pil(s):
    import numpy as np
    from PIL import Image
    s.flush()
    w, h = s.get_width(), s.get_height()
    buf = np.ndarray((h, s.get_stride() // 4, 4), np.uint8, s.get_data())[:, :w]
    a = buf[..., 3:4].astype(np.float32)
    rgb = buf[..., 2::-1].astype(np.float32)
    with np.errstate(divide="ignore", invalid="ignore"):
        rgb = np.where(a > 0, rgb * 255.0 / np.maximum(a, 1), 0)
    out = np.concatenate([rgb, a], axis=2).clip(0, 255).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def pil_to_surface(img):
    import numpy as np
    img = img.convert("RGBA")
    w, h = img.size
    a = np.asarray(img).astype(np.float32)
    al = a[..., 3:4] / 255.0
    bgra = np.concatenate([a[..., 2::-1] * al, a[..., 3:4]], axis=2).astype(np.uint8)
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    stride = s.get_stride()
    data = np.ndarray((h, stride // 4, 4), np.uint8, s.get_data())
    data[:, :w] = bgra
    s.mark_dirty()
    return s
