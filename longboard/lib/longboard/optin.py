"""Opt-in decks: the only way a deck may switch on effects that look like breakage.

Glitch effects require a deliberate opt-in. A deck declares the effect class at its top level:

    "opt_in": "glitch"

and riding that deck IS the opt-in. The guarantees (each one tested in longboard/test/test_optin.py):

1. **Declared, never inherited.** Only the deck file being ridden counts. A deck that `extends` an opt-in deck
   does not inherit the flag; an override cannot add it (`bro deck set opt_in` is refused).
2. **Guarded keys.** The deck schema marks the values that belong to a class (`"x-opt-in"` on a key, e.g.
   `drip.open` member `glitch`). When a deck without the flag carries one of them, the resolver takes it out
   (lint says so), unless it came from YOUR overrides (`bro deck set`, `bro drip add open glitch`, Customize):
   a personal choice is its own opt-in.
3. **Never automatic.** Opt-in decks are never the default deck, never a BrOS pick, never in any rotation
   (`rotation()` is the one list for "surprise me", shuffles and daily picks), and every picker labels them
   with the class's mark ("glitches on purpose"): `bro deck list`, its JSON, the GTK picker, Customize, the
   preview card and the deck's own blurb (lint enforces the blurb).
4. **One heads-up.** The first ride of an opt-in deck shows one friendly heads-up and asks (terminal: y/N;
   no terminal: a small window; neither: refused until `--yes`). The yes is remembered per deck.
5. **Leaving puts it back.** Riding a deck without the class ends the session: every component re-applies
   from a resolved deck that cannot contain the class (2.), and any value of the class that appeared in your
   overrides for OTHER decks while the opt-in deck rode (e.g. a `--all` set made during the session) is taken
   out again. What you had opted into on your own before the ride is kept exactly.

State: `$HYPRBRO_STATE/longboard/opt-in.json` = {"version": 2, "acknowledged": {deck: {classes, at, via}},
"session": {deck, classes, came_from, since, before, components}}.
"""
from __future__ import annotations

import copy
import json
import os
import sys
import time
from pathlib import Path

from . import env, schema

STATE_VERSION = 2

# One entry per class. `mark` is the visible label every picker shows next to such a deck.
CLASSES: dict[str, dict] = {
    "glitch": {
        "mark": "glitches on purpose",
        "badge": "GLITCHES ON PURPOSE",
        "what": "windows tear in and out, the lock clock flickers, some text grows marks",
    },
}


class NeedsConsent(Exception):
    """The ride needs a yes and there was no way to ask (no terminal, no display, no --yes)."""


# ------------------------------------------------------------------------------------------ the flag
def classes_of(raw: dict | None) -> list[str]:
    """The opt-in classes a deck file declares itself (`"opt_in": "glitch"` or a list), known classes only."""
    v = (raw or {}).get("opt_in")
    vals = [v] if isinstance(v, str) else v if isinstance(v, list) else []
    return [c for c in dict.fromkeys(vals) if isinstance(c, str) and c in CLASSES]


def deck_classes(deck: dict | None) -> list[str]:
    """Classes of a RESOLVED deck (the resolver already reduced `opt_in` to what the ridden file declares)."""
    return classes_of(deck)


def mark(classes: list[str]) -> str:
    return " · ".join(CLASSES[c]["mark"] for c in classes if c in CLASSES)


# ------------------------------------------------------------------------------------------ guarded keys
def guarded() -> list[dict]:
    """Every key the schema marks with "x-opt-in": [{path, class, values, deep}]."""
    out: list[dict] = []

    def walk(node: dict, path: list[str]) -> None:
        node = schema._resolve(node)
        x = node.get("x-opt-in")
        if isinstance(x, dict) and x.get("class") in CLASSES:
            out.append({"path": ".".join(path), "class": x["class"], "values": list(x.get("values") or []),
                        "deep": bool(x.get("deep"))})
        for k, sub in (node.get("properties") or {}).items():
            if isinstance(sub, dict):
                walk(sub, path + [k])

    walk(schema.schema(), [])
    return out


def members(value) -> list:
    """A selection's members: "a|b" -> [a, b]; a list -> its items; anything else -> [value]."""
    if isinstance(value, str):
        return value.split("|")
    if isinstance(value, list):
        return list(value)
    return [value]


def _get(d, parts):
    cur = d
    for p in parts:
        if not isinstance(cur, dict) or p not in cur:
            raise KeyError
        cur = cur[p]
    return cur


