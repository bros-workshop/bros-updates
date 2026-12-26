"""The sentence grammar: `bro ride the hellfire deck` -> `bro deck ride hellfire`.

Deterministic, not an LLM. Phrases live in the catalog ([[phrase]]: say = patterns, run = canonical
command template). A pattern is words, `(optional)` words, `a|b` alternatives and `{slot}`s. Input is
normalized (lower case, contractions expanded, punctuation dropped); filler words ("the", "please", "bro",
…) in the input are skipped when they don't match the pattern. The most specific match wins (most literal
words); a tie between different commands is ambiguous and never runs. Slots are checked against real values
(decks, levels, effects, keys…); a slot that only matched fuzzily marks the match `guessed`, which the runner
treats like a risky action (it asks first).
"""
from functools import cached_property, lru_cache
import marshal
import re

from . import values
from .env import products

# A product token is one literal even when the display name spans several words.
# Only the current labels are spoken here. The legacy pet CLI stays in the dispatcher.
PRODUCT_WORDS = {
    **{"@" + role: list(products.spellings(name)) for role, name in products.NAMES.items()},
    "@desktop_pet": list(products.PET_SPELLINGS),
    "@desktop_pet's": [name + "'s" for name in products.PET_SPELLINGS],
}
FILLER = {"the", "a", "an", "my", "please", "pls", "plz", "bro", "dude", "man", "now", "just", "can", "you",
          "could", "would", "kindly", "hey", "yo", "real", "quick", "some", "of", "go", "ahead", "ok", "okay",
          "right", "this", "these", "those", "that", "thing", "stuff", "like"}
ARTICLES = {"the", "a", "an", "my"}  # a sentence that says one of these is still itself without it, or with another
CONTRACTIONS = {"what's": "what is", "whats": "what is", "i'm": "i am", "im": "i am", "it's": "it is",
                "don't": "do not", "dont": "do not", "how's": "how is", "where's": "where is",
                "who's": "who is", "whos": "who is", "that's": "that is", "can't": "can not", "cant": "can not",
                "isn't": "is not", "won't": "will not", "let's": "let us", "lets": "let us", "there's": "there is",
                "i'd": "i would", "you're": "you are", "doesn't": "does not", "why's": "why is", "whys": "why is"}
NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10, "fifteen": 15, "twenty": 20,
           "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "ninety": 90, "half": 0.5, "a": 1, "an": 1}


def normalize(text) -> list[str]:
    if isinstance(text, (list, tuple)):
        text = " ".join(text)
    from .spelling import us
    out = []
    for index, part in enumerate(re.split(r"(?i)(?<!\S)(https://\S+)", text)):
        if index % 2:
            out.append(part.lower())
            continue
        part = re.sub(r"[?!,;:\"()]", " ", part.lower().replace("’", "'"))
        part = re.sub(r"(?<![\w+])\.|\.(?![\w])", " ", part)  # preserve "25.5" and "file.txt"
        for word in part.split():
            expansion = CONTRACTIONS.get(word)
            out += expansion.split() if expansion else [us(word.strip("'"))]
    return [w for w in out if w]


# ------------------------------------------------------------------------------------------- slots
@lru_cache(maxsize=8192)
def _lev(a, b, limit=2):
    from .catalog import _lev1
    return _lev1(a, b, limit)


def _typo(said, word) -> bool:
    """One slip in a word of five letters or more. A single slip leaves the first or the last letter alone."""
    return (len(word) >= 5 and -2 < len(said) - len(word) < 2 and (said[0] == word[0] or said[-1] == word[-1])
            and _lev(said, word, 1) <= 1)


def _choose(word: str, options: list[tuple[str, str]], synonyms: dict | None = None):
    """(value, exact) for one candidate word string against provider values; None if nothing fits."""
    w = word.replace(" ", "-")
    if synonyms and word in synonyms:
        return synonyms[word], True
    names = [v for v, _d in options]
    if w in names:
        return w, True
    pre = [n for n in names if n.startswith(w)] if len(w) >= 3 else []
    if len(pre) == 1:
        return pre[0], False
    if len(w) >= 4:
        close = [n for n in names if _lev(w, n) <= (1 if len(w) < 7 else 2)]
        if len(close) == 1:
            return close[0], False
    return None


def _deck_options():
    out = []
    for name, desc in values.decks():
        out.append((name, desc))
    return out


def slot_deck(words):
    said = " ".join(words)
    s = said.removesuffix(" deck")
    options = _deck_options()
    known = {name for name, _ in options}
    if s in known:
        return s, True
    for old, new in values.deck_aliases().items():  # a renamed deck still answers to what it used to be called
        if s in (old, old.replace("-", " ")) and old not in known and new in known:
            return new, True
    def compact(value):
        return re.sub(r"[-' ’]", "", value.casefold())
    matches = {name for name, desc in options if {compact(s), compact(said)} &  # "Bob's Deck" is a name too
               {compact(name), compact(desc.split(" — ")[0].removesuffix(" [yours]"))}}
    if len(matches) == 1:
        return next(iter(matches)), True
    return _choose(s, options) if not matches else None


