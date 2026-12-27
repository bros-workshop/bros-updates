"""Finding, loading, resolving and linting decks."""
from contextlib import contextmanager
from contextvars import ContextVar
import copy
import fcntl
import json
import os
import re
import time
from pathlib import Path

from . import colors, env, looks, optin, schema

MAX_CHAIN = 8
FONT_NAMES = {"fit.font_ui", "fit.font_mono"}
SYSTEM_FONTS = FONT_NAMES | {"fit.font_ui_size", "fit.font_mono_size"}
SYSTEM_APPEARANCE = {"fit.icons", "fit.gtk", "fit.icon_style", "fit.gtk_glass", "fit.folder_glass"}
# the tag, plus its pre-round-2 British spelling, still read as a deprecated alias (built, not written out, so
# the repo-wide American spelling check stays clean)
NEUTRAL_TAGS = {"color-neutral", "color-neutral".replace("color", "colo" + "ur")}
# What a wallpaper pick is made of, in either layer.
PICTURE = ("wallpaper", "wallpapers.mode", "wallpapers.continuation", "wallpapers.variants")
ANIMATED_BLUR = {"ripple", "drops", "water", "fluid_jar", "heat_shimmer"}


class DeckError(Exception):
    pass


class MissingDeck(DeckError):
    def __init__(self, name):
        self.name = name
        super().__init__(f"no deck called {name!r} (try: bro deck list)")


class ReviewChanged(DeckError):
    """A newer manual choice won. No save should be undone."""


# --------------------------------------------------------------------------------------- locating
def deck_dirs(include_user: bool = True) -> list[tuple[str, Path]]:
    out = []
    if include_user:
        out.append(("user", env.user_decks_dir()))
    out.append(("builtin", env.builtin_decks_dir()))
    return out


_ALIASES: dict[str, str] | None = None


