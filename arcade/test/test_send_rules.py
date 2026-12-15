#!/usr/bin/env python3
"""The arcade must not count as a game for Send (it would switch the desktop's candy off while you play the
desktop's own arcade). Runs Send's own detector with Send's *current* defaults against the arcade's windows
exactly as Hyprland reported them in test/nested.sh (CONTENT=1): class hyprbro-arcade, contentType none, no
tearing hint, windowed and fullscreen."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os
import re
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "..", "..", "send", "lib"))
from send import config, detect  # noqa: E402

games = config.DEFAULTS["games"]
seen = [
    {"class": "hyprbro-arcade", "title": "BrOS Arcade", "mapped": True, "contentType": "none", "fullscreen": 0,
     "tearingHint": False, "pid": -1, "workspace": {"name": "1"}},
    {"class": "hyprbro-arcade", "title": "BrOS Arcade", "mapped": True, "contentType": "none", "fullscreen": 2,
     "tearingHint": False, "pid": -1, "workspace": {"name": "1"}},
]
fails = 0
for r in games.get("classes") or []:
    if re.search(r, "hyprbro-arcade"):
        print(f"FAIL: Send's game pattern {r!r} matches the arcade's class")
        fails += 1
found = detect.find_games(seen, games, env_check=lambda pid: False)
if found:
    print(f"FAIL: Send's defaults count the arcade as a game: {found}")
    fails += 1
# the one opt-in that would catch it: fullscreen = "any" (a user setting; documented in REPORT)
any_fs = detect.find_games(seen, dict(games, fullscreen="any"), env_check=lambda pid: False)
print(f"note: with games.fullscreen = 'any' (opt-in) a fullscreen arcade counts: {bool(any_fs)}")
print("ok: Send does not treat the arcade as a game" if not fails else f"FAIL: {fails}")
sys.exit(1 if fails else 0)
