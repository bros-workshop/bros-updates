"""Adaptive contrast treatment: keeps a head readable on whatever page he stands in front of.

Works on the rendered pixels, never on a head design.  A band just inside the head's solid outline
is measured against the backdrop in OKLab (so hue counts, not only brightness); where that rim is
weak, a soft shade (on a bright page) or light spill (on a dark one) fades in around just that part
of the head, tinted from the rim's own color.  Where the head already reads, nothing is drawn.
Effect pixels (fog, flame edges, glow) are never veiled: the treatment fades out under them.
"""
from __future__ import annotations


class _Numpy:
    """Loads numpy the first time a halo is measured. The 3D figure never needs one."""
    def __getattr__(self, name):
        global np
        import numpy as np
        return getattr(np, name)


np = _Numpy()

TARGET = 0.22          # OKLab distance at or above which a rim pixel counts as legible
WEAK_SHARE = 0.10      # nothing is drawn unless this share of the rim is weak
MAX_ALPHA = 0.60       # strongest the treatment ever gets
SOFT_ALPHA = 0.40      # ... for a translucent (fog or glow) head
DARK, LIGHT = 0.05, 0.97


def _pixels(surface, shrink=1):
    """Straight RGB and alpha arrays of an ARGB32 surface, box-averaged down by `shrink`."""
    surface.flush()
    w, h = surface.get_width(), surface.get_height()
    buf = np.ndarray((h, surface.get_stride() // 4, 4), np.uint8, surface.get_data())[:, :w].astype(np.float32) / 255.0
    if shrink > 1:
        pad = ((0, -h % shrink), (0, -w % shrink), (0, 0))
        buf = np.pad(buf, pad).reshape(-(-h // shrink), shrink, -(-w // shrink), shrink, 4).mean((1, 3))
    a = buf[..., 3]
    rgb = buf[..., 2::-1] / np.maximum(a, 1e-4)[..., None]
    return rgb.clip(0, 1), a


def _oklab(rgb):
    c = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    m1 = np.array([[0.4122214708, 0.5363325363, 0.0514459929],
                   [0.2119034982, 0.6806995451, 0.1073969566],
                   [0.0883024619, 0.2817188376, 0.6299787005]], np.float32)
    lms = np.cbrt(c @ m1.T)
    m2 = np.array([[0.2104542553, 0.7936177850, -0.0040720468],
                   [1.9779984951, -2.4285922050, 0.4505937099],
                   [0.0259040371, 0.7827717662, -0.8086757660]], np.float32)
    return lms @ m2.T


def _delta(a, b):
    return np.sqrt(((_oklab(a) - _oklab(b)) ** 2).sum(-1))


def _window(a, r, op, disc=False):
    p = np.pad(a, r)
    h, w = a.shape
    out = a.copy()
    for dy in range(2 * r + 1):
        for dx in range(2 * r + 1):
            if not disc or (dy - r) ** 2 + (dx - r) ** 2 <= r * r + 1:
                out = op(out, p[dy:dy + h, dx:dx + w])
    return out


def _blur(a, sigma):
    r = max(1, int(sigma * 2.5))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    p = np.pad(a, ((0, 0), (r, r)))
    a = sum(k[i] * p[:, i:i + a.shape[1]] for i in range(2 * r + 1))
    p = np.pad(a, ((r, r), (0, 0)))
    return sum(k[i] * p[i:i + a.shape[0]] for i in range(2 * r + 1))


def _smooth(lo, hi, x):
    t = np.clip((x - lo) / (hi - lo), 0, 1)
    return t * t * (3 - 2 * t)


def _geometry(a, rgb, unit, focus):
    """The solid head mask, the band just inside its outline, and a weight that is 1 on the head and
    fades out past it and down the neck.  `focus` = (x, y, head radius) in device pixels."""
    seen = a[a > 0.05]
    if not seen.size:
        return None
    # solid: the body of the silhouette (a fog head never gets opaque, so the bar follows its density)
    thr = float(np.clip(np.percentile(seen, 90) * 0.9, 0.3, 0.85))
    yy, xx = np.mgrid[:a.shape[0], :a.shape[1]].astype(np.float32)
    if focus is None:
        weight, near = np.ones_like(a), np.ones(a.shape, bool)
    else:
        d = np.hypot(xx - focus[0], yy - focus[1]) / focus[2]
        below = (yy - focus[1]) / focus[2]
        weight = ((1 - _smooth(1.2, 1.9, d)) * (1 - _smooth(1.1, 1.55, below))).astype(np.float32)
        near = (d < 1.35) & (below < 1.1)
    solid = (a > thr) & near
    inner, outer = max(1, round(1.5 * unit)), max(2, round(3.5 * unit))
    band = (_window(a, inner, np.minimum) > thr) & ~(_window(a, outer, np.minimum) > thr) & near
    if not band.any():
        band = solid & ~(_window(a, 1, np.minimum) > thr)
    if not band.any() or not solid.any():
        return None
    return thr, solid, band, weight


def _rim_delta(a, rgb, found, bg, unit):
    """How well each rim pixel reads against the page behind it, in OKLab: its own lightness difference,
    combined with the largest color (chroma) difference among the solid pixels within about 3 px, so a
    rainbow ring, a cyan edge or a flame counts even where its lightness matches the page."""
    thr, solid, band, _ = found
    comp = a[..., None] * rgb + (1 - a[..., None]) * bg
    lab, ref = _oklab(comp), _oklab(bg)
    d_l = np.abs(lab[..., 0] - ref[..., 0])
    d_c = np.where(solid, np.hypot(lab[..., 1] - ref[..., 1], lab[..., 2] - ref[..., 2]), 0).astype(np.float32)
    d_c = _window(d_c, max(1, round(3 * unit)), np.maximum, True)
    return np.hypot(d_l, d_c)[band]


# Per-deck judgment, from looking at each head on each page (None = the head reads everywhere; draw
# nothing).  side: the page tone the head is weak on; zone: where on the head the shortfall is;
# reach/sigma in px at 72 high; tint: the spill color (shade on a bright page, light on a dark one).
SPECS = {
    "golden-era": None,      # the rainbow ring reads on every page
    "hellfire": None,        # flame and cyan face read on every page
    "zalgo": None,           # its colored rim and big eyes carry it
    "business": None,
    "abracadabro": None,     # persimmon and midnight silk read on every page
    "moonshine": None,       # lit wings on a dark page, a dark ball on a bright one
    "hyperborea": dict(side="light", zone="right", reach=1.5, sigma=2.6, cap=0.68, tint=(0.22, 0.30, 0.40)),
    "vaporwave": dict(side="light", zone="top", reach=0.8, sigma=1.8, cap=0.60, tint=(0.30, 0.15, 0.20)),
    "gamergirl": dict(side="dark", zone="bottom", reach=0.8, sigma=2.0, cap=0.40, tint=(0.95, 0.88, 0.84)),
    "hackerman": dict(side="dark", zone="all", reach=0.6, sigma=1.2, cap=0.70, tint=(0.45, 0.62, 0.62)),
}


def _spec_plan(spec, a, solid, weight, bl, unit, focus):
    k = _smooth(0.55, 0.8, bl) if spec["side"] == "light" else 1 - _smooth(0.2, 0.45, bl)
    if k <= 0.01:
        return None
    yy, xx = (g.astype(np.float32) for g in np.mgrid[:a.shape[0], :a.shape[1]])
    zone = np.ones_like(a)
    if spec["zone"] != "all" and focus is not None:
        t = (yy - focus[1]) / focus[2]
        u = (xx - focus[0]) / focus[2]
        if spec["zone"] == "top":
            zone = 1 - _smooth(-0.35, 0.15, t)
        elif spec["zone"] == "right":      # the pale side of the fog, easing to a faint share all round
            zone = 0.3 + 0.7 * _smooth(-0.5, 0.6, u)
        else:
            zone = _smooth(-0.1, 0.45, t)
    core = _window(solid.astype(np.float32), max(1, round(spec["reach"] * unit)), np.maximum, True)
    spread = _blur(core, spec["sigma"] * unit) ** 0.6
    alpha = (spread * zone * weight * spec["cap"] * k).astype(np.float32)
    color = np.broadcast_to(np.asarray(spec["tint"], np.float32), a.shape + (3,))
    return alpha, color, a


def applies(deck, backdrop):
    """Whether any treatment can be drawn for this deck on this backdrop, decided before any pixel work."""
    if backdrop is None:
        return False
    if deck in SPECS:
        spec = SPECS[deck]
        if spec is None:
            return False
        bl = min(1.0, max(0.0, float(backdrop)))
        return (_smooth(0.55, 0.8, bl) if spec["side"] == "light" else 1 - _smooth(0.2, 0.45, bl)) > 0.01
    return True


def _plan(surface, backdrop, density, height, focus, deck=None, shrink=1):
    """(halo alpha, halo rgb) arrays, or None when the head reads or the backdrop is unknown."""
    if not applies(deck, backdrop):
        return None
    bl = min(1.0, max(0.0, float(backdrop)))
    rgb, a = _pixels(surface, shrink)
    unit = max(0.6, density * height / 72.0 / shrink)
    if shrink > 1 and focus is not None:
        focus = (focus[0] / shrink, focus[1] / shrink, focus[2] / shrink)
    found = _geometry(a, rgb, unit, focus)
    if found is None:
        return None
    thr, solid, band, weight = found
    if deck in SPECS:
        return _spec_plan(SPECS[deck], a, solid, weight, bl, unit, focus)
    page = np.full(a.shape + (3,), bl, np.float32)
    dist = _rim_delta(a, rgb, found, page, unit)
    if float((dist < TARGET).mean()) < WEAK_SHARE:
        return None
    # where the rim is weak (spread a little along the rim and outward): a local deficit
    weak = np.zeros(a.shape, np.float32)
    weak[band] = np.clip((TARGET - dist) / TARGET, 0, 1)
    sigma = 2.2 * unit
    support = _blur(band.astype(np.float32), sigma)
    local = np.where(support > 0.02, _blur(weak, sigma) / np.maximum(support, 1e-3), 0)
    need = _smooth(0.12, 0.5, local)
    # a wide soft falloff from the solid core only
    translucent = float(np.percentile(a[a > 0.05], 90)) < 0.85
    reach = (1.5 if translucent else 0.8) * unit
    core = _window(solid.astype(np.float32), max(1, round(reach)), np.maximum, True)
    spread = _blur(core, (2.6 if translucent else 1.9) * unit) ** 0.6
    cap = SOFT_ALPHA if translucent else MAX_ALPHA
    # tint: dark on a bright page, light on a dark one (on a mid page opposite the rim), blended with the rim's own color
    rim = np.stack([_blur(np.where(band, rgb[..., i], 0), sigma) for i in range(3)], -1) / np.maximum(support, 1e-3)[..., None]
    rim_l = rim @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    dark = (bl > 0.62) | ((bl >= 0.38) & (rim_l > bl))
    color = np.where(dark[..., None], 0.5 * DARK + 0.5 * rim * 0.35, 0.5 * LIGHT + 0.5 * (1 - (1 - rim) * 0.35))
    ungated = (spread * need * weight * cap).astype(np.float32)
    return ungated, color.clip(0, 1).astype(np.float32), a


def legibility(surface, backdrop, density=1.0, height=72, focus=None, treated=True, deck=None):
    """10th-percentile OKLab distance of the head's inner rim from its surroundings: the page, or the
    page plus the treatment when `treated` (the surface must hold the figure without any halo)."""
    bl = 0.5 if backdrop is None else float(backdrop)
    rgb, a = _pixels(surface)
    found = _geometry(a, rgb, max(0.6, density * height / 72.0), focus)
    if found is None:
        return 0.0
    band = found[2]
    unit = max(0.6, density * height / 72.0)
    bg = np.full(a.shape + (3,), bl, np.float32)
    plan = _plan(surface, backdrop, density, height, focus, deck) if treated else None
    if plan is not None:
        alpha, color, _ = plan       # the halo as it lies just outside the rim, before it fades under the figure
        bg = alpha[..., None] * color + (1 - alpha[..., None]) * bg
    return float(np.percentile(_rim_delta(a, rgb, found, bg, unit), 10))


def halo(surface, backdrop, density=1.0, height=72, focus=None, deck=None):
    """(premultiplied ARGB halo surface, shrink) to paint under the figure, scaled up by `shrink`, or
    None when nothing is needed.  Above density 1.5 the mask work runs at half size (the spill is soft)."""
    import cairo
    shrink = 2 if density > 1.5 else 1
    plan = _plan(surface, backdrop, density, height, focus, deck, shrink)
    if plan is None:
        return None
    alpha, color, fig = plan
    alpha = alpha * (1 - _smooth(0.2, 0.6, fig))     # never veil effect pixels: fade out under translucent ones
    out = cairo.ImageSurface(cairo.FORMAT_ARGB32, alpha.shape[1], alpha.shape[0])
    data = np.ndarray((alpha.shape[0], out.get_stride() // 4, 4), np.uint8, out.get_data())
    data[:, :alpha.shape[1], :3] = (alpha[..., None] * color[..., ::-1] * 255).astype(np.uint8)
    data[:, :alpha.shape[1], 3] = (alpha * 255).astype(np.uint8)
    out.mark_dirty()
    return out, shrink


def edge_separation(surface, backdrop, density=1.0, height=72, focus=None, treated=True, deck=None):
    """10th-percentile OKLab distance between the head just inside its outline (2-4 px in) and the
    surroundings just outside it (1-3 px out), as finally composited: the figure over the page and,
    when `treated`, the halo.  Local means, so a ring, a glow or a dark disc each count as they look."""
    bl = 0.5 if backdrop is None else float(backdrop)
    rgb, a = _pixels(surface)
    unit = max(0.6, density * height / 72.0)
    found = _geometry(a, rgb, unit, focus)
    if found is None:
        return 0.0
    thr, solid, band, weight = found
    bg = np.full(a.shape + (3,), bl, np.float32)
    plan = _plan(surface, backdrop, density, height, focus, deck) if treated else None
    if plan is not None:
        alpha, color, _ = plan
        alpha = alpha * (1 - _smooth(0.2, 0.6, a))
        bg = alpha[..., None] * color + (1 - alpha[..., None]) * bg
    comp = a[..., None] * rgb + (1 - a[..., None]) * bg
    near = (~solid) & (_window(solid.astype(np.float32), max(2, round(3 * unit)), np.maximum, True) > 0)
    sigma = 1.8 * unit

    def local(mask):
        w = _blur(mask.astype(np.float32), sigma)
        mean = np.stack([_blur(np.where(mask, comp[..., i], 0), sigma) for i in range(3)], -1)
        return mean / np.maximum(w, 1e-3)[..., None], w
    inside, wi = local(band)
    outside, wo = local(near)
    ok = band & (wo > 0.02)
    dist = _delta(inside, outside)[ok]
    return float(np.percentile(dist, 10)) if dist.size else 0.0
