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
    mouse.py deck-sync                        (fluid/hooks/deck) the new deck's pairing and palette, live
    mouse.py colors EFFECT PALETTE [DECK]     the resolved color keys, as `--set k=v` lines (fxbook, tests)
    mouse.py preview PARAM VALUE --output PNG Studio's one-shot preview of the effect in use (fxbook)
    mouse.py live SESSION KEY JSON [--replay] Studio's disposable live preview (page level); SESSION --close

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
import plasma  # noqa: E402  (home/conf/state dirs, live reload, write rules)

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
EFFECT_ALIASES = {"petals": "sakura"}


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
        d = json.loads(state_file().read_text())
        if isinstance(d, dict):
            d.setdefault("effect", None)
            if isinstance(d["effect"], str):
                d["effect"] = effect_id(d["effect"])
            params = d.setdefault("params", {})
            for old, new in EFFECT_ALIASES.items():
                if old in params:
                    params[new] = {**params.pop(old), **params.get(new, {})}
            return d
    except (OSError, ValueError):
        pass
    return {"effect": None, "params": {}}


def save_state(st: dict) -> None:
    plasma.env_ok_for_writes()
    p = state_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".mouse.")
    with os.fdopen(fd, "w") as f:
        json.dump(st, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, p)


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
    pal = d.get("palette") or {}
    out = {}
    for key, val in spec.items():
        if val == "rainbow":
            rb = [h for h in (_hex(c) for c in pal.get("rainbow") or []) if h]
            out[key] = " ".join(rb[:12]) if rb else ""
        elif isinstance(val, list):
            out[key] = " ".join(color_of(str(v), pal) for v in val)
    return {k: v for k, v in out.items() if v}


# ------------------------------------------------------------------------------------------------ values
def values(cat: dict, st: dict, name: str) -> dict:
    eff = cat[name]
    mine = (st.get("params") or {}).get(name) or {}
    # the deck's own starting values for this effect ([deck_settings.<deck>] in the manifest); yours still win
    starts = {deck_id(str(k)): v for k, v in (eff.get("deck_settings") or {}).items()}
    start = starts.get(deck_name(deck())) or {}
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
    plasma.env_ok_for_writes()
    p = conf_path()
    try:
        old = p.read_text()
    except OSError:
        old = None
    if text == old:
        return False
    if text is None:
        p.unlink(missing_ok=True)
        return True
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".config.effect.")
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.chmod(tmp, 0o644)
    os.replace(tmp, p)
    return True


def build_has_effects() -> bool | None:
    lib = Path(os.environ.get("HYPRBRO_LIB") or plasma.home() / ".local" / "lib" / "hyprbro") / "fluid" / "cursor-fluid"
    try:
        return EFFECT_MARK in lib.read_bytes()
    except OSError:
        return None


def apply(cat: dict, st: dict, d: dict) -> str:
    changed = write_conf(render(cat, st, d))
    if not changed:
        return "already like that"
    msg = plasma.apply_live()
    if build_has_effects() is False:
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
        out.update(values(cat, st, name))
    for n in cat:  # every effect's settings as EFFECT.PARAM (Studio's per-effect sections read these)
        for k, v in values(cat, st, n).items():
            out["%s.%s" % (n, k)] = v
        if cat[n].get("preset"):
            out["%s.preset" % n] = preset_in_use(cat, st, n)
    return out


def preset_in_use(cat, st, eff_name) -> str:
    """The preset whose settings match the effect's current ones ("custom" when none does)."""
    mine = st.get("params", {}).get(eff_name, {})
    for pr in cat[eff_name].get("preset", []):
        want = {k: v for k, v in pr.get("settings", {}).items() if param(cat[eff_name], k) and v != param(cat[eff_name], k)["default"]}
        if want == mine:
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
    if what in snap:
        print(fmt(snap[what]))
        return 0
    if "." in what:  # (EFFECT.PARAM is in the snapshot already; this catches the plasma's none)
        e, p = what.split(".", 1)
        if e in cat and param(cat[e], p):
            print(fmt(values(cat, st, e)[p]))
            return 0
    raise Problem("nothing called %r here (effect, source, glass, %s)" % (what, ", ".join(k for k in snap if k not in ("effect", "source", "paired", "deck", "glass"))))


