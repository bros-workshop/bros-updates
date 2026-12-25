"""lingo's settings: the HyprBro terminal's welcome, its text colors, the pink bias, motion.

Values: default ← the deck's `lingo.*` keys (a deck can opt out of the rainbow) ← your own choice in
~/.config/hyprbro/lingo/settings.json (`bro term set KEY VALUE`, the Customize page, the sentences).
The shells read the welcome choice from a plain file next to it (`welcome`), so it's kept in step.
"""
import json

from . import env

SPEC = {
    "welcome": {"default": "neon", "values": ["bros", "neon", "motif", "sunset", "cube", "random", "daily", "off"]},
    "text": {"default": "rainbow", "values": ["rainbow", "deck", "synthwave", "sunset", "ice", "candy"]},
    "pink_bias": {"default": 0.25, "min": 0.0, "max": 1.0},
    "motion": {"default": True},
}


def local_file():
    return env.lingo_config() / "settings.json"


def _local(f=None) -> dict:
    try:
        d = json.loads((f or local_file()).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _deck() -> dict:
    try:
        d = json.loads(env.deck_file().read_text())
        v = d.get("lingo")
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def valid(key: str, value):
    """The value, normalized, or raise ValueError."""
    s = SPEC.get(key)
    if s is None:
        raise ValueError(f"no setting {key!r} (one of: {', '.join(SPEC)})")
    if "values" in s:
        v = str(value).lower()
        if v not in s["values"]:
            raise ValueError(f"{key}: {value!r}? one of: {', '.join(s['values'])}")
        return v
    if isinstance(s["default"], bool):
        if isinstance(value, bool):
            return value
        v = str(value).lower()
        if v in ("true", "on", "yes", "1"):
            return True
        if v in ("false", "off", "no", "0"):
            return False
        raise ValueError(f"{key}: true or false")
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{key}: a number from {s['min']:g} to {s['max']:g}") from None
    return max(s["min"], min(s["max"], round(v, 3)))


def get(key: str):
    """(value, where): where = 'yours' | 'deck' | 'default'."""
    loc = _local()
    if key == "welcome" and key not in loc:  # round 3 kept the choice as a plain word
        try:
            w = (env.lingo_config() / "welcome").read_text().strip()
            if w in SPEC["welcome"]["values"]:
                loc = dict(loc, welcome=w)
        except OSError:
            pass
    if key in loc:
        try:
            return valid(key, loc[key]), "yours"
        except ValueError:
            pass
    dk = _deck()
    if key in dk:
        try:
            return valid(key, dk[key]), "deck"
        except ValueError:
            pass
    return SPEC[key]["default"], "default"


def value(key: str):
    return get(key)[0]


def put(key: str, v) -> None:
    v = valid(key, v)
    d = _local()
    d[key] = v
    env.atomic_write(local_file(), json.dumps(d, indent=1) + "\n")
    _sync()


def unset(key: str) -> None:
    if key not in SPEC:
        raise ValueError(f"no setting {key!r} (one of: {', '.join(SPEC)})")
    d = _local()
    d.pop(key, None)
    env.atomic_write(local_file(), json.dumps(d, indent=1) + "\n")
    _sync()


def _sync() -> None:
    """The shells read the welcome choice as a plain word (no JSON parsing before the prompt)."""
    d = _local()
    f = env.lingo_config() / "welcome"
    if "welcome" in d:
        env.atomic_write(f, f"{d['welcome']}\n")
    else:
        try:
            f.unlink()
        except OSError:
            pass


# ------------------------------------------------------------------------------------------- the text gradient
HOT_PINK = "#ff3f9e"
NAMED = {
    "synthwave": ["#ff3f9e", "#c35cff", "#6f7bff", "#38d9de"],
    "sunset": ["#ffd166", "#ff922b", "#ff3f9e", "#b669ff"],
    "ice": ["#e8f6ff", "#7fdcff", "#5185ff", "#b669ff"],
    "candy": ["#ff8fc8", "#c9a7ff", "#7ff0c8", "#8fd3ff"],
}
HOUSE = ["#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"]


def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _hex(c):
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(v * 255))) for v in c)


def _lum(c):
    def lin(v):
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(v) for v in c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_lum(_rgb(a)), _lum(_rgb(b))), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _hue(h: str) -> float:
    import colorsys
    r, g, b = _rgb(h)
    hh, _l, s = colorsys.rgb_to_hls(r, g, b)
    return hh * 360 if s > 0.25 else -1


def _is_rainbow(cols) -> bool:
    """A real rainbow: at least five distinct hues spread around the wheel."""
    hues = sorted({round(_hue(c) / 30) for c in cols if _hue(c) >= 0})
    return len(hues) >= 5


def _readable(cols, bg: str, need: float = 3.0):
    """Darken (light decks) or lighten (dark ones) each stop until it reads on the deck's background."""
    out = []
    light_bg = _lum(_rgb(bg)) > 0.4 or contrast("#ffffff", bg) < need
    endpoint = "#000000" if light_bg else "#ffffff"
    for c in cols:
        rgb = _rgb(c)
        for _ in range(24):
            if contrast(_hex(rgb), bg) >= need:
                break
            rgb = tuple(v * 0.85 for v in rgb) if light_bg else tuple(v + (1 - v) * 0.15 for v in rgb)
        color = _hex(rgb)
        out.append(color if contrast(color, bg) >= need else endpoint)
    return out


def text_gradient(pal: dict, mode: str | None = None, bias: float | None = None) -> list[str]:
    """The terminal's text gradient. rainbow (default): pink first and a little wider — pink, red, orange,
    yellow, green, cyan, blue, violet — so pink is what you notice first without it becoming a pink theme."""
    mode = mode or value("text")
    bias = value("pink_bias") if bias is None else bias
    if mode == "deck":
        return list(pal["rainbow"])
    if mode in NAMED:
        return _readable(NAMED[mode], pal["bg"])
    base = [c for c in pal["rainbow"]] if _is_rainbow(pal["rainbow"]) else list(HOUSE)
    base = sorted(base, key=lambda c: (_hue(c) if _hue(c) >= 0 else 999))  # red → … → violet
    stops = [HOT_PINK] + base
    w = [1.0 + 3.0 * bias] + [1.0] * (len(base) - 1)  # the pink → red span widens with the bias
    total = sum(w)
    out = []
    n = 24
    for i in range(n):
        t = i / (n - 1) * total
        k = 0
        while k < len(w) - 1 and t > w[k]:
            t -= w[k]
            k += 1
        f = min(1.0, t / w[k])
        a, b = _rgb(stops[k]), _rgb(stops[min(k + 1, len(stops) - 1)])
        out.append(_hex(tuple(a[j] + (b[j] - a[j]) * f for j in range(3))))
    return _readable(out, pal["bg"])