def _leaves(value, prefix: tuple[str, ...]):
    """(path, value) for every non-dict value under `value` (for "deep" keys like drip.per_app)."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _leaves(v, prefix + (k,))
    else:
        yield prefix, value


def _guarded_hits(d: dict, only: list[str] | None = None):
    for g in guarded():
        if only is not None and g["class"] not in only:
            continue
        prefix = tuple(g["path"].split("."))
        try:
            v = _get(d, prefix)
        except KeyError:
            continue
        pairs = _leaves(v, prefix) if g["deep"] else [(prefix, v)]
        for parts, leaf in pairs:
            if any(_is(m, g["values"]) for m in members(leaf)):
                yield parts, leaf, g


def hits(d: dict, only: list[str] | None = None) -> dict[tuple[str, ...], object]:
    """Guarded values in a deck or override, keyed by their literal path components."""
    return {parts: leaf for parts, leaf, _ in _guarded_hits(d, only)}


def _is(member, values: list) -> bool:
    # True must not match 1 (bool is an int in python)
    return any(member == v and type(member) is type(v) for v in values)


def _set(d: dict, parts: tuple[str, ...], value) -> None:
    cur = d
    for p in parts[:-1]:
        cur = cur[p]
    cur[parts[-1]] = value


def _delete(d: dict, parts: tuple[str, ...]) -> None:
    cur = d
    stack = [d]
    for p in parts[:-1]:
        cur = cur[p]
        stack.append(cur)
    cur.pop(parts[-1], None)
    for i in range(len(parts) - 2, -1, -1):          # drop parents we emptied (never the top level)
        if not stack[i + 1] and isinstance(stack[i], dict):
            stack[i].pop(parts[i], None)


def without(value, bad: list):
    """`value` minus the guarded members; None when nothing safe is left (= back to the default)."""
    if isinstance(value, str):
        rest = [m for m in value.split("|") if not _is(m, bad)]
        return "|".join(rest) if rest else None
    if isinstance(value, list):
        rest = [m for m in value if not _is(m, bad)]
        return rest if rest else None
    return None if _is(value, bad) else value


def guard(deck: dict, allowed: list[str], personal: list[dict]) -> list[str]:
    """Take guarded values of classes NOT in `allowed` out of `deck` (in place), unless one of the `personal`
    override layers sets that exact key. Returns one line per value taken out (lint shows them)."""
    out = []
    for parts, value, rule in list(_guarded_hits(deck)):
        cls = rule["class"]
        if cls in allowed:
            continue
        mine = False
        for layer in personal:
            try:
                _get(layer, parts)
                mine = True
                break
            except KeyError:
                pass
        if mine:
            continue
        safe = without(value, rule["values"])
        if safe is None:
            _delete(deck, parts)
        else:
            _set(deck, parts, safe)
        path = ".".join(parts)
        setting = rule["path"] if any("." in part for part in parts) else path
        out.append(f"{path} {json.dumps(value)} is {cls}: a deck needs \"opt_in\": \"{cls}\" for it (left out; "
                   f"yours to switch on: bro deck set {setting} …)")
    return out


# ------------------------------------------------------------------------------------------ state
def state_file() -> Path:
    return env.state_dir() / "longboard" / "opt-in.json"


def load() -> dict:
    try:
        data = json.loads(state_file().read_text())
        if isinstance(data, dict):
            data.setdefault("version", STATE_VERSION)
            data.setdefault("acknowledged", {})
            return data
    except (OSError, ValueError):
        pass
    return {"version": STATE_VERSION, "acknowledged": {}}


def save(data: dict) -> None:
    env.atomic_write(state_file(), json.dumps(data, indent=2, sort_keys=True) + "\n")


def acknowledged(name: str, classes: list[str], data: dict | None = None) -> bool:
    a = (data or load()).get("acknowledged", {}).get(name) or {}
    return set(classes) <= set(a.get("classes") or [])


def acknowledge(name: str, classes: list[str], via: str) -> None:
    data = load()
    data["acknowledged"][name] = {"classes": sorted(set(classes)), "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "via": via}
    save(data)


def session() -> dict | None:
    s = load().get("session")
    return s if isinstance(s, dict) and s.get("deck") else None


def _layer_hits(ov: dict, classes: list[str]) -> dict:
    return {"all": sorted(hits(ov.get("all") or {}, classes)),
            "decks": {n: paths for n, layer in (ov.get("decks") or {}).items()
                      if (paths := sorted(hits(layer or {}, classes)))}}


def begin(name: str, classes: list[str], came_from: str | None, overrides: dict, components: list[str]) -> None:
    """Start (or continue) an opt-in session: remember what was yours before."""
    data = load()
    s = data.get("session") if isinstance(data.get("session"), dict) else None
    if s and s.get("deck"):
        # opt-in deck -> another opt-in deck: keep the first snapshot and where we came from
        s["deck"] = name
        s["classes"] = sorted(set(s.get("classes") or []) | set(classes))
        s["components"] = sorted(set(s.get("components") or []) | set(components))
    else:
        s = {"deck": name, "classes": sorted(set(classes)), "came_from": came_from,
             "since": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "before": _layer_hits(overrides, classes),
             "components": sorted(components)}
        data["version"] = STATE_VERSION
    data["session"] = s
    save(data)


def leaving(target_classes: list[str]) -> dict | None:
    """The session that riding a deck with `target_classes` ends (None: nothing ends)."""
    s = session()
    if not s:
        return None
    ending = [c for c in s.get("classes") or [] if c not in target_classes]
    return s if ending else None


def restore(s: dict, overrides: dict, target_classes: list[str]) -> tuple[dict, list[str]]:
    """Take out of `overrides` every value of an ending class that appeared during the session `s` in a layer
    that applies outside the opt-in deck ("all", other decks). Returns (new overrides, what was taken out)."""
    ending = [c for c in s.get("classes") or [] if c not in target_classes]
    before = s.get("before") or {}
    ov = copy.deepcopy(overrides)
    removed = []
    layers = [("all", ov.get("all") or {}, before.get("all") or {})]
    for n, layer in (ov.get("decks") or {}).items():
        if n == s.get("deck"):
            continue                       # tweaks to the opt-in deck itself only ever apply on it
        layers.append((n, layer or {}, (before.get("decks") or {}).get(n) or {}))
    for label, layer, had in layers:
        # Version 1 recorded dotted keys. Keep their old matching semantics for sessions
        # that are already in progress. New snapshots store each path as a JSON array.
        legacy = had if isinstance(had, dict) else {}
        prior = {tuple(path) for path in had} if isinstance(had, list) else set()
        for parts, value, rule in list(_guarded_hits(layer, ending)):
            path = ".".join(parts)
            if parts in prior or path in legacy:
                continue                   # you had opted in there yourself before the ride: yours, kept
            safe = without(value, rule["values"])
            if safe is None:
                _delete(layer, parts)
            else:
                _set(layer, parts, safe)
            removed.append(f"{path} ({'every deck' if label == 'all' else label})")
    if not ov.get("decks"):
        ov["decks"] = {}
    ov["decks"] = {n: l for n, l in ov["decks"].items() if l}
    return ov, removed


def end() -> None:
    data = load()
    data.pop("session", None)
    save(data)


# ------------------------------------------------------------------------------------------ asking
def headsup_lines(deck: dict, came_from: str | None) -> list[str]:
    classes = deck_classes(deck)
    title = deck.get("title") or deck.get("name")
    back = came_from or "golden-era"
    what = "; ".join(CLASSES[c]["what"] for c in classes)
    return [
        f"Heads-up: {title} {mark(classes)}.",
        f"{what[0].upper()}{what[1:]}. That's the look. Nothing is broken.",
        "Panic key: SUPER+CTRL+ALT+B turns every effect off at once.",
        f"Back to normal anytime: bro deck ride {back}",
    ]


def ask(deck: dict, came_from: str | None, yes: bool = False) -> tuple[bool, str]:
    """-> (ok, via). Terminal: y/N. No terminal: a small window when a display is ours. Else NeedsConsent."""
    if yes:
        return True, "--yes"
    lines = headsup_lines(deck, came_from)
    if sys.stdin.isatty() and sys.stdout.isatty():
        warn = "\x1b[1;38;2;255;214;64m" if os.environ.get("NO_COLOR") is None else ""
        reset = "\x1b[0m" if warn else ""
        print()
        print(f"  {warn}⚠  {lines[0]}{reset}")
        for ln in lines[1:]:
            print(f"     {ln}")
        try:
            ans = input(f"  Ride {deck.get('title') or deck.get('name')}? [y/N] ").strip().lower()
        except EOFError:
            ans = ""
        return ans in ("y", "yes", "yeah", "yep", "send it"), "terminal"
    if gui_possible():
        from . import optin_gui
        return optin_gui.ask(deck, lines), "window"
    raise NeedsConsent("\n".join(lines))


def gui_possible() -> bool:
    if not env.live_allowed() or os.environ.get("HYPRBRO_TEST") or os.environ.get("HYPRBRO_IN_JAIL"):
        return False
    if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        return False
    try:
        import gi
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gtk  # noqa: F401
        return True
    except (ImportError, ValueError):
        return False


# ------------------------------------------------------------------------------------------ less motion
INSTALLER_PREFS = Path("/var/lib/bros-install/welcome-preferences.json")


def less_motion() -> bool:
    """Read Motion from the environment, saved Welcome preferences, tour state, or installer defaults."""
    v = os.environ.get("HYPRBRO_MOTION")
    if v in ("less", "full"):
        return v == "less"
    welcome = env.state_dir() / "welcome"
    for f in (welcome / "preferences.json", welcome / "state.json", INSTALLER_PREFS):
        try:
            m = json.loads(f.read_text()).get("motion")
        except (OSError, ValueError, AttributeError):
            continue
        if m in ("less", "full"):
            return m == "less"
    return False


# ------------------------------------------------------------------------------------------ rotations
def rotation(entries: list[dict], resolve) -> list[str]:
    """The decks any automatic pick may choose from (surprise me, shuffles, daily): never an opt-in deck."""
    out = []
    for e in entries:
        try:
            if not deck_classes(resolve(e["name"])):
                out.append(e["name"])
        except Exception:                     # a broken deck is never a surprise either
            continue
    return out
