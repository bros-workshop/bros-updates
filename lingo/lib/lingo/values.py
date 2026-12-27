"""Argument value providers (`values = "@decks"` in the catalog): what a TAB can offer after a word.

Each provider returns [(value, description)] from cheap, read-only sources (directory listings, JSON,
source literals). Nothing here imports another component's code or touches the desktop.
"""
import json
import re
from functools import lru_cache
from pathlib import Path

from . import env

LEVELS = [("full-send", "all the candy (AC)"), ("chill", "trimmed for battery"),
          ("locked-in", "effects off, game on")]


def _deck_dirs() -> list[tuple[Path, str]]:
    return [(env.ROOT / "longboard" / "decks", "built-in"), (env.config_dir() / "decks", "yours")]


_local_cache = {}
_local_pending = {}


def local_values(name, read, *, timeout=0.035):
    """Bound local filesystem discovery and reuse the result throughout one lookup."""
    from time import monotonic
    old = _local_cache.get(name)
    if old and monotonic() < old[0]:
        return old[1]
    from queue import Queue, Empty
    from threading import Thread
    reply = _local_pending.get(name)
    started = reply is None

    def collect():
        try:
            reply.put((read(), None))
        except Exception as exc:
            reply.put(([], exc))

    if started:
        reply = _local_pending[name] = Queue(maxsize=1)
        Thread(target=collect, daemon=True).start()
    try:
        result, error = reply.get(timeout=timeout if started else 0)
        del _local_pending[name]
    except Empty:
        result, error = [], TimeoutError()
    if error is not None:
        from . import misses
        if started or not isinstance(error, TimeoutError):
            misses.internal_error(name, error)
        if name == 'decks':
            from .rescue import index
            result = [(argv[2], desc) for argv, desc in index('rescue.json')
                      if len(argv) == 3 and argv[:2] == ['deck', 'ride'] and argv[2] != 'current']
    _local_cache[name] = monotonic() + 1, result
    return result


def decks():
    return local_values('decks', _read_decks)


