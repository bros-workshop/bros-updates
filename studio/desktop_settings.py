#!/usr/bin/env python3
"""Where popups show and how the launcher lists apps: get [KEY], set KEY VALUE or unset KEY.

The desktop shell keeps these itself. A write names the revision it read, so it never lands on top of another one.
"""
import json
import os
from pathlib import Path
import sys

ROOT = Path(os.environ.get("HYPRBRO_ROOT") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(ROOT / "afterglow/lib"))
import afterglow

SPOTS = tuple(f"{edge}_{side}" for edge in ("top", "bottom") for side in ("left", "center", "right"))
# Our key: the shell's key, the values it takes, and what a new desktop has.
SETTINGS = {
    "messages": ("position", {spot: spot for spot in SPOTS}, "top_center"),
    "levels": ("indicatorPosition", {spot: spot for spot in SPOTS}, "top_center"),
    "apps": ("grid", {"list": False, "grid": True}, "list"),
}


def ask(change=None):
    ok, out, _ = afterglow.msg("studio-settings", *([json.dumps(change)] if change else []), timeout=3.0)
    try:
        state = json.loads(out) if ok else {}
    except ValueError:
        state = {}
    if "revision" not in state:
        raise ValueError("The desktop shell didn’t answer. Try again after signing in.")
    if state.get("error"):
        raise ValueError(state["error"])
    return state


def main(args):
    if args[:1] == ["get"] and (len(args) == 1 or len(args) == 2 and args[1] in SETTINGS):
        state = ask()
        shown = {key: next((ours for ours, theirs in values.items() if theirs == state.get(name)), None)
                 for key, (name, values, _) in SETTINGS.items()}
        print(json.dumps(shown) if len(args) == 1 else (shown[args[1]] or "").replace("_", " "))
        return
    # "top right" and "top-right" are the same spot.
    if len(args) > 2:
        args = [*args[:2], "_".join(args[2:]).replace("-", "_").replace(" ", "_").lower()]
    if len(args) == 2 and args[0] == "unset" and args[1] in SETTINGS:
        args = ["set", args[1], SETTINGS[args[1]][2]]
    if len(args) != 3 or args[0] != "set" or args[1] not in SETTINGS or args[2] not in SETTINGS[args[1]][1]:
        raise ValueError("usage: bro studio set messages|levels SPOT, or bro studio set apps list|grid. "
                         "A spot is top left, top center, top right, bottom left, bottom center or bottom right.")
    name, values, _ = SETTINGS[args[1]]
    ask({"revision": ask()["revision"], "key": name, "value": values[args[2]]})


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (ValueError, OSError, afterglow.Stop) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
