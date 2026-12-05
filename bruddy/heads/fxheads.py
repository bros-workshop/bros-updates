"""Effect heads (round 4): the head IS the deck's effect, and THE FACE IS MADE OF THE EFFECT.

The face language (heads._eye: open, half, closed, happy, wide, squint, flat, dizzy, focus, suave,
plus the rare mouth) is rendered every frame into a soft MASK in head space (eye_mask). No head
draws eyes on top of itself; each effect reads the mask as an input to its own material:

  Hellfire     the flame parts around two dark hollows (or burns two white-hot cores); licks cross them
  Dry Ice      the fog clears into two hollows lit at the rim by the aurora, drifting and re-forming
  Hackerman    the mask lights glyph pixels on the code grid: the eyes are phosphor code
  Golden Era   inside the neon ring is smoked glass (what is behind, blurred and tinted); the eyes are
               neon light pooled in the glass, Plasma billowing around the ring
  Sunset/ADHD  the eyes are in the bands: a dark visor band opens awake (sunglasses), the cap when sleepy
  Zalgo        prism glass: color planes split around block eyes that drop frames and re-form
  Business     the one solid head (heads.Mullet); an alternative hides the eyes as glints under the fringe

Space: head-local, 1 unit = head radius r; fields use X forward, Y up; cairo drawing uses y down.
Every head keeps its mass within about 1.05 r of the stable center; the effect streams well beyond it.
heads/SPECS.md maps each head onto the real fluid effect.
"""
from __future__ import annotations

import math

import cairo
import numpy as np

TAU = 2 * math.pi

# ---------------------------------------------------------------- noise and helpers

_rng = np.random.default_rng(1234)
_G = _rng.random((64, 64)).astype(np.float32)


def vnoise(x, y):
    xi = np.floor(x).astype(np.int32)
    yi = np.floor(y).astype(np.int32)
    xf = x - xi
    yf = y - yi
    xf = xf * xf * (3 - 2 * xf)
    yf = yf * yf * (3 - 2 * yf)
    x0, y0 = xi & 63, yi & 63
    x1, y1 = (x0 + 1) & 63, (y0 + 1) & 63
    a, b, c, d = _G[y0, x0], _G[y0, x1], _G[y1, x0], _G[y1, x1]
    top = a + (b - a) * xf
    return top + ((c + (d - c) * xf) - top) * yf


def fbm(x, y, oct=3):
    s, amp, tot = 0.0, 0.5, 0.0
    for i in range(oct):
        s = s + amp * vnoise(x + 17.3 * i, y + 31.7 * i)
        tot += amp
        x, y = x * 2.03, y * 2.03
        amp *= 0.5
    return s / tot


def sstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def hexrgb(h):
    h = h.lstrip("#")
    return np.array([int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)], np.float32) / 255.0


def ramp(stops, v):
    v = np.clip(v, stops[0][0], stops[-1][0])
    out = np.zeros(v.shape + (3,), np.float32)
    for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
        m = (v >= p0) & (v <= p1)
        if not m.any():
            continue
        u = ((v[m] - p0) / max(1e-6, p1 - p0))[:, None]
        out[m] = c0 + (c1 - c0) * u
    return out


def h_(i):
    i = (int(i) * 2654435761) & 0xFFFFFFFF
    i ^= i >> 15
    return (i * 2246822519 & 0xFFFFFFFF) / 4294967296.0


def blur(a, k):
    """Box blur, radius k px, two passes (close to a small gaussian)."""
    k = int(max(1, round(k)))
    for _ in range(2):
        for ax in (0, 1):
            c = np.cumsum(np.pad(a, [(k + 1, k)] if a.ndim == 1 else
                                 ([(k + 1, k), (0, 0)] + [(0, 0)] * (a.ndim - 2) if ax == 0 else
                                  [(0, 0), (k + 1, k)] + [(0, 0)] * (a.ndim - 2)), mode="edge"), axis=ax)
            if ax == 0:
                a = (c[2 * k + 1:] - c[:-2 * k - 1]) / (2 * k + 1)
            else:
                a = (c[:, 2 * k + 1:] - c[:, :-2 * k - 1]) / (2 * k + 1)
    return a


_grid_cache: dict = {}


def grid(r_px, box):
    key = (round(r_px, 2), box)
    if key not in _grid_cache:
        x0, x1, y0, y1 = box
        w = int(math.ceil((x1 - x0) * r_px))
        h = int(math.ceil((y1 - y0) * r_px))
        xs = x0 + (np.arange(w, dtype=np.float32) + 0.5) / r_px
        ys = y1 - (np.arange(h, dtype=np.float32) + 0.5) / r_px
        X, Y = np.meshgrid(xs, ys)
        _grid_cache[key] = (X, Y, w, h)
        if len(_grid_cache) > 64:
            _grid_cache.pop(next(iter(_grid_cache)))
    return _grid_cache[key]


def boxfade(X, Y, box, m=0.45):
    """Fade a field to zero at its box edges, so streaming wisps never end in a hard cut."""
    x0, x1, y0, y1 = box
    return (sstep(x0, x0 + m, X) * sstep(x1, x1 - m, X) * sstep(y0, y0 + m, Y) * sstep(y1, y1 - m, Y))


