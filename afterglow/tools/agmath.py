# Home: afterglow/tools/agmath.py in the BrOS tree (copied from the warm-screen study, 2026-12-13). The one source of truth
# for Afterglow's color math; gen_table.py generates qoopa/src/system/afterglow_table.h from it.
"""Afterglow design study: the color math, in one place.

Every method maps content (sRGB-encoded, float 0..1, HxWx3) to what the display pipeline sends to the panel
(sRGB-encoded). Saving that result as an sRGB PNG shows a viewer what the panel would show.

Methods (what each needs from the stack is in METHODS below):
  today      Qoopa's GammaService as shipped: Tanner Helland's curve fit gives three multipliers, applied to the
             encoded ramp (gamma_service.cpp kelvinToRgb + fillGammaRamp).
  tint       Planckian white (CIE 1931 integration), applied per channel in linear light. Light unchanged.
  tint_dim   tint, then every channel scaled by the light factor L (a uniform dimmer).
  tint_soft  tint, then a highlight-compressing curve per channel in linear light: slope 1 at black (shadows kept),
             white lands at L (highlights pulled down most).
  ember      tint_soft, plus, past the point where blue is gone, a blend toward luminance (an amber monochrome),
             so blue content keeps its lightness instead of going black. The blend is done in encoded space because
             the compositor's color matrix (hyprland-ctm-control) runs before the gamma ramp, on encoded values.
  adapt_soft Bradford chromatic adaptation D65 -> the Planckian white in linear light, then the soft curve.
             Needs a signed matrix in linear light: the compositor fork (DEGAMMA_LUT -> CTM -> GAMMA_LUT) or a shader.
"""
from __future__ import annotations

import math

import numpy as np

# ---------------------------------------------------------------- sRGB
def lin(c):
    c = np.asarray(c, dtype=np.float64)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def enc(x):
    x = np.clip(np.asarray(x, dtype=np.float64), 0.0, 1.0)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - 0.055)


def rel_lum(c_enc):
    l = lin(c_enc)
    return 0.2126 * l[..., 0] + 0.7152 * l[..., 1] + 0.0722 * l[..., 2]


def wcag(a_enc, b_enc):
    la, lb = float(rel_lum(np.asarray(a_enc))), float(rel_lum(np.asarray(b_enc)))
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


XYZ_TO_RGB = np.array([[3.2404542, -1.5371385, -0.4985314],
                       [-0.9692660, 1.8760108, 0.0415560],
                       [0.0556434, -0.2040259, 1.0572252]])
RGB_TO_XYZ = np.linalg.inv(XYZ_TO_RGB)
D65 = RGB_TO_XYZ @ np.ones(3)

# ---------------------------------------------------------------- Planckian white
def _g(x, mu, s1, s2):
    s = np.where(x < mu, s1, s2)
    return np.exp(-0.5 * ((x - mu) / s) ** 2)


def _cmf(lam):  # Wyman, Sloan & Shirley 2013 multi-lobe fit of the CIE 1931 2-degree observer
    x = 1.056 * _g(lam, 599.8, 37.9, 31.0) + 0.362 * _g(lam, 442.0, 16.0, 26.7) - 0.065 * _g(lam, 501.1, 20.4, 26.2)
    y = 0.821 * _g(lam, 568.8, 46.9, 40.5) + 0.286 * _g(lam, 530.9, 16.3, 31.1)
    z = 1.217 * _g(lam, 437.0, 11.8, 36.0) + 0.681 * _g(lam, 459.0, 26.0, 13.8)
    return x, y, z


_LAM = np.arange(360.0, 831.0, 1.0)
_CMF = _cmf(_LAM)


def planck_xyz(kelvin: float) -> np.ndarray:
    lam = _LAM * 1e-9
    c2 = 1.4387769e-2
    spd = 1.0 / (lam ** 5 * (np.exp(c2 / (lam * kelvin)) - 1.0))
    X, Y, Z = (float(np.sum(spd * f)) for f in _CMF)
    return np.array([X, Y, Z]) / Y


