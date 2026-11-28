"""Undo for everything Welcome changes, through the owners' own commands.

Welcome owns no settings. Before the first change a chapter makes, the journal snapshots the store that change
lands in; after every change it records the store again. Undoing a chapter replays, newest leaf last, exactly the
leaves that chapter changed (before vs its own after), skipping any leaf someone changed since (so a later
chapter's or a hand edit's value is never clobbered):

  deck   LongBoard's `deck-overrides.json` (every `bro deck set`, `bro lock set`, `bro fit cursors --save`,
         `bro wallpaper set/mode` lands there) -> `bro deck set|unset KEY [--all|--deck NAME] --no-apply`, then one
         `bro deck reapply`
  shelf  Top Shelf's `topshelf.json` -> `bro shelf set|unset KEY`
  value  an option with a getter (Send's level/keep/thermal, Zone's timings) -> its own setter with the old value
  ride   the deck you were riding -> `bro deck ride OLD`

`$HYPRBRO_STATE/welcome/journal.json`. Apps are never uninstalled by undo."""
from __future__ import annotations

import copy
import json
import time

from . import env, runner

MISSING = {"__missing__": True}


def path():
    return env.wstate() / "journal.json"


def load() -> dict:
    j = env.read_json(path(), None)
    if not isinstance(j, dict) or j.get("version") != 1:
        j = {"version": 1, "baseline": None, "chapters": {}, "seq": 0}
    return j


def save(j: dict) -> None:
    env.write_json(path(), j)


# ------------------------------------------------------------------------------------------------ stores
def read_store(kind: str):
    if kind == "deck":
        return env.read_json(env.overrides_file(), {}) or {}
    if kind == "shelf":
        return env.read_json(env.shelf_file(), {}) or {}
    raise ValueError(kind)


def current_deck() -> str:
    try:
        return (env.hb_state() / "longboard" / "current").read_text().strip()
    except OSError:
        d = env.read_json(env.deck_file(), {}) or {}
        return d.get("name") or ""


def baseline() -> dict:
    return {"deck": current_deck(), "overrides": read_store("deck"), "shelf": read_store("shelf"),
            "at": time.strftime("%Y-%m-%dT%H:%M:%S")}


def ensure_baseline(j: dict) -> None:
    if not j.get("baseline"):
        j["baseline"] = baseline()


def _chapter(j: dict, cid: str) -> dict:
    ch = j["chapters"].get(cid)
    if ch is None:
        j["seq"] = int(j.get("seq", 0)) + 1
        ch = {"seq": j["seq"], "stores": {}, "values": {}, "ride": None}
        j["chapters"][cid] = ch
    return ch


def before_change(j: dict, cid: str, kind: str, opt_id: str = "", getter=None) -> None:
    """Call before running a change. kind: deck | shelf | value | ride."""
    ensure_baseline(j)
    ch = _chapter(j, cid)
    if kind in ("deck", "shelf"):
        if kind not in ch["stores"]:
            ch["stores"][kind] = {"before": read_store(kind), "after": None}
    elif kind == "ride":
        if ch["ride"] is None:
            ch["ride"] = {"before": current_deck(), "after": None}
    elif kind == "value":
        if opt_id not in ch["values"]:
            ch["values"][opt_id] = {"before": getter() if getter else None}
    else:
        raise ValueError(kind)


def after_change(j: dict, cid: str, kind: str, opt_id: str = "", setter=None, value=None) -> None:
    ch = _chapter(j, cid)
    if kind in ("deck", "shelf"):
        ch["stores"].setdefault(kind, {"before": read_store(kind), "after": None})["after"] = read_store(kind)
        # a ride also changes the deck store? no: rides change `current`, recorded separately
    elif kind == "ride":
        if ch["ride"] is not None:
            ch["ride"]["after"] = current_deck()
    elif kind == "value":
        rec = ch["values"].setdefault(opt_id, {"before": None})
        rec["after"] = value
        if setter is not None:
            rec["setter"] = setter


# ------------------------------------------------------------------------------------------------ diffs
def flatten(obj, prefix=()) -> dict:
    """Nested dicts -> {path tuple: leaf}. Lists and scalars are leaves; empty dicts vanish."""
    out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, dict) and v:
                out.update(flatten(v, prefix + (k,)))
            elif isinstance(v, dict):
                continue
            else:
                out[prefix + (k,)] = v
    return out


