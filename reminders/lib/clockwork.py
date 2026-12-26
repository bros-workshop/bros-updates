"""The desktop's side of a reminder: systemd keeps the time, the bar shows it, the riding pack sounds it.

Each one that waits is a systemd user unit of its own that runs `bro remind @...` and closes:
  a timer          follows a changed clock, zone and daylight saving; an alarm's may wake a sleeping PC
  a path unit      on the lock screen's socket for "when I get back", on Send's state file for "when I'm plugged in"
The units end when the computer restarts, so bro-session runs `bro remind @start` at sign-in.
"""
from datetime import datetime, timezone
import os
from pathlib import Path
import pwd
import secrets
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
PULSE = "hyprbro/topshelf:pulse"


class Refused(RuntimeError):
    pass


# --------------------------------------------------------------------------- the desktop's own programs

def live():
    return (os.environ.get("HYPRBRO_NO_LIVE") != "1" and not os.environ.get("HYPRBRO_TEST_SANDBOX")
            and str(Path.home()) == pwd.getpwuid(os.getuid()).pw_dir)


def program(tool):
    """One of the desktop's programs, or a test's stand-in for it (BROS_TIMER_SYSTEMD_RUN and so on)."""
    return os.environ.get("BROS_TIMER_" + tool.upper().replace("-", "_")) or (tool if live() else None)


def run(tool, *args, wait=10):
    name = program(tool)
    if not name:
        return None
    try:
        return subprocess.run([name, *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=wait)
    except (OSError, subprocess.SubprocessError):
        return None


def worked(done):
    return done is not None and done.returncode == 0


def bro():
    """The command through its own link, which an update leaves in place."""
    link = Path.home() / ".local/bin/bro"
    return str(link if live() and link.exists() else ROOT / "bin/bro")


def runtime():
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "hyprbro"


def state():
    return Path(os.environ.get("HYPRBRO_STATE") or
                Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "hyprbro")


# --------------------------------------------------------------------------------------------- units

def plan(item):
    """What the item waits for: ("timer", times, may it wake the PC) or ("path", the file, the command). None for nothing."""
    if item.on and not item.due:
        return ("path", str(runtime() / "bouncer.sock"), "@back") if item.on == "back" else \
               ("path", str(state() / "send-desktop.json"), "@power")
    times = [at for at in (item.next(), item.held and datetime.fromtimestamp(item.held, timezone.utc)) if at]
    return ("timer", tuple(times), item.kind == "alarm") if times else None


def spec(at):
    """One OnCalendar line. Wall time has no zone, so 6 stays 6 wherever the PC is."""
    if at.timestamp() < time.time() + 2:    # systemd drops a time that has passed
        at = datetime.fromtimestamp(time.time() + 2, timezone.utc)
    return at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC") if at.tzinfo else at.strftime("%Y-%m-%d %H:%M:%S")


def start(item, wanted):
    """Start the unit and return its name. Refused when systemd did not take it."""
    kind, when, how = wanted
    if kind == "path":
        tries = [[f"--path-property=PathChanged={when}"]]
    else:
        plain = [f"--on-calendar={spec(at)}" for at in when] + ["--timer-property=AccuracySec=1s"]
        # An alarm that may not wake the PC still rings when it's awake.
        tries = [plain + ["--timer-property=WakeSystem=yes"], plain] if how else [plain]
        how = "@ring"
    if not program("systemd-run"):
        return ""
    keep = [f"--setenv={name}={os.environ[name]}" for name in ("HYPRBRO_STATE", "XDG_DATA_HOME") if os.environ.get(name)]
    for options in tries:
        unit = f"bros-reminder-{item.id}-{secrets.token_hex(2)}"
        done = run("systemd-run", "--user", "--quiet", "--collect", f"--unit={unit}", f"--description=BrOS {item.kind}",
                   *options, *keep, "--", bro(), "remind", how)
        unit += "." + kind
        if worked(done) and running(unit):
            return unit
        stop([unit])
    raise Refused(done.stderr.strip() if done else "systemd did not answer")


def running(unit):
    return worked(run("systemctl", "--user", "--quiet", "is-active", unit))


def stop(units):
    if units:
        run("systemctl", "--user", "stop", *units)


# ------------------------------------------------------------------------------------- shown and heard

def tell(event="reminders", payload=""):
    """The bar reads the file again. False when no bar is there to show it."""
    return worked(run("noctalia", "msg", "plugin", PULSE, "all", event, *([payload] if payload else []), wait=3))


def notice(title, text):
    """Without the bar, an ordinary notice that stays until it is closed."""
    run("notify-send", "-a", "BrOS reminder", "-t", "0", "--", title, text)


def sound(ids):
    """The sound has a unit of its own, so that ringing never holds up the next one."""
    run("systemd-run", "--user", "--quiet", "--collect", f"--unit=bros-reminder-sound-{secrets.token_hex(3)}",
        "--description=BrOS reminder sound", "--", bro(), "remind", "@sound", *ids)


def signal(kind="reminder"):
    """The lock screen hears that there is a reminder, an alarm or a timer, and not what it says."""
    run("busctl", "--user", "emit", "/org/bros/Reminder", "org.bros.Reminder", "Due", "s", kind, wait=3)


def locked():
    return (runtime() / "bouncer.sock").exists()


def charging():
    """True on the charger, False on battery, None on a PC without a battery."""
    def word(folder, name):
        try:
            return (folder / name).read_text().strip()
        except OSError:
            return ""
    root = Path(os.environ.get("BROS_TIMER_POWER") or "/sys/class/power_supply")
    rows = [{name: word(p, name) for name in ("type", "scope", "online", "status")} for p in root.glob("*")]
    batteries = [r for r in rows if r["type"] == "Battery" and r["scope"] != "Device"]
    if not batteries:
        return None
    mains = [r["online"] for r in rows if r["type"] in ("Mains", "USB") and r["online"]]
    return "1" in mains if mains else not any(r["status"] == "Discharging" for r in batteries)


def quiet():
    """(on, until) from the shell's own Do Not Disturb switch; off when the shell cannot say."""
    sys.path.append(str(ROOT / "core/lib"))
    from notices import quiet as switch
    if name := program("noctalia"):
        os.environ.setdefault("HYPRBRO_NOCTALIA", name)
    try:
        now = switch.read()
        return now.on, now.until
    except switch.OlderShell as older:
        return older.on, 0
    except switch.Error:
        return False, 0
