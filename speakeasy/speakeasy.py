"""Speak Easy's one switch, and what this PC has for it. The talking itself is the key, src/main.c and ears.py."""
import fcntl
import json
import os
from pathlib import Path
import re
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import kit  # noqa: E402
HOME = Path.home()
SUBS = ["on", "off", "get", "set", "unset", "kit"]   # read by `bro lingo check`
USAGE = "usage: bro speakeasy [on | off | get | set typing on|off | unset | kit [get | full | small | stop | remove]]"
HOW = "Hold {key} and talk. Let go, and the words are in the box. Esc throws them away."


def key():
    """The person's own key for this, named the way the sign names it (hyprland/speakeasy.lua)."""
    sys.path.append(str(HERE.parent / "lingo/lib"))
    from lingo import state
    chord = next((row["effective"] for row in state.live_shortcuts() or [] if row["slot"] == "speakeasy.talk" and row["live"]), "Super+E")
    return re.sub(r"[A-Z]{2,}", lambda word: word[0].capitalize(), chord.replace(" ", ""))


def path():
    config = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config")
    return Path(os.environ.get("HYPRBRO_CONFIG") or config / "hyprbro") / "speakeasy.json"


def on():
    try:
        saved = json.loads(path().read_text())
    except (OSError, ValueError):
        return True
    return not (isinstance(saved, dict) and saved.get("on") is False)


def save(value):
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    folder = os.open(target.parent, os.O_RDONLY)
    try:
        fcntl.flock(folder, fcntl.LOCK_EX)
        if value:                       # the default, so there is nothing to keep
            target.unlink(missing_ok=True)
            return
        with tempfile.NamedTemporaryFile("w", dir=target.parent, delete=False) as new:
            json.dump({"on": False}, new)
        os.replace(new.name, target)
    finally:
        os.close(folder)


def status():
    if not on():
        return "Typing by voice is off. To turn it on: bro turn on voice typing"
    how = HOW.format(key=key())
    return how if not kit.missing() else how + "\n" + kit.sentence() + "\nTo get it: bro get the speech kit"


def main(args):
    match args:
        case []:
            print(status())
        case ["on" | "off" as word] | ["set", "typing", "on" | "off" | "true" | "false" as word]:
            save(word in ("on", "true"))
            print(status())
        case ["get"]:
            print(json.dumps({"typing": on(), "key": key()}))
        case ["get", "typing"]:
            print(json.dumps(on()))
        case ["kit"]:
            print(kit.sentence())
        case ["kit", "get" | "stop" as word]:
            getattr(kit, word)()
            print(kit.sentence())
        case ["kit", "full" | "small" as which]:
            kit.get(which)
            print(kit.sentence(kit.status(which)))
        case ["kit", "remove"]:
            if sys.stdin.isatty() and input("This removes the speech kit from this PC. Big Bro can’t hear without it either. Remove it? [y/N] ").strip().lower() not in ("y", "yes"):
                return
            kit.remove()
            print("The speech kit is gone.")
        case ["unset"] | ["unset", "typing"]:
            save(True)
            print(status())
        case _:
            sys.exit(USAGE)


if __name__ == "__main__":
    main(sys.argv[1:])
