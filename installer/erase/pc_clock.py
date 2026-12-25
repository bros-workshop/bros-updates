"""The clock during setup. Nothing asks a time server until the person picks that on the clock page.

pc_clock.py internet on|off (as root, on the live USB) starts or stops the live system's time service. The live USB's
start hook (secureboot/live-hook) holds that service until ASKED exists.
"""
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ASKED = Path("/run/bros-clock-from-internet")
SYNCED = Path("/run/systemd/timesync/synchronized")   # there once the running time service has an answer
SERVICE = "systemd-timesyncd.service"
SERVERS = "etc/systemd/timesyncd.conf.d/20-bros-clock.conf"
MICROSOFT_RESERVED = "e3c9e316-0b5c-4db8-817d-f92df00215ae"
LOCAL = "0.0 0 0.0\n0\nLOCAL\n"


def one_server(root):
    """time.cloudflare.com alone, with the file BrOS's own root step keeps. The stick carries it beside this one."""
    beside, path = HERE / "20-bros-clock.conf", root / SERVERS
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(beside if beside.is_file() else HERE.parents[1] / "core/privacy/20-bros-clock.conf", path)
    path.chmod(0o644)


def ticks():
    """Seconds since the PC started. It runs on through any change of the clock."""
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def internet(on):
    if on:
        kinds = subprocess.run(["lsblk", "-nro", "PARTTYPE"], capture_output=True, text=True).stdout.split()
        if MICROSOFT_RESERVED in kinds:
            # Windows keeps local time in the hardware clock. Without this the system would soon write UTC there.
            Path("/etc/adjtime").write_text(LOCAL)
        one_server(Path("/"))
        ASKED.touch()
        return subprocess.run(["systemctl", "start", SERVICE]).returncode
    ASKED.unlink(missing_ok=True)
    return subprocess.run(["systemctl", "stop", SERVICE]).returncode


def check(clock):
    """The clock page's answer: who sets the clock, and the time it showed at a moment counted from the PC's start."""
    return (isinstance(clock, dict) and type(clock.get("internet")) is bool
            and all(type(clock.get(key)) in (int, float) and math.isfinite(clock[key]) for key in ("now", "at"))
            and 1735689600 <= clock["now"] < 4102444800 and 0 <= clock["at"] <= ticks())


def settle(target, zone, clock, windows, run):
    """Give the new system its clock: who sets it, how the hardware clock counts, and the time the person saw.

    A PC that keeps Windows holds local time there, and BrOS reads it the same way, or it would be hours off."""
    adjtime = target / "etc/adjtime"
    if windows:
        adjtime.write_text(LOCAL)
    if clock is None:
        return
    one_server(target)
    run("arch-chroot", target, "systemctl", "enable" if clock["internet"] else "disable", SERVICE)
    now = time.time() if clock["internet"] and SYNCED.exists() else clock["now"] + ticks() - clock["at"]
    try:
        run("env", "TZ=" + zone, "hwclock", "--set", "--noadjfile", "--localtime" if windows else "--utc",
            "--date", f"@{round(now)}")
    except subprocess.CalledProcessError:
        pass   # logged. A PC without a working hardware clock still installs.


if __name__ == "__main__":
    if os.geteuid() or len(sys.argv) != 3 or sys.argv[1] != "internet" or sys.argv[2] not in ("on", "off"):
        sys.exit("pc_clock.py internet on|off, as root on the BrOS USB")
    sys.exit(internet(sys.argv[2] == "on"))
