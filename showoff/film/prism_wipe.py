"""The film's house transition: Top Shelf's Prism formation, scaled up from a notification card to the whole frame.

The toast forms along its diagonal: a seed of light blooms on the top-left facet, a crystallization front sweeps to
the bottom-right corner with a caustic line and a color fringe, glints nucleate just ahead of it, ripples trail
behind it, and a spectral fan leaves the exit corner. Here the same front crosses the picture and the next deck is
what it leaves behind.

The clock, the diagonal coordinate and the envelopes are Qoopa's (qoopa/src/shell/notification/prism_timeline.cpp:
front, seed, ripple, fan and scan, "Cruise" profile); the light terms follow its glass shader
(qoopa/src/shell/render/programs/prism_glass_program.cpp: the front's caustic with its R/B fringe, the nuclei, the
wake and the seed rings, the seed star). The live show's mixer plugin (showoff/plugin/main.cpp) draws the same
picture in GLSL; keep the two in step. Both are read-only references: this is a reimplementation in numpy for
offline compositing, with distances scaled from a ~470 px card diagonal to a film frame. Two things are the
film's own, because a full-frame front needs them: a soft halo around the caustic, and the new picture arriving
color-split in a short band behind the front before it converges.
"""
import numpy as np

# prism_timeline.cpp, Cruise profile (milliseconds on the formation clock)
SEED_END, SEED_TAU = 120.0, 45.0
FRONT_START, FRONT_DUR = 60.0, 500.0
FAN_START, FAN_PEAK, FAN_TAU, FAN_END = 420.0, 470.0, 120.0, 780.0
CRUISE_END = 960.0
FRONT_MIN, FRONT_SPAN = -0.04, 1.10


def _clamp01(v):
    return np.clip(v, 0.0, 1.0)


def _smooth(a, b, x):
    t = _clamp01((x - a) / (b - a))
    return t * t * (3 - 2 * t)


def front_at(c: float) -> float:
    u = 1 - _clamp01((c - FRONT_START) / FRONT_DUR)
    return FRONT_MIN + FRONT_SPAN * (1 - u ** 3)


def front_time_for(q: float) -> float:
    """Formation-clock ms at which the front reaches diagonal coordinate q (prism::frontTimeFor)."""
    y = _clamp01((q - FRONT_MIN) / FRONT_SPAN)
    return FRONT_START + (1 - np.cbrt(1 - y)) * FRONT_DUR


def _spec_at(colors: np.ndarray, x: np.ndarray) -> np.ndarray:
    """The deck's rainbow sampled along 0..1 (the shader's specAt)."""
    n = len(colors)
    xf = _clamp01(x) * (n - 1)
    i = np.minimum(xf.astype(np.int32), n - 2)
    f = (xf - i)[..., None]
    return colors[i] * (1 - f) + colors[i + 1] * f