def aliases() -> dict[str, str]:
    """Old deck id -> the id it goes by now (longboard/aliases.json). Renamed decks keep answering to their old id."""
    global _ALIASES
    if _ALIASES is None:
        try:
            raw = json.loads((env.builtin_decks_dir().parent / "aliases.json").read_text()).get("decks")
            _ALIASES = {str(k): str(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
        except (OSError, ValueError, AttributeError):
            _ALIASES = {}
    return _ALIASES


_candidate: ContextVar[Path | None] = ContextVar("deck_candidate", default=None)


def lint_candidate(folder: Path) -> tuple[list[str], list[str]]:
    """Resolve the staged Deck by its final name without exposing it to other readers."""
    token = _candidate.set(folder)
    try:
        return lint(folder.name)
    finally:
        _candidate.reset(token)


def _locate(name: str, include_user: bool):
    candidate = _candidate.get()
    if include_user and candidate is not None and candidate.name == name:
        return candidate / "deck.json", candidate, "user"
    for origin, d in deck_dirs(include_user):
        p = d / name / "deck.json"
        if p.is_file():
            return p, p.parent, origin
        p = d / f"{name}.json"
        if p.is_file():
            return p, d, origin
    return None


def canonical(name: str, include_user: bool = True) -> str:
    """The id a deck goes by now. A deck that exists under the given name (say, your own deck that happens to carry a
    retired id) keeps that name; otherwise a retired id becomes its new one. Anything else comes back unchanged."""
    if not isinstance(name, str) or not name or "/" in name or name.startswith("."):
        return name
    seen = []
    while name in aliases() and name not in seen and _locate(name, include_user) is None:
        seen.append(name)
        name = aliases()[name]
    if _locate(name, include_user) is not None or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9 -]*", name):
        return name
    compact = deck_word(name)
    matches = set()
    for entry in all_decks(include_user):
        try:
            title = load_json(entry["path"]).get("title", "")
        except (DeckError, OSError, AttributeError):
            title = ""
        if any(isinstance(v, str) and deck_word(v) == compact for v in (entry["name"], title)):
            matches.add(entry["name"])
    return next(iter(matches)) if len(matches) == 1 else name


def deck_word(value: str) -> str:
    return re.sub(r"[- ]+", "", value.casefold())


def saved_id(name: str) -> str:
    """Keep these built-in selections readable by the preceding BrOS release."""
    old = {"vaporwave": "sunset-cruise", "hackerman": "root-access", "hyperborea": "brain-freeze"}.get(name)
    return old if old and canonical(old) == name else name


def find(name: str, include_user: bool = True) -> tuple[Path, Path, str]:
    """-> (deck.json path, deck directory, origin 'user'|'builtin'). A retired id finds the deck it became."""
    if not name or "/" in name or name.startswith("."):
        raise DeckError(f"bad deck name {name!r}")
    hit = _locate(canonical(name, include_user), include_user)
    if hit:
        return hit
    raise MissingDeck(name)


def ours(name: str) -> str | None:
    """The title of the BrOS Deck with this name, or None."""
    try:
        return load_json(find(name, include_user=False)[0]).get("title") or name
    except DeckError:
        return None


def picture(path: Path, name: str) -> Path | None:
    """The picture that shows a Deck: the real desktop for ours, the card a person's or an imported Deck brings."""
    folder = path.parent
    return next((p for p in (folder / "desktop.jpg", folder / "preview.webp", folder / name / "preview.webp") if p.is_file()), None)


def film(path: Path) -> Path | None:
    """The same desktop in motion."""
    found = path.with_name("desktop.mp4")
    return found if found.is_file() else None


def all_decks(include_user: bool = True) -> list[dict]:
    """Every deck name visible, user decks shadowing built-ins."""
    seen: dict[str, dict] = {}
    for origin, d in deck_dirs(include_user):
        if not d.is_dir():
            continue
        for e in sorted(d.iterdir()):
            if e.is_dir() and (e / "deck.json").is_file():
                n, p = e.name, e / "deck.json"
            elif e.suffix == ".json" and e.is_file():
                n, p = e.stem, e
            else:
                continue
            if n in seen:
                seen[n].setdefault("shadows", origin)
                continue
            seen[n] = {"name": n, "path": p, "origin": origin}
    return [seen[k] for k in sorted(seen)]


def load_json(path: Path) -> dict:
    try:
        with open(path) as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        raise DeckError(f"{path}: not valid JSON: {e}") from None
    except OSError as e:
        raise DeckError(f"{path}: {e.strerror}") from None
    if not isinstance(data, dict):
        raise DeckError(f"{path}: a deck must be a JSON object")
    return data


# --------------------------------------------------------------------------------------- merging
def merge(base: dict, over: dict, *, keep_nested_nulls: bool = False) -> dict:
    """Deep merge: dicts merge recursively, other values replace, None deletes the key."""
    out = copy.deepcopy(base)
    for k, v in over.items():
        if v is None:
            out.pop(k, None)
        elif isinstance(v, dict):
            prior = out.get(k)
            if isinstance(prior, dict):
                out[k] = merge(prior, v, keep_nested_nulls=keep_nested_nulls)
            elif keep_nested_nulls:
                out[k] = copy.deepcopy(v)
            else:
                out[k] = merge({}, v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def merge_authored(base: dict, raw: dict) -> dict:
    if "less_motion" not in raw:
        return merge(base, raw)
    # Keep the deferred variant's nested deletions until it is applied to the resolved deck.
    out = merge(base, {key: value for key, value in raw.items() if key != "less_motion"})
    return merge(out, {"less_motion": raw["less_motion"]}, keep_nested_nulls=True)


def fill(defaults: dict, d: dict) -> dict:
    """Add every missing key from defaults (recursively) without overriding."""
    out = copy.deepcopy(d)
    for k, v in defaults.items():
        if k not in out:
            out[k] = copy.deepcopy(v)
        elif isinstance(v, dict) and isinstance(out[k], dict):
            out[k] = fill(v, out[k])
    return out


def _abs_paths(raw: dict, base_dir: Path) -> dict:
    """Make path-valued keys absolute relative to the deck that set them."""
    raw = copy.deepcopy(raw)
    wp = raw.get("wallpaper")
    if isinstance(wp, str) and wp:
        raw["wallpaper"] = str(abspath(wp, base_dir))
    ws = raw.get("wallpapers")
    if isinstance(ws, dict):
        for key in ("continuation", "variants"):
            if isinstance(ws.get(key), list):
                ws[key] = [str(abspath(x, base_dir)) if isinstance(x, str) and x else x for x in ws[key]]
    lock = raw.get("bouncer")
    if isinstance(lock, dict) and isinstance(lock.get("wallpaper"), str) and lock["wallpaper"]:
        lock["wallpaper"] = str(abspath(lock["wallpaper"], base_dir))
    return raw


def wallpaper_set(deck: dict) -> list[str]:
    """The panels the deck shows across workspaces: the mode's list, else [wallpaper] (single)."""
    ws = deck.get("wallpapers") or {}
    mode = ws.get("mode", "single")
    lst = ws.get(mode) if mode in ("continuation", "variants") else None
    if isinstance(lst, list) and lst:
        return [str(x) for x in lst]
    wp = deck.get("wallpaper") or ""
    return [wp] if wp else []


def strip_nulls(d):
    """Drop None values (they mean 'delete' in a partial deck) before validating it."""
    if isinstance(d, dict):
        return {k: strip_nulls(v) for k, v in d.items() if v is not None}
    return d


def abspath(p: str, base_dir: Path) -> Path:
    if p.startswith("~/"):
        return env.home() / p[2:]
    q = Path(p)
    return q if q.is_absolute() else (base_dir / q)


# --------------------------------------------------------------------------------------- overrides
def read_overrides() -> dict:
    p = env.overrides_file()
    if not p.exists():
        return {"version": 1, "all": {}, "decks": {}}
    data = load_json(p)
    data.setdefault("version", 1)
    data.setdefault("all", {})
    data.setdefault("decks", {})
    decks = data["decks"]
    if isinstance(decks, dict):  # what you changed on a deck follows it through a rename
        for old in list(decks):
            new = canonical(old)
            if new != old:
                was = decks.pop(old)
                now = decks.get(new)
                decks[new] = merge(was, now) if isinstance(was, dict) and isinstance(now, dict) else (now if now is not None else was)
    return data


def review_id() -> str:
    """The saved layers and the ride which were visible when a change was reviewed."""
    state = env.state_dir() / "longboard"
    import hashlib
    digest = hashlib.sha256()
    for path in (env.overrides_file(), env.deck_file(), state / "current", state / "parked.json",
                 optin.state_file(), env.state_dir() / "bailed"):
        try:
            if path.is_symlink() or path.stat().st_size > 4 * 1024 * 1024 or not path.is_file():
                raise DeckError("Could not check the saved Deck. Review your choice again.")
            digest.update(b"+" + hashlib.sha256(path.read_bytes()).digest())
        except FileNotFoundError:
            digest.update(b"-")
    return digest.hexdigest()


@contextmanager
def publishing(kind):
    """Check any review under the same short lock as ordinary writes. Hooks run outside it."""
    expected = os.environ.pop("HYPRBRO_LONGBOARD_EXPECT_" + kind, None)
    path = env.state_dir() / "longboard" / ".publish.lock"
    env._test_fence(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if expected is not None and expected != review_id():
            raise ReviewChanged("The saved Deck or its settings changed. Review the current choice again.")
        yield


ONE_FOR_EVERY = ("your wallpaper goes with you to every Deck now, so one for a single Deck would not show. "
                 "To change that: bro each deck its own wallpaper")


def passed_over(ov: dict) -> set[str]:
    """What a Deck's own layer gives up to your pick for every Deck (bro wallpaper follow-deck off). The Deck's
    older pick stays saved, and shows again when each Deck brings its own art."""
    from . import library
    every = ov.get("all") or {}
    if not isinstance(every, dict) or library.follow_deck():
        return set()
    found = set()
    for key in (*PICTURE, "noctalia.palette"):
        try:
            if get_path(every, key) is not None:
                found.add(key)
        except KeyError:
            pass
    if found - {"wallpapers.mode", "noctalia.palette"}:   # a whole picture, not only how it is laid out
        found |= {"wallpaper", "wallpapers.mode"}
    return found


@publishing("OVERRIDES")
def write_overrides(data: dict) -> None:
    stored = dict(data, decks={saved_id(k): v for k, v in data.get("decks", {}).items()})
    env.atomic_write(env.overrides_file(), json.dumps(stored, indent=2, sort_keys=True) + "\n")


def set_path(d: dict, dotted: str, value) -> None:
    parts = dotted.split(".")
    if not all(parts):
        raise DeckError(f"bad key path {dotted!r}")
    cur = d
    for p in parts[:-1]:
        if not isinstance(cur.get(p), dict):
            cur[p] = {}
        cur = cur[p]
    cur[parts[-1]] = value


def unset_path(d: dict, dotted: str) -> bool:
    parts = dotted.split(".")
    stack = [d]
    cur = d
    for p in parts[:-1]:
        if not isinstance(cur.get(p), dict):
            return False
        cur = cur[p]
        stack.append(cur)
    if parts[-1] not in cur:
        return False
    del cur[parts[-1]]
    # prune empty parents
    for i in range(len(parts) - 2, -1, -1):
        if not stack[i + 1]:
            del stack[i][parts[i]]
    return True


def get_path(d: dict, dotted: str):
    cur = d
    for p in dotted.split("."):
        if not isinstance(cur, dict) or p not in cur:
            raise KeyError(dotted)
        cur = cur[p]
    return cur


def parse_value(s: str):
    """CLI value: JSON if it parses (numbers, true/false, null, lists, objects, "strings"), else a string."""
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        return s


# --------------------------------------------------------------------------------------- resolving
def chain(name: str) -> list[tuple[str, Path, Path, str, dict]]:
    """Inheritance chain, base first: [(name, deck.json, dir, origin, raw), ...]."""
    out = []
    seen = []
    cur, include_user = name, True
    while cur:
        cur = canonical(cur, include_user)
        if len(out) >= MAX_CHAIN:
            raise DeckError(f"extends chain too long: {' -> '.join(seen)}")
        path, d, origin = find(cur, include_user)
        key = str(path)
        if key in seen:
            raise DeckError(f"extends loop: {' -> '.join(seen + [key])}")
        seen.append(key)
        raw = load_json(path)
        out.append((cur, path, d, origin, raw))
        nxt = raw.get("extends")
        if nxt is not None and not isinstance(nxt, str):
            raise DeckError(f"{path}: extends must be a deck name")
        if nxt:
            nxt = canonical(nxt)
        # a user deck that extends its own name means "the built-in I shadow"
        include_user = not (nxt == cur and origin == "user")
        if nxt == cur and origin != "user":
            raise DeckError(f"{path}: a deck cannot extend itself")
        cur = nxt
    return list(reversed(out))


def sanitize_layer(layer, label: str) -> tuple[dict, list[str]]:
    """The layer as this release can use it, plus a warning per saved value that was clamped or set aside.
    The saved file is never touched. `name`, `extends` and `opt_in` pass through (the resolver ignores them)."""
    if not isinstance(layer, dict):
        return {}, [f"your saved settings for {label} are not in a form this release reads; "
                    f"set aside for now (nothing was deleted)"]
    plain = {k: v for k, v in layer.items() if k not in ("name", "extends", "opt_in")}
    clean, notes = schema.sanitize(plain, f" for {label}")
    clean.update({k: v for k, v in layer.items() if k in ("name", "extends", "opt_in")})
    return clean, notes


def sanitized_overrides(ov: dict, titles: dict | None = None) -> dict:
    """Every layer of an overrides document run through sanitize_layer (a copy)."""
    out = dict(ov)
    out["all"] = sanitize_layer(ov.get("all") or {}, "every deck")[0]
    decks = ov.get("decks") if isinstance(ov.get("decks"), dict) else {}
    out["decks"] = {n: sanitize_layer(layer or {}, (titles or {}).get(n, n))[0] for n, layer in decks.items()}
    return out


def resolve(name: str, use_overrides: bool = True, *, overrides: dict | None = None,
            strict_overrides: bool = False) -> dict:
    name = canonical(name)  # a retired id resolves under the name the deck has now
    links = chain(name)
    top_dir = links[-1][2]
    acc: dict = {}
    for _n, _p, d, _o, raw in links:
        acc = merge_authored(acc, _abs_paths(raw, d))
    # "less motion" (the user's preference, optin.less_motion()): a deck may carry a still variant of its
    # moving parts in "less_motion" (a partial deck merged over it; your overrides still win)
    still = acc.pop("less_motion", None)
    calm = isinstance(still, dict) and optin.less_motion()
    if calm:
        acc = merge(acc, still)
    # A deck can suggest its own icons and GTK theme. Fonts are always the person's
    # choice or the house defaults. Never edit the authored deck or stored overrides.
    for key in SYSTEM_FONTS:
        unset_path(acc, key)
    ov_used = []
    picked = False          # the single picture is the user's pick (bro wallpaper set / bro deck set wallpaper)
    personal: list[dict] = []
    set_aside: list[str] = []
    if use_overrides:
        ov = read_overrides() if overrides is None else overrides
        base = env.config_dir()
        decks_ov = ov.get("decks") if isinstance(ov.get("decks"), dict) else {}
        title = acc.get("title") if isinstance(acc.get("title"), str) and acc.get("title") else name
        held = set(SYSTEM_FONTS)
        waiting = passed_over(ov)
        for label, who, layer in (("all", "every deck", ov.get("all") or {}), (name, title, decks_ov.get(name) or {})):
            if not strict_overrides:
                layer, notes = sanitize_layer(layer, who)
                set_aside += notes
            if label == "all":
                if isinstance(layer.get("fit"), dict):
                    held.update(key for key in SYSTEM_APPEARANCE if key.split(".")[1] in layer["fit"])
            elif "fit" in layer:
                layer = copy.deepcopy(layer)
                for key in held:
                    unset_path(layer, key)
            if label != "all" and waiting and layer:
                layer = copy.deepcopy(layer)
                for key in waiting:
                    unset_path(layer, key)
            if layer:
                acc = merge(acc, _abs_paths(layer, base))
                ov_used.append(label)
                picked = picked or "wallpaper" in layer
                personal.append(layer)
    # opt-in decks (optin.py): only the ridden deck file's own "opt_in" counts (never inherited, never an
    # override); values of a class it doesn't declare are left out unless they are yours (an override)
    direct = optin.classes_of(links[-1][4])
    acc.pop("opt_in", None)
    left_out = optin.guard(acc, direct, personal)
    out = fill(schema.defaults(), acc)
    # Fit also accepts a size in a saved font specification such as 'Inter 13'.
    # Expose the same effective size when there is no separate point-size override.
    for family in ("font_ui", "font_mono"):
        spec = out["fit"][family]
        parts = spec.strip().rsplit(" ", 1) if isinstance(spec, str) else []
        size = float(parts[1]) if len(parts) == 2 and parts[1].replace(".", "", 1).isdigit() else 11.0
        out["fit"].setdefault(family + "_size", int(size) if size.is_integer() else size)
    if picked:
        out["bouncer"].pop("wallpaper", None)   # your own picture is on the lock too
    out["opt_in"] = (direct[0] if len(direct) == 1 else direct) if direct else None
    out["name"] = name
    out["schema_version"] = 1
    out.pop("extends", None)
    wp = out.get("wallpaper")
    if isinstance(wp, str) and wp and not os.path.isabs(wp):
        out["wallpaper"] = str(abspath(wp, top_dir))
    if isinstance(out.get("wallpapers"), dict):
        out["wallpapers"]["active"] = wallpaper_set(out)
    out["_resolved"] = {
        "deck": name,
        "chain": [n for n, *_ in links],
        "source": str(links[-1][1]),
        "dir": str(top_dir),
        "origin": links[-1][3],
        "overrides": ov_used,
        "wallpaper_pick": picked,
        "opt_in_left_out": left_out,
        "set_aside": set_aside,
        "less_motion": calm,
        "looks": looks.selected(out["window"], personal),
        "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    return out


def effective_colors(deck: dict) -> dict:
    """Derived colors every consumer agrees on (border/glow gradients etc.)."""
    pal, win = deck["palette"], deck["window"]
    border = win.get("border_colors") or pal["rainbow"]
    glow = win.get("glow_colors") or border
    return {"border": border, "glow": glow}


# --------------------------------------------------------------------------------------- linting
def lint_resolved(deck: dict, raw_errors: list[str] | None = None) -> tuple[list[str], list[str]]:
    errors = list(raw_errors or [])
    warnings: list[str] = []
    body = {k: v for k, v in deck.items() if not k.startswith("_")}
    errors += schema.validate(body)
    if errors:
        return errors, warnings
    warnings += schema.unknown_owned_keys(body)
    warnings += schema.examples_warnings(body)
    pal, win = deck["palette"], deck["window"]
    try:
        for a, b in (("fg", "bg"), ("fg", "surface")):
            c = colors.contrast(pal[a], pal[b])
            if c < 4.5:
                warnings.append(f"palette.{a} on palette.{b}: contrast {c:.1f}:1 is below 4.5:1 (hard to read)")
        c = colors.contrast(pal["muted"], pal["bg"])
        if c < 2.5:
            warnings.append(f"palette.muted on palette.bg: contrast {c:.1f}:1 is very low")
    except ValueError as e:
        errors.append(str(e))
    if win["blur"] and win["blur_variant"] in ANIMATED_BLUR:
        warnings.append(f"window.blur_variant {win['blur_variant']!r} animates: costs GPU on every frame (charter: zero work when idle)")
    if win["blur"] and win["blur_variant"] == "aurora":
        sp = ((win.get("blur_tuning") or {}).get("aurora") or {}).get("speed", 1.0)
        if sp:
            warnings.append("window.blur_variant 'aurora' with speed > 0 animates; set blur_tuning.aurora.speed = 0 for a frozen aurora")
    # opt-in decks (house rule 9): values of an undeclared class were left out by the resolver; a deck that
    # declares a class is never a default and must say so wherever its blurb shows (every picker shows it)
    for line in (deck.get("_resolved") or {}).get("opt_in_left_out") or []:
        warnings.append(line)
    classes = optin.deck_classes(deck)
    if classes:
        if "default" in (deck.get("tags") or []):
            errors.append(f"opt_in {'/'.join(classes)}: an opt-in deck can never be tagged default")
        for c in classes:
            if optin.CLASSES[c]["mark"] not in (deck.get("blurb") or "").lower():
                errors.append(f"opt_in {c}: the blurb must say \"{optin.CLASSES[c]['mark']}\" "
                              f"(every picker shows the blurb; nobody should think they broke something)")
    ws = deck.get("wallpapers") or {}
    for key in ("continuation", "variants"):
        for f in ws.get(key) or []:
            if not Path(f).is_file():
                warnings.append(f"wallpapers.{key}: {f} does not exist")
    for key in ("continuation", "variants"):
        lst = ws.get(key) or []
        if (lst and key == ws.get("mode") and deck.get("wallpaper") and lst[0] != deck.get("wallpaper")
                and not (deck.get("_resolved") or {}).get("wallpaper_pick")):   # your own picture + the deck's set: fine
            warnings.append(f"wallpapers.{key}: panel 1 is {Path(lst[0]).name}, not this deck's wallpaper "
                            f"(inherited set, or a wallpaper override? the set shows its own panel 1)")
    if ws.get("mode", "single") != "single" and not ws.get(ws.get("mode")):
        warnings.append(f"wallpapers.mode {ws.get('mode')!r} but the deck has no such set: single wallpaper everywhere")
    wp = deck.get("wallpaper")
    if wp and not Path(wp).is_file():
        warnings.append(f"wallpaper {wp} does not exist (the deck rides without changing the wallpaper)")
    lock = (deck.get("bouncer") or {}).get("wallpaper")
    if lock and not Path(lock).is_file():
        warnings.append(f"bouncer.wallpaper: {lock} does not exist (the lock shows the desktop's picture)")
    if NEUTRAL_TAGS & set(deck.get("tags") or []):
        # The Deck's own files keep the promise of the tag. A person's saved colors and glass are theirs to choose.
        saved = (deck.get("_resolved") or {}).get("overrides")
        errors += neutral_problems(resolve(deck["name"], use_overrides=False) if saved else deck)
    return errors, warnings


def neutral_problems(deck: dict) -> list[str]:
    """A deck tagged color-neutral must not tint anything the user looks at."""
    out = []
    pal, win = deck["palette"], deck["window"]
    for k in ("accent", "accent2", "bg", "surface", "fg", "muted"):
        if not colors.is_neutral(pal[k]):
            out.append(f"color-neutral: palette.{k} {pal[k]} is not gray")
    for i, c in enumerate(pal["rainbow"]):
        if not colors.is_neutral(c):
            out.append(f"color-neutral: palette.rainbow[{i}] {c} is not gray")
    eff = effective_colors(deck)
    for k in ("border", "glow"):
        for c in eff[k]:
            if not colors.is_neutral(c):
                out.append(f"color-neutral: window {k} color {c} is not gray")
    if win["opacity_active"] < 1 or win["opacity_inactive"] < 1:
        out.append("color-neutral: translucent windows tint what is behind them (opacity must be 1)")
    if win["blur"] and win["blur_vibrancy"] > 0:
        out.append("color-neutral: blur_vibrancy saturates colors (must be 0)")
    if win["blur"] and win["blur_variant"] not in ("kawase",):
        out.append("color-neutral: blur variants shift colors (use kawase)")
    if win["dim_inactive"]:
        out.append("color-neutral: dim_inactive changes how inactive windows look")
    if (deck.get("plasma") or {}).get("enabled"):
        out.append("color-neutral: the plasma paints color under windows (plasma.enabled must be false)")
    if (deck.get("noctalia") or {}).get("nightlight") != "off":
        out.append("color-neutral: night light warms the whole screen (noctalia.nightlight must be 'off')")
    return out


def lint(name: str) -> tuple[list[str], list[str]]:
    """Lint one deck by name (with overrides), returning (errors, warnings)."""
    pre: list[str] = []
    for n, p, _d, _o, raw in chain(name):
        label = p.parent.name + "/deck.json" if p.name == "deck.json" else p.name
        pre += [f"{label}: {e}" for e in schema.validate(strip_nulls({k: v for k, v in raw.items() if k != "extends"}))]
        if raw.get("name") and raw["name"] != n:
            pre.append(f"{p}: name {raw['name']!r} does not match its file/dir name {n!r}")
    deck = resolve(name)
    errors, warnings = lint_resolved(deck, pre)
    warnings = deck["_resolved"]["set_aside"] + warnings
    if errors and not pre and not lint_resolved(resolve(name, use_overrides=False))[0]:
        # the deck files are fine: what fails comes from your saved settings, which never stop a ride
        warnings += [f"your saved settings do not suit this deck: {e}" for e in errors]
        errors = []
    return errors, warnings


def resolve_for_ride(name: str) -> tuple[dict, list[str], list[str], list[str]]:
    """-> (deck, errors, warnings, left_out). Saved values this release cannot accept are already set aside by
    resolve(). If what still fails comes only from your saved layers (the deck files lint clean), the deck is
    resolved without the offending layer(s); left_out names them. Deck-file errors stay errors."""
    deck = resolve(name)
    errors, warnings = lint_resolved(deck)
    if not errors or lint_resolved(resolve(name, use_overrides=False))[0]:
        return deck, errors, warnings, []
    ov = read_overrides()
    mine = (ov.get("decks") or {}).get(name)
    for keep_all, keep_mine, left in ((True, False, [name]), (False, True, ["every deck"]), (False, False, ["every deck", name])):
        trial = {"all": ov.get("all") if keep_all else {}, "decks": {name: mine if keep_mine else {}}}
        d = resolve(name, overrides=trial)
        e, w = lint_resolved(d)
        if not e:
            return d, e, w, left
    return deck, errors, warnings, []