def deck_aliases():
    """Old deck id -> the id it goes by now (longboard/aliases.json)."""
    try:
        raw = json.loads((env.ROOT / "longboard" / "aliases.json").read_text()).get("decks")
        return {str(k): str(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def _read_decks():
    out, seen = [], set()
    for base, origin in reversed(_deck_dirs()):  # yours first: they shadow built-ins
        if not base.is_dir():
            continue
        for p in sorted(base.iterdir()):
            f = p / "deck.json" if p.is_dir() else p
            name = p.name if p.is_dir() else p.stem
            if not f.is_file() or f.suffix != ".json" or name in seen:
                continue
            seen.add(name)
            try:
                d = json.loads(f.read_text())
                desc = d.get("title") or name
                if d.get("blurb"):
                    desc = f"{desc} — {d['blurb']}"
            except (OSError, ValueError):
                desc = name
            out.append((name, (desc + (" [yours]" if origin == "yours" else ""))[:90]))
    return sorted(out)


def components():
    out = []
    for p in sorted(env.ROOT.iterdir()):
        f = p / "component.json"
        if f.is_file():
            try:
                d = json.loads(f.read_text())
                out.append((p.name, d.get("title", p.name) + ": " + (d.get("description") or "")[:70]))
            except (OSError, ValueError):
                out.append((p.name, p.name))
    return out


def installed_components():
    reg = env.state_dir() / "installed"
    have = {p.name for p in reg.iterdir()} if reg.is_dir() else set()
    return [c for c in components() if c[0] in have]


def send_levels():
    return list(LEVELS)


def drip_open():
    return [("stardust", "stars swirl in and land (default)"), ("liquid", "liquid glass beads flow together"),
            ("portal", "a spinning energy ring tears open"), ("spiral", "clear beads gather along an outward spiral"),
            ("smoke", "layers of deck-colored smoke curl upward"),
            ("daybreak", "one bead of sun, then the shadow slides off the window"), ("silk", "the window whips out of the air as a silk scarf"), ("pour", "folds of light slide into focus"),
            ("weave", "two strands of yarn knit the window from the bottom up"), ("glitch", "broken blocks snap clean (opt-in)"),
            ("random", "a weighted pick per window"), ("none", "Hyprland's own animation")]


def drip_close():
    return [("burn", "the fire (default)"), ("scatter", "grains become stars and spiral away"),
            ("glitch-out", "RGB split, then a CRT power-off (opt-in)"), ("shatter", "Prism light breaks the window into flying glass"),
            ("slime", "the window splits into tinted glass jelly"),
            ("unravel", "the page is knitted, and one pulled thread undoes it"),
            ("eclipse", "the moon goes over the window, and its last light runs along the edge as beads"),
            ("sleeve", "the window turns to silk and goes like a scarf up a sleeve"),
            ("nightcap", "the window folds up and gives its light back"),
            ("random", "a weighted pick"),
            ("none", "Hyprland's own fade")]


def drip_fire():
    return [("inferno", "classic orange fire (default)"), ("spirit", "blue"), ("hellfire", "green"),
            ("palette", "the deck's colors"), ("rainbow", "the same rainbow on every deck"),
            ("custom", "your own colors from the hot core to the ember edge")]


def drip_effects():
    seen, out = set(), []
    for v, d in drip_open() + drip_close():
        if v not in seen and v not in ("random", "none"):
            seen.add(v)
            out.append((v, d))
    return out


def lift_scenarios():
    """Scenario ids from lift's source (`id, title[, ...] = "x", "what"`), without importing it."""
    f = env.ROOT / "lift" / "lib" / "lift" / "scenarios.py"
    out = [("quick", "the short set (~3 min)")]
    try:
        src = f.read_text()
    except OSError:
        return out
    for m in re.finditer(r'^\s+id(?:, title)?(?:, \w+)?\s*=\s*"([a-z0-9-]+)"(?:,\s*"([^"]*)")?', src, re.M):
        if m.group(1) not in {v for v, _ in out}:
            out.append((m.group(1), m.group(2) or "scenario"))
    return out


def lift_specs():
    return [("last", "the last run"), ("ref", "the shipped reference for this rig")]


def dropin_acts():
    import ast
    f = env.ROOT / "dropin" / "lib" / "dropin_common.py"
    try:
        tree = ast.parse(f.read_text())
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "ALL_ACTS" for t in node.targets):
                return [(a, "splash act") for a in ast.literal_eval(node.value)]
    except (OSError, SyntaxError, ValueError):
        pass
    return []


def dropin_entrance():
    return [("iris", "the ring opens as an iris"), ("crt-warmup", "CRT warm-up (bouncer's timeline)")]


def deck_keys():
    """Every settable deck key (dotted), from LongBoard's JSON schema."""
    try:
        s = _deck_schema()
    except (OSError, ValueError):
        return []
    out = []

    def walk(node, pre):
        props = node.get("properties") or {}
        for k, v in props.items():
            p = f"{pre}{k}"
            if p in ("name", "extends", "schema_version"):
                continue
            if v.get("type") == "object" and v.get("properties"):
                walk(v, p + ".")
            else:
                d = v.get("description") or ""
                dv = v.get("default")
                if dv is not None and not isinstance(dv, (dict, list)):
                    d = (d + f" (default {json.dumps(dv)})").strip()
                out.append((p, d[:80]))
    walk(s, "")
    return out


def hooks():
    return [("deck", "apply the resolved deck"), ("send", "apply a power level"), ("bail", "turn off now"),
            ("unbail", "come back"), ("doctor", "one status line"), ("lift", "benchmark scenarios")]


def fit_cursor_flags():
    return []


def sound_apps() -> list[str]:
    """Names of the apps that have played or recorded sound here, from WirePlumber's own list of remembered volumes."""
    path = env.state_home() / "wireplumber/stream-properties"
    try:
        return _read_sound_apps(path, path.stat().st_mtime_ns)
    except OSError:
        return []


@lru_cache(maxsize=1)
def _read_sound_apps(path, _changed):
    from sound_names import common
    keys = re.findall(r"(?m)^(?:Output|Input)/Audio:application\.(?:name|id):(.+?)=\{", path.read_text(errors="replace"))
    names = {re.sub(r"\\([\\s])", lambda m: " " if m[1] == "s" else "\\", key) for key in keys if not key.startswith("bluetooth.")}
    return sorted({common(name, look=False) for name in names})


def things():
    """Everything `bro what` can explain (for TAB after `bro what`)."""
    from . import catalog
    cat = catalog.load()
    out = []
    for it in cat.items:
        if it["kind"] == "command":
            if it.get("hidden"):
                continue
            if len(it["path"].split()) == 1:
                name = env.products.DESKTOP_PET.lower() if it["path"] == env.products.PET_COMMAND else it["path"]
                out.append((name, it.get("summary", "")))
        elif it["kind"] in ("concept", "component"):
            name = it["title"].lower() if it["id"] in ("component:bruddy", "concept:lil-bro") else it["id"].split(":", 1)[1]
            out.append((name, it.get("summary") or it.get("headline", "")))
    seen, uniq = set(), []
    for v, d in out:
        if v not in seen:
            seen.add(v)
            uniq.append((v, d))
    return uniq


def recipes():
    from . import catalog
    return [(it["id"].split(":", 1)[1], it.get("task", "")) for it in catalog.load().of_kind("recipe")]


def places():
    from . import catalog
    return [(it["id"].split(":", 1)[1], it.get("thing", "")) for it in catalog.load().of_kind("place")]


def key_groups():
    from . import catalog
    seen = []
    for it in catalog.load().of_kind("key"):
        g = it.get("group", "other")
        if g not in seen:
            seen.append(g)
    return [(g, "keys") for g in seen]


def moves():
    from . import catalog
    return [(it["path"], it.get("summary", "")) for it in catalog.load().top_commands()]


def shells():
    return [("fish", "fish completions"), ("zsh", "zsh _bro"), ("bash", "bash completion")]


def _theme_dirs(sub: str) -> list[Path]:
    h = env.home()
    return [env.data_home() / sub, h / ("." + sub), Path("/usr/share") / sub, Path("/usr/local/share") / sub]


def cursor_themes():
    out = {}
    for d in _theme_dirs("icons"):
        for t in sorted(d.glob("*/cursors")) if d.is_dir() else []:
            out.setdefault(t.parent.name, "cursor theme")
    return sorted(out.items())


def icon_themes():
    out = {}
    for d in _theme_dirs("icons"):
        for t in sorted(d.glob("*/index.theme")) if d.is_dir() else []:
            if any(x.is_dir() and x.name != "cursors" for x in t.parent.iterdir()):
                out.setdefault(t.parent.name, "icon theme")
    return sorted(out.items())


def gtk_themes():
    out = {}
    for d in _theme_dirs("themes"):
        for t in sorted(d.iterdir()) if d.is_dir() else []:
            if (t / "gtk-3.0").is_dir() or (t / "gtk-4.0").is_dir():
                out.setdefault(t.name, "GTK theme")
    return sorted(out.items())


@lru_cache(maxsize=1)
def _person_rows():
    """[(full_key, area, area data, row)] for every person-scoped deck key that has a spoken name (a row outside the deck area)."""
    from . import setting_catalog
    out, seen = [], set()
    for area_name, data in setting_catalog.load()["areas"].items():
        if area_name == "deck":
            continue
        for row in data["keys"].values():
            key = row.get("full_key", "")
            if key and key not in seen and setting_catalog._scope(key) == "person":
                seen.add(key)
                out.append((key, area_name, data, row))
    return out


def _spoken(text: str) -> str:
    return " ".join(text.replace(".", " ").replace("_", " ").replace("-", " ").split())


def person_settings():
    """The deck keys that belong to the person on every deck (deck schema x-scope person) and have a spoken name."""
    return [(key, _spoken(f"{area} {row['key']}")) for key, area, _data, row in _person_rows()]


def person_setting_words():
    """(spoken words, key): the row's area and key ("cursor lean"), its aliases, its area's aliases, and the key
    words alone when only one person key has them ("lean")."""
    rows = _person_rows()
    bare = {}
    for key, _area, _data, row in rows:
        bare.setdefault(_spoken(row["key"]), set()).add(key)
    out = []
    for key, area, data, row in rows:
        words = [f"{area} {row['key']}", *row.get("aliases", [])]
        words += [f"{alias} {row['key']}" for alias in data.get("aliases", [])]
        if len(bare[_spoken(row["key"])]) == 1:
            words.append(row["key"])
        out.extend((spoken, key) for spoken in dict.fromkeys(_spoken(w) for w in words))
    return out


def spoken_person_setting(key: str) -> str:
    """How a person says one of those keys ("cursor lean"); the key with spaces for one without a row."""
    return next((spoken for k, spoken in person_settings() if k == key), _spoken(key))


PROVIDERS = {
    "cursor-themes": cursor_themes, "icon-themes": icon_themes, "gtk-themes": gtk_themes,
    "decks": decks, "components": components, "installed-components": installed_components,
    "send-levels": send_levels, "drip-open": drip_open, "drip-close": drip_close, "drip-fire": drip_fire,
    "drip-effects": drip_effects, "lift-scenarios": lift_scenarios, "lift-specs": lift_specs,
    "dropin-acts": dropin_acts, "dropin-entrance": dropin_entrance, "deck-keys": deck_keys, "hooks": hooks,
    "person-settings": person_settings, "person-setting-words": person_setting_words, "things": things, "moves": moves, "recipes": recipes, "places": places, "key-groups": key_groups, "shells": shells,
}


def slot_synonyms(raw) -> dict:
    """A [[slot]]'s `synonyms`: a table, or a provider ("@person-setting-words") of (spoken words, value) pairs."""
    return dict(provide(raw)) if isinstance(raw, str) else dict(raw or {})


@lru_cache(maxsize=1)
def _parsed(path, _mtime, _size):
    return json.loads(Path(path).read_text())


def _deck_schema():
    """LongBoard's schema, read once until the file changes. Raises OSError or ValueError."""
    f = env.ROOT / "longboard" / "schema" / "deck.schema.json"
    info = f.stat()
    return _parsed(str(f), info.st_mtime_ns, info.st_size)


def schema_node(key: str) -> dict:
    """The JSON-schema node of a dotted deck key (LongBoard's schema), {} if unknown."""
    try:
        node = _deck_schema()
    except (OSError, ValueError):
        return {}
    for part in key.split("."):
        node = (node.get("properties") or {}).get(part)
        if not isinstance(node, dict):
            return {}
    return node


def schema_values(key: str) -> list[tuple[str, str]]:
    """Enum (or listed examples) of a deck key, straight from the schema."""
    n = schema_node(key)
    vals = n.get("enum") or n.get("examples") or []
    return [(str(v).lower() if isinstance(v, bool) else str(v), "") for v in vals if not isinstance(v, (dict, list))]


def provide(spec) -> list[tuple[str, str]]:
    """spec = "@provider" | "@schema:deck.key" | [values] | [[value, desc]] | None."""
    if not spec:
        return []
    if isinstance(spec, str):
        if spec.startswith("@schema:"):
            return schema_values(spec[8:])
        if spec.startswith("@"):
            name = spec[1:]
            fn = PROVIDERS.get(name)
            if name in ('icon-themes', 'cursor-themes', 'gtk-themes'):
                return local_values(name, fn)
            return fn() if fn else []
        return [(spec, "")]
    out = []
    for v in spec:
        if isinstance(v, (list, tuple)):
            out.append((str(v[0]), str(v[1]) if len(v) > 1 else ""))
        else:
            out.append((str(v), ""))
    return out