def planck_white(kelvin: float) -> np.ndarray:
    """Linear sRGB multipliers of the Planckian white at `kelvin`, brightest channel = 1 (the 6500 K end is
    pinned to exactly 1,1,1 so 'off' and 'warmth 0' are identical)."""
    rgb = XYZ_TO_RGB @ planck_xyz(kelvin)
    rgb = np.clip(rgb, 0.0, None)
    ref = np.clip(XYZ_TO_RGB @ planck_xyz(6500.0), 1e-9, None)
    w = rgb / ref  # relative to the 6500 K Planckian white, so warmth 0 is neutral on a D65 panel
    return w / w.max()


def tanner_helland(kelvin: int) -> np.ndarray:  # exact copy of GammaService::kelvinToRgb
    t = min(max(kelvin, 1000), 10000) / 100.0
    if t <= 66.0:
        r = 1.0
        g = min(max((99.4708025861 * math.log(t) - 161.1195681661) / 255.0, 0.0), 1.0)
        b = 0.0 if t <= 19.0 else min(max((138.5177312231 * math.log(t - 10.0) - 305.0447927307) / 255.0, 0.0), 1.0)
    else:
        r = min(max(329.698727446 * (t - 60.0) ** -0.1332047592 / 255.0, 0.0), 1.0)
        g = min(max(288.1221695283 * (t - 60.0) ** -0.0755148492 / 255.0, 0.0), 1.0)
        b = 1.0
    return np.array([r, g, b])


BRADFORD = np.array([[0.8951, 0.2664, -0.1614], [-0.7502, 1.7135, 0.0367], [0.0389, -0.0685, 1.0296]])


def bradford_rgb(kelvin: float) -> np.ndarray:
    """Linear-sRGB 3x3 adapting D65 content to the Planckian white, scaled so no channel of white exceeds 1."""
    dst = planck_xyz(kelvin)
    src_ref = planck_xyz(6500.0)
    # adapt relative to the 6500 K Planckian (consistent with planck_white's neutral point)
    s, d = BRADFORD @ src_ref, BRADFORD @ dst
    m = XYZ_TO_RGB @ np.linalg.inv(BRADFORD) @ np.diag(d / s) @ BRADFORD @ RGB_TO_XYZ
    white = m @ np.ones(3)
    return m / white.max()

# ---------------------------------------------------------------- the warmth scale
K_NEUTRAL, K_END = 6500.0, 1200.0


def _white_lab(k):
    return lab(RGB_TO_XYZ @ planck_white(k))


def _build_scale(n=2000):
    """Equal steps of perceived change: cumulative CIELAB distance of the displayed white along the Planckian path
    6500 K -> 1200 K, normalized to 0..1. kelvin_at() inverts it."""
    mireds = np.linspace(1e6 / K_NEUTRAL, 1e6 / K_END, n)
    labs = np.array([_white_lab(1e6 / m) for m in mireds])
    d = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(labs, axis=0), axis=1))]
    return mireds, d / d[-1]


_SCALE = None


def kelvin_at(p: float) -> float:
    """Slider 0..1 -> Kelvin, so that equal slider steps give equal perceived change of white."""
    global _SCALE
    if _SCALE is None:
        _SCALE = _build_scale()
    mireds, frac = _SCALE
    return 1e6 / float(np.interp(min(max(p, 0.0), 1.0), frac, mireds))


def light_at(p: float) -> float:
    """Coupled softness: white's light as a fraction of the panel's, by slider position. Proposal: gentle at first
    (dusk), stronger at the warm end (a lamp-lit room). 1.0 at 0, 0.80 at 0.5, 0.55 at 1. This is on top of the
    light the tint itself removes."""
    return 1.0 - 0.45 * p ** 1.2


LIGHT_FLOOR = 0.20  # white never goes below 20 % of the panel's white through coupled softness alone


def light_for(p: float, white) -> float:
    """Coupled light factor for a method whose tinted white is `white` (linear RGB): the softness curve, but never
    pushing white's luminance below LIGHT_FLOOR (the tint alone may already be below it at the warm end)."""
    y = 0.2126 * white[0] + 0.7152 * white[1] + 0.0722 * white[2]
    return float(min(1.0, max(light_at(p), LIGHT_FLOOR / max(y, 1e-6))))


def soft_curve(x, peak: float):
    """Per-channel tone curve in linear light: f(0)=0, f'(0)=1 (shadows untouched), f(1)=peak (highlights down).
    Reinhard-shaped: f(x) = x / (1 + k x), k = 1/peak - 1."""
    k = 1.0 / peak - 1.0
    return x / (1.0 + k * x)


