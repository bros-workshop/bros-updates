"""Color helpers: parsing, Hyprland/Noctalia formats, OKLab mixing, WCAG contrast."""
import math
import re

HEX = re.compile(r"^#([0-9a-fA-F]{6})([0-9a-fA-F]{2})?$")


def parse(c: str) -> tuple[float, float, float, float]:
    m = HEX.match(c or "")
    if not m:
        raise ValueError(f"not a color: {c!r} (want #rrggbb or #rrggbbaa)")
    h = m.group(1)
    a = int(m.group(2), 16) / 255 if m.group(2) else 1.0
    return int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, a


def fmt(r: float, g: float, b: float, a: float = 1.0, alpha: bool = False) -> str:
    def c8(x): return max(0, min(255, round(x * 255)))
    s = f"#{c8(r):02x}{c8(g):02x}{c8(b):02x}"
    return s + f"{c8(a):02x}" if alpha or a < 0.999 else s


def hypr(c: str) -> str:
    """'#rrggbb[aa]' -> 'rgba(rrggbbaa)' (Hyprland color string)."""
    r, g, b, a = parse(c)
    return "rgba(" + fmt(r, g, b, a, alpha=True)[1:] + ")"


def strip_alpha(c: str) -> str:
    r, g, b, _ = parse(c)
    return fmt(r, g, b)


def with_alpha(c: str, a: float) -> str:
    r, g, b, _ = parse(c)
    return fmt(r, g, b, a, alpha=True)


# sRGB <-> OKLab
def _lin(x): return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4
def _gam(x): return 12.92 * x if x <= 0.0031308 else 1.055 * (max(x, 0) ** (1 / 2.4)) - 0.055


def to_oklab(c: str):
    r, g, b, _ = parse(c)
    r, g, b = _lin(r), _lin(g), _lin(b)
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l, m, s = (math.copysign(abs(v) ** (1 / 3), v) for v in (l, m, s))
    return (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s)


def from_oklab(L, a, b) -> str:
    l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    r = 4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s
    g = -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s
    bb = -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s
    return fmt(*(min(1, max(0, _gam(v))) for v in (r, g, bb)))


def mix(c1: str, c2: str, t: float) -> str:
    """OKLab interpolation, t=0 -> c1, t=1 -> c2 (alpha dropped)."""
    a, b = to_oklab(c1), to_oklab(c2)
    return from_oklab(*(x + (y - x) * t for x, y in zip(a, b)))


def lightness(c: str) -> float:
    return to_oklab(c)[0]


def chroma(c: str) -> float:
    _, a, b = to_oklab(c)
    return math.hypot(a, b)


def set_lightness(c: str, L: float) -> str:
    _, a, b = to_oklab(c)
    return from_oklab(L, a, b)


def luminance(c: str) -> float:
    r, g, b, _ = parse(c)
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def contrast(c1: str, c2: str) -> float:
    l1, l2 = sorted((luminance(c1), luminance(c2)), reverse=True)
    return (l1 + 0.05) / (l2 + 0.05)


def on_color(c: str, dark: str = "#101114", light: str = "#ffffff") -> str:
    """Readable text color on top of c."""
    return dark if contrast(c, dark) >= contrast(c, light) else light


def is_neutral(c: str, tol: float = 0.012) -> bool:
    """Color-neutral (gray) within a small OKLab chroma tolerance."""
    return chroma(c) <= tol