def to_surface(rgb, alpha):
    h, w = alpha.shape
    a = np.clip(alpha, 0, 1)[..., None]
    pm = np.clip(rgb, 0, 1) * a
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    buf = np.ndarray((h, s.get_stride() // 4, 4), np.uint8, s.get_data())
    buf[:, :w, 0] = (pm[..., 2] * 255).astype(np.uint8)
    buf[:, :w, 1] = (pm[..., 1] * 255).astype(np.uint8)
    buf[:, :w, 2] = (pm[..., 0] * 255).astype(np.uint8)
    buf[:, :w, 3] = (a[..., 0] * 255).astype(np.uint8)
    s.mark_dirty()
    return s


def paint_field(ctx, surf, r_px, box, squash=1.0, op=None):
    x0, x1, y0, y1 = box
    ctx.save()
    ctx.scale(1.0 / math.sqrt(squash), squash)
    ctx.set_source_surface(surf, x0 * r_px, -y1 * r_px)
    if op is not None:
        ctx.set_operator(op)
    ctx.paint()
    ctx.restore()


def halo(ctx, x, y, r0, r1, col, a):
    if a <= 0.01:
        return
    g = cairo.RadialGradient(x, y, r0, x, y, r1)
    g.add_color_stop_rgba(0, float(col[0]), float(col[1]), float(col[2]), a)
    g.add_color_stop_rgba(1, float(col[0]), float(col[1]), float(col[2]), 0)
    ctx.set_source(g)
    ctx.arc(x, y, r1, 0, TAU)
    ctx.fill()


def backdrop(ctx, r, a=0.3, rad=1.3):
    """A faint dark bloom under the head mass: separates any head from a busy wallpaper."""
    halo(ctx, 0, 0, r * 0.4, r * rad, (0.02, 0.01, 0.04), a)


# ---------------------------------------------------------------- the face as a mask

AWAKE = ("open", "wide", "happy", "squint", "flat", "dizzy", "focus", "suave")


def eye_mask(g, box, dx=0.0, dy=0.0, grow=0.0, block=False, quant=0.0, mouth=True, size=1.0, catch=False, sleep_lids=True):
    """The face language rendered into a mask over the field grid (values 0..1, row 0 = top).
    dx, dy (head units) nudge the face; grow (px) fattens the shapes; quant (px) snaps to pixels."""
    from heads import _eye, eye_layout
    r = g.r
    X, Y, w, h = grid(r, box)
    x0, x1, y0, y1 = box
    surf = cairo.ImageSurface(cairo.FORMAT_A8, w, h)
    c = cairo.Context(surf)
    c.translate(-x0 * r, y1 * r)
    c.rotate(math.radians(g.rot) * 0.7)
    c.translate(dx * r, -dy * r)
    pose = g.pose
    eyes = pose.get("eyes", "open")
    lid = float(pose.get("lid", 0.0))
    # round 6: sleepiness is the lid coming down in stages (the head's material covers the eye from above);
    # excitement widens the eyes a little
    if sleep_lids and eyes in ("open", "half", "wide", "focus", "suave", "happy") and g.sleep > 0.1:
        lid = max(lid, min(0.9, (g.sleep - 0.1) * 1.15))
        if eyes == "happy":
            eyes = "open"
    size = size * (1 + 0.12 * g.excite)
    gx, gy = float(pose.get("gaze_x", 0.0)), float(pose.get("gaze_y", 0.0))
    cx, cy, sp, ew, eh = eye_layout(r, g.turn, gx, gy)
    sp, ew, eh = sp * (0.15 + 0.85 * size), ew * size * (0.85 + 0.15 / size), eh * size   # spread with size: they must stay two
    lw = max(0.12 * r, 1.3) * size + 2 * grow
    for side in (1, -1):
        kk = 1.0 if side == 1 else 1 - 0.3 * g.turn
        _eye(c, eyes, cx + side * sp / 2, cy, ew * kk + 2 * grow, eh * (1 if side == 1 else 1 - 0.08 * g.turn) + 2 * grow,
             lid, lw, (1, 1, 1, 1), block, side, 0.0)
    if catch and eyes in ("open", "wide", "focus", "suave", "half") and lid < 0.6:
        # a catchlight carved out of each eye (the effect's own light shows through it)
        c.set_operator(cairo.OPERATOR_CLEAR)
        for side in (1, -1):
            kk = 1.0 if side == 1 else 1 - 0.3 * g.turn
            ex = cx + side * sp / 2 + ew * kk * 0.18
            ey = cy - eh * 0.2 + lid * eh * 0.5
            c.arc(ex, ey, ew * kk * (0.2 + 0.08 * g.excite), 0, TAU)
            c.fill()
        c.set_operator(cairo.OPERATOR_OVER)
    m = pose.get("mouth", "none")
    if mouth and m != "none":
        mx, my = cx + 0.02 * r, cy + 0.46 * r
        c.set_line_width(lw * 0.85)
        c.set_line_cap(cairo.LINE_CAP_ROUND)
        c.set_source_rgba(1, 1, 1, 1)
        if m in ("o", "yawn"):
            c.save()
            c.translate(mx, my + 0.04 * r)
            c.scale(0.1 * r + grow, (0.13 if m == "o" else 0.2) * r + grow)
            c.arc(0, 0, 1, 0, TAU)
            c.restore()
            c.fill()
        elif m == "smile":
            c.arc(mx, my - 0.12 * r, 0.15 * r, math.radians(30), math.radians(150))
            c.stroke()
        elif m == "flat":
            c.move_to(mx - 0.09 * r, my)
            c.line_to(mx + 0.09 * r, my)
            c.stroke()
    surf.flush()
    a = np.ndarray((h, surf.get_stride()), np.uint8, surf.get_data())[:, :w].astype(np.float32) / 255.0
    if quant > 1.0:
        q = int(round(quant))
        hh, ww = (h // q) * q, (w // q) * q
        blk = a[:hh, :ww].reshape(hh // q, q, ww // q, q).mean(axis=(1, 3))
        blk = (blk > 0.42).astype(np.float32)
        out = np.zeros_like(a)
        out[:hh, :ww] = np.repeat(np.repeat(blk, q, 0), q, 1)
        a = out
    return a


def eye_center(g):
    from heads import eye_layout
    gx, gy = float(g.pose.get("gaze_x", 0.0)), float(g.pose.get("gaze_y", 0.0))
    cx, cy, sp, ew, eh = eye_layout(g.r, g.turn, gx, gy)
    return cx / g.r, -cy / g.r, sp / g.r, eh / g.r   # head units, Y up


def grab_backdrop(ctx, r, rad):
    """The pixels already painted under the head (device space), as float RGB, with the device box.
    This is what the real compositor's blur pass gives a smoked-glass surface."""
    target = ctx.get_target()
    pts = [ctx.user_to_device(x * r * rad, y * r * rad) for x in (-1, 1) for y in (-1, 1)]
    x0 = int(math.floor(min(p[0] for p in pts))) - 2
    y0 = int(math.floor(min(p[1] for p in pts))) - 2
    x1 = int(math.ceil(max(p[0] for p in pts))) + 2
    y1 = int(math.ceil(max(p[1] for p in pts))) + 2
    W, H = target.get_width(), target.get_height()
    cx0, cy0, cx1, cy1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    if cx1 <= cx0 or cy1 <= cy0:
        return None
    target.flush()
    buf = np.ndarray((H, target.get_stride() // 4, 4), np.uint8, target.get_data())
    patch = np.zeros((y1 - y0, x1 - x0, 3), np.float32)
    patch[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0] = buf[cy0:cy1, cx0:cx1, 2::-1].astype(np.float32) / 255.0
    return patch, (x0, y0)


def paint_device(ctx, rgb, alpha, origin, clip_path=None):
    """Paint a device-space field at origin, optionally clipped to a path built in user space."""
    ctx.save()
    if clip_path:
        clip_path()
        ctx.clip()
    ctx.identity_matrix()
    ctx.set_source_surface(to_surface(rgb, alpha), origin[0], origin[1])
    ctx.paint()
    ctx.restore()


# ---------------------------------------------------------------- Hellfire

class Motion:
    """The head's recent path, in head radii, world frame (Y up), from pose["_hhist"] (rig.Animator).
    Effects place parcels in the world from it, so motion is rebuilt, never a skew of a resting field."""

    def __init__(self, g):
        h = g.pose.get("_hhist")
        hr = float(g.pose.get("_hr", 1.0)) or 1.0
        self.t = g.pose.get("_time", g.clk.t)
        if not h:
            h = [(self.t - 1.0, 0.0, 0.0, 1.0), (self.t, 0.0, 0.0, 1.0)]
        self.T = np.array([e[0] for e in h], np.float64)
        self.X = np.array([e[1] for e in h], np.float64) / hr
        self.Y = np.array([e[2] for e in h], np.float64) / hr
        self.PF = np.array([e[3] for e in h], np.float64)
        self.now = len(self.T) - 1
        self.pf = float(self.PF[-1])

    def pos(self, t):
        if t <= self.T[0]:
            return float(self.X[0]), float(self.Y[0]), float(self.PF[0])
        if t >= self.T[-1]:
            return float(self.X[-1]), float(self.Y[-1]), float(self.PF[-1])
        x = float(np.interp(t, self.T, self.X))
        y = float(np.interp(t, self.T, self.Y))
        i = int(np.searchsorted(self.T, t))
        return x, y, float(self.PF[min(i, len(self.PF) - 1)])

    def vel(self, t, w=0.06):
        x0, y0, _ = self.pos(t - w)
        x1, y1, _ = self.pos(t)
        return (x1 - x0) / w, (y1 - y0) / w

    def to_local(self, wx, wy):
        hx, hy, pf = self.pos(self.t)
        return (wx - hx) * pf, wy - hy


def parcels(g, mo, rate, life, place, seed=0, max_dist=4.2):
    """Deterministic parcels: parcel i is born at i/rate (jittered), lives `life` (scaled per parcel), and
    `place(i, tb, age, u)` returns (local x, local y, dir x, dir y, size, strength) or None."""
    t = mo.t
    out = []
    n = int(math.ceil(rate * life * 1.4)) + 2
    i0 = int(math.floor(t * rate))
    for k in range(n):
        i = i0 - k
        tb = (i + 0.8 * h_(i * 7 + seed)) / rate
        L = life * (0.75 + 0.5 * h_(i * 13 + seed + 1))
        age = t - tb
        if age < 0 or age >= L:
            continue
        r_ = place(i, tb, age, age / L)
        if r_ is None:
            continue
        if abs(r_[0]) > max_dist or abs(r_[1]) > max_dist:
            continue
        out.append(r_)
    return out


def splat(field, X, Y, box, r_px, x, y, dx, dy, la, lp, amp, noise_seed=None, age=0.0):
    """Add an elongated soft puff (along (dx, dy)) into field, only inside its bounding box; its texture is
    noise in the puff's own coordinates, so it travels with the puff."""
    x0b, x1b, y0b, y1b = box
    rad = max(la, lp) * 2.2
    h, w = field.shape
    c0 = max(0, int((x - rad - x0b) * r_px))
    c1 = min(w, int((x + rad - x0b) * r_px) + 1)
    r0 = max(0, int((y1b - (y + rad)) * r_px))
    r1 = min(h, int((y1b - (y - rad)) * r_px) + 1)
    if c1 <= c0 or r1 <= r0:
        return
    Xs, Ys = X[r0:r1, c0:c1] - x, Y[r0:r1, c0:c1] - y
    along = Xs * dx + Ys * dy
    perp = -Xs * dy + Ys * dx
    q = (along / la) ** 2 + (perp / lp) ** 2
    v = np.exp(-q * 1.6) * amp
    if noise_seed is not None:
        n = fbm(along * 2.6 / max(la, 0.2) + noise_seed * 7.3, perp * 2.6 / max(lp, 0.2) - age * 3.0 + noise_seed, 2)
        v = v * (0.35 + 1.3 * n)
    field[r0:r1, c0:c1] += v


class FireHead:
    """Hellfire's torch as a head, rebuilt for motion (round 5). A stable hot core holds the face upright;
    tongues are gas parcels born at the core's rim and placed in the world from the head's recent path
    (Motion): buoyant, keeping only a little of the head's velocity, their turbulence traveling with
    them (the real effect's solution: "a stop lets the old gas burn out where it is while new gas rises
    straight up. No hinge, no spring"). On the move tongues are born toward the leading side and stream
    off the trailing side, longer with speed; on a reversal the old ones keep going and die while new ones
    grow on the new trailing side. Nothing is resampled sideways, so nothing can tear.
    The face is in the fire: two hollows the flame parts around (or two white-hot cores). Asleep it is a
    bed of embers shaped as his head (see _embers); waking, the embers catch and the flame climbs back."""
    BOX = (-3.4, 3.4, -1.5, 4.2)

    def draw(self, ctx, g):
        r, pal = g.r, g.pal
        e, s, imp = g.excite, g.sleep, g.impact
        mo = Motion(g)
        t = mo.t
        rb = [hexrgb(c) for c in pal["rainbow"]]
        wake = float(sstep(0.97, 0.5, s))      # 1 = awake fire, 0 = embers (a long overlap: the embers catch)
        ember = 1.0 - wake
        if ember > 0.01:
            self._embers(ctx, g, mo, ember)
        if wake < 0.01:
            return
        style = g.opts.get("eyes_style", "hollow")
        X, Y, w, h = grid(r, self.BOX)
        vx, vy = mo.vel(t, 0.1)
        speed = math.hypot(vx, vy)
        lean = max(-1.0, min(1.0, -vx * mo.pf / 4.0))   # the core leans only slightly
        size = (1 + 0.3 * e) * (0.2 + 0.8 * wake) * (1 - 0.35 * s) * (1 - 0.25 * imp)
        H = 2.5 * size
        U = H / 0.55                                     # rise speed, head radii per second
        cx0, cy0 = 0.05 * lean, -0.05
        rr = np.sqrt(((X - cx0) / (1.0 + 0.25 * imp)) ** 2 + ((Y - cy0) / (1.0 - 0.15 * imp)) ** 2)
        tt = t * (1.6 + 1.4 * e)
        nb = fbm(X * 3.0 + 1.0, Y * 2.6 - tt * 1.2, 3)    # upright turbulence: rises, never shears
        core = sstep(1.12, 0.6, rr + (nb - 0.5) * 0.45) * (0.75 + 0.25 * wake)
        gas = np.zeros_like(X)
        carry = 0.2

        def place(i, tb, age, u):
            hx, hy, pfb = mo.pos(tb)
            bvx, bvy = mo.vel(tb, 0.1)
            lead = max(-1.0, min(1.0, bvx * pfb / 3.0))  # + = moving toward his front at birth (local frame)
            th = (h_(i * 3 + 11) - 0.5) * 2.0 * math.radians(105) + math.radians(30) * lead
            rr0 = 0.72 + 0.2 * h_(i * 5 + 2)
            lx0, ly0 = math.sin(th) * rr0 + cx0, math.cos(th) * rr0 + cy0
            sway = 0.12 * math.sin(age * 7.0 + i)
            wx = hx + lx0 * pfb + (carry * bvx) * age + sway
            wy = hy + ly0 + U * age * (0.75 + 0.5 * h_(i * 17)) + carry * bvy * age
            x, y = mo.to_local(wx, wy)
            rvx = (carry * bvx - vx) * mo.pf
            rvy = U + carry * bvy - vy
            m = math.hypot(rvx, rvy) or 1.0
            stretch = min(2.2, m / U)
            la = (0.32 + 0.45 * u) * (0.9 + 0.5 * stretch) * size
            lp = (0.42 - 0.18 * u) * size
            amp = sstep(0.0, 0.12, u) * (1 - u) ** 1.1 * (0.85 + 0.12 * e) * wake
            return (x, y, rvx / m, rvy / m, la, lp, amp, i)

        rate = 38 + 6 * e + 10 * min(1.0, speed / 4)
        for (x, y, dx, dy, la, lp, amp, i) in parcels(g, mo, rate, 0.55 * (1 + 0.25 * e), place, seed=3):
            splat(gas, X, Y, self.BOX, r, x, y, dx, dy, la, lp, amp, noise_seed=h_(i) * 9, age=0.0)
        n3 = fbm(X * 8.0 + 5.0, Y * 5.0 - tt * 3.2, 2)
        heat = core * (1.3 + 0.08 * e) + gas * (1.05 - 0.15 * e)
        heat = heat - (n3 - 0.5) * 0.35 * np.clip(1.2 - core, 0, 1) - 0.1
        heat = heat + 0.22 * np.exp(-((X - 0.12 - cx0) ** 2 + (Y - cy0) ** 2) / 0.3)
        heat = 1.25 * np.tanh(heat / 1.25)      # soft ceiling: excitement makes the fire leap, not blow out white
        # ---- the face, in the fire (on the core, upright)
        M0 = eye_mask(g, self.BOX, dx=cx0, catch=True)
        n2 = fbm(X * 5.0 + 9.0, Y * 3.8 - tt * 2.4, 2)
        M = np.clip(M0 * 1.25 - (n2 - 0.5) * 1.1 * blur(M0, r * 0.05), 0, 1)
        Mb = blur(M, r * 0.09)
        rimz = np.clip(Mb * 1.6 - M, 0, 1)
        cross = sstep(0.58, 0.78, fbm(X * 3.0 + 7.0, Y * 1.6 - tt * 2.2, 2)) * (0.45 + 0.4 * e)
        if style == "core":
            heat = heat - 0.55 * rimz + 1.1 * M
        else:
            heat = heat + (0.35 + 0.35 * e) * rimz - 1.6 * M * (1 - cross)
        stops = [(-0.6, np.array([0.13, 0.02, 0.01], np.float32)), (0.0, rb[0] * 0.35), (0.18, rb[0]), (0.4, rb[1]),
                 (0.62, rb[2]), (0.85, rb[3]), (1.15, rb[4]), (1.45, np.array([1.0, 0.97, 0.86], np.float32))]
        col = ramp(stops, heat)
        alpha = sstep(-0.05, 0.42, heat)
        if style != "core":
            hol = M * (1 - cross) * core
            depth = blur(M, r * 0.05)
            fl = fbm(X * 6.0 + 2.0, Y * 4.0 - tt * 3.0, 2)
            inner = ramp([(0.0, rb[0] * 0.75), (0.5, np.array([0.3, 0.05, 0.02], np.float32)),
                          (1.0, np.array([0.1, 0.015, 0.01], np.float32))], np.clip(depth * 1.3 - (fl - 0.5) * 0.5, 0, 1))
            col = col * (1 - hol[..., None]) + inner * hol[..., None]
            alpha = np.maximum(alpha, hol * 0.9)
        halo(ctx, 0, -0.35 * r, 0.5 * r, (2.0 + 0.5 * e) * r * (0.6 + 0.4 * wake), rb[2], (0.3 + 0.15 * e) * wake)
        backdrop(ctx, r, 0.28 * wake)
        paint_field(ctx, to_surface(col, alpha * boxfade(X, Y, self.BOX) * wake), r, self.BOX, g.sq)
        # embers shed by the tongues: born at the crown, left in the world, drifting up
        def eplace(i, tb, age, u):
            hx, hy, pfb = mo.pos(tb)
            bvx, bvy = mo.vel(tb, 0.1)
            wx = hx + (h_(i) - 0.5) * 1.1 * pfb + carry * bvx * age + 0.15 * math.sin(age * 9 + i)
            wy = hy + 0.8 + U * 0.8 * age
            x, y = mo.to_local(wx, wy)
            return (x, y, 0, 0, 0, 0, math.sin(u * math.pi) * (0.9 - 0.5 * s) * wake, i)
        for (x, y, _, _, _, _, a, i) in parcels(g, mo, 5 + 6 * e, 1.1, eplace, seed=21):
            c = rb[3] if i % 4 else hexrgb(pal.get("accent2", "#3dff7a"))
            ctx.set_source_rgba(float(c[0]), float(c[1]), float(c[2]), a)
            ctx.arc(x * r, -y * r, max(0.06 * r, 0.8), 0, TAU)
            ctx.fill()

    def _embers(self, ctx, g, mo, k):
        """Asleep: a bed of embers banked in the shape of his head, breathing. Charcoal lumps with a crack network;
        slow orange pulses travel through the cracks; a little ash on top; the eyes are two soft ember glows that
        dim and brighten with his breath; now and then a thin curl of smoke. (Vocabulary from Hellfire's scorch
        crust: ember rim, cracks glowing, ash.)"""
        r, pal = g.r, g.pal
        rb = [hexrgb(c) for c in pal["rainbow"]]
        box = (-1.6, 1.6, -1.4, 1.8)
        X, Y, w, h = grid(r, box)
        t = mo.t
        breath = 0.5 + 0.5 * math.sin(TAU * t / 3.6)
        rr = np.sqrt(X ** 2 + ((Y + 0.05) / 0.95) ** 2)
        lumpn = fbm(X * 2.2 + 3.0, Y * 2.2 + 1.0, 3)
        bed = sstep(1.04, 0.94, rr + (lumpn - 0.5) * 0.1)
        # crack network: ridges of noise (|n - 0.5| small), wobbled
        cn = fbm(X * 3.4 + 0.3 * fbm(X * 6 + 2, Y * 6, 2), Y * 3.4 + 7.0, 3)
        crack = sstep(0.085, 0.0, np.abs(cn - 0.5)) * bed
        # pulses traveling through the cracks: a slow wave moving around and up the bed
        wave = 0.5 + 0.5 * np.sin(TAU * (np.arctan2(Y, X) / TAU * 2.0 + Y * 0.6 - t * 0.22))
        glow = crack * (0.35 + 0.75 * wave ** 2) * (0.75 + 0.3 * breath)
        inner = np.exp(-(rr ** 2) / 0.45) * (0.35 + 0.15 * breath)        # banked heat under the crust
        rimg = sstep(0.8, 0.98, rr) * bed * (0.3 + 0.2 * breath)          # the ember rim at the edge
        M = eye_mask(g, box)
        eyes = blur(M, r * 0.13) * 1.8 + M * 0.6
        heat = glow * 1.1 + inner * 0.6 + rimg + eyes * (0.55 + 0.45 * breath)
        char = np.array([0.17, 0.11, 0.1], np.float32) + (lumpn[..., None] - 0.5) * 0.08
        col = char * (1 - np.clip(heat, 0, 1)[..., None]) + ramp(
            [(0.0, rb[0] * 0.6), (0.5, rb[1]), (0.9, rb[3]), (1.3, rb[4])], heat) * np.clip(heat, 0, 1)[..., None]
        ash = sstep(0.66, 0.74, fbm(X * 7.0 + 11.0, Y * 7.0, 2)) * sstep(0.1, 0.6, Y + 0.3) * bed * (1 - crack)
        col = col * (1 - 0.7 * ash[..., None]) + np.array([0.55, 0.52, 0.5], np.float32) * 0.7 * ash[..., None]
        alpha = bed * k
        halo(ctx, 0, 0, 0.5 * r, 1.6 * r, rb[1], (0.12 + 0.08 * breath) * k)
        backdrop(ctx, r, 0.3 * k)
        paint_field(ctx, to_surface(col, alpha), r, box, g.sq)
        # a thin curl of smoke now and then (every ~5 s, lasting ~3 s)
        ph = (t % 5.0) / 3.0
        if ph < 1.0 and k > 0.5:
            a = math.sin(ph * math.pi) * 0.4 * k
            ctx.set_line_cap(cairo.LINE_CAP_ROUND)
            ctx.set_line_width(max(0.06 * r, 0.8))
            x0, y0 = 0.15 * r, -0.95 * r
            ctx.move_to(x0, y0)
            for j in range(1, 12):
                yy = y0 - j * r * 0.13 * (0.6 + ph)
                xx = x0 + math.sin(j * 0.7 + t * 1.3) * r * 0.12 * (j / 12) - j * r * 0.02
                ctx.line_to(xx, yy)
            ctx.set_source_rgba(0.7, 0.68, 0.72, a)
            ctx.stroke()


# ---------------------------------------------------------------- Hyperborea: Dry Ice

class FogHead:
    """Dry Ice in its aurora colors, as a head. The eyes are clearings in the fog: the fog thins away
    into two hollows whose rims catch the aurora light; they drift a little and their edges re-form
    with the fog; half-lidded is fog settling over them; a blink is the fog closing."""
    BOX = (-3.4, 2.0, -2.5, 2.1)

    def draw(self, ctx, g):
        r, pal = g.r, g.pal
        e, s, imp, th = g.excite, g.sleep, g.impact, g.think
        X, Y, w, h = grid(r, self.BOX)
        t = g.clk.t
        drift = (0.25 + 0.5 * e - 0.15 * s) * (1 - 0.6 * th)
        ang = TAU * g.clk.frac(0.05) * th
        ca, sa = math.cos(ang), math.sin(ang)
        Xr, Yr = X * ca - Y * sa, X * sa + Y * ca
        rr = np.sqrt(X ** 2 + (Y * 1.05) ** 2)
        R = (1.0 + 0.28 * imp + 0.03 * math.sin(TAU * g.clk.frac(0.28))) * (1 - 0.06 * s)
        n = fbm(Xr * 1.8 + t * drift * 0.7, Yr * 1.8 - t * drift * 0.4, 3)
        dens = sstep(R + 0.35, R - 0.45, rr + (n - 0.5) * 0.6)
        mo = Motion(g)
        hvx, hvy = mo.vel(mo.t, 0.1)
        mv = min(1.0, math.hypot(hvx, hvy) / 2.5)
        tail = np.zeros_like(X)

        def fplace(i, tb, age, u):
            hx, hy, pfb = mo.pos(tb)
            bvx, bvy = mo.vel(tb, 0.1)
            th = h_(i * 3 + 5) * TAU
            lx0, ly0 = math.cos(th) * 0.85, math.sin(th) * 0.8
            wx = hx + lx0 * pfb + 0.15 * bvx * age + 0.25 * math.cos(th) * age     # radiates out, mostly stays put
            wy = hy + ly0 + 0.15 * bvy * age - 0.35 * age * (0.6 + 0.4 * (1 - s))     # heavy: it sinks
            x, y = mo.to_local(wx, wy)
            rad = (0.3 + 0.55 * u) * (1 + 0.3 * e)
            return (x, y, 1.0, 0.0, rad, rad * 0.8, sstep(0.0, 0.15, u) * (1 - u) ** 1.6 * 0.42, i)
        for (x, y, dx, dy, la, lp, amp, i) in parcels(g, mo, 14 + 10 * mv + 6 * e, 1.6, fplace, seed=33):
            splat(tail, X, Y, self.BOX, r, x, y, dx, dy, la, lp, amp, noise_seed=h_(i) * 5, age=0.0)
        tail = np.clip(tail * (0.45 + 0.9 * fbm(X * 3.2 + t * 0.4, Y * 3.2 - t * 0.3 + 7.0, 3)), 0, 0.8) * (0.7 + 0.4 * mv)   # wispy, never solid
        spill = 0.3 * sstep(0.4, 0.0, np.abs(rr - (1.2 + 0.15 * g.clk.frac(0.3)))) * sstep(0.5, 0.7, n) * (1 - mv)
        D = np.clip(dens + tail * (1 - dens) + spill * (1 - dens), 0, 1)
        # ---- the face: clearings in the fog
        jx = 0.03 * math.sin(TAU * g.clk.frac(0.21))
        jy = 0.025 * math.sin(TAU * g.clk.frac(0.17, 0.3))
        M = blur(eye_mask(g, self.BOX, jx, jy, grow=r * 0.03, catch=True), r * 0.045) * (1 - sstep(0.55, 0.95, s))   # asleep: the clearings fill
        ne = fbm(X * 5.0 + t * drift * 1.5, Y * 5.0 - t * drift, 2)
        Mf = np.clip(M * 1.3 - (ne - 0.5) * 1.2 * blur(M, r * 0.07), 0, 1)   # edges re-forming with the fog
        strand = sstep(0.6, 0.8, fbm(X * 1.8 - t * drift * 0.9, Y * 3.0 + 3.0, 2))  # soft fog drifting across (no thin lines)
        Mf = Mf * (1 - 0.55 * strand)
        Mb = blur(Mf, r * 0.1)
        settle = 0.1 * s
        clear = Mf * (0.92 - settle)
        n2 = fbm((X + 0.18) * 1.8 + t * drift * 0.7, (Y - 0.18) * 1.8 - t * drift * 0.4, 3)
        Dl = sstep(R + 0.25, R - 0.35, np.sqrt((X + 0.18) ** 2 + ((Y - 0.18) * 1.05) ** 2) + (n2 - 0.5) * 0.75)
        rim = np.clip(D - Dl, 0, 1)
        rb = [hexrgb(c) for c in pal["rainbow"]]
        good = hexrgb(pal["good"])
        violet = hexrgb(pal["accent2"])
        band = (Y * 0.35 + X * 0.15 + t * (0.05 + 0.12 * e) + 0.3 * fbm(X * 0.8 + 2.0, Y * 0.5 + t * 0.05, 2)) % 1.0
        tint = ramp([(0.0, good), (0.3, rb[1]), (0.55, rb[2]), (0.8, violet), (1.0, good)], band)
        milk = np.array([0.9, 0.95, 0.98], np.float32)
        strength = (0.62 + 0.25 * e) * (1 - 0.3 * s)
        sat = strength * (0.3 + 0.7 * D)
        col = milk * (1 - sat[..., None]) + tint * sat[..., None]
        col = col * (0.95 + 0.25 * e - 0.25 * s) + rim[..., None] * 0.8
        # the clearing's rim: fog piled at the edge of the hollow, catching the aurora
        erim = np.clip(Mb * 1.8 - Mf, 0, 1) * D
        col = col + erim[..., None] * (0.25 * milk + 0.55 * tint) * (1 + 0.6 * e)
        # inside the clearing: the deep, shadowed fog (aurora-dark), so the hollow reads on any backdrop
        deep = (violet * 0.3 + rb[3] * 0.2 + good * 0.05) * (0.6 + 0.25 * e)
        wisp = fbm(X * 7.0 - t * drift * 1.2, Y * 7.0 + t * drift, 2)
        deep = deep[None, None, :] + (wisp[..., None] - 0.5) * 0.18 * tint
        clear = clear * (0.85 + 0.3 * (wisp - 0.5))
        col = col * (1 - clear[..., None]) + deep * clear[..., None]
        alpha = np.clip(D * 1.15 * (0.95 - 0.3 * s) * (1 - 0.25 * imp), 0, 1)
        alpha = alpha * (1 - 0.5 * clear) + clear * 0.55 * dens
        halo(ctx, -0.1 * r, 0.0, 0.6 * r, (2.0 + 0.4 * e) * r, tuple(good), 0.18 + 0.12 * e)
        backdrop(ctx, r, 0.45, 1.35)
        paint_field(ctx, to_surface(col, alpha * boxfade(X, Y, self.BOX)), r, self.BOX, g.sq)
        tw = max(0.0, g.clk.sin(0.35, 0.6)) * (1 - s)
        if tw > 0.05:
            sx, sy, sz = r * 0.8, -r * 0.95, r * (0.07 + 0.1 * tw)
            ctx.move_to(sx, sy - sz)
            for k in range(1, 8):
                rk = sz if k % 2 == 0 else sz * 0.22
                a = k * math.pi / 4
                ctx.line_to(sx + math.sin(a) * rk, sy - math.cos(a) * rk)
            ctx.close_path()
            ctx.set_source_rgba(1, 1, 1, tw)
            ctx.fill()


# ---------------------------------------------------------------- Hackerman: Hackerman

GLYPHS = np.array([[int(b) for b in format(v, "012b")] for v in
                   [0b111101111101, 0b010110010111, 0b111001111100, 0b110001110001, 0b101101111001, 0b111100111001,
                    0b100111101111, 0b111001010010, 0b111101111101, 0b111101111001, 0b010101101011, 0b011100100011,
                    0b111010010010, 0b101111101101, 0b001001001111, 0b110101101110]], np.uint8).reshape(-1, 4, 3)


# Rain Check's / Hackerman's glyph set: half-width katakana U+FF66..U+FF9D plus digits and a few symbols
KANA = "".join(map(chr, range(0xFF66, 0xFF9E))) + "0123456789Z:.=*+-<>|"
KANA_FONT = "Noto Sans CJK JP"


class CodeHead:
    """Hackerman as a head (the owner's reference: "the eyes emanate from the theme"). Falling glyph
    streams over smoked glass, denser at the core, spilling behind when he moves. The eyes are glyph
    pixels of the same code grid lit to the head color: every face shape is drawn in code; now and then
    an eye pixel flickers like a glyph changing, and a stream's bright head passing through brightens it."""
    BOX = (-2.6, 1.3, -1.9, 1.5)

    def draw(self, ctx, g):
        r, pal = g.r, g.pal
        e, s = g.excite, g.sleep
        head = hexrgb(pal["fg"])
        bright = hexrgb(pal["accent2"])
        body = hexrgb(pal["accent"])
        tail = hexrgb(pal["rainbow"][2])
        dim = 1.0 - 0.55 * s
        halo(ctx, 0, 0, 0.6 * r, 2.0 * r, tuple(body), (0.24 + 0.14 * e) * dim)
        gr = cairo.RadialGradient(0, 0, r * 0.2, 0, 0, r * 1.08)
        gr.add_color_stop_rgba(0, 0.0, 0.03, 0.01, 0.8)
        gr.add_color_stop_rgba(0.8, 0.0, 0.03, 0.01, 0.6)
        gr.add_color_stop_rgba(1, 0.0, 0.03, 0.01, 0)
        ctx.set_source(gr)
        ctx.arc(0, 0, r * 1.08, 0, TAU)
        ctx.fill()
        ctx.arc(0, 0, r * 1.02, 0, TAU)
        ctx.set_line_width(max(0.05 * r, 0.7))
        ctx.set_source_rgba(float(body[0]), float(body[1]), float(body[2]), 0.35 * dim)
        ctx.stroke()
        cell = r * 0.27
        gw = cell * 0.78
        cols = 9
        speed = 0.9 + 1.4 * e - 0.6 * s
        q = max(0.5, cell / 4.6)
        rects = {k: [] for k in range(7)}
        heads_pos = []
        for c in range(cols):
            x = (c - (cols - 1) / 2) * gw
            half = math.sqrt(max(0.0, (1.02 * r) ** 2 - x * x))
            if half < cell * 0.6:
                continue
            for k in range(2 if abs(x) < 0.55 * r else 1):
                sp = speed * (0.7 + 0.6 * h_(c * 7 + k))
                u = g.clk.frac(0.35 * sp, h_(c * 13 + k * 5))
                hy = -half - cell * 3 + u * (2 * half + cell * 6)
                hy_snap = math.floor(hy / cell) * cell
                heads_pos.append((x, hy_snap))
                L = int(4 + 3 * e + (2 if abs(x) < 0.5 * r else 0))
                for j in range(L):
                    y = hy_snap - j * cell
                    if abs(y) > half - cell * 0.3:
                        continue
                    edge = 1 - (abs(y) / max(half, 1e-3)) ** 4
                    rects[0 if j == 0 else min(6, j)].append((x, y, int(h_(c * 31 + j * 7 + int(hy / cell) * 3) * 16), edge))
        ctx.select_font_face(KANA_FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        ctx.set_font_size(cell * 0.92)
        for lvl in range(7):
            if not rects[lvl]:
                continue
            if lvl == 0:
                cc, a = head, 1.0
            elif lvl == 1:
                cc, a = bright, 0.95
            else:
                cc, a = (body if lvl < 4 else tail), 0.85 * (1 - (lvl - 2) / 6.0)
            ctx.set_source_rgba(float(cc[0]), float(cc[1]), float(cc[2]), a * dim * 0.9)
            for (x, y, gi, edge) in rects[lvl]:
                if edge < 0.2:
                    continue
                ch = KANA[int(h_(gi * 977 + int(x * 13) + int(y * 7)) * len(KANA))]
                ctx.move_to(x - cell * 0.36, y + cell * 0.4)
                ctx.show_text(ch)
        # ---- the eyes: glyph pixels of the code grid, lit
        text = g.pose.get("fx_text", "")
        if not text:
            es = float(g.opts.get("eye_scale", 1.8))
            M = eye_mask(g, self.BOX, size=es, mouth=False)     # round 6: no mouth; the eyes carry it all
            X, Y, w, hpx = grid(r, self.BOX)
            qq = max(1.0, q * 1.3 * (0.75 + 0.25 * es))
            # asleep: the terminal goes idle. The right eye is erased, then the left, leaving one blinking
            # cursor that breathes; waking runs it backwards (the cursor types his eyes back).
            sl = g.sleep
            ex_, ey_, sp_, eh_ = eye_center(g)
            hide_r = sl > 0.62
            hide_l = sl > 0.76
            if hide_r:
                M = M * (X < ex_)
            if hide_l:
                M = M * 0
            cur = None
            if sl > 0.55:
                if hide_l:
                    cx_c = ex_ - sp_ / 2 * 0.2
                elif hide_r:
                    cx_c = ex_ + sp_ / 2 * 0.15
                else:
                    cx_c = ex_ + sp_ / 2 + 0.3
                cur = (cx_c, ey_)
            x0b, y1b = self.BOX[0], self.BOX[3]
            nyc, nxc = int(hpx / qq), int(w / qq)
            ctx.set_source_rgba(0.0, 0.04, 0.015, 0.9)  # the glass behind the lit pixels darkens a touch
            lit = []
            for j in range(nyc):
                for i in range(nxc):
                    ys, xs = int((j + 0.5) * qq), int((i + 0.5) * qq)
                    if ys >= hpx or xs >= w or M[ys, xs] < 0.5:
                        continue
                    px = x0b * r + i * qq
                    py = -y1b * r + j * qq
                    lit.append((px, py, i, j))
                    ctx.rectangle(px - qq * 0.3, py - qq * 0.3, qq * 1.6, qq * 1.6)
            ctx.fill()
            step = g.clk.step(6.0)
            for px, py, i, j in lit:
                flick = h_(i * 131 + j * 17 + step) < 0.06
                near = any(abs(px - hx) < cell * 0.6 and 0 <= (hy - py) < cell * 1.2 for hx, hy in heads_pos)
                cc = head if not flick else body
                a = (1.0 if not flick else 0.55) * (0.85 + 0.15 * e)
                if near:
                    cc = np.minimum(1.0, head * 1.15 + 0.1)
                ctx.set_source_rgba(float(cc[0]), float(cc[1]), float(cc[2]), a * (0.8 + 0.2 * dim))
                ctx.rectangle(px, py, qq * 0.92, qq * 0.92)
                ctx.fill()
            if cur is not None:
                on = (g.clk.frac(0.8) < 0.6) or not hide_l
                breath = 0.55 + 0.45 * math.sin(TAU * g.clk.t / 3.6)
                if on:
                    cw_, ch_ = qq * 4, qq * 6
                    ctx.set_source_rgba(0.0, 0.04, 0.015, 0.9)
                    ctx.rectangle(cur[0] * r - cw_ / 2 - qq * 0.5, -cur[1] * r - ch_ / 2 - qq * 0.5, cw_ + qq, ch_ + qq)
                    ctx.fill()
                    ctx.set_source_rgba(float(head[0]), float(head[1]), float(head[2]), 0.95 * (breath if hide_l else 1.0))
                    ctx.rectangle(cur[0] * r - cw_ / 2, -cur[1] * r - ch_ / 2, cw_, ch_)
                    ctx.fill()
        # scanline dim every third pixel row (Rain Check's look)
        ctx.save()
        ctx.arc(0, 0, r * 1.05, 0, TAU)
        ctx.clip()
        stp = max(1.5, q * 1.5)
        yy = -r * 1.1
        while yy < r * 1.1:
            ctx.rectangle(-r * 1.1, yy, r * 2.2, stp / 3)
            yy += stp
        ctx.set_source_rgba(0, 0, 0, 0.22)
        ctx.fill()
        ctx.restore()
        # code spilling out behind when moving, and a short drizzle under the head at rest
        mv = min(1.0, max(0.0, (g.speed - 20) / 120))
        for i in range(8):
            u = g.clk.frac(1.0 + 0.3 * (i % 3), i / 8)
            if mv > 0.05:
                x = -r * (0.8 + 1.6 * u) * (0.6 + 0.4 * mv)
                y = -r * 0.7 + (h_(i) - 0.5) * r * 1.3 + u * r * 1.0
                a = (1 - u) * mv * 0.9
            else:
                x = (h_(i + 40) - 0.5) * r * 1.2
                y = r * (0.9 + 1.0 * u)
                a = (1 - u) * 0.35 * dim
            cc = head if u < 0.15 else body
            ctx.set_source_rgba(float(cc[0]), float(cc[1]), float(cc[2]), a)
            ctx.select_font_face(KANA_FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
            ctx.set_font_size(cell * 0.92)
            ctx.move_to(x, y)
            ctx.show_text(KANA[int(h_(i * 3 + g.clk.step(4.0)) * len(KANA))])
        if text:
            import pixfont
            n = int(round(len(text) * min(1.0, max(0.0, float(g.pose.get("fx_type", 1.0))))))
            shown = "> " + text[:n]
            px = max(1.0, r * 0.1)
            wpx = pixfont.width(shown + "_", px)
            if wpx > r * 1.8:
                px = max(1.0, px * r * 1.8 / wpx)
                wpx = pixfont.width(shown + "_", px)
            x0, y0 = -wpx / 2, -3.5 * px
            ctx.set_source_rgba(0, 0.03, 0.01, 0.85)
            ctx.rectangle(x0 - px, y0 - px, wpx + 2 * px, 9 * px)
            ctx.fill()
            pixfont.draw(ctx, shown, x0, y0, px, (float(head[0]), float(head[1]), float(head[2]), 1))
            if g.clk.frac(1.6) < 0.55 or n < len(text):
                ctx.rectangle(x0 + pixfont.width(shown, px) + px, y0 + 6 * px, 5 * px, px)
                ctx.fill()


# ---------------------------------------------------------------- Golden Era: neon ring, smoked glass, Plasma

def _hue_ramp(rb, hh):
    n = len(rb)
    hh = (hh % 1.0) * n
    i = np.floor(hh).astype(np.int32)
    f = (hh - i)[..., None]
    st = np.stack(rb)
    return st[i % n] + (st[(i + 1) % n] - st[i % n]) * f


class GlassRingHead:
    """Golden Era as a piece of the BrOS interface: inside the neon rainbow ring is smoked glass
    (what is behind his head, blurred and tinted, with the house scanline hint and a sheen), Plasma's
    rainbow dye billows around the ring and streams back as he moves, and the eyes are neon light in
    the glass: white-hot cores with a rainbow bloom, the ring's own tube-light."""
    BOX = (-2.6, 2.0, -2.0, 2.2)

    def draw(self, ctx, g):
        r, pal = g.r, g.pal
        e, s, imp, th = g.excite, g.sleep, g.impact, g.think
        X, Y, w, h = grid(r, self.BOX)
        t = g.clk.t
        sq = 1 - 0.22 * imp
        dim = (1 - 0.55 * s) * (1 - 0.25 * s * (0.5 + 0.5 * math.sin(TAU * g.clk.t / 3.6)))   # breathing when asleep
        rb = [hexrgb(c) for c in pal["rainbow"]]
        spin = g.clk.frac((0.08 + 0.4 * th + 0.15 * e) * (1 - 0.8 * s))
        pulse = 1 + 0.5 * e * (0.5 + 0.5 * math.sin(TAU * g.clk.frac(2.0)))
        # ---- Plasma corona
        rr = np.sqrt((X * math.sqrt(sq)) ** 2 + (Y / sq) ** 2)
        th_ = np.arctan2(Y, X)
        nl = fbm(np.cos(th_) * 1.6 + t * 0.3, np.sin(th_) * 1.6 + rr * 1.2 - t * 0.25, 3)
        curl = fbm(X * 5.0 + 4.0, Y * 5.0 - t * 0.6, 2)
        ro = rr - (nl - 0.5) * 0.55 - (curl - 0.5) * 0.2
        cor = np.exp(-((ro - 1.28) / (0.22 + 0.07 * e)) ** 2) * (0.5 + 0.75 * nl) * pulse * dim
        # plasma puffs shed off the ring and left in the world: they stream behind him as he moves
        mo = Motion(g)
        puffs = np.zeros_like(X)
        huesum = np.zeros_like(X)

        def pplace(i, tb, age, u):
            hx, hy, pfb = mo.pos(tb)
            bvx, bvy = mo.vel(tb, 0.1)
            th = h_(i * 7 + 1) * TAU
            wx = hx + math.cos(th) * 1.25 * pfb + 0.3 * bvx * age + 0.2 * math.cos(th) * age
            wy = hy + math.sin(th) * 1.25 + 0.3 * bvy * age + 0.2 * math.sin(th) * age + 0.15 * age
            x, y = mo.to_local(wx, wy)
            rad = 0.22 + 0.3 * u
            return (x, y, 1.0, 0.0, rad * (1 + 0.4 * mvp), rad, sstep(0.0, 0.2, u) * (1 - u) ** 1.2 * (0.8 + 0.6 * mvp) * dim, i)
        mvp = min(1.0, math.hypot(*mo.vel(mo.t, 0.1)) / 2.5)
        for (x, y, dx, dy, la, lp, amp, i) in parcels(g, mo, 16 + 8 * e + 24 * mvp, 1.2, pplace, seed=44):
            before = puffs.copy()
            splat(puffs, X, Y, self.BOX, r, x, y, dx, dy, la, lp, amp, noise_seed=h_(i) * 3, age=0.0)
            huesum += (puffs - before) * (h_(i * 7 + 1) + 0.25 * spin)
        dens = np.clip(np.maximum(cor, puffs), 0, 1) * sstep(0.98, 1.08, rr)
        hue_p = np.where(puffs > 1e-3, huesum / np.maximum(puffs, 1e-3), 0)
        hue = np.where(puffs > cor, hue_p - spin, nl * 1.3 + th_ / TAU * 0.6 - spin)
        pcol = _hue_ramp(rb, hue)
        white = np.clip(dens - 0.85, 0, 1)[..., None] * 2
        pcol = pcol * (1 - white) + white
        halo(ctx, 0, 0, 0.9 * r, (2.0 + 0.4 * e) * r, (0.75, 0.6, 1.0), (0.24 + 0.15 * e) * dim)
        paint_field(ctx, to_surface(pcol, dens * 0.92 * boxfade(X, Y, self.BOX)), r, self.BOX)
        # ---- smoked glass: the real backdrop under the ring, blurred and tinted
        def disc_path():
            ctx.save()
            ctx.scale(1 / math.sqrt(sq), sq)
            ctx.arc(0, 0, r * 0.98, 0, TAU)
            ctx.restore()
        got = grab_backdrop(ctx, r, 1.05)
        if got is not None:
            patch, org = got
            b = blur(patch, max(2.0, r * 0.16))
            lum = b.mean(axis=2, keepdims=True)
            tintc = hexrgb(pal["surface"]) * 0.6 + np.array([0.16, 0.1, 0.3], np.float32) * 0.4
            glass = b * 0.6 + lum * 0.06 + tintc * 0.4 + 0.05
            glass = glass * (0.85 + 0.2 * e) * (0.75 + 0.25 * dim)
            hh_, ww_ = glass.shape[:2]
            yy_ = np.arange(hh_, dtype=np.float32)[:, None]
            scan = 1 - 0.1 * ((yy_.astype(np.int32) % 3) == 0)        # the house scanline hint
            glass = glass * scan[..., None] if glass.ndim == 3 else glass
            paint_device(ctx, glass, np.full(glass.shape[:2], 0.92, np.float32), org, disc_path)
        # a sheen across the glass
        ctx.save()
        disc_path()
        ctx.clip()
        lg = cairo.LinearGradient(-r, -r, r * 0.2, r * 0.1)
        lg.add_color_stop_rgba(0, 1, 1, 1, 0.16)
        lg.add_color_stop_rgba(0.45, 1, 1, 1, 0.03)
        lg.add_color_stop_rgba(0.5, 1, 1, 1, 0.0)
        ctx.set_source(lg)
        ctx.paint()
        ctx.restore()
        # ---- the eyes: neon light in the glass
        M = eye_mask(g, self.BOX, grow=0.0)
        M = eye_mask(g, self.BOX, grow=r * 0.03)
        Mi = eye_mask(g, self.BOX, grow=-r * 0.01)
        zz = float(sstep(0.6, 0.95, s))          # asleep: the eyes fade down to two dim points
        if zz > 0:
            ex_, ey_, sp_, eh_ = eye_center(g)
            pts = np.zeros_like(M)
            for sd in (1, -1):
                pts = np.maximum(pts, np.exp(-(((X - ex_ - sd * sp_ / 2) ** 2 + (Y - ey_ + 0.05) ** 2) / 0.004)))
            M = M * (1 - zz) + pts * zz * 0.8
            Mi = Mi * (1 - zz) + pts * zz * 0.5
        Mb = blur(M, r * 0.14)
        hue = _hue_ramp(rb, X * 0.25 + Y * 0.1 - spin)
        glow = np.clip(Mb * 2.8, 0, 1) * (0.85 + 0.35 * e) * dim
        core = np.clip(Mi, 0, 1)
        ecol = hue * (1 - core[..., None]) + np.array([1.0, 0.98, 1.0], np.float32) * core[..., None]
        ea = np.clip(np.maximum(glow * 0.85, core), 0, 1) * (0.55 + 0.45 * dim)
        ctx.save()
        disc_path()
        ctx.clip()
        paint_field(ctx, to_surface(ecol, ea), r, self.BOX)
        ctx.restore()
        # ---- the neon ring: a rainbow tube with a white-hot core
        rbc = [tuple(float(v) for v in c) for c in rb]
        ang = TAU * spin
        dx, dy = math.cos(ang) * r, math.sin(ang) * r
        lgr = cairo.LinearGradient(-dx, -dy, dx, dy)
        for i, c in enumerate(rbc):
            lgr.add_color_stop_rgba(i / (len(rbc) - 1), c[0], c[1], c[2], dim)
        ctx.save()
        ctx.scale(1 / math.sqrt(sq), sq)
        ctx.arc(0, 0, r, 0, TAU)
        ctx.set_line_width(max(0.26 * r, 2.6))
        ctx.set_source_rgba(0.03, 0.02, 0.06, 0.5)
        ctx.stroke_preserve()
        ctx.set_line_width(max((0.15 + 0.04 * e) * r, 1.6))
        ctx.set_source(lgr)
        ctx.stroke_preserve()
        ctx.set_line_width(max(0.045 * r, 0.6))
        ctx.set_source_rgba(1, 1, 1, 0.8 * dim)
        ctx.stroke()
        ctx.restore()


# ---------------------------------------------------------------- Vaporwave: the ADHD sun

class SunHead:
    """The ADHD sun (fluid/shots/sunset-cruise-sketches, phase 3) as the head: a banded sun, slices
    scrolling down its lower half, a horizon line. The eyes are in the bands: awake, one band widens
    into a dark visor and the eyes are sun showing through it (the sunglasses gap); sleepy, the sun
    sinks behind its horizon and the eyes move onto the cap as dark shapes."""
    BOX = (-2.6, 1.7, -1.6, 1.6)

    def draw(self, ctx, g):
        r, pal = g.r, g.pal
        e, s, imp = g.excite, g.sleep, g.impact
        X, Y, w, h = grid(r, self.BOX)
        rb = [hexrgb(c) for c in pal["rainbow"]]
        cream = np.array([1.0, 0.95, 0.66], np.float32)
        # round 6: sleep sinks the whole sun (face included) behind a fixed horizon; asleep only the glow and
        # the horizon remain; waking is sunrise. Excitement lifts it a little.
        sink = 1.75 * float(sstep(0.3, 1.0, s)) - 0.1 * e
        horizon = -0.62
        Ys = Y + sink
        rr = np.sqrt(X ** 2 + Ys ** 2) / (1 + 0.15 * imp)
        disc = sstep(1.0, 0.95, rr) * sstep(horizon - 0.015, horizon + 0.015, Y) if sink > 0.02 else sstep(1.0, 0.95, rr)
        col = ramp([(-1.0, rb[2]), (-0.4, rb[1]), (0.15, rb[0]), (0.9, cream)], Ys)
        bright = (1.0 + 0.2 * e) * (1 - 0.15 * s)
        u = g.clk.frac(0.3 + 0.3 * e)
        pitch = 0.2
        yl = ((-Ys + u * pitch) % pitch) / pitch
        k = np.clip(-Ys, 0, 1)
        gap = 0.12 + 0.55 * k
        slices = np.where(Ys < 0.0, (yl > gap).astype(np.float32), 1.0)
        col = col * bright
        alpha = disc * slices
        ex, ey, esp, eh = eye_center(g)
        # the visor band (a widened gap between bands) with the eyes as two white-hot pieces in it, all riding
        # with the sun; sleepy lids are the band closing over them from above (eye_mask's lids)
        bh = eh * 0.62 + 0.05
        band = sstep(bh + 0.03, bh, np.abs(Ys - ey)) * disc
        M = eye_mask(g, self.BOX, dy=-sink, mouth=False)
        visor = band * (1 - M)
        vcol = np.array([0.08, 0.02, 0.14], np.float32)
        col = col * (1 - visor[..., None]) + vcol * visor[..., None]
        hot = (M * band)[..., None]
        col = col * (1 - hot) + np.array([1.0, 0.97, 0.9], np.float32) * hot
        alpha = np.maximum(alpha, band * disc)
        # chrome glint
        gu = g.clk.frac(1 / 4.8)
        if gu < 0.22 and s < 0.5:
            x = -1.4 + gu / 0.22 * 2.8
            col = col + (np.exp(-((X + Ys * 0.6 - x) / 0.12) ** 2) * (Ys > ey + 0.3))[..., None] * 0.5
        hy_ = min(sink, 0.85) * r                      # the glow follows the sun down and stays at the horizon
        halo(ctx, 0, hy_, 0.6 * r, (2.0 + 0.4 * e) * r * (1 - 0.3 * s), rb[1], (0.38 + 0.15 * e) * (1 - 0.35 * s))
        backdrop(ctx, r, 0.25 * (1 - 0.8 * s))
        # the slices' soft wake behind him when moving (ADHD's A layer)
        mv = min(1.0, max(0.0, (g.speed - 20) / 120))
        if mv > 0.02:
            for i in range(5):
                yb = -0.15 - i * 0.18
                if yb < horizon:
                    continue
                half = math.sqrt(max(0.0, 1 - yb * yb))
                L = (0.5 + 0.35 * i) * mv * r
                c = ramp([(-1.0, rb[2]), (-0.4, rb[1]), (0.15, rb[0])], np.array([yb]))[0]
                lg = cairo.LinearGradient(-half * r, 0, -half * r - L, 0)
                lg.add_color_stop_rgba(0, float(c[0]), float(c[1]), float(c[2]), 0.8)
                lg.add_color_stop_rgba(1, float(c[0]), float(c[1]), float(c[2]), 0.0)
                ctx.set_source(lg)
                ctx.rectangle(-half * r - L, -yb * r - 0.05 * r, L + half * r * 0.5, 0.09 * r)
                ctx.fill()
        paint_field(ctx, to_surface(col, alpha), r, self.BOX)
        # the horizon line when setting
        if s > 0.05:
            hw = math.sqrt(max(0.0, 1 - horizon * horizon)) * 1.35
            ctx.move_to(-hw * r, -horizon * r)
            ctx.line_to(hw * r, -horizon * r)
            c = rb[1]
            ctx.set_source_rgba(float(c[0]), float(c[1]), float(c[2]), 0.9)
            ctx.set_line_width(max(0.05 * r, 0.8))
            ctx.stroke()


# ---------------------------------------------------------------- Zalgo: the glitch is the head

class PrismHead:
    """Zalgo option A, prism glass: smoked glass of what is behind him, split into color planes
    (Prism Shimmer) inside a rim that fringes cyan/magenta. The eyes are white pixel blocks that split
    into cyan and magenta planes with energy; in a burst (fx_glitch) a band of the head slips sideways,
    the eyes drop a frame (a stale copy lags behind) and re-form; moving, ghost copies trail."""
    BOX = (-2.2, 1.6, -1.6, 1.6)

    def draw(self, ctx, g):
        r, pal = g.r, g.pal
        e, gl = g.excite, g.glitch
        cyan, mag = hexrgb(pal["accent"]), hexrgb(pal["accent2"])
        energy = 0.08 + 0.25 * e + 0.9 * gl + min(1.0, g.speed / 300.0) * 0.4
        off = r * (0.045 + 0.1 * energy)                      # stronger aberration (Zalgo phase 2)
        rot_a = g.clk.t * 0.9 + (h_(g.clk.step(9.0)) * 3.0 if gl > 0.4 else 0.0)   # the planes orbit at rest; jump in bursts
        ovx, ovy = math.cos(rot_a) * off, math.sin(rot_a) * off
        halo(ctx, 0, 0, 0.8 * r, 1.8 * r, (cyan + mag) / 2, 0.22 + 0.15 * e)
        if gl > 0.05:
            ctx.push_group()
        # ghost copies when moving
        if g.speed > 30:
            for k, c in ((1, cyan), (2, mag)):
                ctx.arc(-k * 0.35 * r * min(1.0, g.speed / 150), 0, r, 0, TAU)
                ctx.set_source_rgba(float(c[0]), float(c[1]), float(c[2]), 0.18 / k)
                ctx.fill()

        def disc():
            ctx.arc(0, 0, r * 0.98, 0, TAU)
        got = grab_backdrop(ctx, r, 1.05)
        if got is not None:
            patch, org = got
            b = blur(patch, max(2.0, r * 0.14))
            ox_, oy_ = int(round(ovx)), int(round(ovy))
            split = np.empty_like(b)
            split[..., 0] = np.roll(np.roll(b[..., 0], ox_, axis=1), oy_, axis=0)      # magenta plane (R) one way
            split[..., 1] = np.roll(np.roll(b[..., 1], -ox_, axis=1), -oy_, axis=0)    # cyan plane (G) the other
            split[..., 2] = b[..., 2]
            tintc = np.array([0.1, 0.07, 0.18], np.float32)
            glass = split * 0.35 + tintc * 0.65
            paint_device(ctx, glass, np.full(glass.shape[:2], 0.92, np.float32), org, disc)
        es = float(g.opts.get("eye_scale", 1.8))
        q = max(1.0, round(r * 0.1 * (0.7 + 0.3 * es)))
        step = g.clk.step(9.0)
        drop = gl > 0.4 and h_(step) < 0.6
        sl = g.sleep
        flat = float(sstep(0.5, 0.82, sl))          # asleep: the pixel eyes flatten and join into a monitor trace
        M = eye_mask(g, self.BOX, quant=q, mouth=False, grow=r * 0.02, size=es) * (1 - flat)
        # tears: a few thin rows of the glass shoved sideways, re-rolled at 9 Hz (more with energy)
        ctx.save()
        ctx.arc(0, 0, r * 0.97, 0, TAU)
        ctx.clip()
        for i in range(int(2 + 5 * energy)):
            yy = (h_(i * 19 + step) - 0.5) * 1.9 * r
            hh = max(1.0, r * (0.03 + 0.05 * h_(i + step)))
            x0 = (h_(i * 7 + step) - 0.5) * r
            c = cyan if i % 2 else mag
            ctx.set_source_rgba(float(c[0]), float(c[1]), float(c[2]), 0.35 + 0.3 * energy)
            ctx.rectangle(x0 - r * 0.5, yy, r * (0.4 + 0.6 * h_(i * 3 + step)), hh)
            ctx.fill()
        ctx.restore()
        planes = [((-ovx, -ovy), cyan, 0.95), ((ovx, ovy), mag, 0.95), ((0, 0), np.array([1, 1, 1], np.float32), 1.0)]
        if drop:
            planes.insert(0, ((-0.25 * r, q), np.array([1, 1, 1], np.float32), 0.35))   # the stale frame
        for (dx, dy), c, a in planes:
            rgb = np.broadcast_to(c, M.shape + (3,)).astype(np.float32)
            ctx.save()
            ctx.translate(dx, dy)
            paint_field(ctx, to_surface(rgb, M * a), r, self.BOX, op=cairo.OPERATOR_OVER)
            ctx.restore()
        if flat > 0.01:
            self._monitor(ctx, g, flat, cyan, mag, ovx, ovy, q)
        # the rim (Zalgo phase 3 resting look): a thin ring whose cyan and magenta arcs rotate around it,
        # each fringed a little off the white core
        ang = g.clk.t * (0.7 - 0.5 * sl)
        ctx.set_line_width(max(0.07 * r, 1.0))
        for k, c in enumerate((cyan, mag)):
            a0 = ang + k * math.pi
            for seg in range(2):
                b0 = a0 + seg * math.pi * 0.5
                ctx.new_path()
                ctx.arc((-1 if k == 0 else 1) * ovx * 0.6, (-1 if k == 0 else 1) * ovy * 0.6, r, b0, b0 + math.pi * 0.42)
                ctx.set_source_rgba(float(c[0]), float(c[1]), float(c[2]), 0.95)
                ctx.stroke()
        ctx.new_path()
        ctx.arc(0, 0, r, 0, TAU)
        ctx.set_line_width(max(0.035 * r, 0.6))
        ctx.set_source_rgba(1, 1, 1, 0.7)
        ctx.stroke()
        if gl > 0.05:
            pat = ctx.pop_group()
            band = (-0.35 + 0.6 * h_(step)) * r
            bh = r * 0.32
            shove = r * 0.35 * gl * (1 if h_(step + 1) > 0.5 else -1)
            ctx.save()
            ctx.rectangle(-r * 4, -r * 4, r * 8, band + r * 4)
            ctx.rectangle(-r * 4, band + bh, r * 8, r * 8)
            ctx.clip()
            ctx.set_source(pat)
            ctx.paint()
            ctx.restore()
            ctx.save()
            ctx.rectangle(-r * 4, band, r * 8, bh)
            ctx.clip()
            ctx.translate(shove, 0)
            ctx.set_source(pat)
            ctx.paint()
            ctx.restore()
            for i in range(5):    # macroblocks knocked loose
                qb = r * 0.16
                x = (h_(i * 7 + step) - 0.5) * 2.6 * r
                y = (h_(i * 11 + 3 + step) - 0.5) * 2.2 * r
                c = cyan if i % 2 else mag
                ctx.set_source_rgba(float(c[0]), float(c[1]), float(c[2]), 0.85 * gl)
                ctx.rectangle(x, y, qb, qb)
                ctx.fill()


def _ecg(u):
    """One heartbeat (P, QRS, T) as y offset, u in 0..1 across the beat window."""
    y = 0.0
    y += 0.12 * math.exp(-((u - 0.18) / 0.05) ** 2)
    y -= 0.12 * math.exp(-((u - 0.40) / 0.02) ** 2)
    y += 0.95 * math.exp(-((u - 0.45) / 0.022) ** 2)
    y -= 0.28 * math.exp(-((u - 0.50) / 0.02) ** 2)
    y += 0.22 * math.exp(-((u - 0.72) / 0.06) ** 2)
    return y


def _prism_monitor(self, ctx, g, flat, cyan, mag, ovx, ovy, q):
    """Asleep: a heart-monitor trace across his face, cyan and magenta planes around a white core. Coming in,
    it grows out from where the eyes were (they flatten and join); a slow beat blip travels across."""
    r = g.r
    ex, ey, sp, eh = eye_center(g)
    grow = float(sstep(0.0, 1.0, flat))
    half = (sp / 2 + 0.12) + (0.92 - sp / 2 - 0.12) * grow        # from the eyes outward to the rim
    period = 2.6
    u0 = (g.clk.t % period) / period
    n = 64
    pts = []
    for i in range(n + 1):
        x = ex - half + 2 * half * i / n
        xx = (x + 1.0) / 2.0                              # 0..1 across the face
        bu = (xx - u0 * 1.4 + 0.2)
        yb = _ecg(bu / 0.4) if 0 <= bu <= 0.4 else 0.0
        lim = math.sqrt(max(0.0, 0.94 ** 2 - x * x))
        y = ey + yb * 0.45 * grow
        if abs(y) < lim:
            pts.append((x * r, -y * r))
    if len(pts) < 2:
        return
    ctx.save()
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    for (dx, dy), c, w_, a in (((-ovx, -ovy), cyan, 0.09, 0.9), ((ovx, ovy), mag, 0.09, 0.9), ((0, 0), (1, 1, 1), 0.05, 1.0)):
        ctx.new_path()
        ctx.move_to(pts[0][0] + dx, pts[0][1] + dy)
        for px, py in pts[1:]:
            ctx.line_to(px + dx, py + dy)
        ctx.set_line_width(max(1.0, w_ * r))
        ctx.set_source_rgba(float(c[0]), float(c[1]), float(c[2]), a * (0.4 + 0.6 * flat))
        ctx.stroke()
    ctx.restore()


PrismHead._monitor = _prism_monitor


class BlockHead:
    """Zalgo option B, macroblock: the head is a mosaic of blocks that keep re-decoding (dark violet with
    stray cyan/magenta/white blocks, stepped at 8 Hz); the eyes are blocks lit white; bursts slip whole
    block rows and leave stale blocks behind."""
    BOX = (-1.6, 1.6, -1.6, 1.6)

    def draw(self, ctx, g):
        r, pal = g.r, g.pal
        e, gl = g.excite, g.glitch
        cyan, mag = hexrgb(pal["accent"]), hexrgb(pal["accent2"])
        halo(ctx, 0, 0, 0.8 * r, 1.8 * r, (cyan + mag) / 2, 0.22 + 0.15 * e)
        q = r * 0.2
        n = int(math.ceil(1.05 * r / q))
        step = g.clk.step(8.0)
        M = eye_mask(g, self.BOX)
        X, Y, w, h = grid(r, self.BOX)
        for j in range(-n, n):
            slip = 0.0
            if gl > 0.05 and h_(j * 13 + step) < 0.3 * gl:
                slip = (h_(j + step) - 0.5) * 2 * q * 2
            for i in range(-n, n):
                cx, cy = (i + 0.5) * q, (j + 0.5) * q
                if cx * cx + cy * cy > (1.02 * r) ** 2:
                    continue
                px = int((cx / r - self.BOX[0]) * r)
                py = int((self.BOX[3] - (-cy / r)) * r)
                ev = M[min(h - 1, max(0, py)), min(w - 1, max(0, px))] if 0 <= py < h and 0 <= px < w else 0
                v = h_(i * 31 + j * 17 + step // (1 + int(h_(i * 7 + j) * 3)))
                if ev > 0.45:
                    c, a = (1.0, 1.0, 1.0), 1.0
                elif v < 0.06 + 0.06 * e:
                    c, a = tuple(float(x) for x in (cyan if v < 0.03 else mag)), 0.9
                else:
                    shade = 0.12 + 0.1 * h_(i * 5 + j * 3)
                    c, a = (shade * 0.8, shade * 0.6, shade * 1.4), 0.95
                ctx.set_source_rgba(c[0], c[1], c[2], a)
                ctx.rectangle(cx - q / 2 + slip, cy - q / 2, q * 0.94, q * 0.94)
                ctx.fill()
        ctx.arc(0, 0, r * 1.02, 0, TAU)
        ctx.set_line_width(max(0.06 * r, 0.8))
        ctx.set_source_rgba(float(cyan[0]), float(cyan[1]), float(cyan[2]), 0.7)
        ctx.stroke()


# ---------------------------------------------------------------- Business: eyes as glints under the fringe

class MulletGlintHead:
    """Business alternative: the solid head and mullet, the fringe swept low, and the eyes reduced to
    two glints under it, as if the face were in the shade of the hair. Shapes still act (a closed eye is
    a short glint line), but they read smaller than the default drawn face."""

    def draw(self, ctx, g):
        import heads
        m = heads.Mullet()
        m.back(ctx, g)
        r = g.r
        heads.ball(ctx, g, heads.hexrgb(g.pal["accent"]), 0.6, sq=g.sq, shade=(0.16, 0.16, 0.17))
        M = eye_mask(g, (-1.2, 1.2, -1.2, 1.2), mouth=True)
        Mb = blur(M, r * 0.08)
        rgb = np.broadcast_to(np.array([0.95, 0.97, 1.0], np.float32), M.shape + (3,))
        a = np.clip(M * 0.95 + Mb * 0.5, 0, 1)
        paint_field(ctx, to_surface(rgb, a), r, (-1.2, 1.2, -1.2, 1.2))
        ctx.save()
        ctx.arc(0, 0, r * 0.98, 0, TAU)
        ctx.clip()
        px = 0.1 * r + g.turn * 0.15 * r
        ctx.move_to(-r, 0.12 * r)
        ctx.line_to(-0.5 * r, -0.18 * r)
        ctx.line_to(px, -0.14 * r)
        ctx.line_to(r, 0.02 * r)
        ctx.line_to(r, -r)
        ctx.line_to(-r, -r)
        ctx.close_path()
        ctx.set_source_rgba(*heads.hexrgb("#a6a6a6"))
        ctx.fill()
        ctx.restore()


FX_STYLES = {
    "fx_fire": FireHead(), "fx_fog": FogHead(), "fx_code": CodeHead(), "glass_ring": GlassRingHead(),
    "adhd_sun": SunHead(), "zalgo_prism": PrismHead(), "zalgo_blocks": BlockHead(), "mullet_glint": MulletGlintHead(),
}
