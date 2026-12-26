#!/usr/bin/env python3
"""Holiday effects: snow at Christmas and fireworks on New Year's Eve.

    bro holidays                    whether they are on
    bro holidays on | off
    bro holidays get [KEY]          enabled; all of it as JSON
    bro holidays set enabled on|off
    bro holidays unset [KEY]        back to the default, on
    bro holidays play [snow]        the midnight show or a minute of snow, now, on every screen. Studio's button; it ends with Studio
    bro holidays preview [snow]     the same in one window, for Studio's page
"""
import json
import os
from pathlib import Path
import random
import signal
import socket
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import holidays

SUBS = ["on", "off", "get", "set", "unset", "play", "preview"]   # read by `bro lingo check`
ROOT = Path(os.environ.get("HYPRBRO_ROOT") or Path(__file__).resolve().parents[1])
UNIT = "hyprbro-fx-rain.service"
MINUTE = 60     # How long the snow stays when somebody asks to see it, in seconds. An hour of it settles in fifteen seconds.


class Problem(ValueError):
    pass


def state():
    return Path(os.environ.get("HYPRBRO_STATE") or Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "hyprbro")


def renderer():
    return str(Path(os.environ.get("HYPRBRO_LIB") or Path.home() / ".local/lib/hyprbro") / "rain/rain")


def live():
    return os.environ.get("HYPRBRO_NO_LIVE") != "1" and bool(os.environ.get("WAYLAND_DISPLAY"))


def save(on):
    folder = state()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / holidays.SETTING
    if on:
        path.unlink(missing_ok=True)
    else:
        new = path.with_name(f".{path.name}.{os.getpid()}")
        new.write_text('{"enabled": false}\n')
        os.replace(new, path)
    # A watcher that runs has seen the file change. On the evening itself this starts one, and rain/due says no on any other.
    if on and live() and (holidays.new_year(time.time()) or holidays.christmas(time.time())):
        subprocess.run(["systemctl", "--user", "start", "--no-block", UNIT], check=False)


def sentence():
    return "Holiday effects are on. Snow at Christmas, fireworks on New Year’s Eve." if holidays.enabled(state()) else "Holiday effects are off."


# ---- showing them now
def deck():
    return holidays.read(os.environ.get("HYPRBRO_DECK") or state() / "deck.json")


def year():
    now = time.localtime()
    return now.tm_year + (now.tm_mon > 1)


def ask(command):
    door = Path(os.environ["XDG_RUNTIME_DIR"]) / "hypr" / os.environ["HYPRLAND_INSTANCE_SIGNATURE"] / ".socket.sock"
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(2)
        sock.connect(str(door))
        sock.sendall(b"j/" + command)
        with sock.makefile("rb") as reply:
            return json.loads(reply.read())


def arguments(kind, name, scale):
    return [renderer(), "--holiday", kind, name, str(scale), holidays.colors(deck().get("palette", {})), "//",
            str(random.randrange(1, 2**31)), str(year())]


def pictures(monitors):
    """-> what each screen's picture does with snow, as holidays.winks() says it."""
    store = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "hyprbro/wallpapers/files"
    known, walls = holidays.skies(ROOT, store), holidays.read(state() / "wallpapers.json")
    return {m["name"]: holidays.winks(known.get(holidays.panel(walls, m["activeWorkspace"].get("id", 1))), *holidays.across(m)) for m in monitors}


def flakes(name, scale, hurry, line):
    ridden = deck()
    return [renderer(), "--holiday-snow", name, str(scale), holidays.colors(ridden.get("palette", {})).split(",")[0],
            "melts" if ridden.get("name") in holidays.HOT else "falls", str(random.randrange(1, 2**31)), str(hurry), line]


def preview():
    """The page shows the first picture of the Deck they ride, in the shape of their screen."""
    first = holidays.read(state() / "wallpapers.json").get("cycle", [])[:1]
    try:
        screen = ask(b"monitors")[0]
    except (OSError, KeyError, ValueError, IndexError):
        screen = {"width": 16, "height": 9}
    return pictures([screen | {"name": "-", "activeWorkspace": {"id": 1}}])["-"] if first else "="


