"""Shared command highlighting grammar and precomputed terminal colors."""
from functools import lru_cache
import re
import shlex

from . import catalog, grammar, prefs, term, values
from .env import products

SETTINGS_VERBS = {"get", "list", "reset", "set", "try"}

RAMP_SIZE = 256
FALLBACK = ("#ff5d9e", "#ffcc38", "#b671ff")
WORD_SEP = "\x1f"
COLOR = re.compile(r"#[0-9a-fA-F]{6}")


def command_ramp(palette):
    """Pick ordered red-to-violet stops, keeping the deck's colors where it spans that interval."""
    house = term.GOLDEN["rainbow"]
    deck = [color for color in palette["rainbow"] if COLOR.fullmatch(color)]
    hues = [(prefs._hue(color) % 360, color) for color in deck if prefs._hue(color) >= 0]
    hues = sorted(((hue - 360 if hue >= 330 else hue), color) for hue, color in hues)
    if hues and hues[0][0] <= 30 and hues[-1][0] >= 260 and len({round(hue / 30) for hue, _ in hues}) >= 5:
        stops = [color for hue, color in hues if hue <= 295]
        if not stops or prefs._hue(stops[-1]) < 260:
            stops.append(house[-1])
    else:
        stops = house
    samples = [term.along(stops, index / (RAMP_SIZE - 1)) for index in range(RAMP_SIZE)]
    return prefs._readable(samples, palette["bg"], 4.5)


@lru_cache(maxsize=128)
def sample(ramp, length):
    if length <= 1:
        return ramp[:length]
    return tuple(ramp[index * (len(ramp) - 1) // (length - 1)] for index in range(length))


def closed_settings(cat):
    """Known setting domains where a free-form catalog VALUE alone would overstate validity."""
    settings = {item["key"]: item.get("values") for item in cat.of_kind("setting")}
    specs = {
        "lock set background": settings.get("bouncer.background"),
        "lock set crt": settings.get("bouncer.crt"),
        "bar set profile": settings.get("topshelf.profile"),
        "kickflip set backdrop": ["starfield", "aurora", "grid", "embers", "rain", "plain", "wallpaper", "solid"],
        "boombox set enabled": ["on", "off", "true", "false", "default"],
        "fx set enabled": ["true", "false"],
        "fx set open": "@drip-open",
        "fx set close": "@drip-close",
    }
    domains = {}
    aliases = {"bar": "shelf", "boombox": "sound", "fx": "drip"}
    for prefix, spec in specs.items():
        options = [value for value, _ in values.provide(spec)]
        if not options:
            continue
        if prefix.endswith((" set open", " set close")):
            options.extend(("off", "shuffle"))
        if prefix.endswith(" set close"):
            options.extend(("glitch", "glitch_out", "glitchout", "silk"))
        literal = "|".join(re.escape(value) for value in options)
        domain = f'^({literal}|["]({literal})["])$'
        if prefix == "lock set background":
            domain = f'^({literal}|["]({literal})["]|[^/]*[/].*|[^.]*[.].*)$'
        domains[prefix] = domain
        move, rest = prefix.split(" ", 1)
        if move in aliases:
            domains[f"{aliases[move]} {rest}"] = domain
    return domains


def command_patterns(cat):
    """Catalog command shapes over decoded shell words separated by WORD_SEP."""
    paths = {it["path"]: it for it in cat.of_kind("command") if " " not in it["path"]}
    patterns = {}
    sep = WORD_SEP
    free = f"[^{sep}]*"
    for item in cat.of_kind("command"):
        if item.get("planned") or item["path"] in SETTINGS_VERBS:
            continue
        words = item["path"].split()
        if item.get("handler"):
            routes = (item["path"], *item.get("aliases", []), *item.get("legacy_aliases", []))
            for route in routes:
                name, *parts = route.split()
                tail = "".join(sep + re.escape(word) for word in parts)
                patterns.setdefault(name, set()).add(tail + f"({sep}(-h|--help))?")
            continue
        root = paths[words[0]]
        tail = "".join(sep + re.escape(word) for word in words[1:])
        flagged = []
        for flag in item["flags"]:
            name = re.escape(flag["name"])
            if flag.get("arg"):
                vals = flag.get("values")
                choices = "|".join(re.escape(word) for word, _ in values.provide(vals)) if isinstance(vals, list) else ""
                name += f"(=|{sep})" + (f"({choices})" if choices else free)
            flagged.append(name)
        if item["path"] in ("lock set", "lock unset"):
            flagged.append("--preview")
        flags = f"({sep}({'|'.join(flagged)}))*" if flagged else ""
        tail += flags
        for argument in item["args"]:
            spec = argument.get("values")
            options = values.provide(spec) if isinstance(spec, list) else []
            literal = [re.escape(word) for word, _ in options]
            # Providers can grow live. Numeric examples are usually samples from a range.
            token = "(" + "|".join(literal) + ")" if literal and not any(word[:1].isdigit() for word, _ in options) else free
            segment = f"({sep}{token}{flags})"
            tail += segment + ("*" if argument.get("repeat") and argument.get("optional") else
                               "+" if argument.get("repeat") else "?" if argument.get("optional") else "")
        for move in (words[0], *root.get("aliases", [])):
            forms = patterns.setdefault(move, set())
            forms.add(tail)
            if root.get("validate", {}).get("kind") == "argparse":
                forms.add("".join(sep + re.escape(word) for word in words[1:]) + f"{sep}(-h|--help)")
            if move == products.PET_COMMAND:
                for spelling in products.PET_SPELLINGS:
                    name, *more = spelling.split()
                    patterns.setdefault(name, set()).add("".join(sep + word for word in more) + tail)
    return {move: "^(" + "|".join(sorted(forms)) + ")$" for move, forms in patterns.items()}


class Recognizer:
    def __init__(self):
        self.cat = catalog.load()
        self.paths = {word: re.compile(pattern) for word, pattern in command_patterns(self.cat).items()}
        self.domains = {key: re.compile(pattern) for key, pattern in closed_settings(self.cat).items()}

    @lru_cache(maxsize=512)
    def valid(self, text):
        try:
            words = shlex.split(text)
        except ValueError:
            return False
        if not words or words[0] != "bro" or any(WORD_SEP in word for word in words):
            return False
        if len(words) == 1:
            return True
        if words[1] in SETTINGS_VERBS:
            from .highlight_settings import recognized
            status = recognized(words[1:])
            if status is not None:
                return status
        tokens = [word for word in words[1:] if word != "--preview"]
        if len(tokens) == 4:
            domain = self.domains.get(" ".join(tokens[:3]))
            if domain and not domain.fullmatch(tokens[3]):
                return False
        pattern = self.paths.get(words[1])
        rest = WORD_SEP + WORD_SEP.join(words[2:]) if len(words) > 2 else ""
        if pattern and pattern.fullmatch(rest):
            return True
        _, status = grammar.resolve(words[1:], self.cat, fuzzy=False)
        return status == "ok"