LEVEL_SYN = {"full": "full-send", "full send": "full-send", "max": "full-send", "everything": "full-send",
             "battery": "chill", "battery mode": "chill", "eco": "chill", "low power": "chill", "power saving": "chill",
             "game": "locked-in", "game mode": "locked-in", "gaming": "locked-in", "locked in": "locked-in",
             "auto": "auto", "automatic": "auto"}


def slot_level(words):
    s = " ".join(words)
    return _choose(s, values.send_levels() + [("auto", "")], LEVEL_SYN)


FIRE_SYN = {"blue": "spirit", "green": "hellfire", "orange": "inferno", "red": "inferno", "normal": "inferno",
            "classic": "inferno", "deck": "palette", "deck colors": "palette",
            "your colors": "custom", "my colors": "custom"}


def slot_fire(words):
    return _choose(" ".join(words), values.drip_fire(), FIRE_SYN)


def slot_open(words):
    syn = {"stars": "stardust", "star dust": "stardust", "glass": "liquid", "water": "liquid", "a portal": "portal",
           "nothing": "none", "no effect": "none", "random": "random"}
    return _choose(" ".join(words), values.drip_open(), syn)


def slot_close(words):
    syn = {"fire": "burn", "flames": "burn", "burning": "burn", "stars": "scatter", "dust": "scatter",
           "nothing": "none", "no effect": "none", "a crt": "glitch-out", "crt": "glitch-out"}
    return _choose(" ".join(words), values.drip_close(), syn)


KEYWORDS = {"super": "SUPER", "win": "SUPER", "windows": "SUPER", "mod": "SUPER", "meta": "SUPER", "ctrl": "CTRL",
            "control": "CTRL", "alt": "ALT", "shift": "SHIFT", "enter": "Return", "return": "Return",
            "space": "Space", "spacebar": "Space", "slash": "/", "tab": "Tab", "escape": "Escape", "esc": "Escape",
            "print": "Print", "period": "period", "dot": "period", "plus": "Plus", "minus": "Minus"}


def slot_key(words):
    if " ".join(words) in ("super slash", "super question mark", "super and question mark"):
        return "super+?", True
    parts = []
    for w in words:
        for x in [y for y in re.split(r"[+\-]", w) if y] if w not in ("+", "-") else []:
            k = KEYWORDS.get(x)
            if k:
                parts.append(k)
            elif len(x) == 1:
                parts.append(x.upper())
            elif re.fullmatch(r"f\d{1,2}", x):
                parts.append(x.upper())
            else:
                return None
    mods = [p for p in parts if p in ("SUPER", "CTRL", "ALT", "SHIFT")]
    keys = [p for p in parts if p not in ("SUPER", "CTRL", "ALT", "SHIFT")]
    if len(keys) != 1 or not mods and len(parts) == 1 and keys[0] not in ("Print",):
        return None
    order = ["SUPER", "CTRL", "ALT", "SHIFT"]
    mods = sorted(set(mods), key=order.index)
    return "+".join(m.lower() for m in mods + keys).lower(), True