class PrismWipe:
    """One wipe geometry for a frame size. `frame(a, b, t, rainbow)` -> the composite at t seconds into the wipe."""

    def __init__(self, w: int, h: int, *, stretch: float = 1.25, k: float = 3.5, seed: int = 7):
        self.w, self.h = w, h
        self.stretch = stretch                    # the film's clock runs this much slower than a Cruise toast
        self.k = k                                # px distances in the shader, scaled to the frame
        y, x = np.mgrid[0:h, 0:w].astype(np.float32)
        self.x, self.y = x, y
        self.wh = float(w + h)
        self.q = (x + y) / self.wh
        rng = np.random.default_rng(seed)
        cell = max(2, int(round(2 * k)))
        hh = rng.random(((h + cell - 1) // cell, (w + cell - 1) // cell), dtype=np.float32)
        self.nuclei = (np.repeat(np.repeat(hh, cell, 0), cell, 1)[:h, :w] > 0.988).astype(np.float32)
        self.scanline = (0.70 + 0.30 * (0.5 + 0.5 * np.cos(2 * np.pi * y / 4.0))).astype(np.float32)
        cut = 0.11 * h                            # the frame's virtual top-left facet: the seed sits on its middle
        self.seed_p = (cut / 2, cut / 2)
        rx, ry = x - self.seed_p[0], y - self.seed_p[1]
        self.seed_r = np.hypot(rx, ry)
        self.seed_along = (rx - ry) * 0.70710678
        self.seed_across = (rx + ry) * 0.70710678
        ex, ey = (w - cut / 2) - x, (h - cut / 2) - y          # from a pixel to the exit facet's middle
        self.exit_r = np.hypot(ex, ey)
        self.exit_ang = np.arctan2(ey, ex) - np.pi / 4          # 0 = straight back up the diagonal

    @property
    def seconds(self) -> float:
        return CRUISE_END * self.stretch / 1000.0

    @property
    def center_at(self) -> float:
        """Seconds into the wipe at which the front crosses the middle of the frame (put this on the beat)."""
        return float(front_time_for(0.5)) * self.stretch / 1000.0

    def frame(self, a: np.ndarray, b: np.ndarray, t: float, rainbow, fade_ms: float = 0.0) -> np.ndarray:
        """a, b: float32 HxWx3 in 0..1 (outgoing, incoming). rainbow: the incoming deck's colors, Nx3 in 0..1.
        fade_ms: the outgoing picture also dissolves into the incoming one over this many formation-clock ms."""
        c = t * 1000.0 / self.stretch
        if c >= CRUISE_END:
            return b
        k = self.k
        colors = np.asarray(rainbow, dtype=np.float32)
        front = front_at(c)
        db = (front - self.q) * self.wh                         # px behind the front (> 0 = the new deck)
        dbp = np.maximum(db, 0)
        formed = _smooth(-1.5, 1.5, db)[..., None]

        # the incoming picture, color-split in a band behind the front, converging as the front moves on
        split = (np.exp(-dbp / (26 * k)) * (db > 0))[..., None] * 0.85
        d = int(round(2.2 * k))
        fringe = np.stack([np.roll(b[..., 0], (d, d), (0, 1)), b[..., 1], np.roll(b[..., 2], (-d, -d), (0, 1))], axis=-1)
        new = b * (1 - split) + fringe * split

        ripple_env = 3.0 * (1 - _smooth(300, 900, c)) * _smooth(FRONT_START, FRONT_START + 40, c)
        wake = 0.30 * ripple_env * np.exp(-dbp / (38 * k)) * _smooth(0, 4 * k, db) * np.sin(dbp * 2 * np.pi / (11 * k))
        r0 = max(front, 0.0) * self.wh * 0.62
        rr = self.seed_r - r0
        rings = 0.39 * ripple_env * np.exp(-np.abs(rr) / (14 * k)) * np.sin(rr * 0.36 / k) * (db > 0)
        rp = (wake + rings)[..., None]
        new = new + 0.30 * rp * np.maximum(rp, 0) - 0.03 * np.maximum(-rp, 0)

        if fade_ms > 0:
            f = float(_smooth(0.0, fade_ms, c))
            a = a * (1 - f) + b * f
        out = a * (1 - formed) + new * formed

        scan = 1 - _smooth(0, 750, c)
        scan_mod = (1 + (self.scanline - 1) * 0.5 * scan)[..., None]
        add = np.zeros_like(out)

        # the crystallization front: a caustic line with an R/B fringe, tinted by the deck, in a soft halo
        amp = float(_smooth(-0.04, 0.0, front) * (1 - _smooth(0.90, 1.06, front)))
        if amp > 0:
            line = np.stack([np.exp(-np.abs(db - 1.8 * k) / (2 * k)), np.exp(-np.abs(db) / (2 * k)),
                             np.exp(-np.abs(db + 1.8 * k) / (2 * k))], axis=-1)
            tint = _spec_at(colors, self.q)
            g = line[..., 1:2]
            line = line * 0.45 + (g * 0.4 + g * tint * 1.3 * 0.6) * 0.55
            halo = np.exp(-np.abs(db) / (22 * k))[..., None] * tint * 0.30
            add += (line * 1.05 + halo) * amp * scan_mod
            ahead = self.nuclei * np.exp(db / (5 * k)) * (db <= 0) * _smooth(-14 * k, -2 * k, db)
            add += ahead[..., None] * amp * 1.4

        # the seed: a four-point star on the top-left facet
        e = float(1 - (1 - c / SEED_END) ** 2) if c < SEED_END else float(np.exp(-(c - SEED_END) / SEED_TAU))
        if e > 0.004:
            ks = k * 1.6
            rad = (1.8 + 3.6 * e) * ks
            core = _smooth(rad + 1.5, rad - 1.5, self.seed_r) * float(_smooth(0, 0.25, e))
            halo = np.exp(-self.seed_r / ((5 + 17 * e) * ks)) * 0.85 * e
            rays = (np.exp(-np.abs(self.seed_across) / (0.9 * ks)) * np.exp(-np.abs(self.seed_along) / ((10 + 34 * e) * ks)) * 0.9
                    + np.exp(-np.abs(self.seed_along) / (0.9 * ks)) * np.exp(-np.abs(self.seed_across) / ((6 + 16 * e) * ks)) * 0.40) * e
            add += ((core * 1.4 * e + halo + rays)[..., None] * np.array([0.96, 0.98, 1.0], np.float32)) * scan_mod

        # the exit fan: dispersed light leaving the bottom-right facet, back across the new picture
        fan = 0.0
        if FAN_START <= c < FAN_END:
            fan = float(_smooth(FAN_START, FAN_PEAK, c)) if c < FAN_PEAK else float(np.exp(-(c - FAN_PEAK) / FAN_TAU))
        if fan > 0.004:
            spread = 0.62
            u = self.exit_ang / spread                          # -1..1 across the fan
            blades = 0.55 + 0.45 * np.cos(u * 9.0) ** 2
            body = np.exp(-(u * 1.25) ** 4) * np.exp(-self.exit_r / (0.42 * self.wh)) * blades
            add += body[..., None] * _spec_at(colors, u * 0.5 + 0.5) * fan * 0.55

        return np.clip(out + add, 0.0, 1.0)
