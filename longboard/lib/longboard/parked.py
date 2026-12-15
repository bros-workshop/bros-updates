"""Settings set aside for a release that cannot use them: $HYPRBRO_STATE/longboard/parked.json (one record, shared
with the updater, which writes it with by="update"). The deck the person was riding when this release lacked it, and
override values this release cannot accept, wait here until a release that knows them rides again.
Shape: {"deck", "fallback", "parked_at", "by", "release", "overrides": [{"layer": "all"|"decks.<id>", "path", "value"}]}"""
import json
import os
import time

from . import deck as deckmod, env, schema


def path():
    return env.state_dir() / "longboard" / "parked.json"


def read() -> dict:
    try:
        rec = json.loads(path().read_text())
    except (OSError, ValueError):
        return {}
    return rec if isinstance(rec, dict) else {}


def write(rec: dict) -> None:
    """Atomic, user-only. An empty record removes the file."""
    if not rec.get("deck") and not rec.get("overrides"):
        try:
            path().unlink()
        except OSError:
            pass
        return
    env.atomic_write(path(), json.dumps(rec, indent=2) + "\n", 0o600)


def _release() -> str:
    try:
        return (env.ROOT / "VERSION").read_text().split()[0]
    except (OSError, IndexError):
        return "unknown"


def _leaf_key(leaf: dict):
    return (leaf.get("layer"), leaf.get("path"))


def park_deck(deck_id: str, by: str = "longboard", *, fallback: str) -> None:
    """Merge: the first parked deck stays until an explicit ride clears it; leaves already parked stay."""
    rec = read()
    if rec.get("deck"):
        return
    rec.update({"deck": deck_id, "fallback": fallback,
                "parked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "by": by, "release": _release()})
    write(rec)


def park_leaves(leaves: list[dict], by: str = "longboard") -> None:
    """Merge override leaves into the record, a union by (layer, path)."""
    rec = read()
    have = {_leaf_key(x) for x in rec.get("overrides") or []}
    new = [x for x in leaves if _leaf_key(x) not in have]
    if not new:
        return
    rec.setdefault("parked_at", time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    rec.setdefault("by", by)
    rec.setdefault("release", _release())
    rec["overrides"] = list(rec.get("overrides") or []) + new
    write(rec)


def _forget_deck(rec: dict) -> None:
    for key in ("deck", "fallback", "parked_at", "by", "release"):
        rec.pop(key, None)


def clear_deck() -> None:
    """An explicit ride chose a deck: the parked deck choice goes, parked settings stay."""
    rec = read()
    if not rec.get("deck"):
        return
    _forget_deck(rec)
    write(rec)


def _layer_of(ov: dict, name: str):
    if name == "all":
        return ov["all"]
    if isinstance(name, str) and name.startswith("decks."):
        layer = ov["decks"].get(name[6:])
        return layer if isinstance(layer, dict) else None
    return None


def restore(say, current: str | None) -> str | None:
    """Riding "current": put back every parked leaf this release accepts and whose place is still empty, then
    return the parked deck's id when this release has it again (the record's deck part is cleared)."""
    rec = read()
    if not rec:
        return None
    leaves = [x for x in rec.get("overrides") or [] if isinstance(x, dict)]
    if leaves:
        ov = deckmod.read_overrides()
        kept, back = [], 0
        for leaf in leaves:
            key, value, name = leaf.get("path"), leaf.get("value"), leaf.get("layer")
            layer = None
            if isinstance(key, str) and key:
                layer = _layer_of(ov, name)
                if layer is None and isinstance(name, str) and name.startswith("decks.") and name not in ("decks.",):
                    layer = {}  # a deck layer that is not there yet; attached below only if the leaf goes back
            one: dict = {}
            try:
                deckmod.set_path(one, key, value)
                ok = layer is not None and not schema.sanitize(one)[1] and _empty(layer, key)
            except (deckmod.DeckError, TypeError, AttributeError):
                ok = False
            if ok:
                if _layer_of(ov, name) is None:
                    ov["decks"][name[6:]] = layer
                deckmod.set_path(layer, key, value)
                back += 1
            else:
                kept.append(leaf)
        if back:
            deckmod.write_overrides(ov)
            say(f"put back {back} saved setting{'s' if back != 1 else ''} this release can use again")
        if kept:
            rec["overrides"] = kept
        else:
            rec.pop("overrides", None)
    deck_id = rec.get("deck")
    found = None
    if deck_id:
        # Frozen releases update longboard/current without touching this record.
        # Before we recorded the fallback, both used Golden Era.
        fallback = rec.get("fallback") or "golden-era"
        if current and current != deckmod.canonical(fallback):
            _forget_deck(rec)
        else:
            try:
                deckmod.find(deck_id)
                found = deckmod.canonical(deck_id)
                _forget_deck(rec)
            except deckmod.DeckError:
                pass
    write(rec)
    return found


def _empty(layer: dict, key: str) -> bool:
    try:
        deckmod.get_path(layer, key)
        return False
    except (KeyError, TypeError):
        return True