def cmd_set(cat, st, d, what, value) -> int:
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
        save_state(st)
        print("glass: %s — %s" % (v, apply(cat, st, d)))
        return 0
    if what == "effect":
        v = effect_id(value.strip().lower())
        if v in ("default", "deck", "normal", "deck default", "deck-default", "deck_default"):
            st["effect"] = None
        elif v in cat:
            st["effect"] = v
        else:
            raise Problem("effects: %s, or default (each deck's own pick)" % " | ".join(cat))
        save_state(st)
        name, src = current(cat, st, d)
        print("mouse effect: %s (%s) — %s" % (name, "yours, on every deck" if src == "yours" else "the deck's pick",
                                              apply(cat, st, d)))
        return 0
    name, _ = current(cat, st, d)
    eff_name, pname = (what.split(".", 1) if "." in what else (name, what))
    if eff_name not in cat:
        raise Problem("no effect %r" % eff_name)
    if pname == "preset":  # a named starting point from the effect's manifest: every setting in one go
        presets = {pr["name"]: pr for pr in cat[eff_name].get("preset", [])}
        pick = presets.get(value.strip().lower())
        if not pick:
            raise Problem("%s presets: %s" % (eff_name, ", ".join(presets) or "none"))
        new = {}
        for k, raw in pick.get("settings", {}).items():
            pk = param(cat[eff_name], k)
            if pk and raw != pk["default"]:
                new[k] = raw
        st.setdefault("params", {})[eff_name] = new
        save_state(st)
        print("%s preset: %s — %s" % (eff_name, pick["name"], apply(cat, st, d)))
        return 0
    p = param(cat[eff_name], pname)
    if not p:
        names = [x["name"] for x in cat[eff_name].get("params", [])]
        if not names:
            raise Problem("%s has no settings here%s" % (eff_name, " (the plasma's are `bro plasma set ...`)" if eff_name == "plasma" else ""))
        raise Problem("%s settings: %s" % (eff_name, ", ".join(names)))
    cur = values(cat, st, eff_name)[pname]
    v = parse_value(p, value, cur)
    st.setdefault("params", {}).setdefault(eff_name, {})
    if v == p["default"]:
        st["params"][eff_name].pop(pname, None)
    else:
        st["params"][eff_name][pname] = v
    save_state(st)
    print("%s %s: %s — %s" % (eff_name, pname, fmt(v), apply(cat, st, d)))
    return 0


def cmd_reset(cat, st, d, what) -> int:
    if what == "effect":
        return cmd_set(cat, st, d, "effect", "deck-default")
    if what == "glass":
        return cmd_set(cat, st, d, "glass", GLASS_DEFAULT)
    name, _ = current(cat, st, d)
    if what and "." in what and what.split(".", 1)[0] in cat:
        name, what = what.split(".", 1)
    if what in (None, "all"):
        st.get("params", {}).pop(name, None)
    else:
        if not param(cat.get(name, {}), what):
            raise Problem("%s has no setting %r" % (name, what))  # bro mouse reset hackerman.density works too
        st.get("params", {}).get(name, {}).pop(what, None)
    save_state(st)
    print("%s: %s back to default — %s" % (name, what or "all settings", apply(cat, st, d)))
    return 0


def cmd_deck_sync(cat, st, d) -> int:
    write_conf(render(cat, st, d)) and plasma.apply_live()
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


def cmd_preview(cat, st, d, key, value, output) -> int:
    """One small still of a candidate (Studio's option-level argv): the effect in use, or EFFECT.SETTING's effect."""
    name, _ = current(cat, st, d)
    if key == "effect":
        name, key = effect_id(value), None
    elif "." in key and key.split(".", 1)[0] in cat:
        name, key = key.split(".", 1)
    if name not in cat or name in ("plasma", "none"):
        still = HERE / "previews" / {"plasma": "classic.jpg", "none": "off.jpg"}.get(name, "off.jpg")
        shutil.copyfile(still, output)
        return 0
    over = {}
    if key:
        p = param(cat[name], key)
        if not p:
            raise Problem("%s has no setting %r" % (name, key))
        over[key] = parse_value(p, value, values(cat, st, name)[key])
    tmp = tempfile.mkdtemp(prefix="mouse-preview.")
    try:
        r = preview_run([str(fxbook()), name, tmp, "--size", "512x288", "--scale", "0.75", "--path", "showcase",
                         "--frames", "41", "--from", "40", "--every", "1000"] + fx_args(cat, st, d, name, over), name, d, 384, 216, 10)
        if r.returncode:
            raise Problem("preview failed: %s" % (r.stderr.strip() or r.stdout.strip()))
        shutil.move(os.path.join(tmp, "f0040.png"), output)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


def preview_cache() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or plasma.home() / ".cache") / "hyprbro" / "fluid" / "previews"


def pass_effects() -> set:
    """Effects whose look goes through Outline's pass (draw_distort/draw_glitch): previews show them with --pass, over
    content they can bend, with a cursor. Asked of fxbook once per build (an fxbook without --passes: none)."""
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


