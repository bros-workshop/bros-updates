"""bro mouse: what follows the mouse (the effect slot in cursor-fluid, fluid/EFFECTS.md) and its settings.

Every deck pairs an effect: the deck's own `mouse.effect` key, else the effect whose manifest (fluid/effects/*.toml)
lists the deck in `decks`, else the plasma. An effect you pick (`set effect NAME`) wins on every deck until
`set effect default`, like the cursor look. Your settings are kept per effect and survive switching.

    mouse.py effects [--json]                 the effects, one line each (* = in use; yours or the deck's)
    mouse.py get [--json|effect|source|PARAM] everything, or one bare value (`get effect` -> hackerman)
    mouse.py set effect NAME|default     plasma | hackerman | ... | none
    mouse.py set PARAM VALUE|more|less        a setting of the effect in use (or EFFECT.PARAM)
    mouse.py set glass every|paced|held       how often what moves behind frosted glass (the bar, see-through
                                              windows) catches up; one setting for the plasma and every effect
    mouse.py reset [PARAM|all]                back to the effect's own default
    mouse.py deck-sync                        the new deck's pairing and palette, live
    mouse.py ride                             (fluid/hooks/deck) plasma.py deck-sync, then ours. Exit status:
                                              1 the plasma failed, 2 the mouse effect did, 3 both
    mouse.py colors EFFECT PALETTE [DECK]     the resolved color keys, as `--set k=v` lines (fxbook, tests)
    mouse.py preview PARAM VALUE --output PNG Studio's one-shot preview of the effect in use (fxbook)
    mouse.py live SESSION KEY JSON [--replay] Studio's disposable live preview (page level); SESSION --close
    mouse.py wear [plasma]                    Studio's live try-on: one line of JSON each way (fluid/lib/tryon.py)

Files: your pick and settings live in $HYPRBRO_STATE/fluid/mouse.json; cursor-fluid reads the result from
~/.config/cursor-fluid/config.effect (between config.look and Send's config.level). Plasma with nothing else to
say = no config.effect at all (your plasma exactly as before). Changes apply live (SIGHUP, see plasma.py).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import effect_store
    import plasma  # (home/conf/state dirs, live reload, write rules)
    import tryon
finally:
    sys.path.pop(0)

HERE = Path(__file__).resolve().parents[1]                 # fluid/
ROOT = HERE.parent
EFFECTS_DIR = HERE / "effects"
EFFECT_MARK = b"cursor-fluid: effect '"                     # a build with the effect slot contains this string
BUILTIN = {
    "plasma": {"name": "plasma", "title": "Plasma", "blurb": "the glowing fluid that trails your cursor (its looks are on the Plasma page)",
               "params": [], "decks": [], "preview": "mouse-plasma"},
    "none": {"name": "none", "title": "Nothing", "blurb": "nothing follows the mouse", "params": [], "decks": [],
             "preview": "mouse-none"},
}
STILLS = {"plasma": "classic.jpg", "none": "mouse-none.png"}  # the two that no renderer draws
# How often what an effect paints behind frosted glass (the bar, see-through windows) is refreshed while it moves:
# cursor-fluid's `glass_updates` (EFFECTS.md). Refreshing it repaints the whole monitor, so it is the main cost of an
# effect under tiled see-through windows. One setting for the plasma and every effect. paced is the default and
# writes nothing (cursor-fluid's own default); held is never picked for anybody, only chosen.
GLASS = ("every", "paced", "held")
GLASS_DEFAULT = "paced"
GLASS_WORDS = {"auto": "paced", "automatic": "paced", "default": "paced", "normal": "paced",
               "smooth": "every", "smoothest": "every", "always": "every", "every frame": "every", "always smooth": "every",
               "steady": "paced", "smooth enough": "paced", "thirty": "paced", "30": "paced", "thirty a second": "paced",
               "still": "held", "hold": "held", "lazy": "held", "battery": "held", "wait": "held", "catch up": "held",
               "catch up when i stop": "held"}
WORDS_MORE = {"more", "up", "higher"}
WORDS_LESS = {"less", "down", "lower"}
EFFECT_ALIASES = {"petals": "sakura", "fairy dust": "fairydust", "gold dust": "fairydust", "pixie dust": "fairydust", "black hole": "blackhole", "gravity": "blackhole"}


def effect_id(name: str) -> str:
    return EFFECT_ALIASES.get(name, name)


def setting_key(key: str) -> str:
    name, dot, setting = key.partition(".")
    return effect_id(name) + dot + setting


class Problem(Exception):
    pass


# ------------------------------------------------------------------------------------------------ catalog
def catalog() -> dict[str, dict]:
    out = {"plasma": BUILTIN["plasma"]}
    for f in sorted(EFFECTS_DIR.glob("*.toml")):
        try:  # one effect's broken manifest must not take the others down
            d = tomllib.loads(f.read_text())
            name = d["name"]
        except (OSError, ValueError, KeyError) as e:
            print("bro mouse: skipping %s (%s)" % (f.name, e), file=sys.stderr)
            continue
        params = []
        for p in d.pop("param", []):
            ok = isinstance(p, dict) and {"name", "type", "default"} <= p.keys() and (
                p["type"] == "choice" and isinstance(p.get("choices"), list)
                or p["type"] == "num" and {"min", "max"} <= p.keys())
            if ok:
                params.append(p)
            elif isinstance(p, dict) and p.get("type") == "colors":
                pass  # resolved from [palettes.*], not a user setting
            else:
                print("bro mouse: %s: skipping an incomplete setting %r" % (f.name, p.get("name") if isinstance(p, dict) else p),
                      file=sys.stderr)
        d["params"] = params
        d.setdefault("title", name.title())
        out[name] = d
    out["none"] = BUILTIN["none"]
    return out


def param(eff: dict, name: str) -> dict | None:
    for p in eff.get("params", []):
        if p["name"] == name:
            return p
    return None


def default_of(p: dict):
    return p["default"]


# ------------------------------------------------------------------------------------------------ state
def state_file() -> Path:
    return plasma.state_dir() / "fluid" / "mouse.json"


def load_state() -> dict:
    try:
        raw = state_file().read_bytes()
        st = effect_store.Loaded(normalize_state(json.loads(raw)))
        st.loaded = effect_store._digest(raw)
        return st
    except (OSError, ValueError):
        return normalize_state({})


def normalize_state(raw) -> dict:
    st = dict(raw) if isinstance(raw, dict) else {}
    pick = st.get("effect")
    st["effect"] = effect_id(pick) if isinstance(pick, str) else None
    params = st.get("params")
    params = {k: v for k, v in params.items() if isinstance(v, dict)} if isinstance(params, dict) else {}
    for old, new in EFFECT_ALIASES.items():
        if old in params:
            params[new] = {**params.pop(old), **params.get(new, {})}
    st["params"] = params
    return st


def save_state(st: dict) -> None:
    effect_store.save(sys.modules[__name__], st)


# ------------------------------------------------------------------------------------------------ deck
def deck() -> dict:
    p = Path(os.environ.get("HYPRBRO_DECK") or plasma.state_dir() / "deck.json")
    try:
        d = json.loads(p.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def named_deck(name: str) -> dict:
    """A built-in deck resolved (for colors/previews without riding it)."""
    try:
        sys.path.insert(0, str(ROOT / "longboard" / "lib"))
        from longboard import deck as deckmod  # type: ignore
        return deckmod.resolve(name, use_overrides=False)
    except Exception:  # noqa: BLE001 — no LongBoard here: read the file and its extends chain by hand
        out: dict = {}
        chain = []
        n = name
        while n and len(chain) < 8:
            f = ROOT / "longboard" / "decks" / deck_id(n) / "deck.json"
            try:
                d = json.loads(f.read_text())
            except (OSError, ValueError):
                break
            chain.append(d)
            n = d.get("extends")
        for d in reversed(chain):
            for k, v in d.items():
                if isinstance(v, dict) and isinstance(out.get(k), dict):
                    out[k] = {**out[k], **v}
                else:
                    out[k] = v
        return out


_DECK_ALIASES = None


def deck_id(name: str) -> str:
    """A deck's id as it is now (longboard/aliases.json): a deck saved, or named in a manifest, under an old id."""
    global _DECK_ALIASES
    if _DECK_ALIASES is None:
        try:
            raw = json.loads((ROOT / "longboard" / "aliases.json").read_text()).get("decks")
            _DECK_ALIASES = {str(k): str(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
        except (OSError, ValueError, AttributeError):
            _DECK_ALIASES = {}
    for _ in range(4):
        if name not in _DECK_ALIASES:
            break
        name = _DECK_ALIASES[name]
    return name


def deck_name(d: dict) -> str:
    return deck_id(str(d.get("name") or ""))


def paired(d: dict, cat: dict) -> str:
    want = ((d.get("mouse") or {}) if isinstance(d.get("mouse"), dict) else {}).get("effect")
    if isinstance(want, str) and effect_id(want) in cat:
        return effect_id(want)
    name = deck_name(d)
    for n, e in cat.items():
        if name and name in [deck_id(str(x)) for x in (e.get("decks") or [])]:
            return n
    return "plasma"


def current(cat: dict, st: dict, d: dict) -> tuple[str, str]:
    """(effect, 'yours'|'deck')"""
    mine = st.get("effect")
    if isinstance(mine, str) and effect_id(mine) in cat:
        return effect_id(mine), "yours"
    return paired(d, cat), "deck"


# ------------------------------------------------------------------------------------------------ palettes
def _hex(c) -> str | None:
    if isinstance(c, str) and re.fullmatch(r"#?[0-9a-fA-F]{6}", c.strip()):
        return c.strip().lstrip("#").lower()
    return None


def color_of(entry: str, pal: dict) -> str:
    if entry.startswith("dim:"):
        x = color_of(entry[4:], pal)
        return "".join("%02x" % (int(x[i:i + 2], 16) // 2) for i in (0, 2, 4))
    if entry.startswith("mix:"):
        a, b = entry[4:].split(":", 1)
        x, y = color_of(a, pal), color_of(b, pal)
        return "".join("%02x" % ((int(x[i:i + 2], 16) + int(y[i:i + 2], 16)) // 2) for i in (0, 2, 4))
    if entry.startswith("rainbow."):
        rb = [h for h in (_hex(c) for c in pal.get("rainbow") or []) if h]
        i = int(entry.split(".", 1)[1])
        if rb:
            return rb[min(i, len(rb) - 1)]
        return "00ff53"
    h = _hex(pal.get(entry)) if entry in pal else None
    if h:
        return h
    h = _hex(entry)
    if h:
        return h
    return {"fg": "e8ecf4", "accent": "38d9de", "accent2": "b669ff"}.get(entry, "ffffff")


def resolve_colors(eff: dict, palette_word: str, d: dict) -> dict[str, str]:
    """{param: 'rrggbb rrggbb ...'} for the effect's FX_COLORS params under the chosen palette."""
    pals = eff.get("palettes") or {}
    spec = pals.get(palette_word) or pals.get("deck") or {}
    pal = dict(d.get("palette") or {})
    pair = (d.get("cursor") or {}).get("colors") or []       # the Two-Tone pointer's: the Deck's own two, else its accents
    for i, spare in enumerate(("accent", "accent2")):
        pal["pointer.%d" % i] = (_hex(pair[i]) if len(pair) == 2 else None) or color_of(spare, pal)
    out = {}
    for key, val in spec.items():
        if val == "rainbow":
            rb = [h for h in (_hex(c) for c in pal.get("rainbow") or []) if h]
            out[key] = " ".join(rb[:12]) if rb else ""
        elif isinstance(val, list):
            out[key] = " ".join(color_of(str(v), pal) for v in val)
    return {k: v for k, v in out.items() if v}


# ------------------------------------------------------------------------------------------------ values
def values(cat: dict, st: dict, name: str, d=None) -> dict:
    eff = cat[name]
    mine = (st.get("params") or {}).get(name) or {}
    # the deck's own starting values for this effect ([deck_settings.<deck>] in the manifest); yours still win
    starts = {deck_id(str(k)): v for k, v in (eff.get("deck_settings") or {}).items()}
    start = starts.get(deck_name(deck() if d is None else d)) or {}
    out = {}
    for p in eff.get("params", []):
        v = mine.get(p["name"], start.get(p["name"], p["default"]))
        out[p["name"]] = v
    return out


def fmt(v) -> str:
    if isinstance(v, float):
        return ("%.3f" % v).rstrip("0").rstrip(".")
    return str(v)


def parse_value(p: dict, word: str, cur):
    w = word.strip().lower()
    if p["type"] == "choice":
        names = [c[0] for c in p["choices"]]
        if w in names:
            return w
        for c in p["choices"]:
            if w == c[1].lower():
                return c[0]
        raise Problem("%s takes %s (got %r)" % (p["name"], " | ".join(names), word))
    lo, hi, step = float(p["min"]), float(p["max"]), float(p.get("step", 0.1))
    if w in ("default", "reset"):
        return p["default"]
    if w in WORDS_MORE or w in [x.lower() for x in p.get("more", [])]:
        v = float(cur) + step
    elif w in WORDS_LESS or w in [x.lower() for x in p.get("less", [])]:
        v = float(cur) - step
    else:
        try:
            v = float(w.rstrip("%"))
        except ValueError:
            raise Problem("%s takes a number %s-%s, more or less (got %r)" % (p["name"], fmt(lo), fmt(hi), word)) from None
        if w.endswith("%") and hi <= 1.0:
            v /= 100.0
    if not (lo - 1e-9 <= v <= hi + 1e-9):
        if w in WORDS_MORE | WORDS_LESS or w in [x.lower() for x in p.get("more", []) + p.get("less", [])]:
            v = min(hi, max(lo, v))
        else:
            raise Problem("%s goes from %s to %s (got %s)" % (p["name"], fmt(lo), fmt(hi), fmt(v)))
    v = round(v / step) * step if step else v
    v = min(hi, max(lo, v))
    return int(round(v)) if float(step).is_integer() and float(p["default"]).is_integer() else round(v, 4)


# ------------------------------------------------------------------------------------------------ config.effect
def glass(st: dict) -> str:
    g = st.get("glass")
    return g if g in GLASS else GLASS_DEFAULT


def render(cat: dict, st: dict, d: dict) -> str | None:
    name, src = current(cat, st, d)
    glass_line = [] if glass(st) == GLASS_DEFAULT else ["glass_updates = %s" % glass(st)]
    if name == "plasma":   # the plasma needs no file of its own; only a glass choice other than the default
        if not glass_line:
            return None
        return "\n".join(["# Written by bro mouse (fluid/lib/mouse.py): how often the plasma behind frosted glass catches up. "
                          "Don't edit."] + glass_line) + "\n"
    lines = ["# Written by bro mouse (fluid/lib/mouse.py) for the %s deck; your pick wins: %s. Don't edit." %
             (deck_name(d) or "current", "yes" if src == "yours" else "no (the deck's pairing)"),
             "effect = %s" % name]
    if name != "none":
        eff = cat[name]
        vals = values(cat, st, name)
        for p in eff.get("params", []):
            lines.append("%s.%s = %s" % (name, p["name"], fmt(vals[p["name"]])))
        for k, v in resolve_colors(eff, str(vals.get("palette", "deck")), d).items():
            lines.append("%s.%s = %s" % (name, k, v))
    lines += glass_line
    return "\n".join(lines) + "\n"


def conf_path() -> Path:
    return plasma.conf_dir() / "config.effect"


def write_conf(text: str | None) -> bool:
    with effect_store.writer(sys.modules[__name__], catalog()) as txn:
        if text != render(txn.cat, txn.before, txn.deck):
            raise effect_store.Conflict("Renderer result is out of date")
        changed = txn.original != txn._render(txn.before)
        txn.sync()
        return changed


def build_has_effects() -> bool | None:
    lib = Path(os.environ.get("HYPRBRO_LIB") or plasma.home() / ".local" / "lib" / "hyprbro") / "fluid" / "cursor-fluid"
    try:
        return EFFECT_MARK in lib.read_bytes()
    except OSError:
        return None


def apply(cat: dict, st: dict, d: dict) -> str:
    msg = effect_store.apply(sys.modules[__name__], cat, st, d)
    if msg != "already like that" and build_has_effects() is False:
        msg += "; this cursor-fluid predates mouse effects (bro plasma rebuild --restart gets one that has them)"
    return msg


# ------------------------------------------------------------------------------------------------ moves
def cmd_effects(cat, st, d, as_json=False) -> int:
    name, src = current(cat, st, d)
    pair = paired(d, cat)
    if as_json:
        print(json.dumps([{"name": n, "title": e["title"], "blurb": e.get("blurb", ""), "current": n == name,
                           "paired": n == pair} for n, e in cat.items()]))
        return 0
    for n, e in cat.items():
        mark = "*" if n == name else " "
        tag = " (this deck's pick)" if n == pair else ""
        print("%s %-10s %s%s" % (mark, n, e.get("blurb", ""), tag))
    print("in use: %s (%s)" % (name, "yours: wins on every deck until `bro set mouse effect default`" if src == "yours"
                                else "the %s deck's pairing" % (deck_name(d) or "current")))
    return 0


def snapshot(cat, st, d) -> dict:
    name, src = current(cat, st, d)
    out = {"effect": name, "source": src, "paired": paired(d, cat), "deck": deck_name(d), "glass": glass(st)}
    if name in cat:
        out.update(values(cat, st, name, d))
    for n in cat:  # every effect's settings as EFFECT.PARAM (Studio's per-effect sections read these)
        for k, v in values(cat, st, n, d).items():
            out["%s.%s" % (n, k)] = v
        if cat[n].get("preset"):
            out["%s.preset" % n] = preset_in_use(cat, st, n)
    return out


def preset_params(effect, preset):
    return {k: v for k, v in preset.get("settings", {}).items()
            if (p := param(effect, k)) and v != p["default"]}


def preset_named(effect, value):
    """IDs survive display-name changes. Never guess between ambiguous labels."""
    presets = effect.get("preset", [])
    key = value.strip().casefold()
    for pr in presets:
        if key == pr["name"].casefold():
            return pr

    def spelling(text):
        return re.sub(r"[\s_-]+", "", text.casefold())

    wanted = spelling(key)
    matches = [pr for pr in presets if wanted and spelling(pr.get("label", pr["name"])) == wanted]
    if len(matches) == 1:
        return matches[0]
    labels = [pr.get("label", pr["name"]) for pr in presets]
    raise Problem("%s presets: %s" % (effect["name"], ", ".join(labels) or "none"))


def preset_in_use(cat, st, eff_name) -> str:
    """The preset whose settings match the effect's current ones ("custom" when none does)."""
    mine = st.get("params", {}).get(eff_name, {})
    for pr in cat[eff_name].get("preset", []):
        if preset_params(cat[eff_name], pr) == mine:
            return pr["name"]
    return "custom"


def cmd_get(cat, st, d, what) -> int:
    snap = snapshot(cat, st, d)
    if what in (None, "--json"):
        if what == "--json":
            print(json.dumps(snap))
        else:
            for k, v in snap.items():
                print("%-11s %s" % (k, fmt(v)))
        return 0
    if what == "preset" and snap["effect"] + ".preset" in snap:
        what = snap["effect"] + ".preset"
    if what in snap:
        print(fmt(snap[what]))
        return 0
    if "." in what:  # (EFFECT.PARAM is in the snapshot already; this catches the plasma's none)
        e, p = what.split(".", 1)
        if e in cat and param(cat[e], p):
            print(fmt(values(cat, st, e)[p]))
            return 0
    raise Problem("nothing called %r here (effect, source, glass, %s)" % (what, ", ".join(k for k in snap if k not in ("effect", "source", "paired", "deck", "glass"))))


def put(cat, st, d, what, value) -> str:
    """Change one setting in st, unsaved. Returns what to call it."""
    if what == "glass":
        v = value.strip().lower().replace("-", " ").replace("_", " ")
        v = GLASS_WORDS.get(v, v)
        if v not in GLASS:
            raise Problem("glass: every (every frame: smoothest, most work) | paced (thirty a second, the default) | "
                          "held (frozen under glass until you stop: least work)")
        if v == GLASS_DEFAULT:
            st.pop("glass", None)
        else:
            st["glass"] = v
        return "glass: " + v
    if what == "effect":
        v = effect_id(value.strip().lower())
        if v in ("default", "deck", "normal", "deck default", "deck-default", "deck_default"):
            st["effect"] = None
        elif v in cat:
            st["effect"] = v
        else:
            raise Problem("effects: %s, or default (each deck's own pick)" % " | ".join(cat))
        name, src = current(cat, st, d)
        return "mouse effect: %s (%s)" % (name, "yours, on every deck" if src == "yours" else "the deck's pick")
    name, _ = current(cat, st, d)
    eff_name, pname = (what.split(".", 1) if "." in what else (name, what))
    if eff_name not in cat:
        raise Problem("no effect %r" % eff_name)
    if pname == "preset":  # a named starting point from the effect's manifest: every setting in one go
        pick = preset_named(cat[eff_name], value)
        st.setdefault("params", {})[eff_name] = preset_params(cat[eff_name], pick)
        return "%s preset: %s" % (eff_name, pick.get("label", pick["name"]))
    p = param(cat[eff_name], pname)
    if not p:
        names = [x["name"] for x in cat[eff_name].get("params", [])]
        if not names:
            raise Problem("%s has no settings here%s" % (eff_name, " (the plasma's are `bro plasma set ...`)" if eff_name == "plasma" else ""))
        raise Problem("%s settings: %s" % (eff_name, ", ".join(names)))
    cur = values(cat, st, eff_name)[pname]
    v = parse_value(p, value, cur)
    st.setdefault("params", {}).setdefault(eff_name, {})
    # An explicit global choice can differ from a Deck's own starting value.
    deck_starts = cat[eff_name].get("deck_settings", {}).values()
    if v == p["default"] and not any(pname in start for start in deck_starts):
        st["params"][eff_name].pop(pname, None)
    else:
        st["params"][eff_name][pname] = v
    return "%s %s: %s" % (eff_name, pname, fmt(v))


def unset(cat, st, d, what) -> str:
    """Forget one setting in st, unsaved. Returns what to call it."""
    if what == "effect":
        return put(cat, st, d, "effect", "deck-default")
    if what == "glass":
        return put(cat, st, d, "glass", GLASS_DEFAULT)
    name, _ = current(cat, st, d)
    if what and "." in what and what.split(".", 1)[0] in cat:
        name, what = what.split(".", 1)
    # A preset is derived from the entire parameter set, just like cmd_set
    # replaces that set. Only effects with presets expose this reset target.
    if what in (None, "all") or (what == "preset" and cat.get(name, {}).get("preset")):
        st.get("params", {}).pop(name, None)
    else:
        if not param(cat.get(name, {}), what):
            raise Problem("%s has no setting %r" % (name, what))  # bro mouse reset hackerman.density works too
        st.get("params", {}).get(name, {}).pop(what, None)
    return "%s: %s back to default" % (name, what or "all settings")


@effect_store.edit
def cmd_set(cat, st, d, what, value) -> int:
    label = put(cat, st, d, what, value)
    save_state(st)
    print("%s — %s" % (label, apply(cat, st, d)))
    return 0


@effect_store.edit
def cmd_reset(cat, st, d, what) -> int:
    label = unset(cat, st, d, what)
    save_state(st)
    print("%s — %s" % (label, apply(cat, st, d)))
    return 0


def cmd_deck_sync(cat, st, d) -> int:
    effect_store.apply(sys.modules[__name__], cat, st, d)
    return 0


def cmd_colors(cat, effect, palette_word, deckname=None) -> int:
    d = named_deck(deckname) if deckname else deck()
    for k, v in resolve_colors(cat[effect], palette_word, d).items():
        print("%s.%s=%s" % (effect, k, v))
    print("%s.palette=%s" % (effect, palette_word))
    return 0


# ------------------------------------------------------------------------------------------------ previews
def fxbook() -> Path:
    lib = Path(os.environ.get("HYPRBRO_LIB") or plasma.home() / ".local" / "lib" / "hyprbro") / "fluid" / "fxbook"
    if lib.exists():
        return lib
    return HERE / "tools" / "fxbook"


def fx_args(cat, st, d, name, override: dict | None = None) -> list[str]:
    vals = values(cat, st, name)
    vals.update(override or {})
    args = []
    for k, v in vals.items():
        args += ["--set", "%s.%s=%s" % (name, k, fmt(v))]
    for k, v in resolve_colors(cat[name], str(vals.get("palette", "deck")), d).items():
        args += ["--set", "%s.%s=%s" % (name, k, v)]
    return args


def preset_values(cat, name, value):
    # Applying a preset replaces the effect's whole group, including custom
    # sliders omitted by the preset. Use the same defaults in both previews.
    effect = cat[name]
    params = preset_params(effect, preset_named(effect, str(value)))
    return values(cat, {"params": {name: params}}, name)


def cmd_preview(cat, st, d, key, value, output) -> int:
    """One small still of a candidate (Studio's option-level argv): the effect in use, or EFFECT.SETTING's effect."""
    name, over, _ = live_candidate(cat, st, d, {}, setting_key(key), value)
    if name in ("plasma", "none"):
        still = HERE / "previews" / STILLS[name]
        shutil.copyfile(still, output)
        return 0
    tmp = tempfile.mkdtemp(prefix="mouse-preview.")
    try:
        frame = preview_frame(cat, name)
        r = preview_run([str(fxbook()), name, tmp] + preview_scene(cat, name, .4) + [
                         "--frames", str(frame + 1), "--from", str(frame), "--every", "1000"] + fx_args(cat, st, d, name, over), name, d, 384, 216, 10, cat[name].get("preview_zoom", 1))
        if r.returncode:
            raise Problem("preview failed: %s" % (r.stderr.strip() or r.stdout.strip()))
        shutil.move(os.path.join(tmp, f"f{frame:04d}.png"), output)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


def preview_cache() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or plasma.home() / ".cache") / "hyprbro" / "fluid" / "previews"


def pass_effects() -> set:
    """Check for an Outline-aware fxbook once per build. Older tools lack --passes."""
    fx = fxbook()
    try:
        key = hashlib.sha1(("%s %d" % (fx, fx.stat().st_mtime_ns)).encode()).hexdigest()[:12]
    except OSError:
        return set()
    cache = preview_cache() / ("passes-%s.txt" % key)
    if not cache.exists():
        r = subprocess.run([str(fx), "--passes"], capture_output=True, text=True, timeout=5)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(r.stdout if r.returncode == 0 else "")
    return {ln.strip() for ln in cache.read_text().splitlines() if ln.strip()}


def preview_cursor(scale: float = 1.0) -> Path | None:
    """An Outline cursor record (outline/FORMAT.md) of a plain arrow for --pass previews, cached (None without PIL).
    72 px at scale 1, so it stays legible when the scene is scaled down for a tile."""
    out = preview_cache() / ("cursor-arrow-%d.rec" % round(72 / scale))
    if out.exists():
        return out
    try:
        import struct
        from PIL import Image  # type: ignore
        im = Image.open(HERE / "test" / "hellfire-cursors" / "arrow.png").convert("RGBA")
        w, h = im.size
        px = bytearray(im.tobytes())
        for i in range(0, len(px), 4):  # premultiplied, as the plugin publishes it
            a = px[i + 3]
            px[i], px[i + 1], px[i + 2] = px[i] * a // 255, px[i + 1] * a // 255, px[i + 2] * a // 255
        rec = struct.pack("<8sIIII5f", b"BROSCUR1", 1, 3, w, h, 9 / scale, 4 / scale, scale, w / scale, h / scale) + bytes(px)
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=out.parent, delete=False) as tmp:
            tmp.write(rec)
        Path(tmp.name).replace(out)
        return out
    except Exception:  # noqa: BLE001 — no PIL or no image: no cursor in the preview
        return None


def preview_frame(cat, name):
    # Between strokes the cursor is near the corner. Show the trail on its way
    # back through the center. A preset preview and a live edit use the same beat.
    return cat[name].get("preview_frame", {"adhd": 69, "hellfire": 69, "zalgo": 105}.get(name, 40))


# Where the sun is in a Deck's first picture (rain/scenes): x and y across it, its radius in heights of it.
SUNS = {"totality": "0.6356 0.485 0.172"}


def preview_scene(cat, name, scale: float) -> list:
    """The desktop a preview shows. An effect that is small on it may ask for a closer look (preview_zoom)."""
    zoom = cat[name].get("preview_zoom", 1)
    return ["--size", "%dx%d" % (960 / zoom, 540 / zoom), "--scale", "%g" % (scale * zoom), "--path", "showcase"]


def preview_run(cmd: list, name: str, d: dict, w: int, h: int, timeout: int, zoom: float = 1):
    """Use the compositor pass for the real cursor, including on pure particle effects."""
    env = None
    passes = pass_effects()
    if passes:
        rec = preview_cursor(zoom)
        if rec:
            env = dict(os.environ, CF_CURSOR_SHAPE=str(rec))
            if deck_name(d) in SUNS and Path(str(d.get("wallpaper") or "")).name in ("", "wallpaper.jpg"):
                env["CF_SUN"] = SUNS[deck_name(d)]
        cmd = cmd + ["--pass", "--seed", "63"]
    # A quiet topographic sample makes translucent fog and displaced pixels
    # visible. Only the backdrop changes. fx_args still uses the actual Deck.
    backdrop = {"name": "business"} if name in ("adhd", "dryice", "hellfire", "zalgo") else d
    bg = preview_bg(backdrop, w, h, dim=name == "dryice")
    return subprocess.run(cmd + ["--bg", str(bg)], capture_output=True, text=True, timeout=timeout, env=env)


def preview_bg(d: dict, w: int, h: int, *, dim: bool = False) -> Path:
    """Center-crop the sample wallpaper once per preview size."""
    wall = str(d.get("wallpaper") or "")
    if wall and not os.path.isabs(wall):  # a raw deck file: relative to its own directory
        wall = str(ROOT / "longboard" / "decks" / (deck_name(d) or "golden-era") / wall)
    if not wall or not os.path.exists(wall):
        wall = str(ROOT / "longboard" / "decks" / (deck_name(d) or "golden-era") / "wallpaper.jpg")
    cache = preview_cache()
    key = hashlib.sha1(("%s %dx%d" % (wall, w, h)).encode()).hexdigest()[:12]
    out = cache / ("bg-%s%s.png" % (key, "-dim" if dim else ""))
    if out.exists():
        return out
    cache.mkdir(parents=True, exist_ok=True)
    try:
        from PIL import Image  # type: ignore
        im = Image.open(wall).convert("RGB")
        r = max(w / im.width, h / im.height)
        im = im.resize((max(w, round(im.width * r)), max(h, round(im.height * r))), Image.LANCZOS)
        im = im.crop(((im.width - w) // 2, (im.height - h) // 2, (im.width - w) // 2 + w, (im.height - h) // 2 + h))
        if dim:  # Keep the sample wallpaper quieter than the faintest fog.
            im = im.point(lambda c: c * 0.46)
        with tempfile.NamedTemporaryFile(dir=out.parent, delete=False) as tmp:
            im.save(tmp, format="PNG")
        Path(tmp.name).replace(out)
    except Exception:  # noqa: BLE001 — no PIL or no wallpaper: a dark plate
        subprocess.run(["magick", "-size", "%dx%d" % (w, h), "xc:#0b0d12", str(out)], check=False)
    return out


def live_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    return Path(base) / "hyprbro-mouse-preview"


def live_candidate(cat, st, d, cand, key, val):
    """Keep a disposable draft per effect. The addressed effect owns the frame."""
    name = cand.get("effect") or current(cat, st, d)[0]
    if key == "effect" and val is not None:
        name = effect_id(str(val).strip().lower())
        if name in ("deck", "normal", "default", "deck default", "deck-default", "deck_default"):
            name = paired(d, cat)
    elif "." in key:
        name, key = key.split(".", 1)
    if name not in cat:
        raise Problem("no effect %r" % name)
    prefix = name + "."
    draft = dict(cand, effect=name)
    if key and key not in ("effect", "glass") and val is not None:
        if key == "preset":
            group = preset_values(cat, name, val)
            draft = {k: v for k, v in draft.items() if not k.startswith(prefix)}
            draft.update({prefix + k: v for k, v in group.items()})
        else:
            p = param(cat[name], key)
            if not p:
                raise Problem("%s has no setting %r" % (name, key))
            prior = draft.get(prefix + key, values(cat, st, name)[key])
            draft[prefix + key] = parse_value(p, str(val), prior)
    over = {p["name"]: draft[prefix + p["name"]] for p in cat[name]["params"] if prefix + p["name"] in draft}
    return name, over, draft


def cmd_live(cat, st, d, argv) -> int:
    """Studio's disposable live preview: PREFIX SESSION KEY JSON [--replay] | PREFIX SESSION --close."""
    root = live_dir()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    for old in root.iterdir():  # expire sessions idle for 10 minutes (a crashed client never closes)
        try:
            if time.time() - old.stat().st_mtime > 600:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass
    if len(argv) < 2:
        print(json.dumps({"ok": False, "error": "usage: live SESSION KEY JSON [--replay] | SESSION --close"}))
        return 2
    session = argv[0]
    if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,79}", session) or (root / session).is_symlink():
        print(json.dumps({"ok": False, "error": "Invalid preview session"}))
        return 2
    sdir = root / session
    if argv[1] == "--close":
        shutil.rmtree(sdir, ignore_errors=True)
        print(json.dumps({"ok": True}))
        return 0
    key, raw = argv[1], argv[2] if len(argv) > 2 else "null"
    replay = "--replay" in argv[3:]
    sdir.mkdir(exist_ok=True)
    try:
        cand = json.loads((sdir / "candidate.json").read_text())
    except (OSError, ValueError):
        cand = {}
    if not isinstance(cand, dict) or not isinstance(cand.get("effect", ""), str):
        cand = {}
    try:
        val = json.loads(raw)
    except ValueError:
        val = raw
    try:
        name, over, draft = live_candidate(cat, st, d, cand, setting_key(key), val)
    except Problem as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        return 0

    def remember():
        # A failed or interrupted render must not change the next preview.
        with tempfile.NamedTemporaryFile(mode="w", dir=sdir, delete=False) as tmp:
            json.dump(draft, tmp)
        Path(tmp.name).replace(sdir / "candidate.json")

    if name in ("plasma", "none"):
        still = HERE / "previews" / STILLS[name]
        out = sdir / ("still-%d%s" % (time.monotonic_ns(), still.suffix))
        shutil.copyfile(still, out)
        remember()
        for old in sorted(sdir.glob("still-*"), key=lambda p: p.stat().st_mtime_ns)[:-2]:
            old.unlink(missing_ok=True)
        print(json.dumps({"ok": True, "image": str(out)}))
        return 0
    tag = "%d" % time.monotonic_ns()
    fdir = sdir / ("r-" + tag)
    fdir.mkdir()
    frame = preview_frame(cat, name)
    frames, every, start = (180, 3, 0) if replay else (frame + 1, 1000, frame)
    try:
        r = preview_run([str(fxbook()), name, str(fdir)] + preview_scene(cat, name, .5) + [
                         "--frames", str(frames), "--from", str(start), "--every", str(every)] + fx_args(cat, st, d, name, over),
                        name, d, 480, 270, 20, cat[name].get("preview_zoom", 1))
        if r.returncode:
            raise Problem((r.stderr.strip() or r.stdout.strip() or "Preview failed.")[:300])
        imgs = [str(fdir / f"f{n:04d}.png") for n in range(start, frames, every)]
        if not all(Path(img).is_file() for img in imgs):
            raise Problem("The preview did not finish.")
        remember()
    except (Problem, OSError, subprocess.TimeoutExpired) as error:
        shutil.rmtree(fdir, ignore_errors=True)
        print(json.dumps({"ok": False, "error": str(error)[:300]}))
        return 0
    # Studio may still be showing the last frame while the new one loads.
    prior = [p for p in sdir.glob("r-*") if p.name[2:].isdigit() and int(p.name[2:]) < int(tag)]
    for old in sorted(prior, key=lambda p: int(p.name[2:]))[:-1]:
        shutil.rmtree(old, ignore_errors=True)
    reply = {"ok": True, "image": imgs[-1] if not replay else imgs[len(imgs) // 2]}
    if replay:
        reply["frames"] = imgs
    print(json.dumps(reply))
    return 0


# ------------------------------------------------------------------------------------------------ main
def ride() -> int:
    """Both halves of a deck change. One failing never stops the other."""
    failed = 0
    for bit, sync in ((1, plasma.main), (2, main)):
        try:
            failed |= bit if sync(["deck-sync"]) else 0
        except Exception as error:  # noqa: BLE001
            print("bro %s: %s" % ("plasma" if bit == 1 else "mouse", error), file=sys.stderr)
            failed |= bit
    return failed


def main(argv: list[str]) -> int:
    if argv == ["ride"]:
        return ride()
    if argv in (["wear"], ["wear", "plasma"]):
        return tryon.main(sys.modules[__name__], "fluid." if argv[1:] else "")
    cat = catalog()
    if argv and argv[0] in ("set", "reset", "deck-sync"):
        try:
            with effect_store.writer(sys.modules[__name__], cat):
                return dispatch(argv, cat, load_state(), deck())
        except (ValueError, OSError, plasma.Problem) as error:
            print("bro mouse: %s" % error, file=sys.stderr)
            return 2
    return dispatch(argv, cat, load_state(), deck())


def dispatch(argv, cat, st, d):
    cmd = argv[0] if argv else "get"
    rest = argv[1:]
    if rest and cmd in ("get", "set", "reset", "preview", "colors"):
        rest[0] = setting_key(rest[0])
    try:
        if cmd in ("effects", "list"):
            return cmd_effects(cat, st, d, "--json" in rest)
        if cmd == "get":
            return cmd_get(cat, st, d, rest[0] if rest else None)
        if cmd == "set":
            if len(rest) == 1 and rest[0] in cat:   # bro mouse set hackerman
                rest = ["effect", rest[0]]
            if len(rest) > 2 and (rest[0] == "preset" or rest[0].endswith(".preset")):
                rest = [rest[0], " ".join(rest[1:])]
            if len(rest) != 2:
                raise Problem("usage: set effect NAME|default · set glass every|paced|held · set SETTING VALUE|more|less")
            return cmd_set(cat, st, d, rest[0], rest[1])
        if cmd == "reset":
            return cmd_reset(cat, st, d, rest[0] if rest else None)
        if cmd == "deck-sync":
            return cmd_deck_sync(cat, st, d)
        if cmd == "colors":
            return cmd_colors(cat, rest[0], rest[1], rest[2] if len(rest) > 2 else None)
        if cmd == "preview":
            if len(rest) > 4 and rest[-2] == "--output" and (rest[0] == "preset" or rest[0].endswith(".preset")):
                rest = [rest[0], " ".join(rest[1:-2]), *rest[-2:]]
            if len(rest) != 4 or rest[2] != "--output":
                raise Problem("usage: preview SETTING VALUE --output PNG")
            return cmd_preview(cat, st, d, rest[0], rest[1], rest[3])
        if cmd == "live":
            return cmd_live(cat, st, d, rest)
        raise Problem("unknown move %r (effects | get | set | reset | colors | preview | live | wear)" % cmd)
    except Problem as e:
        print("bro mouse: %s" % e, file=sys.stderr)
        return 2
    except plasma.Problem as e:
        print("bro mouse: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