def ember_mix(p: float) -> float:
    """How far content is pulled toward its own luminance (0 = full color, 1 = amber monochrome). Starts as the
    blue in white runs low (2800 K) and reaches 85 % at the warm end."""
    m, m0, m1 = 1e6 / kelvin_at(p), 1e6 / 2800.0, 1e6 / K_END
    if m <= m0:
        return 0.0
    return min(1.0, (m - m0) / (m1 - m0)) * 0.85


def ember_kelvin(p: float) -> float:
    """Past 1900 K (blue gone) the ember white keeps some green (amber, not red): it travels at 40 % speed."""
    k = kelvin_at(p)
    m0 = 1e6 / 1900.0
    if 1e6 / k <= m0:
        return k
    return 1e6 / (m0 + (1e6 / k - m0) * 0.4)


# ---------------------------------------------------------------- methods
def m_today(c, p):
    return np.clip(c * tanner_helland(int(round(kelvin_at(p)))), 0, 1)


def m_tint(c, p):
    return enc(lin(c) * planck_white(kelvin_at(p)))


def m_tint_dim(c, p):
    w = planck_white(kelvin_at(p))
    return enc(lin(c) * w * light_for(p, w))


def m_tint_soft(c, p):
    w = planck_white(kelvin_at(p))
    return enc(soft_curve(lin(c), light_for(p, w)) * w)


def m_ember(c, p):
    s = ember_mix(p)
    if s > 0:
        luma = 0.2126 * c[..., 0] + 0.7152 * c[..., 1] + 0.0722 * c[..., 2]  # encoded luma: what a CTM can do
        c = (1 - s) * c + s * luma[..., None]
    w = planck_white(ember_kelvin(p))
    return enc(soft_curve(lin(c), light_for(p, w)) * w)


def m_adapt_soft(c, p):
    m = bradford_rgb(kelvin_at(p))
    out = np.clip(lin(c) @ m.T, 0.0, None)
    return enc(soft_curve(out, light_for(p, m @ np.ones(3))))


METHODS = [
    ("today", "Today (shipped)", "1D ramp, no change", m_today),
    ("tint_dim", "Tint + dimmer", "1D ramp: next release", m_tint_dim),
    ("tint_soft", "Tint + soft curve", "1D ramp: next release", m_tint_soft),
    ("ember", "Ember", "ramp + color matrix: next release", m_ember),
    ("adapt_soft", "Adapt + soft curve", "needs the Halfpipe fork", m_adapt_soft),
]
EXTRA = {"tint": m_tint}

# ---------------------------------------------------------------- numbers
SWATCH = {
    "white": (1.0, 1.0, 1.0), "black": (0.0, 0.0, 0.0),
    "dark_bg": (0x1e / 255, 0x1e / 255, 0x1e / 255), "dark_text": (0xde / 255, 0xdd / 255, 0xda / 255),
    "link": (0x1c / 255, 0x71 / 255, 0xd8 / 255), "term_blue": (0x35 / 255, 0x84 / 255, 0xe4 / 255),
    "mid_gray": (0.5, 0.5, 0.5),
}


def numbers(fn, p) -> dict:
    s = {k: fn(np.array([[v]]), p)[0, 0] for k, v in SWATCH.items()}
    w_lin = lin(s["white"])
    return {
        "white_light": float(rel_lum(s["white"])),
        "blue_left": float(w_lin[2]),
        "cr_black_on_white": wcag(s["white"], s["black"]),
        "cr_dark_mode_text": wcag(s["dark_text"], s["dark_bg"]),
        "cr_link_on_white": wcag(s["link"], s["white"]),
        "cr_blue_on_black": wcag(s["term_blue"], s["black"]),
        "mid_gray_light": float(rel_lum(s["mid_gray"])),
    }


def lab(xyz, white=None):
    white = D65 if white is None else white
    f = lambda t: np.where(t > (6 / 29) ** 3, np.cbrt(t), t / (3 * (6 / 29) ** 2) + 4 / 29)
    fx, fy, fz = (f(xyz[i] / white[i]) for i in range(3))
    return np.array([116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)])