UNITS = {"s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1, "m": 60, "min": 60, "mins": 60, "minute": 60,
         "minutes": 60, "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600}


def duration_seconds(words) -> int | None:
    s = " ".join(words).replace("-", " ")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(s|sec|secs|m|min|mins|h|hr|hrs)?", s)
    if m:
        return int(float(m.group(1)) * UNITS.get(m.group(2) or "m", 60))
    ws = s.split()
    if len(ws) == 2 and ws[1] in UNITS:
        n = NUMBERS.get(ws[0])
        if n is None:
            try:
                n = float(ws[0])
            except ValueError:
                return None
        return int(n * UNITS[ws[1]])
    if len(ws) == 3 and ws[0] in ("a", "an", "half") and ws[1] == "an" and ws[2] == "hour":
        return 1800
    if s in ("half an hour", "half hour"):
        return 1800
    if m := re.fullmatch(r"(an|\d+) hours? and a half", s):
        return 3600 * (1 if m[1] == "an" else int(m[1])) + 1800
    if m := re.fullmatch(r"(?:an|1) hour (?:and )?(\d+)(?: minutes| min)?|(\d+) hours (?:and )?(\d+)(?: minutes| min)?|"
                         r"(\d+) ?h ?(\d+) ?m", s):
        return 3600 * int(m[2] or m[4] or 1) + 60 * int(m[1] or m[3] or m[5])
    return None


def slot_duration(words):
    sec = duration_seconds(words)
    if not sec or sec <= 0 or sec > 7 * 86400:
        return None
    return f"{sec // 60}m" if sec % 60 == 0 and sec >= 60 else f"{sec}s", True


def slot_seconds(words):
    sec = duration_seconds(words)
    return (str(sec), True) if sec and 0 < sec <= 7 * 86400 else None


def slot_release(words):
    """`v2026.12.0`, `12.4`: a release is said by its number."""
    return (words[0], True) if len(words) == 1 and re.fullmatch(r"v?\d[\w.+-]{0,63}", words[0]) else None


def slot_word(words):
    w = " ".join(words)
    if len(words) == 1 and re.fullmatch(r"[\w.@+-]{1,64}", w):
        return w, True
    return None


def slot_soundapp(words):
    """An app to turn up or down: one word, or the whole name of one that has made sound here ("nova drift")."""
    if words == ["big"]:                 # "bro" is left out of every sentence before it gets here
        return products.NAMES["investigator"].lower(), True
    if len(words) == 1:
        return slot_word(words)

    def plain(text):
        ws = normalize(text)
        return " ".join(ws[1:] if ws[:1] == ["the"] else ws)
    said = " ".join(words)
    names = {plain(name): name for name in values.sound_apps()}
    hits = [names[said]] if said in names else [name for key, name in names.items() if key.startswith(said + " ")]
    return (hits[0] if len(hits) == 1 else said, True) if hits else None


def slot_rest(words):
    ws = list(words)
    while ws and ws[0] in FILLER:
        ws.pop(0)
    while ws and ws[-1] in FILLER:
        ws.pop()
    return (" ".join(ws), True) if ws else None


NUMBER_WORDS = {"zero": 0, "no": 0, "none": 0, "one": 1, "a": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15,
                "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "hundred": 100}


def slot_number(words):
    """`20`, `0.5`, `twenty`, `20px`, `20%` (a percentage stays a number; phrases that mean a fraction say so)."""
    w = " ".join(words)
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:px|pixels?|%|percent|degrees?|ms|fps|hz)?", w)
    if m:
        return m.group(1), True
    if len(words) == 1 and words[0] in NUMBER_WORDS and words[0] not in ("a", "no", "none"):
        return str(NUMBER_WORDS[words[0]]), True
    return None


COLOR_NAMES = {
    "red": "#ff4545", "orange": "#ff922b", "yellow": "#ffdf44", "gold": "#ffc83d", "lime": "#a6e22e",
    "green": "#45da72", "mint": "#5fe3b0", "teal": "#2ec4b6", "cyan": "#38d9de", "aqua": "#38d9de",
    "sky": "#5ec8ff", "blue": "#5185ff", "navy": "#1f3a93", "indigo": "#6a5cff", "purple": "#b669ff",
    "violet": "#9b6bff", "lavender": "#c3a6ff", "magenta": "#ff3fd1", "pink": "#ff6fb5", "hot pink": "#ff3f9e",
    "rose": "#ff6f91", "coral": "#ff7f66", "peach": "#ffb38a", "brown": "#a0522d", "white": "#ffffff",
    "silver": "#c0c6d4", "gray": "#8b93a7", "black": "#000000", "charcoal": "#1a1d24",
}


def slot_color(words):
    """A color: `#ff6fb5`, `ff6fb5`, or a name (pink, teal, hot pink…) — always out as #rrggbb."""
    w = " ".join(words)
    m = re.fullmatch(r"#?([0-9a-f]{6}|[0-9a-f]{3})", w)
    if m:
        h = m.group(1)
        return "#" + ("".join(c * 2 for c in h) if len(h) == 3 else h), True
    if w in COLOR_NAMES:
        return COLOR_NAMES[w], True
    if len(w) >= 4:
        close = [n for n in COLOR_NAMES if _lev(w, n) <= 1]
        if len(close) == 1:
            return COLOR_NAMES[close[0]], False
    return None


def slot_fire_colors(words):
    """Recognize two to four colors using the shared names and hex syntax."""
    import json

    colors = []
    index = 0
    while index < len(words):
        for width in (2, 1):
            segment = words[index:index + width]
            if len(segment) != width:
                continue
            result = slot_color(segment)
            if result and result[1]:
                colors.append(result[0])
                index += width
                break
        else:
            return None
        if index < len(words) and words[index] in ("and", "plus"):
            index += 1
            if index == len(words):
                return None
    return (json.dumps(colors, separators=(",", ":")), True) if 2 <= len(colors) <= 4 else None


def slot_list(words):
    """`volume and media` -> ["volume","media"] (one argument, JSON)."""
    import json
    items = [w for w in words if w not in ("and", "or", "plus", "also")]
    return (json.dumps(items, separators=(",", ":")), True) if items and all(re.fullmatch(r"[\w.-]+", w) for w in items) else None


def slot_csv(words):
    """`orbit and warp` -> orbit,warp (one argument)."""
    items = [w for w in words if w not in ("and", "or", "plus", "also")]
    return (",".join(items), True) if items and all(re.fullmatch(r"[\w.-]+", w) for w in items) else None


def slot_text(words):
    """Free words that stay ONE argument (a font name, what the lock screen says)."""
    return slot_rest(words)


# "Make the font bigger" names a size. No font is called any of these.
NOT_FONTS = frozenset("big bigger biggest small smaller smallest large larger largest huge giant tiny little bold bolder thick "
                      "thicker thin thinner size sizes text font fonts a bit much way lot even too very more less up down again something".split())


def slot_font(words):
    """A font's name, maybe with its size ("inter 11"). Never a size or a weight alone."""
    found = slot_rest(words)
    return found if found and not all(w in NOT_FONTS or w.isdigit() for w in found[0].split()) else None


def slot_spoken(words):
    """Words to say aloud, kept whole as ONE argument, greetings included (a wake phrase: "hey computer")."""
    ws = list(words)
    while ws and ws[-1] in ("please", "pls", "plz"):
        ws.pop()
    return (" ".join(ws), True) if ws else None


def slot_url(words):
    return (words[0], True) if words[0].startswith("https://") else None


def slot_action(words):
    syn = {"shut down": "shutdown", "shutdown": "shutdown", "power off": "shutdown", "turn off": "shutdown",
           "restart": "reboot", "reboot": "reboot", "log out": "logout", "logout": "logout", "sign out": "logout",
           "sleep": "sleep", "suspend": "sleep", "nap": "sleep", "windows": "windows", "bios": "firmware",
           "firmware": "firmware", "uefi": "firmware", "boot menu": "bootmenu"}
    s = " ".join(words)
    return (syn[s], True) if s in syn else None


SAVERS = [("starfield", ""), ("plasma", ""), ("burnout", ""), ("nightmarket", ""), ("glitch", "opt-in")]
SAVER_SYN = {"stars": "starfield", "fire": "burnout", "embers": "burnout", "night market": "nightmarket",
             "market": "nightmarket", "neon alley": "nightmarket", "alley": "nightmarket"}


def slot_saver(words):
    return _choose(" ".join(words), SAVERS, SAVER_SYN)


def slot_comp(words):
    return _choose(" ".join(words), values.components())


def slot_scenario(words):
    return _choose(" ".join(words), values.lift_scenarios())


def slot_profile(words):
    return _choose(" ".join(words), [("cockpit", ""), ("hud", ""), ("island", "")], {"all meters": "hud",
                   "minimal": "island", "default": "cockpit"})


class _Slots(dict):
    """A slot from the catalog reads its values (installed themes, a Deck schema) when something first asks for it.
    There are over seventy, and a sentence meets two or three."""
    def __missing__(self, name):
        register_slot(_declared.pop(name))
        return self[name]

    def __contains__(self, name):
        return super().__contains__(name) or name in _declared

    def get(self, name, default=None):
        return self[name] if name in self else default


_declared = {}  # slot name -> its catalog entry, until it is needed
SLOTS = _Slots({"deck": (slot_deck, 5), "level": (slot_level, 2), "fire": (slot_fire, 2), "open": (slot_open, 2),
         "close": (slot_close, 2), "key": (slot_key, 4), "duration": (slot_duration, 5),
         "seconds": (slot_seconds, 5), "app": (slot_word, 1), "word": (slot_word, 1), "release": (slot_release, 1), "rest": (slot_rest, 12),
         "soundapp": (slot_soundapp, 6),
         "thing": (slot_rest, 8), "task": (slot_rest, 12), "action": (slot_action, 2), "saver": (slot_saver, 2),
         "comp": (slot_comp, 1), "scenario": (slot_scenario, 1), "profile": (slot_profile, 2),
         "number": (slot_number, 2), "color": (slot_color, 2), "fire_colors": (slot_fire_colors, 11), "text": (slot_text, 10), "font": (slot_font, 10), "spoken": (slot_spoken, 10), "list": (slot_list, 9), "csv": (slot_csv, 9), "url": (slot_url, 1)})
_BUILTIN_SLOTS = frozenset(SLOTS)
FREE = ("rest", "thing", "task", "text", "font", "spoken")  # open-ended words, weighted below typed slots
def register_slot(it: dict) -> None:
    """A slot defined in the catalog ([[slot]]): one of a list of values (or a provider), with synonyms —
    `{wmode}` with synonyms infinite → continuation. Values can be multi-word ("one picture")."""
    name = it["name"]
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
        raise ValueError(f"slot name {name!r}: lower-case letters, digits, _")
    if name in _BUILTIN_SLOTS:
        raise ValueError(f"slot {name!r} is built in")
    spec = it["values"]
    raw_syn = it.get("synonyms")
    lazy = isinstance(raw_syn, str)  # a provider of synonyms: computed on first use, never while loading the grammar

    @lru_cache(maxsize=1)
    def synonyms():
        return {" ".join(str(k).lower().split()): str(v) for k, v in values.slot_synonyms(raw_syn).items()}

    def opts():
        return values.provide(spec)

    def fn(words, _opts=opts):
        o = _opts()
        low = {v.lower(): v for v, _d in o}
        r = _choose(" ".join(words), [(v.lower(), d) for v, d in o], synonyms())
        return (low.get(r[0], r[0]), r[1]) if r else None
    want = it.get("sample")
    if lazy:
        if not it.get("max_words") or not want:
            raise ValueError(f"slot {name!r}: synonyms from a provider need max_words and sample")
        SLOTS[name] = (fn, int(it["max_words"]))
        SAMPLES[name] = want
    else:
        have = [v for v, _d in opts()]
        longest = max([len(k.split()) for k in synonyms()] + [len(v.replace("-", " ").split()) for v in have] + [1])
        SLOTS[name] = (fn, int(it.get("max_words") or longest))
        # the sample must exist here (theme lists differ per machine); else the first value there is
        SAMPLES[name] = want if want and want.lower() in {h.lower() for h in have} else (have[0] if have else (want or name))
    SLOT_VALUES[name] = opts


def register_catalog_slots(cat) -> None:
    for it in cat.of_kind("slot"):
        if it["name"] not in _BUILTIN_SLOTS:
            for table in (SLOTS, SAMPLES, SLOT_VALUES):
                table.pop(it["name"], None)
            _declared[it["name"]] = it


SAMPLES = _Slots({"deck": "hellfire", "level": "chill", "fire": "spirit", "open": "portal", "close": "scatter",
           "key": "super g", "duration": "25 minutes", "seconds": "an hour", "app": "firefox", "soundapp": "firefox", "word": "kitty", "release": "v2026.12.0",
           "rest": "save battery", "thing": "the deck", "task": "save battery", "action": "reboot",
           "saver": "plasma", "comp": "drip", "scenario": "plasma", "profile": "hud", "number": "20",
           "color": "pink", "fire_colors": "cyan and magenta", "text": "get a warrant", "font": "comic neue", "spoken": "hey computer", "list": "volume and media", "csv": "orbit and warp", "url": "https://example.org/bros.git"})


# ------------------------------------------------------------------------------------------- patterns
@lru_cache(maxsize=2048)
def _pattern_literal(word):
    """Catalog patterns share most of their words across sentences."""
    return " ".join(normalize(word.replace("_", " ")))


class Pattern:
    def __init__(self, text: str, toks=None):
        self.text = text
        if toks is not None:  # pre-compiled in the catalog cache
            self.toks = [(k, v, o) for k, v, o in toks]
            self.literals = sum(1 for k, _v, o in self.toks if k == "lit" and not o)
            return
        self.toks = []  # (kind, value, optional) kind: lit | slot
        for raw in re.findall(r"\([^()]*\)|\S+", text):  # "(on the lock screen)" may be left out whole
            opt = raw.startswith("(") and raw.endswith(")")
            w = raw[1:-1] if opt else raw
            if w in PRODUCT_WORDS:
                self.toks.append(("lit", PRODUCT_WORDS[w], opt))
            elif w.startswith("{") and w.endswith("}"):
                name = w[1:-1]
                if name not in SLOTS:
                    raise ValueError(f"unknown slot {{{name}}} in {text!r}")
                self.toks.append(("slot", name, opt))
            else:
                alts = [_pattern_literal(a) for a in w.split("|") if a]
                self.toks.append(("lit", alts, opt))
        self.literals = sum(1 for k, _v, o in self.toks if k == "lit" and not o)

    def first_words(self) -> set[str]:
        out = set()
        for k, v, opt in self.toks:
            if k == "lit":
                out |= {a.split()[0] for a in v if a}
            if not opt:
                break
        return out

    def match(self, words: list[str], fuzzy: bool, slot_matches=None):
        """Best match: (score, slots{name: value}, guessed) or None."""
        best = [None]
        if slot_matches is None:
            slot_matches = {}

        def rec(ti, wi, slots, score, guessed):
            if ti == len(self.toks):
                rest = words[wi:]
                if all(w in FILLER for w in rest):
                    cand = (score, dict(slots), guessed)
                    if best[0] is None or (cand[0], -cand[2]) > (best[0][0], -best[0][2]):
                        best[0] = cand
                return
            kind, val, opt = self.toks[ti]
            if opt:
                rec(ti + 1, wi, slots, score, guessed)
            elif kind == "lit" and ARTICLES.issuperset(val):
                rec(ti + 1, wi, slots, score - 0.01, guessed)  # the pattern that says it exactly still wins
            if kind == "lit":
                for alt in val:
                    aw = alt.split()
                    seg = words[wi:wi + len(aw)]
                    if seg == aw:
                        rec(ti + 1, wi + len(aw), slots, score + (1 if not opt else 0.5), guessed)
                    elif fuzzy and len(aw) == 1 and len(seg) == 1 and _typo(seg[0], aw[0]):
                        rec(ti + 1, wi + 1, slots, score + 0.6, guessed + 1)
                if wi < len(words) and words[wi] in FILLER:
                    rec(ti, wi + 1, slots, score, guessed)
            else:
                fn, maxw = SLOTS[val]
                for k in range(1, maxw + 1):
                    if wi + k > len(words):
                        break
                    seg = words[wi:wi + k]
                    if val not in FREE and seg[0] in FILLER and seg[0] not in ("a", "an", "half"):
                        continue
                    key = (val, wi, k)
                    if key not in slot_matches:
                        slot_matches[key] = fn(seg)
                    r = slot_matches[key]
                    if r is None:
                        continue
                    v, exact = r
                    slots[val] = v
                    weight = 0.1 if val in FREE else 0.25  # a typed slot is more specific
                    if val == "spoken":
                        weight += 0.001 * k  # keep every word said: "Hey Bro" beats "Hey" and a skipped filler
                    rec(ti + 1, wi + k, slots, score + weight, guessed + (0 if exact else 1))
                    del slots[val]
                if wi < len(words) and words[wi] in FILLER and val not in FREE:
                    rec(ti, wi + 1, slots, score, guessed)

        rec(0, 0, {}, 0.0, 0)
        return best[0]


def compile_patterns(say: list[str]) -> bytes:
    """A phrase's tokens, packed for the catalog cache: a sentence opens only the phrases it could be."""
    return marshal.dumps([Pattern(text).toks for text in say])


class Phrase:
    def __init__(self, it: dict, packed: bytes):
        self.it = it
        self.packed = packed
        self.run = it["run"]
        self.theme = it.get("theme", "other")
        self.summary = it.get("summary", "")
        self.risk = it.get("risk")

    @cached_property
    def patterns(self) -> list[Pattern]:
        return [Pattern(s, toks) for s, toks in zip(self.it.get("say", []), marshal.loads(self.packed))]

    def command(self, slots: dict) -> list[str]:
        out = []
        for w in self.run.split():
            m = re.fullmatch(r"\{(\w+)\}", w)
            if m:
                v = slots.get(m.group(1), "")
                out += v.split() if m.group(1) in ("rest", "thing", "task") else [v]
            else:  # a slot inside a word: drip.per_app.{app}.close
                out.append(re.sub(r"\{(\w+)\}", lambda mm: slots.get(mm.group(1), ""), w))
        return [w for w in out if w != ""]

    def example(self) -> str:
        p = self.patterns[0]
        ws = []
        for k, v, opt in p.toks:
            if k == "lit":
                ws.append(v[0])
            else:
                ws.append(SAMPLES[v])
        return " ".join(ws)


class Match:
    def __init__(self, phrase, pattern, score, slots, guessed):
        self.phrase, self.pattern, self.score, self.slots, self.guessed = phrase, pattern, score, slots, guessed
        self.argv = phrase.command(slots)

    @property
    def canonical(self) -> str:
        from .setting_catalog import shortest
        return "bro " + " ".join(_q(a) for a in shortest(self.argv) or self.argv)


def _q(a: str) -> str:
    return a if re.fullmatch(r"[\w@%+=:,./~-]+", a) else "'" + a.replace("'", "'\\''") + "'"


_phrases = None
_starts = {}, []  # the catalog's `sentences`: where a sentence can start


def phrases(cat=None) -> list[Phrase]:
    global _phrases, _starts
    if _phrases is None or (cat is not None and getattr(cat, "_phr", None) is not _phrases):
        from . import catalog
        cat = cat or catalog.load()
        register_catalog_slots(cat)
        said, *_starts = cat.sentences
        _phrases = [Phrase(it, packed) for it, packed in zip(cat.of_kind("phrase"), said)]
        cat._phr = _phrases
    return _phrases


_PLACE = 1 << 10


def index_sentences(said: list[bytes]) -> tuple[list, dict, list]:
    """The catalog's `sentences`: every phrase's packed patterns, {first literal word: places}, and the places of
    patterns that can start with a slot. A place is a phrase's number and a pattern's within it, so places sort in
    catalog order."""
    by, anyfirst = {}, []
    for n, packed in enumerate(said):
        for i, toks in enumerate(marshal.loads(packed)):
            pat, place = Pattern("", toks), n * _PLACE + i
            j = 0  # the first token a sentence has to say
            while j < len(toks) - 1 and toks[j][2]:
                j += 1
            if not toks or toks[0][0] == "slot" or toks[j][0] == "slot":
                anyfirst.append(place)
            else:
                for w in pat.first_words():
                    by.setdefault(w, []).append(place)
    return said, by, anyfirst


def _at(phs, places):
    for place in places:
        ph = phs[place // _PLACE]
        yield ph, ph.patterns[place % _PLACE]


def _lead(words) -> list[str]:
    """What a sentence can start with: its first word, and the ones after it while they are filler."""
    n = next((i for i, word in enumerate(words) if word not in FILLER), len(words) - 1)
    return words[:n + 1]


def _raw_case(slots: dict, raw: str) -> dict:
    """Recover the spelling of free text and URLs after matching."""
    for key in ("text", "font", "spoken", "rest", "url"):
        if value := slots.get(key):
            pattern = r"\s+".join(re.escape(word) for word in value.split())
            if match := re.search(pattern, raw, re.IGNORECASE):
                slots = slots | {key: match.group(0)}
            elif typed := _typed(value.split(), raw):
                slots = slots | {key: typed}
    return slots


def _typed(words: list[str], raw: str) -> str:
    """The typed words behind normalized ones that read differently: "don't", a comma, British spelling."""
    spans = list(re.finditer(r"\S+", raw))
    said = [(word, i) for i, span in enumerate(spans) for word in normalize(span[0])]
    for n in range(len(said) - len(words) + 1):
        if [word for word, _ in said[n:n + len(words)]] == words:
            return raw[spans[said[n][1]].start():spans[said[n + len(words) - 1][1]].end()].strip('",;:.')
    return ""


def resolve(text, cat=None, fuzzy=True) -> tuple[list[Match], str]:
    """-> (matches, status): status 'ok' (one best), 'ambiguous' (a tie between commands), 'none'."""
    words = normalize(text)
    if words and words[0] == "bro":
        words = words[1:]
    if not words:
        return [], "none"
    phs = phrases(cat)
    by, anyfirst = _starts
    lead = _lead(words)
    keys = set(lead)
    if fuzzy:  # a typo'd first word: try every literal-first pattern too (still deterministic, just slower)
        keys |= {k for k in by for w in lead if _typo(w, k)}
    places = sorted({place for k in keys for place in by.get(k, ())}) + anyfirst
    found = []
    raw = text if isinstance(text, str) else " ".join(text)
    # Patterns often ask the same provider about the same span. Share answers for this input only.
    slot_matches = {}
    for ph, pat in _at(phs, places):
        r = pat.match(words, fuzzy, slot_matches)
        if r:
            found.append(Match(ph, pat, r[0] - 0.4 * r[2], _raw_case(r[1], raw), r[2]))
    if not found:
        return [], "none"
    # A literal typo must not shadow a known catalog choice (scatter vs shatter).
    # Open-ended text slots remain a fallback for more specific sentence patterns.
    exact = [m for m in found if not m.guessed and not any(
        kind == "slot" and val in FREE for kind, val, _ in m.pattern.toks)]
    if exact:
        found = [m for m in found if not m.guessed]
    found.sort(key=lambda m: (-m.score, m.guessed))
    top = found[0]
    rivals = [m for m in found[1:] if abs(m.score - top.score) < 1e-9 and m.argv != top.argv]
    # keep one per command
    seen, uniq = set(), []
    for m in found:
        k = tuple(m.argv)
        if k not in seen:
            seen.add(k)
            uniq.append(m)
    return uniq, ("ambiguous" if rivals else "ok")


def starters(cat=None) -> set[str]:
    out = set()
    for ph in phrases(cat):
        for p in ph.patterns:
            out |= p.first_words()
    return out


def offered_phrases(cat=None):
    """Keep explicit requests resolvable even when a suggestion is unavailable."""
    from . import env
    for ph in phrases(cat):
        if ph.run != "peace windows" or env.windows_offered():
            yield ph


def continuations(typed: list[str], cur: str, cat=None) -> list[tuple[str, str]]:
    """Whole-sentence suggestions for what's typed so far (completions, palette): [(sentence, '= canonical')]."""
    pre = normalize(typed + ([cur] if cur else []))
    out = []
    seen = set()
    for ph in offered_phrases(cat):
        for p in ph.patterns:
            ex = surface(p)
            ew = normalize(ex)
            if len(ew) < len(pre):
                continue
            ok = all(a == b for a, b in zip(ew[:len(pre) - (1 if cur else 0)], pre))
            if ok and cur:
                ok = ew[len(pre) - 1].startswith(normalize(cur)[0]) if normalize(cur) else True
            if ok and ex not in seen:
                seen.add(ex)
                out.append((ex, ph.summary or ("= " + display_run(ph.run))))
    return out


# names as they're written when bro SHOWS a sentence (patterns are lower case; input is matched in any case)
DISPLAY_CASE = {products.DESKTOP_PET.lower(): products.DESKTOP_PET,
                products.DESKTOP_PET.lower() + "'s": products.DESKTOP_PET + "’s",
                "bros": "BrOS", "hyprbro": "HyprBro", "hyprbro's": "HyprBro's", "hyprland": "Hyprland",
                "displaylink": "DisplayLink", "steam": "Steam"}


def slot_label(name):
    return {"bruddysoundlevel": "level", "bruddysamplelevel": "level", "bruddysoundtoggle": "on or off",
            "bruddy_toggle": "on or off", "soundapp": "app", "pet_bubble": "bubble style"}.get(name, name.removeprefix("bruddy_"))


def display_run(run):
    return products.command("bro " + re.sub(r"\{(\w+)\}", lambda m: f"<{slot_label(m[1])}>", run))


def surface(p: Pattern) -> str:
    """A readable example of a pattern: optional words kept, slots shown as <slot>."""
    ws = []
    for k, v, opt in p.toks:
        if k == "lit":
            ws.append(DISPLAY_CASE.get(v[0], v[0]))
        else:
            if v in ("pet_bubble", "bruddy_speech"):
                ws.append(SAMPLES[v].replace("-", " "))
            else:
                ws.append(f"<{slot_label(v)}>")
    return " ".join(ws)


# ------------------------------------------------------------------------------------------- completion
SLOT_VALUES = _Slots({"deck": lambda: values.decks(), "level": lambda: values.send_levels() + [("auto", "Send decides")],
               "fire": lambda: values.drip_fire(), "open": lambda: values.drip_open(), "close": lambda: values.drip_close(),
               "saver": lambda: list(SAVERS),
               "profile": lambda: [("cockpit", ""), ("hud", ""), ("island", "")], "comp": lambda: values.components(),
               "scenario": lambda: values.lift_scenarios()})


def _prefix_next(pat: Pattern, words: list[str]) -> list[tuple[str, str | None]]:
    """After consuming `words` as a prefix of the pattern: [(next literal word | slot name, None|'slot')]."""
    out = []

    def rec(ti, wi):
        if wi == len(words):
            # what may come next
            j = ti
            while j < len(pat.toks):
                kind, val, opt = pat.toks[j]
                if kind == "lit":
                    out.extend((a.split()[0], None) for a in val)
                else:
                    out.append((val, "slot"))
                if not opt:
                    break
                j += 1
            return
        if ti == len(pat.toks):
            return
        kind, val, opt = pat.toks[ti]
        if opt:
            rec(ti + 1, wi)
        if kind == "lit":
            for alt in val:
                aw = alt.split()
                seg = words[wi:wi + len(aw)]
                if seg == aw:
                    rec(ti + 1, wi + len(aw))
                elif len(seg) < len(aw) and aw[:len(seg)] == seg and wi + len(seg) == len(words):
                    out.append((aw[len(seg)], None))
            if words[wi] in FILLER:
                rec(ti, wi + 1)
        else:
            fn, maxw = SLOTS[val]
            for k in range(1, maxw + 1):
                if wi + k > len(words):
                    break
                if fn(words[wi:wi + k]):
                    rec(ti + 1, wi + k)
    rec(0, 0)
    return out


def next_words(typed: list[str], cur: str = "", cat=None, limit: int = 40) -> list[tuple[str, str]]:
    """Word-by-word sentence completion: what can follow `typed` (normalized), filtered by `cur`.
    -> [(word, "→ example sentence = bro canonical")]"""
    words = normalize(typed)
    if words and words[0] == "bro":
        words = words[1:]
    cur_n = cur.lower()
    found = {}
    for ph, pat in _that_start(words, cur_n, cat):
        if pat.toks and pat.toks[0][0] == "slot" and pat.toks[0][1] in ("app", "soundapp", "word", *FREE, "number", "color"):
            continue  # "{app} is frozen" would follow any word: don't steer completion with it
        for w, kind in _prefix_next(pat, words):
            if kind == "slot":
                prov = SLOT_VALUES.get(w)
                vals = prov() if prov else []
                for v, d in vals:
                    if v.startswith(cur_n) and v not in found:
                        found[v] = f"{w}: {d}" if d else w
                if not vals and w not in found and not cur_n:
                    found[f"<{slot_label(w)}>"] = f"type a {slot_label(w)}"
            elif w.startswith(cur_n) and w not in found:
                if "@desktop_pet" in pat.text and w.removesuffix("'s") in PRODUCT_WORDS["@desktop_pet"][1:]:
                    continue  # legacy aliases are accepted silently
                found[w] = f"{surface(pat)} → {display_run(ph.run)}"
    return list(found.items())[:limit]


def _that_start(words, cur, cat):
    """(phrase, pattern) that can start with `words`, or with a word that starts with `cur`, in catalog order."""
    if all(word in FILLER for word in words) and (words or not cur):
        return ((ph, pat) for ph in offered_phrases(cat) for pat in ph.patterns)
    return _in_places(_lead(words) if words else (k for k in _starts_of(cat) if k.startswith(cur)), cat)


def _starts_of(cat):
    """Every literal word a sentence can start with."""
    phrases(cat)
    return _starts[0]


def _in_places(starts, cat):
    """The offered (phrase, pattern) pairs that start with one of these words or with a slot, in catalog order."""
    phs = phrases(cat)
    by, anyfirst = _starts
    offered = set(offered_phrases(cat))
    places = {*anyfirst, *(place for k in starts for place in by.get(k, ()))}
    return (hit for hit in _at(phs, sorted(places)) if hit[0] in offered)


def sentence_items(text: str, cat=None, limit: int = 60) -> list[tuple[str, str]]:
    """Whole sentences whose words fuzzy-match what's typed (the palette): [(surface, "= bro canonical")]."""
    from .catalog import norm, score
    q = norm(text)
    out = []
    for ph in offered_phrases(cat):
        best, bs = None, 0
        for pat in ph.patterns:
            sf = surface(pat)
            s = score(q, norm(sf)) if q else 1
            if s > bs:
                best, bs = sf, s
        if best and bs:
            out.append((bs, best, "= " + display_run(ph.run), ph.summary))
    out.sort(key=lambda x: -x[0])
    return [(sf, f"{summ}  {canon}" if summ else canon) for _s, sf, canon, summ in out[:limit]]


def surfaces(typed: str, cat=None) -> list[tuple[str, str]]:
    """The patterns that start with `typed` (normalized) as readable sentences + '<summary>  = bro <canonical>'
    (palette), in catalog order."""
    from .catalog import norm
    first = typed.split()[0]
    out, canon = {}, {}
    for ph, pat in _in_places((k for k in _starts_of(cat) if norm(k).startswith(first)), cat):
        if pat.toks and pat.toks[0][0] == "slot":
            continue
        sf = surface(pat)
        if sf not in out and norm(sf).startswith(typed):
            if ph not in canon:
                run = "= " + display_run(ph.run)
                canon[ph] = f"{ph.summary}  {run}" if ph.summary else run
            out[sf] = canon[ph]
    return list(out.items())