def _deck_target(path: tuple):
    """overrides path -> (key, scope flags) or None for paths that aren't overrides."""
    if len(path) >= 2 and path[0] == "all":
        return ".".join(path[1:]), ["--all"]
    if len(path) >= 3 and path[0] == "decks":
        return ".".join(path[2:]), ["--deck", path[1]]
    return None


def restore_commands(kind: str, before, after, now) -> list[list[str]]:
    """Commands that put back the leaves this chapter changed (before -> after), unless changed since (now)."""
    fb, fa, fn = flatten(before or {}), flatten(after or {}), flatten(now or {})
    cmds: list[list[str]] = []
    for p in sorted(set(fb) | set(fa)):
        b, a = fb.get(p, MISSING), fa.get(p, MISSING)
        if b == a:
            continue
        if fn.get(p, MISSING) != a:          # someone changed it since this chapter: leave it alone
            continue
        if kind == "deck":
            t = _deck_target(p)
            if not t:
                continue
            key, scope = t
            if b is MISSING:
                cmds.append(["bro", "deck", "unset", key] + scope + ["--no-apply"])
            else:
                cmds.append(["bro", "deck", "set", key, json.dumps(b)] + scope + ["--no-apply"])
        elif kind == "shelf":
            key = ".".join(p)
            if len(p) != 1:                   # shelf keys are top-level; nested values restore whole
                key = p[0]
                bv = (before or {}).get(key, MISSING)
                cmd = ["bro", "shelf", "unset", key] if bv is MISSING else ["bro", "shelf", "set", key, json.dumps(bv)]
                if cmd not in cmds:
                    cmds.append(cmd)
                continue
            cmds.append(["bro", "shelf", "unset", key] if b is MISSING else ["bro", "shelf", "set", key, json.dumps(b)])
    return cmds


def chapter_undo_plan(j: dict, cid: str) -> list[list[str]]:
    ch = j["chapters"].get(cid)
    if not ch:
        return []
    cmds: list[list[str]] = []
    if ch.get("ride") and ch["ride"].get("before") and ch["ride"]["before"] != ch["ride"].get("after"):
        if current_deck() == ch["ride"].get("after"):
            cmds.append(["bro", "deck", "ride", ch["ride"]["before"]])
    for kind in ("deck", "shelf"):
        s = ch["stores"].get(kind)
        if s and s.get("after") is not None:
            cmds += restore_commands(kind, s["before"], s["after"], read_store(kind))
    if any(c[:3] == ["bro", "deck", "set"] or c[:3] == ["bro", "deck", "unset"] for c in cmds) and \
            not any(c[:3] == ["bro", "deck", "ride"] for c in cmds):
        cmds.append(["bro", "deck", "reapply"])
    for oid, rec in ch.get("values", {}).items():
        setter = rec.get("setter")
        if setter and "before" in rec and rec.get("before") is not None and rec.get("before") != rec.get("after"):
            cmds.append([str(x).replace("{value}", _raw(rec["before"])) for x in setter_for(setter, rec["before"])])
    return cmds


def _raw(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def setter_for(setter, value):
    """setter is either an argv template or {"on": argv, "off": argv} for toggles."""
    if isinstance(setter, dict):
        return setter["on"] if value else setter["off"]
    return setter


def undo_chapter(j: dict, cid: str, run=runner.run) -> list[tuple[list[str], int, str]]:
    results = []
    for cmd in chapter_undo_plan(j, cid):
        r = run(cmd)
        results.append((cmd, r.rc, r.line() if not r.ok else ""))
    j["chapters"].pop(cid, None)
    return results


def undo_all(j: dict, run=runner.run) -> list[tuple[list[str], int, str]]:
    """Every chapter, newest first, then the deck you rode before Welcome."""
    results = []
    order = sorted(j["chapters"].items(), key=lambda kv: -int(kv[1].get("seq", 0)))
    for cid, _ in order:
        results += undo_chapter(j, cid, run)
    base = j.get("baseline") or {}
    if base.get("deck") and current_deck() and base["deck"] != current_deck():
        r = run(["bro", "deck", "ride", base["deck"]])
        results.append((["bro", "deck", "ride", base["deck"]], r.rc, r.line() if not r.ok else ""))
    return results


def changed_chapters(j: dict) -> list[str]:
    return [cid for cid, ch in sorted(j["chapters"].items(), key=lambda kv: kv[1].get("seq", 0))
            if ch.get("stores") or ch.get("values") or ch.get("ride")]


def snapshot_copy(obj):
    return copy.deepcopy(obj)
