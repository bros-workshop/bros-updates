"""send hooks/send LEVEL and hooks/deck FILE: Send's own Hyprland knobs (80-send.lua + live eval)."""
import json
import sys
from pathlib import Path

from . import config as configmod, env, hyprfx, state


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in ("send", "deck"):
        print("usage: hook send LEVEL | hook deck FILE", file=sys.stderr)
        return 64
    env.require_sane_env("send")
    cfg, _ = configmod.load()
    if argv[0] == "send":
        level = argv[1] if len(argv) > 1 and argv[1] in env.LEVELS else state.read_level()
        deck = hyprfx.load_deck()
    else:
        try:
            deck = json.loads(Path(argv[1]).read_text()) if len(argv) > 1 else hyprfx.load_deck()
        except (OSError, ValueError) as e:
            print(f"send: cannot read deck: {e}", file=sys.stderr)
            return 2
        st = state.read_json()
        level = (st.get("components") or {}).get("send") or state.read_level()
    rc, msg = hyprfx.apply(level, deck, cfg)
    print(f"send: hyprland at {level} → {msg}")
    return rc
