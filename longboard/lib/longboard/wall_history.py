"""Wallpaper Undo. Save only fields owned by the edit, never an entire settings file."""

import copy
import hashlib
import json

from . import deck, library

PICTURE = ("wallpaper", "wallpapers.mode", "wallpapers.continuation", "wallpapers.variants")
KEYS = {"picture": PICTURE, "follow": PICTURE, "mode": ("wallpapers.mode",),
        "colors": ("noctalia.palette",), "folders": ()}
PREFERENCES = {"follow": ("follow_deck",), "folders": ("folders", "files")}


def _pick(layer, keys):
    found = {}
    for key in keys:
        try:
            found[key] = deck.get_path(layer, key)
        except KeyError:
            pass
    return found


def snapshot(kind, name, overrides, config):
    """The owner and Studio derive the same token even for inherited values."""
    follow = library.follow_deck(config)
    decks = overrides.get("decks")
    local = decks.get(name, {}) if isinstance(decks, dict) else {}
    keys = KEYS[kind]
    result = {"kind": kind, "preferences": _pick(config, PREFERENCES.get(kind, ()))}
    if keys:
        result.update(deck=name, follow=follow)
        # A shared picture also clears the active Deck's competing picture.
        # A one-off pick can use either scope regardless of the switch.
        if follow or kind in ("follow", "picture"):
            result["local"] = _pick(local, keys)
        if not follow or kind in ("follow", "picture"):
            result["shared"] = _pick(overrides.get("all", {}), keys)
    return copy.deepcopy(result)


def token(state):
    data = json.dumps(state, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def _mode(picture):
    field = "local" if picture["follow"] else "shared"
    mode = {key: picture[key] for key in ("deck", "follow", "preferences")}
    return dict(mode, kind="mode", **{field: {k: v for k, v in picture[field].items() if k == "wallpapers.mode"}})


def remember(history, before, after, why, *, continuing=False):
    """The first Try owns the undo point through the whole preview."""
    records = history.get("records", {})
    key = token(before)
    if continuing:
        previous = records.get(history.get("last"))
        if not previous or previous["after"] != key:
            raise deck.DeckError("The wallpaper changed during the preview. Check the current picture.")
        before = previous["before"]
        key = token(before)
    # Studio keeps a previous choice per control. Store a short bounded history
    # for those tokens. The ordinary command still goes back one step.
    records.pop(key, None)
    records[key] = {"before": before, "after": token(after)}
    # Trying a mode and trying a picture share a session. After Keep, Studio
    # can undo a mode-only preview from either of its mode controls.
    if why == "try" and before["kind"] == "picture":
        old_mode, new_mode = _mode(before), _mode(after)
        if old_mode != new_mode:
            records.pop(token(old_mode), None)
            records[token(old_mode)] = {"before": old_mode, "after": token(new_mode)}
    # Adding a folder while trying pictures must leave Cancel on that preview.
    if why == "folders" and history.get("why") == "try" and history.get("last") in records:
        why, key = "try", history["last"]
        records[key] = records.pop(key)
    return {"why": why, "last": key, "records": dict(list(records.items())[-12:])}


def restore(history, wanted, name, overrides, config):
    """Compare the affected fields before merging them into today's choices."""
    entries = history.get("records", {})
    kind_hint, key = wanted.split(".", 1) if wanted is not None else (None, history.get("last"))
    record = entries.get(key)
    if not record or not isinstance(record, dict):
        raise deck.DeckError("That wallpaper change is no longer available to undo.")
    before = record["before"]
    kind = before["kind"]
    if kind not in KEYS or token(before) != key or (kind_hint is not None and kind_hint != kind):
        raise deck.DeckError("Invalid saved wallpaper change.")
    now = snapshot(kind, name, overrides, config)
    if record["after"] != token(now):
        raise deck.DeckError("Your wallpaper settings have changed since then. Nothing was replaced.")
    result, preferences = copy.deepcopy(overrides), copy.deepcopy(config)
    for field in ("local", "shared"):
        if field not in now:
            continue
        layer = result["all"] if field == "shared" else result["decks"].setdefault(name, {})
        for path in KEYS[kind]:
            if path in before[field]:
                deck.set_path(layer, path, before[field][path])
            else:
                deck.unset_path(layer, path)
        if field == "local" and not layer:
            result["decks"].pop(name, None)
    for path in PREFERENCES.get(kind, ()):
        if path in before["preferences"]:
            preferences[path] = before["preferences"][path]
        else:
            preferences.pop(path, None)
    return key, result, preferences
