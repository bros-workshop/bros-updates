"""Read the screen aloud. Off until someone asks. Then it fetches Orca and a voice into a folder of their own, and starts them.

The switch is the service itself: enabled means on, now and at the next sign-in. Nothing else is saved.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit

UNIT = "bros-reader.service"
SUBS = ["on", "off", "remove", "get", "set", "unset"]   # read by `bro lingo check`
USAGE = "usage: bro reader [on | off | remove | get | set on on|off | unset]"
ON = "A voice is reading the screen aloud."
OFF = "The screen isn’t being read aloud."
LEFT = "Say “bro remove the reading voice” to free 40 MB."
FAILED = (OSError, subprocess.SubprocessError, tarfile.TarError, ValueError)
NOT_YET = "It can’t read the bar, notices, power menu or lock screen yet."


def live():
    return not (os.getenv("HYPRBRO_TEST_JAIL") or os.getenv("HYPRBRO_NO_LIVE") == "1" or os.getenv("HYPRBRO_NO_SYSTEMCTL") == "1"
                or os.getenv("HYPRBRO_DRY_RUN") == "1")


def systemctl(*words):
    return subprocess.run(["systemctl", "--user", *words], capture_output=True, text=True, timeout=30)


def enabled():
    return live() and systemctl("is-enabled", UNIT).stdout.strip() == "enabled"


def turn(on):
    if not live():
        sys.exit("No desktop here.")
    if not on:
        if systemctl("disable", "--now", UNIT).returncode and enabled():
            sys.exit("The voice didn’t turn off. Try again.")
        return f"{OFF} {LEFT}" if kit.works() else OFF
    new = not kit.fits()
    if new:
        try:
            kit.fetch()
        except FAILED as problem:
            print(problem, file=sys.stderr)
            if not kit.works():     # an older one that still starts will do
                sys.exit("The voice didn’t finish downloading. Check your connection and try again.")
    started = not systemctl("enable", UNIT).returncode and not systemctl("restart", UNIT).returncode
    if started and new:             # a voice that can’t run here ends within moments
        time.sleep(3)
        started = not systemctl("is-active", UNIT).returncode
    if not started:
        systemctl("disable", "--now", UNIT)
        sys.exit("The voice didn’t start, so it’s still off.")
    return f"{ON} {NOT_YET}"


def remove():
    if enabled():
        turn(False)
    kit.remove()
    return "The reading voice is gone."


def renew():
    """After an update that needs a newer voice. Turning it on covered this download, and a notice couldn’t be heard."""
    subprocess.run(["nm-online", "-q", "-t", "60"])     # sign-in comes before Wi-Fi
    if kit.fits() or not enabled():
        return
    try:
        kit.fetch()
    except FAILED as problem:
        sys.exit(f"{problem}\nThe next sign-in tries again.")
    if enabled():
        systemctl("restart", UNIT)


def main(args):
    match args:
        case ["on" | "off" as word] | ["set", "on", "on" | "off" | "true" | "false" as word]:
            print(turn(word in ("on", "true")))
        case ["unset"] | ["unset", "on"]:
            print(turn(False))
        case ["remove"]:
            print(remove())
        case ["renew"]:
            renew()
        case []:
            print(f"{ON} {NOT_YET}" if enabled() else OFF)
        case ["get"]:
            print(json.dumps({"on": enabled(), "ready": kit.fits()}))
        case ["get", "on"]:
            print(json.dumps(enabled()))
        case _:
            sys.exit(USAGE)


if __name__ == "__main__":
    main(sys.argv[1:])
