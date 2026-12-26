"""Deck access and color helpers shared by the Fit generators.

Reads the resolved deck JSON ($HYPRBRO_DECK) and fills every key Fit uses with a default, so the
generators work without a deck, with a partial deck, or with a deck written for an older schema.
"""
import json
import math
import os


class _LazyNumpy:
    """numpy is imported on first use: the cheap paths (deck reading, theme names) stay fast."""

    def __getattr__(self, k):
        import numpy
        globals()["np"] = numpy
        return getattr(numpy, k)


np = _LazyNumpy()

DEFAULTS = {
    "name": "golden-era",
    "palette": {
        "rainbow": ["#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"],
        "accent": "#38d9de", "accent2": "#b669ff",
        "bg": "#0b0d12", "surface": "#161a22", "fg": "#e8ecf4", "muted": "#8b93a7",
        "good": "#45da72", "warn": "#ffdf44", "bad": "#ff4545",
        "terminal": {},
    },
    "window": {"rounding": 14, "rounding_power": 4, "opacity_active": 0.70, "opacity_inactive": 0.50},
    "cursor": {"theme": "HyprBro-Rainbow", "size": 48, "animation": "full", "style": "sharp", "stance": "regular"},
    "fit": {
        "icons": "HyprBro", "gtk": "HyprBro", "color_scheme": "dark",
        "font_ui": "Inter 11", "font_mono": "JetBrains Mono 11",
        "icon_style": "glass",        # glass | candy
        "colors": "deck",             # deck: Fit's color layer overrides Noctalia's | noctalia: leave colors to Noctalia
        "gtk_glass": False,           # translucent GTK window backgrounds (off: windows are already 70 % opaque)
        "folder_glass": "aero",       # aero: Frutiger Aero glass, HyprBro edition (folders v5) | smoked: the v4 smoked glass
    },
}


def _merge(base, over):
    if not isinstance(base, dict) or not isinstance(over, dict):
        return over if over is not None else base
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(base.get(k), v) if k in base else v
    return out


def load(path=None):
    """Return the deck merged over DEFAULTS. Missing/broken file -> defaults."""
    path = path or os.environ.get("HYPRBRO_DECK")
    deck = {}
    if path and os.path.isfile(path):
        try:
            with open(path) as f:
                deck = json.load(f)
        except (OSError, ValueError):
            deck = {}
    merged = _merge(DEFAULTS, deck if isinstance(deck, dict) else {})
    pal = merged["palette"]
    rb = pal.get("rainbow") or DEFAULTS["palette"]["rainbow"]
    if isinstance(rb, str):
        rb = [rb]
    rb = [c for c in rb if parse_hex(c) is not None] or DEFAULTS["palette"]["rainbow"]
    pal["rainbow"] = rb[:8]
    for k, v in DEFAULTS["palette"].items():
        if k not in ("rainbow", "terminal") and parse_hex(pal.get(k)) is None:
            pal[k] = v
    return merged


def get(deck, dotted, default=None):
    cur = deck
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def pointer_colors(deck):
    """The two colors of the Two-Tone pointer, exactly as named: `cursor.colors`, else the deck's two accents."""
    named = get(deck, "cursor.colors")
    if isinstance(named, list) and len(named) == 2 and all(parse_hex(c) for c in named):
        return [to_hex(parse_hex(c)) for c in named]
    return [deck["palette"]["accent"], deck["palette"]["accent2"]]


# ---------------------------------------------------------------------------------------- color
def parse_hex(s):
    if not isinstance(s, str):
        return None
    s = s.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) == 8:
        s = s[:6]
    if len(s) != 6:
        return None
    try:
        return tuple(int(s[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    except ValueError:
        return None


def rgb(s):
    c = parse_hex(s)
    return c if c is not None else (1.0, 0.0, 1.0)


def to_hex(c):
    return "#%02x%02x%02x" % tuple(int(round(max(0.0, min(1.0, v)) * 255)) for v in c[:3])


def _srgb_to_lin(c):
    c = np.asarray(c, dtype=np.float64)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _lin_to_srgb(c):
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)


def rgb_to_oklab(c):
    r, g, b = _srgb_to_lin(c).T if np.ndim(c) > 1 else _srgb_to_lin(c)
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l, m, s = np.cbrt(l), np.cbrt(m), np.cbrt(s)
    L = 0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s
    A = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s
    B = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s
    return np.stack([L, A, B], axis=-1)


def oklab_to_rgb(lab):
    lab = np.asarray(lab, dtype=np.float64)
    L, A, B = lab[..., 0], lab[..., 1], lab[..., 2]
    l = (L + 0.3963377774 * A + 0.2158037573 * B) ** 3
    m = (L - 0.1055613458 * A - 0.0638541728 * B) ** 3
    s = (L - 0.0894841775 * A - 1.2914855480 * B) ** 3
    r = 4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s
    g = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s
    b = -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s
    return _lin_to_srgb(np.stack([r, g, b], axis=-1))


def cyclic_lut(stops, n=1024):
    """n x 3 float sRGB LUT that runs through the stops and wraps back to the first (OKLCh, short hue path)."""
    cols = [rgb(s) for s in stops]
    if len(cols) == 1:
        return np.tile(np.array(cols[0]), (n, 1))
    lab = rgb_to_oklab(np.array(cols))
    Lc = lab[:, 0]
    C = np.hypot(lab[:, 1], lab[:, 2])
    H = np.arctan2(lab[:, 2], lab[:, 1])
    k = len(cols)
    t = np.arange(n) / n * k
    i0 = np.floor(t).astype(int) % k
    i1 = (i0 + 1) % k
    f = t - np.floor(t)
    f = f * f * (3 - 2 * f) * 0.35 + f * 0.65          # slight ease: colors dwell a little on each stop
    dh = H[i1] - H[i0]
    dh = (dh + math.pi) % (2 * math.pi) - math.pi
    h = H[i0] + dh * f
    c = C[i0] + (C[i1] - C[i0]) * f
    lightness = Lc[i0] + (Lc[i1] - Lc[i0]) * f
    out = oklab_to_rgb(np.stack([lightness, c * np.cos(h), c * np.sin(h)], axis=-1))
    return np.clip(out, 0, 1)


def mix(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


# One color at a time, in plain Python: the toolkit files need a few dozen, and starting numpy costs more than
# everything else in them. Same numbers as the array versions above.
def _lin(v):
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def _unlin(v):
    v = min(1.0, max(0.0, v))
    return 12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055


def oklab(c):
    r, g, b = (_lin(v) for v in c)
    l = math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
    m = math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    s = math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    return (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s)


def from_oklab(lightness, a, b):
    l = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s = (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3
    return (_unlin(4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s),
            _unlin(-1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s),
            _unlin(-0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s))


def luminance(c):
    r, g, b = (_lin(float(v)) for v in c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def lighten(c, amt):
    lightness, a, b = oklab(c)
    return from_oklab(min(1.0, lightness + amt), a, b)


def saturate(c, factor):
    lightness, a, b = oklab(c)
    return from_oklab(lightness, a * factor, b * factor)


def hue_rotate(c, deg):
    lightness, a, b = oklab(c)
    r = math.radians(deg)
    return from_oklab(lightness, a * math.cos(r) - b * math.sin(r), a * math.sin(r) + b * math.cos(r))
