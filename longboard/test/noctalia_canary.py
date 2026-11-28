"""Detect writes from an isolated test to the live Noctalia wallpaper and color settings.

    noctalia_canary.py snapshot FILE     before the suite
    noctalia_canary.py check FILE        after it: exit 1 (and says why) if a test could have changed it

The live session legitimately changes the wallpaper while a suite runs (bro-sendd's walls follower parks Noctalia
on the current workspace's panel; the user may pick a picture), so a change passes only when every new wallpaper path
is one the LIVE HyprBro state names (wallpapers.json cycle/display/fallback, the live deck, the wallpaper store) or
was there before, and the [theme] table changes only together with the live deck. A path inside a test dir or
/tmp always fails. Read-only; stdlib only."""
import json
import os
import pwd
import sys
import tomllib
from pathlib import Path

REAL = Path(pwd.getpwuid(os.getuid()).pw_dir)
SETTINGS = REAL / ".local/state/noctalia/settings.toml"
LIVE_STATE = REAL / ".local/state/hyprbro"
STORE = REAL / ".local/share/hyprbro/wallpapers"
TEST_DIRS = (str(REAL / ".cache/hyprbro/tmp"), "/tmp/", "/var/tmp/")


def paths_in(x) -> set[str]:
    out = set()
    if isinstance(x, dict):
        for v in x.values():
            out |= paths_in(v)
    elif isinstance(x, list):
        for v in x:
            out |= paths_in(v)
    elif isinstance(x, str) and x.startswith("/"):
        out.add(x)
    return out


def read() -> dict:
    try:
        d = tomllib.loads(SETTINGS.read_text())
    except (OSError, tomllib.TOMLDecodeError):
        d = {}
    deck = LIVE_STATE / "deck.json"
    try:
        deck_m = deck.stat().st_mtime_ns
    except OSError:
        deck_m = 0
    return {"wallpaper": d.get("wallpaper") or {}, "theme": d.get("theme") or {}, "deck_mtime": deck_m}


def live_allowed_paths() -> set[str]:
    ok = set()
    try:
        w = json.loads((LIVE_STATE / "wallpapers.json").read_text())
        ok |= set(w.get("cycle") or []) | set(w.get("display") or []) | {w.get("fallback") or ""}
    except (OSError, ValueError):
        pass
    try:
        d = json.loads((LIVE_STATE / "deck.json").read_text())
        ok |= paths_in({"w": d.get("wallpaper"), "s": (d.get("wallpapers") or {}).get("active")})
    except (OSError, ValueError):
        pass
    return {p for p in ok if p}


def main() -> int:
    cmd, f = sys.argv[1], Path(sys.argv[2])
    now = read()
    if cmd == "snapshot":
        f.write_text(json.dumps(now))
        return 0
    before = json.loads(f.read_text())
    if before["wallpaper"] == now["wallpaper"] and before["theme"] == now["theme"]:
        return 0
    problems = []
    new = paths_in(now["wallpaper"]) - paths_in(before["wallpaper"])
    allowed = live_allowed_paths()
    for p in sorted(new):
        if any(p.startswith(t) for t in TEST_DIRS):
            problems.append(f"live Noctalia wallpaper now points into a test dir: {p}")
        elif p not in allowed and not p.startswith(str(STORE) + "/"):
            problems.append(f"live Noctalia wallpaper changed to {p}, which the live HyprBro state doesn't name")
    if before["theme"] != now["theme"] and before["deck_mtime"] == now["deck_mtime"]:
        problems.append(f"live Noctalia [theme] changed without a live deck ride: {before['theme']} -> {now['theme']}")
    for p in problems:
        print("  CANARY (live Noctalia): " + p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
