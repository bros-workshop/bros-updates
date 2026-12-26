#!/usr/bin/env python3
"""Low HP: worn red edges around every screen while the battery runs down.

    bro low-hp                      whether it is on, where it starts, how strong it is, its color and whether it rests
    bro low-hp on | off
    bro low-hp get [KEY]            enabled, from, strength, color or breathing; all of them as JSON
    bro low-hp set KEY VALUE        from takes a percent, strength a percent of the house look, color red, deck or #rrggbb,
                                    breathing always, or rest: three breaths at each new percent, then still
    bro low-hp unset [KEY]          back to the default
    bro low-hp wear                 Studio's try-on, one line of JSON each way (studio/README.md, "Trying on")

The desktop shell draws the edges and keeps these settings (`noctalia msg low-battery-settings`).
"""
import json
import os
from pathlib import Path
import re
import select
import socket
import subprocess
import sys

SUBS = ["on", "off", "get", "set", "unset", "wear"]   # read by `bro lingo check`
DEFAULTS = {"enabled": True, "from": 15, "strength": 100, "color": "red", "breathing": "always"}
FROM = range(5, 51)
STRENGTH = range(40, 161, 10)
SHELL_KEYS = {"enabled": "on", "from": "from", "strength": "strength", "color": "color", "breathing": "rest"}
NO_BATTERY = "This PC has no battery, so Low HP has nothing to show."
NO_SHELL = "The desktop shell didn’t answer. Try again after signing in."
NOT_LIVE = "Your desktop can’t show changes before they are saved right now."
CHANGED = "Something else changed Low HP meanwhile."
# The shell drops a try-on ten seconds after it last heard about it. This is how often it hears.
LEASE = 4


class Problem(ValueError):
    pass


def has_battery():
    """A battery that runs this PC. A mouse or a headset has one too, and says so."""
    def read(path):
        try:
            return path.read_text().strip()
        except OSError:
            return ""
    supplies = Path(os.environ.get("HYPRBRO_SEND_SYSFS", "/sys/class/power_supply"))
    try:
        found = sorted(supplies.iterdir())
    except OSError:
        return False
    return any(read(one / "type") == "Battery" and read(one / "scope") != "Device" for one in found)


# ---- the shell
def ask(*words):
    """-> the shell's answer. HYPRBRO_NOCTALIA is a stand-in for tests, and a test home never reaches a real shell."""
    stand_in = os.environ.get("HYPRBRO_NOCTALIA")
    try:
        if stand_in:
            return subprocess.run([stand_in, "msg", *words], capture_output=True, text=True, timeout=4, check=False).stdout.strip()
        if os.environ.get("HYPRBRO_NO_LIVE") == "1":
            raise Problem(NO_SHELL)
        door = Path(os.environ.get("XDG_RUNTIME_DIR") or "/nonexistent") / f"noctalia-{os.environ.get('WAYLAND_DISPLAY')}.sock"
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(4)
            sock.connect(str(door))
            sock.sendall(" ".join(words).encode())
            sock.shutdown(socket.SHUT_WR)
            with sock.makefile("rb") as reply:
                return reply.read().decode(errors="replace").strip()
    except (OSError, subprocess.SubprocessError) as error:
        raise Problem(NO_SHELL) from error


def to_shell(key, value):
    if key == "strength":
        return value / 100
    if key == "breathing":
        return value == "rest"
    return "" if (key, value) == ("color", "red") else value


def settings(change=None):
    """-> the saved settings, after an optional change in one save. A default is saved as nothing."""
    words = [] if change is None else [json.dumps(
        {SHELL_KEYS[k]: None if v == DEFAULTS[k] else to_shell(k, v) for k, v in change.items()})]
    try:
        said = json.loads(ask("low-battery-settings", *words))
        found = {"enabled": said["on"], "from": said["from"], "strength": round(said["strength"] * 100), "color": said["color"] or "red",
                 "breathing": "rest" if said.get("rest") else "always"}
    except (ValueError, KeyError, TypeError) as error:
        raise Problem(NO_SHELL) from error
    if said.get("error"):
        raise Problem(said["error"])
    return found


