#!/usr/bin/python3 -IB
"""Put a locked laptop to sleep on battery although a program asked it to stay awake.

systemd refuses sleep to everyone while a program holds a "sleep" block. Mike, December 23, 2026: "On battery, sleep
is OK." The idle timer (Zone) may knock here when its own sleep came due and was refused. A knock is a connection to
/run/bros-battery-sleep.sock and nothing more: whatever is written to it is never read.

This runs as an account that exists only while it runs, owns nothing and may do one thing. It believes nobody. It looks
at the kernel, logind, systemd and the lock table itself, and on any doubt or error it does nothing.

The worst a program can do by knocking is put a locked laptop that runs on its battery to sleep, once a minute at most.
"Locked" is logind's hint, which the signed-in person's own programs can set. One that lies about it gets a laptop that
locks itself on the way to sleep.

It can't see what holds the computer awake inside Zone: a film, `bro keep the screen on`. Zone doesn't knock then.
"""
import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import sys
import time

NAME = "bros-battery-sleep"
LOGIN = "org.freedesktop.login1"
MANAGER = ("/org/freedesktop/login1", LOGIN + ".Manager")
SYSTEMD = "org.freedesktop.systemd1"
SKIP_BLOCKS = 1 << 4  # SD_LOGIND_SKIP_INHIBITORS
SUPPLIES = Path("/sys/class/power_supply")
PROC = Path("/proc")
PACMAN = "/var/lib/pacman/db.lck"
UPDATER = "/usr/lib/bros/fixed-release/"
QUIET = 60  # seconds since the computer last slept
DYNAMIC = range(61184, 65520)  # the uids systemd hands out for one run


class No(Exception):
    """A reason to leave the computer awake."""


def need(fact, why):
    if not fact:
        raise No(why)


def bus(*args):
    out = subprocess.run(["/usr/bin/busctl", "--system", "--json=short", "--timeout=3", "--auto-start=no",
                          "--allow-interactive-authorization=no", *args],
                         check=True, timeout=5, env={"PATH": "/usr/bin", "LC_ALL": "C"},
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
    return json.loads(out)["data"] if out.strip() else None


def props(service, path, interface):
    return {key: value["data"] for key, value in
            bus("call", service, path, "org.freedesktop.DBus.Properties", "GetAll", "s", interface)[0].items()}


def on_battery():
    def read(supply, name):
        try:
            return (supply / name).read_text().strip()
        except FileNotFoundError:
            return ""
    supplies = list(SUPPLIES.iterdir())
    need(not any(read(s, "online") not in ("", "0") for s in supplies if read(s, "type") != "Battery"), "it is on power")
    states = [read(s, "status") for s in supplies if read(s, "type") == "Battery" and read(s, "scope") != "Device"]
    need(states and "Discharging" in states and "Charging" not in states, "it does not run on its battery")


def seated_person():
    """The one person signed in, whose session is on the screen and locked."""
    sessions = [props(LOGIN, row[4], LOGIN + ".Session") for row in bus("call", LOGIN, *MANAGER, "ListSessions")[0]]
    people = {s["User"][0] for s in sessions if s["Class"].startswith("user")}
    need(len(people) == 1, "not exactly one person is signed in")
    person = people.pop()
    need(person >= 1000 and person not in DYNAMIC, "a system account is signed in")
    here = [s for s in sessions if s["Active"] and s["Seat"][0] == "seat0" and s["Class"].startswith("user")]
    need(len(here) == 1 and here[0]["LockedHint"] is True and not here[0]["Remote"], "the screen is not locked")
    return person


def only_their_programs_ask(person):
    asked = False
    for what, who, why, mode, uid, _pid in bus("call", LOGIN, *MANAGER, "ListInhibitors")[0]:
        what = set(what.split(":"))
        if not mode.startswith("block") or not what & {"sleep", "idle", "shutdown"}:
            continue
        need(uid == person, "the system or another account holds it awake")
        need((who, why) != ("noctalia", "Caffeine"), "Caffeine is on")
        need(who != "Big Bro", "files are being copied")
        asked |= "sleep" in what
    need(asked, "nothing refuses an ordinary sleep")


def disk_of(folder):
    """The disk a folder is on, as the lock table names it. The number from stat is another one on Btrfs."""
    folder, best, number = Path(folder).resolve(), "", None
    for line in (PROC / "self/mountinfo").read_text().splitlines():
        fields = line.split()
        point = re.sub(r"\\([0-7]{3})", lambda found: chr(int(found[1], 8)), fields[4])
        if len(point) >= len(best) and folder.is_relative_to(point):
            best, number = point, fields[2]
    return "%02x:%02x" % tuple(map(int, number.split(":")))


def nothing_is_installing(person):
    need(not os.path.lexists(PACMAN), "packages are being installed")
    # `bro update` and an undo hold the person's home folder for the whole run. The kernel's lock table names it by
    # its disk and its number there.
    folder = pwd.getpwuid(person).pw_dir
    home = os.stat(folder)
    need(stat.S_ISDIR(home.st_mode), "the home folder is missing")
    home = f"{disk_of(folder)}:{home.st_ino}"
    for line in (PROC / "locks").read_text().splitlines():
        fields = line.split()
        need(not ("FLOCK" in fields and fields[-3] == home), "BrOS is updating")
    for process in PROC.glob("[0-9]*"):
        try:
            if process.stat().st_uid == 0:
                words = (process / "cmdline").read_bytes().split(b"\0")
                need(not any(os.fsdecode(w).startswith(UPDATER) or os.path.basename(w) == b"pacman" for w in words),
                     "the system is being updated")
        except (FileNotFoundError, ProcessLookupError):
            continue  # it ended while we looked


def slept_long_ago():
    sleep = props(SYSTEMD, "/org/freedesktop/systemd1/unit/sleep_2etarget", SYSTEMD + ".Unit")
    need(sleep["ActiveState"] == "inactive", "it is going to sleep already")
    ended = sleep["InactiveEnterTimestampMonotonic"] / 1e6
    need(not ended or time.clock_gettime(time.CLOCK_MONOTONIC) - ended > QUIET, "it slept a moment ago")


def look():
    on_battery()
    person = seated_person()
    only_their_programs_ask(person)
    nothing_is_installing(person)
    slept_long_ago()


def main():
    need(os.getuid() in DYNAMIC and os.geteuid() == os.getuid() and pwd.getpwuid(os.getuid()).pw_name == NAME,
         "this is not its own account")
    look()
    look()  # again, right before the call
    bus("call", LOGIN, *MANAGER, "SuspendWithFlags", "t", str(SKIP_BLOCKS))
    print("Sleeping on battery past a program's request.")


if __name__ == "__main__":
    try:
        main()
    except No as reason:
        print(f"Staying awake: {reason}.")
    except Exception as error:  # any doubt at all
        print(f"Staying awake: could not check ({type(error).__name__}).")
        sys.exit(0)