def play(snow=False):
    """Until it is over, or until whoever asked goes away: our input closes with them."""
    try:
        monitors, clients = ask(b"monitors"), ask(b"clients")
    except (OSError, KeyError, ValueError) as error:
        raise Problem("Holiday effects need your desktop. Try again after signing in.") from error
    if holidays.away(monitors):
        raise Problem("The screens are locked or dark.")
    if holidays.full_screen(monitors, clients):
        raise Problem("Something is full screen. Leave it first, then try again.")
    monitors = [m for m in monitors if m.get("dpmsStatus", True)]
    if snow:
        seen = pictures(monitors)
        told = [holidays.snow_line(m, clients, "falls", seen[m["name"]]) for m in monitors]
        shows = [subprocess.Popen(flakes(m["name"], m["scale"], 240, line), stdin=subprocess.PIPE) for m, line in zip(monitors, told)]
    else:
        shows = [subprocess.Popen(arguments("show", m["name"], m["scale"]), stdin=subprocess.DEVNULL) for m in monitors]
    until, shown = time.monotonic() + MINUTE, None
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        if not sys.stdin.isatty():
            os.set_blocking(0, False)
        while any(one.poll() is None for one in shows):
            time.sleep(.2)
            try:
                if not sys.stdin.isatty() and os.read(0, 256) == b"":
                    break
            except BlockingIOError:
                pass
            if snow:
                # The person tries it: opens a window, closes another. At the end it fades.
                left = until - time.monotonic()
                clients, screens = ask(b"clients"), {m["name"]: m for m in ask(b"monitors")}
                if (spaces := [m["activeWorkspace"].get("id") for m in screens.values()]) != shown:
                    seen, shown = pictures(screens.values()), spaces
                for k, (m, one) in enumerate(zip(monitors, shows)):
                    if m := screens.get(m["name"]):
                        line = holidays.snow_line(m, clients, "falls" if left > 1 and not holidays.full_screen([m], clients) else "hides", seen[m["name"]])
                        if line != told[k]:
                            told[k] = line
                            os.write(one.stdin.fileno(), line.encode() + b"\n")
                if left < 0:
                    break
    except (OSError, ValueError):
        pass  # The desktop went away, or the program did.
    finally:
        for one in shows:
            if one.poll() is None:
                one.terminate()
        for one in shows:
            one.wait()


def main(args):
    if args in (["-h"], ["--help"], ["help"]):
        print(__doc__.strip())
        return
    word, rest = (args[0], args[1:]) if args else ("", [])
    if word in ("on", "off") and not rest:
        word, rest = "set", ["enabled", word]
    if not args:
        print(sentence())
    elif word == "get" and rest in ([], ["enabled"]):
        on = holidays.enabled(state())
        print(("on" if on else "off") if rest else json.dumps({"enabled": on}))
    elif word == "set" and len(rest) == 2 and rest[0] == "enabled":
        told = rest[1].lower()
        if told not in ("on", "off", "true", "false", "yes", "no"):
            raise Problem("Holiday effects are on or off.")
        save(told in ("on", "true", "yes"))
        print(sentence())
    elif word == "unset" and rest in ([], ["enabled"]):
        save(True)
        print(sentence())
    elif word == "play" and rest in ([], ["snow"]):
        play(bool(rest))
    elif word == "preview" and rest in ([], ["snow"]):
        # Studio says on our input which windows its picture has.
        os.execv(renderer(), flakes("-", 1, 240, "1280;falls;" + preview()) if rest else arguments("window", "-", 1))
    else:
        raise Problem("Say bro holidays on, bro holidays off, or bro holidays to see which it is.")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Problem as problem:
        print(problem, file=sys.stderr)
        sys.exit(1)