# ---- words
def parse(key, words):
    text = " ".join(words).strip().lower()
    if key == "enabled":
        if text in ("on", "true", "yes"):
            return True
        if text in ("off", "false", "no"):
            return False
        raise Problem("Low HP is on or off.")
    if key == "color":
        if text in ("red", "deck"):
            return text
        if re.fullmatch(r"#?[0-9a-f]{6}", text):
            return "#" + text.removeprefix("#")
        raise Problem("The color is red, deck for your Deck’s own, or one like #ff8a4c.")
    if key == "breathing":
        if text in ("rest", "then rest", "breathe then rest", "breathe, then rest"):
            return "rest"
        if text in ("always", "keep", "keep breathing"):
            return "always"
        raise Problem("Breathing is always, or rest to hold still after three breaths.")
    now = settings()[key] if text in ("more", "less", "stronger", "softer") else 0
    step = 10 if key == "strength" else 5
    if text in ("more", "stronger"):
        return min(now + step, 160 if key == "strength" else 50)
    if text in ("less", "softer"):
        return max(now - step, 40 if key == "strength" else 5)
    number = re.fullmatch(r"(\d{1,3})\s*(?:%|percent)?", text)
    if key == "from":
        if number and int(number[1]) in FROM:
            return int(number[1])
        raise Problem("The edges can start anywhere from 5 to 50 percent.")
    if number and 40 <= int(number[1]) <= 160:
        return int((int(number[1]) + 5) // 10 * 10)
    raise Problem("The strength goes from 40 to 160 percent. 100 is the house look.")


def sentence(now):
    if not now["enabled"]:
        return "Low HP is off."
    color = {"red": "in red", "deck": "in your Deck’s color"}.get(now["color"], "in " + now["color"])
    then = "take three breaths at each new percent, then rest" if now["breathing"] == "rest" else "keep breathing"
    return f"Low HP is on. The edges start at {now['from']}%, {color}, at {now['strength']}% strength. They {then}."


# ---- trying it on
class Fitting:
    """What Studio is trying on, over what is saved. The shell shows it and forgets it when this process stops asking."""

    def __init__(self):
        self.level, self.plugged, self.wearing = 8, False, False
        self.fresh()

    def fresh(self):
        self.saved = settings()
        self.outfit, self.picked, self.over = dict(self.saved), [], {}

    def moved(self):
        return {k: v for k, v in self.outfit.items() if v != self.saved[k]}

    def on(self):
        return self.wearing or bool(self.over) or self.outfit != self.saved

    def show(self):
        """The edges on the real screens, at the level in the picture."""
        if not self.on():
            return self.home()
        look = self.outfit | self.over
        said = ask("low-battery-preview", json.dumps({"percent": self.level, "plugged": self.plugged} | {
            SHELL_KEYS[k]: to_shell(k, v) for k, v in look.items()}))
        if said != "ok":
            raise Problem(NOT_LIVE)

    @staticmethod
    def home():
        ask("low-battery-preview", "off")

    def dressed(self):
        self.show()
        now = self.moved()
        self.picked = [k for k in self.picked if k in now]
        return {"live": True, "worn": {k: {"saved": self.saved[k], "now": v} for k, v in now.items()}, "picked": self.picked}

    # ---- what Studio says
    def do_hello(self, _):
        self.fresh()
        self.home()
        return {"live": True}

    def do_wear(self, values):
        if not self.picked:
            self.fresh()
        for key, value in values.items():
            if key not in DEFAULTS:
                raise Problem(f"no setting {key!r} here")
            self.outfit[key] = DEFAULTS[key] if value is None else value
            self.picked = [k for k in self.picked if k != key] + [key]
        self.over = {}
        return self.dressed()

    def do_unset(self, key):
        return self.do_wear({key: None})

    def do_peek(self, values):
        self.over = {k: v for k, v in (values or {}).items() if k in DEFAULTS}
        self.show()
        return {}

    def do_play(self, values):
        """The picture's battery moved, or was plugged in. `wear` puts the real screens at its level from then on."""
        self.level = max(1, min(100, int(values.get("level", self.level))))
        self.plugged = bool(values.get("plugged", self.plugged))
        self.wearing = self.wearing or bool(values.get("wear"))
        if self.on():
            self.show()
        return {}

    def do_off(self, _):
        self.wearing = False
        self.home()
        self.fresh()
        return {"worn": {}, "picked": []}

    def do_keep(self, _):
        after = self.moved()
        if settings() != self.saved:
            self.do_off(None)
            raise Problem(CHANGED)
        before = {k: self.saved[k] for k in after}
        self.saved = settings(after)
        self.outfit, self.picked, self.over = dict(self.saved), [], {}
        self.show()
        return {"worn": {}, "picked": [], "receipt": {"before": before, "after": after}}

    def do_undo(self, receipt):
        now = settings()
        if any(now[k] != v for k, v in receipt["after"].items()):
            raise Problem("Low HP changed since, so there is nothing to undo.")
        self.saved = settings(receipt["before"])
        self.outfit, self.picked, self.over = dict(self.saved), [], {}
        self.show()
        return {"worn": {}, "picked": []}


def undress_after():
    """Take the edges off the real screens when this process is gone. Closing Studio kills it, so a fork stays behind."""
    gone, held = os.pipe()
    if os.fork():
        os.close(gone)
        return
    os.setsid()
    for one in (0, 1, 2, held):
        os.close(one)
    os.read(gone, 1)
    try:
        Fitting.home()
    except Problem:
        pass
    os._exit(0)


def wear():
    def say(reply):
        os.write(1, (json.dumps(reply) + "\n").encode())

    fit = None

    def answer(line):
        nonlocal fit
        word, what = "", None
        try:
            (word, what), = json.loads(line).items()
            if word not in ("hello", "wear", "unset", "peek", "play", "off", "keep", "undo"):
                raise Problem("Unknown word " + word)
            if word == "hello" and not has_battery():
                return {"ok": True, "live": False, "why": NO_BATTERY}
            fit = fit or Fitting()
            return {"ok": True} | getattr(fit, "do_" + word)(what)
        except (ValueError, KeyError, TypeError) as error:
            if word == "hello" or str(error) in (NO_SHELL, NOT_LIVE):
                return {"ok": word == "hello", "live": False, "why": NOT_LIVE, "error": str(error)}
            return {"ok": False, "error": str(error)}

    heard = b""
    undress_after()
    while True:
        on = fit is not None and fit.on()
        if not select.select([0], [], [], LEASE if on else None)[0]:
            try:
                if settings() != fit.saved:
                    fit.do_off(None)
                    say({"ok": True, "worn": {}, "picked": [], "ended": True})
                else:
                    fit.show()
            except Problem:
                fit = None
                say({"ok": True, "worn": {}, "picked": [], "ended": True})
            continue
        chunk = os.read(0, 65536)
        if not chunk:
            return
        *lines, heard = (heard + chunk).split(b"\n")
        for line in lines:
            if line.strip():
                say(answer(line))


def main(args):
    if args in (["-h"], ["--help"], ["help"]):
        print(__doc__.strip())
        return
    if args == ["wear"]:
        return wear()
    if not has_battery():
        raise Problem(NO_BATTERY)
    word, rest = (args[0], args[1:]) if args else ("", [])
    if word in ("on", "off") and not rest:
        word, rest = "set", ["enabled", word]
    if not args:
        print(sentence(settings()))
    elif word == "get" and len(rest) <= 1 and set(rest) <= DEFAULTS.keys():
        now = settings()
        if not rest:
            print(json.dumps(now))
        else:
            value = now[rest[0]]
            print({True: "on", False: "off"}[value] if isinstance(value, bool) else value)
    elif word == "set" and len(rest) >= 2 and rest[0] in DEFAULTS:
        print(sentence(settings({rest[0]: parse(rest[0], rest[1:])})))
    elif word == "unset" and len(rest) <= 1 and set(rest) <= DEFAULTS.keys():
        print(sentence(settings({key: DEFAULTS[key] for key in rest or DEFAULTS})))
    else:
        raise Problem("usage: bro low-hp [on | off | get [KEY] | set KEY VALUE | unset [KEY]]. "
                      "The settings are enabled, from, strength, color and breathing.")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Problem as problem:
        print(problem, file=sys.stderr)
        sys.exit(1)