def preview_cursor() -> Path | None:
    """An Outline cursor record (outline/FORMAT.md) of a plain arrow for --pass previews, cached (None without PIL)."""
    out = preview_cache() / "cursor-arrow.rec"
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
        scale = 1.5   # the image is 72 px: a 48 px cursor, hotspot (9, 4) in image pixels
        rec = struct.pack("<8sIIII5f", b"BROSCUR1", 1, 3, w, h, 9 / scale, 4 / scale, scale, w / scale, h / scale) + bytes(px)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".tmp")
        tmp.write_bytes(rec)
        tmp.replace(out)
        return out
    except Exception:  # noqa: BLE001 — no PIL or no image: no cursor in the preview
        return None


def preview_run(cmd: list, name: str, d: dict, w: int, h: int, timeout: int):
    """fxbook for a preview: effects with a pass get --pass-auto, a cursor and a background with content to bend."""
    env = None
    if name in pass_effects():
        cmd = cmd + ["--pass-auto"]
        rec = preview_cursor()
        if rec:
            env = dict(os.environ, CF_CURSOR_SHAPE=str(rec))
        bg = preview_bg(d, w, h, busy=True)
    else:
        bg = preview_bg(d, w, h)
    return subprocess.run(cmd + ["--bg", str(bg)], capture_output=True, text=True, timeout=timeout, env=env)


