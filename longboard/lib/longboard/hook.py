"""longboard hooks/deck FILE — apply what no other component owns:
1. Hyprland window look: fragment ~/.config/hypr/hyprbro/20-longboard.lua, then a live eval of it
   (skipped while bailed: the loader skips fragments then, and Bail means effects off).
2. Noctalia: palette / theme source / wallpaper / night light (see noctalia.py).
Idempotent; never prompts; ~0.1-0.5 s."""
import json
import os
import sys
from pathlib import Path

from . import env, hypr, noctalia


def main(argv: list[str]) -> int:
    env.require_sane_env("longboard")
    path = Path(argv[0]) if argv else env.deck_file()
    try:
        deck = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        print(f"longboard: cannot read deck {path}: {e}", file=sys.stderr)
        return 2
    rc = 0
    frag, changed, created = hypr.write_fragment_status(deck)
    err = hypr.luac_check(frag)
    if err:
        print(f"longboard: generated fragment does not parse: {err}", file=sys.stderr)
        rc = 1
    elif created:
        # new file: core's loader lists fragments from an index that only a reload request refreshes
        env.core("bro_reload_request")
        print(f"longboard: window look → {frag.name}: new fragment, reload requested")
    elif env.bailed():
        print(f"longboard: wrote {frag} (bailed: not applied live; `bro unbail` brings it back)")
    elif os.environ.get("HYPRBRO_BATCH"):
        if changed:
            hypr.queue_eval(frag)
        print(f"longboard: window look → {frag.name}: {'queued (applied once when the ride ends)' if changed else 'unchanged'}")
    else:
        ok, msg = hypr.eval_file(frag)
        print(f"longboard: window look → {frag.name}: {msg}")
        if not ok and msg.startswith("hyprctl eval:"):
            rc = 1
    try:
        from . import walls
        st = walls.write_state(deck, walls.hypr_monitors() if env.live_allowed() else [])
        if st["mode"] != "single":
            print(f"longboard: wallpapers → {st['mode']} set of {len(st['cycle'])} (workspace k shows panel (k-1) mod {len(st['cycle'])})")
        if env.live_allowed():
            walls.nudge_follower()
    except OSError as e:
        print(f"longboard: wallpapers.json: {e}", file=sys.stderr)
    try:
        notes = noctalia.apply(deck)
        for note in notes:
            if os.environ.get("HYPRBRO_VERBOSE") or "FAILED" in note or "not reachable" in note:
                print(f"longboard: {note}")
        live = not any("not reachable" in n for n in notes)
        print(f"longboard: noctalia → {deck.get('noctalia', {}).get('palette', 'wallpaper')} colors"
              + (", wallpaper set" if "wallpaper.default" in noctalia.wanted(deck) else "")
              + ("" if live else " (baseline file only)"))
    except OSError as e:
        print(f"longboard: noctalia: {e}", file=sys.stderr)
        rc = 1
    return rc
