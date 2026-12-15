#!/usr/bin/env python3
"""A stand-in `bro` for Welcome's tests (WELCOME_BRO). Never touches the live session or the real home.

- `deck …` / `wallpaper …` / `longboard …` run the REAL LongBoard (sandbox HOME; with HYPRBRO_HYPR_SIG set, its
  live eval reaches only the nested test compositor), so deck picks, glass, borders and motion really change the
  nested desktop and really land in deck-overrides.json (what the journal undoes).
- `shelf set|unset|profile|skin|colors` edit `$HYPRBRO_CONFIG/topshelf.json` the way Top Shelf does.
- everything else (lock, send, fit, zone, lift, customize, plasma…) is recorded and answered from a small state
  file, with the owners' defaults, so getters and setters agree.
Every call is appended to $HOME/.local/state/fakebro.log (one JSON line)."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
import subprocess
import sys
from pathlib import Path

HOME = Path(os.environ["HOME"])
ROOT = Path(os.environ["HYPRBRO_ROOT"])
CFG = Path(os.environ.get("HYPRBRO_CONFIG") or HOME / ".config/hyprbro")
STATE = Path(os.environ.get("HYPRBRO_STATE") or HOME / ".local/state/hyprbro")
STORE = HOME / ".local/state/fakebro.json"
LOG = HOME / ".local/state/fakebro.log"

DEFAULTS = {
    "lock": {"background": "auto", "preset": "neon", "clock_style": "neon", "crt": "medium", "slide_text": "slide to unlock", "copy": "bro",
             "text_success": "welcome home, bro", "seconds": "false", "crt_kicks": "true", "ambient": "auto"},
    "send": {"mode": "auto", "level": "full-send", "chill.keep": [], "thermal.enabled": False},
    "plasma": {"look": "classic"},
}


def load():
    try:
        return json.loads(STORE.read_text())
    except (OSError, ValueError):
        return json.loads(json.dumps(DEFAULTS))


def save(s):
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(s, indent=1))


def log(argv, rc):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a") as fh:
        fh.write(json.dumps({"argv": argv, "rc": rc}) + "\n")


def real(argv):
    p = subprocess.run([str(ROOT / "bin" / "bro"), *argv])
    return p.returncode


def jval(s):
    try:
        return json.loads(s)
    except ValueError:
        return s


def main(argv):
    if not argv:
        print("fake bro")
        return 0
    head = argv[0]
    if os.environ.get("FAKEBRO_FAIL") == head:
        print(f"bro {head}: refused by the test (FAKEBRO_FAIL)", file=sys.stderr)
        log(argv, 1)
        return 1
    if (head in ("deck", "longboard", "wallpaper") or argv[:2] == ["fx", "get"]
            or (head == "zone" and argv[1:2] in (["get"], ["set"]))):
        rc = real(argv)
        log(argv, rc)
        return rc
    s = load()
    rc = 0
    if head in ("shelf", "bar"):
        f = CFG / "topshelf.json"
        try:
            loc = json.loads(f.read_text())
        except (OSError, ValueError):
            loc = {}
        sub = argv[1] if len(argv) > 1 else ""
        if sub == "set":
            loc[argv[2]] = jval(argv[3])
        elif sub == "unset":
            loc.pop(argv[2], None)
        elif sub == "profile":
            loc["profile"] = argv[2]
        elif sub == "skin":
            loc["battery_skin"] = argv[2]
        elif sub == "colors":
            loc["meter_colors"] = argv[2]
        if sub == "close":
            # the shelf panel stand-in (a layer surface the nested test started) goes away
            pf = HOME / ".local/state/fake-shelf.pid"
            try:
                os.kill(int(pf.read_text().strip()), 15)
            except (OSError, ValueError):
                pass
        if sub in ("set", "unset", "profile", "skin", "colors"):
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(loc, indent=1) + "\n")
    elif head == "lock":
        sub = argv[1] if len(argv) > 1 else ""
        if sub == "preview" and os.environ.get("WAYLAND_DISPLAY"):
            # a stand-in for Bouncer's preview window (same class and window rule); Welcome owns this process
            log(argv, 0)
            os.execvp("kitty", ["kitty", "--class", "hyprbro-bouncer-preview", "-o", "confirm_os_window_close=0", "-o", "remember_window_size=no", "sh", "-c", "sleep 600"])
        if sub == "get":
            print(s["lock"].get(argv[2], ""))
        elif sub == "set":
            k, v = argv[2], argv[3]
            if k == "slide_text":
                v = {"slide": "slide to unlock", "third-eye": "third eye to unlock", "warrant": "get a warrant"}.get(v, v)
            s["lock"][k] = v
            # Bouncer writes machine-wide deck keys: mirror that so the journal sees the store change
            rc = real(["deck", "set", f"bouncer.{k}", json.dumps(v), "--all", "--no-apply"])
        elif sub == "unset":
            s["lock"][argv[2]] = DEFAULTS["lock"].get(argv[2], "")
            rc = real(["deck", "unset", f"bouncer.{argv[2]}", "--all", "--no-apply"])
    elif head == "send":
        sub = argv[1] if len(argv) > 1 else "status"
        if sub == "status":
            print(json.dumps({"level": s["send"]["level"], "mode": s["send"]["mode"]}))
        elif sub == "get":
            print(json.dumps(s["send"].get(argv[2])))
        elif sub == "auto":
            s["send"]["mode"] = "auto"
        elif sub in ("full-send", "chill", "locked-in"):
            s["send"].update(mode="pinned", level=sub)
        elif sub == "keep":
            s["send"]["chill.keep"] = sorted(set(s["send"]["chill.keep"]) | {argv[2]})
        elif sub == "unkeep":
            s["send"]["chill.keep"] = [x for x in s["send"]["chill.keep"] if x != argv[2]]
        elif sub == "thermal" and len(argv) > 2:
            s["send"]["thermal.enabled"] = argv[2] == "on"
    elif head in ("fit", "style", "cursor"):
        args = argv[1:]
        if args and args[0] == "cursors":
            args = args[1:]
        if "--save" in args:
            for a in args:
                if a in ("--goofy", "--regular"):
                    rc = real(["deck", "set", "cursor.stance", json.dumps(a[2:]), "--all"])
                if a in ("--sharp", "--soft"):
                    rc = real(["deck", "set", "cursor.style", json.dumps(a[2:]), "--all"])
    elif head in ("plasma", "fluid") and len(argv) > 2 and argv[1] in ("get", "set") and argv[2] == "look":
        s.setdefault("plasma", {"look": "classic"})
        if argv[1] == "get":
            print(s["plasma"]["look"])
        elif len(argv) > 3:
            s["plasma"]["look"] = argv[3]
    elif head == "boombox":
        bb = s.setdefault("boombox", {"pack": "off", "volume": 20, "events": dict.fromkeys(("kickflip", "window-close", "window-open", "workspace", "usb-in", "usb-out"), "off")})
        sub = argv[1] if len(argv) > 1 else ""
        if sub == "list":
            out = []
            for name in ("glass", "arcade", "crt", "skate", "off"):
                img = ROOT / "boombox" / ("customize/off.png" if name == "off" else f"packs/{name}/preview.png")
                out.append({"value": name, "label": name.capitalize(), "description": name, "current": bb["pack"] == name,
                            "pick": name == "glass", "image": str(img)})
            print(json.dumps(out))
        elif sub == "get":
            k = argv[2] if len(argv) > 2 else ""
            default = "on"
            if k.startswith("custom-"):
                default = ""
            elif k.startswith("sound-"):
                default = "pack"
            print(bb.get(k, bb["events"].get(k, default)) if k else json.dumps(bb))
        elif sub == "set" and len(argv) > 3:
            k, v = argv[2], argv[3]
            if k in ("pack", "volume"):
                bb[k] = int(v) if k == "volume" else v
            else:
                bb["events"][k] = v
    elif head == "help":
        print("deck wallpaper shelf lock send fit zone lift customize welcome")
    save(s)
    log(argv, rc)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