def preview_bg(d: dict, w: int, h: int, busy: bool = False) -> Path:
    """The deck's wallpaper, dimmed like the desktop under glass, cached by size (PNG for fxbook --bg). busy: with a
    window of text over it near where the showcase stroke lands, so a pass effect has something to bend and split."""
    wall = str(d.get("wallpaper") or "")
    if wall and not os.path.isabs(wall):  # a raw deck file: relative to its own directory
        wall = str(ROOT / "longboard" / "decks" / (deck_name(d) or "golden-era") / wall)
    if not wall or not os.path.exists(wall):
        wall = str(ROOT / "longboard" / "decks" / (deck_name(d) or "golden-era") / "wallpaper.jpg")
    cache = preview_cache()
    key = hashlib.sha1(("%s %dx%d" % (wall, w, h)).encode()).hexdigest()[:12]
    out = cache / ("bg-%s.png" % key)
    if busy:
        plain = preview_bg(d, w, h)
        out = cache / ("bg-%s-busy.png" % key)
        if not out.exists():
            try:
                busy_bg(plain, out, d, w, h)
            except Exception:  # noqa: BLE001 — no PIL: the plain wallpaper
                return plain
        return out
    if out.exists():
        return out
    cache.mkdir(parents=True, exist_ok=True)
    try:
        from PIL import Image  # type: ignore
        im = Image.open(wall).convert("RGB")
        r = max(w / im.width, h / im.height)
        im = im.resize((max(w, round(im.width * r)), max(h, round(im.height * r))), Image.LANCZOS)
        im = im.crop(((im.width - w) // 2, (im.height - h) // 2, (im.width - w) // 2 + w, (im.height - h) // 2 + h))
        im.save(out)
    except Exception:  # noqa: BLE001 — no PIL or no wallpaper: a dark plate
        subprocess.run(["magick", "-size", "%dx%d" % (w, h), "xc:#0b0d12", str(out)], check=False)
    return out


def busy_bg(plain: Path, out: Path, d: dict, w: int, h: int) -> None:
    """Lines of colored text and a bright note on the desktop itself (no window: the effect's own frame is drawn over the
    whole background, and on screen it is behind windows), around where the showcase stroke lands (0.82 W, 0.22 H)."""
    from PIL import Image, ImageDraw  # type: ignore
    im = Image.open(plain).convert("RGB")
    dr = ImageDraw.Draw(im, "RGBA")
    pal = d.get("palette") or {}
    def col(key, fb):
        h_ = _hex(pal.get(key)) or fb
        return tuple(int(h_[i:i + 2], 16) for i in (0, 2, 4))
    fg, acc, acc2, muted = col("fg", "e8ecf4"), col("accent", "38d9de"), col("accent2", "b669ff"), col("muted", "8f8aab")
    x0, y0, x1, y1 = int(0.30 * w), int(0.07 * h), int(0.97 * w), int(0.66 * h)
    lh = max(6, h // 27)
    for i, y in enumerate(range(y0 + lh, y1 - lh, lh)):   # lines of "text": short dashes like words
        x = x0 + lh
        c = (fg, acc, fg, muted, acc2, fg)[i % 6]
        k = 0
        while x < x1 - lh * 2:
            wd = lh * (1 + (i * 7 + k * 3) % 5)
            dr.rectangle([x, y, min(x + wd, x1 - lh), y + max(2, lh // 2)], fill=c + (255,))
            x += wd + lh // 2
            k += 1
    cx0, cy0 = int(0.33 * w), int(0.30 * h)   # a bright card with dark lines and colored chips
    cx1, cy1 = int(0.58 * w), int(0.62 * h)
    dr.rectangle([cx0, cy0, cx1, cy1], fill=(238, 237, 255, 255))
    for i, y in enumerate(range(cy0 + lh, cy1 - lh * 2, lh)):
        dr.rectangle([cx0 + lh, y, cx1 - lh * (1 + i % 3), y + max(2, lh // 2)], fill=(40, 36, 56, 255))
    for i, c in enumerate((acc, acc2, fg)):
        dr.rectangle([cx0 + lh + i * 3 * lh, cy1 - lh * 2, cx0 + lh + i * 3 * lh + 2 * lh, cy1 - lh], fill=c + (255,))
    tmp = out.with_suffix(".tmp.png")
    im.save(tmp)
    tmp.replace(out)


def live_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    return Path(base) / "hyprbro-mouse-preview"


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
    session = re.sub(r"[^A-Za-z0-9_.-]", "_", argv[0])[:80]
    sdir = root / session
    if argv[1] == "--close":
        shutil.rmtree(sdir, ignore_errors=True)
        print(json.dumps({"ok": True}))
        return 0
    key, raw = argv[1], argv[2] if len(argv) > 2 else "null"
    replay = "--replay" in argv[3:]
    sdir.mkdir(exist_ok=True)
    cand = json.loads(sdir.joinpath("candidate.json").read_text()) if sdir.joinpath("candidate.json").exists() else {}
    try:
        val = json.loads(raw)
    except ValueError:
        val = raw
    if key and val is not None:
        cand[key] = val
    sdir.joinpath("candidate.json").write_text(json.dumps(cand))
    name = cand.get("effect") or current(cat, st, d)[0]
    if name in ("plasma", "none") or name not in cat:
        still = HERE / "previews" / {"plasma": "classic.jpg", "none": "off.jpg"}.get(name, "off.jpg")
        out = sdir / ("still-%d.jpg" % time.monotonic_ns())
        shutil.copyfile(still, out)
        print(json.dumps({"ok": True, "image": str(out)}))
        return 0
    over = {}
    for k, v in cand.items():
        if "." in k:  # EFFECT.SETTING (the page's keys): only this effect's
            e, k = k.split(".", 1)
            if e != name:
                continue
        p = param(cat[name], k)
        if p:
            try:
                over[k] = parse_value(p, str(v), values(cat, st, name)[k])
            except Problem as e:
                print(json.dumps({"ok": False, "error": str(e)}))
                return 0
    tag = "%d" % time.monotonic_ns()
    fdir = sdir / ("r-" + tag)
    fdir.mkdir()
    frames, every, start = (180, 3, 0) if replay else (49, 1000, 48)
    r = preview_run([str(fxbook()), name, str(fdir), "--size", "960x540", "--scale", "0.5", "--path", "showcase",
                     "--frames", str(frames), "--from", str(start), "--every", str(every)] + fx_args(cat, st, d, name, over),
                    name, d, 480, 270, 20)
    if r.returncode:
        print(json.dumps({"ok": False, "error": (r.stderr.strip() or r.stdout.strip())[:300]}))
        return 0
    imgs = sorted(str(p) for p in fdir.glob("f*.png"))
    for old in sdir.glob("r-*"):  # keep this render and the previous one (Studio may still show it)
        if old != fdir and old.name < fdir.name and len(list(sdir.glob("r-*"))) > 2:
            shutil.rmtree(old, ignore_errors=True)
    reply = {"ok": True, "image": imgs[-1] if not replay else imgs[len(imgs) // 2]}
    if replay:
        reply["frames"] = imgs
    print(json.dumps(reply))
    return 0


# ------------------------------------------------------------------------------------------------ main
def main(argv: list[str]) -> int:
    cat = catalog()
    st = load_state()
    d = deck()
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
            if len(rest) != 4 or rest[2] != "--output":
                raise Problem("usage: preview SETTING VALUE --output PNG")
            return cmd_preview(cat, st, d, rest[0], rest[1], rest[3])
        if cmd == "live":
            return cmd_live(cat, st, d, rest)
        raise Problem("unknown move %r (effects | get | set | reset | colors | preview | live)" % cmd)
    except Problem as e:
        print("bro mouse: %s" % e, file=sys.stderr)
        return 2
    except plasma.Problem as e:
        print("bro mouse: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
