"""Send's manual choice and optional session timer.

The ordinary pin stays put during a hold. The running daemon reports the
choice it actually applied, after arming the deadline and running the hooks.
"""
from collections import namedtuple
import fcntl
import json
import os
from pathlib import Path
import signal
import time

from . import env, levels, state

MAX_MINUTES = 24 * 60


class Changed(Exception):
    """A newer choice or a different session wins."""


class Unconfirmed(Exception):
    def __init__(self, restored):
        self.restored = restored


class Choice(namedtuple("Choice", "pin revision held until by", defaults=(None, 0, None))):
    # A dataclass would keep inspect and its parsers in the daemon's memory all day.
    __slots__ = ()

    def decide(self, cfg, inputs):
        result = levels.decide(cfg, inputs, self.held or self.pin)
        if self.held:
            result["until"] = self.until
            result["reasons"][0] = f"held until {time.strftime('%H:%M', time.localtime(self.until))} (bro send resume to end early)"
        return result


def _file(suffix):
    from .daemon import pid_file
    return pid_file().with_suffix(suffix)  # includes the state-directory key in a sandbox


def _read(path):
    try:
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (ValueError, OSError):
        return {}


def _stamp():
    try:
        stat = state.pin_file().stat()
        return f"{stat.st_ino}-{stat.st_ctime_ns}"
    except FileNotFoundError:
        return "auto"


def _born(pid):
    """When a process started, or None once it has ended, reaped or not."""
    field = Path(f"/proc/{int(pid)}/stat").read_text().rpartition(")")[2].split()
    return None if field[0] in "ZX" else int(field[19])


def alive(by):
    """A hold may belong to a running program ([pid, when it started]). It ends with that program, however it ends."""
    if by is None:
        return True
    try:
        pid, born = by
        return born is not None and _born(pid) == born
    except (OSError, ValueError, TypeError, IndexError):
        return False


def myself():
    return [os.getpid(), _born(os.getpid())]


def current():
    raw = _read(_file(".choice"))
    stamp = _stamp()
    pin = state.read_pin()
    revision = stamp + ":" + str(raw.get("ticket", ""))
    level, until = raw.get("level"), raw.get("until")
    now = time.time()
    if (raw.get("base") == stamp and level in env.LEVELS and type(until) is int
            and now < until <= now + MAX_MINUTES * 60 + 1 and alive(raw.get("by"))):
        return Choice(pin, revision, level, until, raw.get("by"))
    return Choice(pin, revision)


def save(pin, *, held=None, until=0, by=None, expected=None):
    """Ordinary pin commands and checked changes invalidate the same ticket."""
    now = time.time()
    if type(until) is not int or pin is not None and pin not in env.LEVELS:
        raise ValueError("invalid power choice")
    if held is None:
        if until != 0:
            raise ValueError("deadline without a power level")
    elif held not in env.LEVELS or not now < until <= now + MAX_MINUTES * 60 + 1:
        raise ValueError("invalid power timer")
    path = _file(".choice")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".choice-lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if expected is not None and expected != current():
            raise Changed
        # Save the session ticket first. A full runtime directory must never
        # leave a new permanent pin behind without a receipt.
        ticket = os.urandom(12).hex()
        data = dict(ticket=ticket, base=_stamp(), level=held, until=until, by=by)
        previous = _read(path)
        env.atomic_write(path, json.dumps(data) + "\n", mode=0o600)
        if expected is None or pin != expected.pin:
            try:
                state.store_pin(pin)
            except OSError:
                env.atomic_write(path, json.dumps(previous) + "\n", mode=0o600)
                raise
        return Choice(pin, _stamp() + ":" + ticket, held, until, by)


def acknowledge(choice, applied):
    """Only sendd can confirm that the timer is armed and all hooks finished."""
    data = dict(pid=os.getpid(), revision=choice.revision, until=choice.until, level=applied["level"],
                ok=not applied.get("hook_failures") and not env.bailed())
    path = _file(".applied")
    if _read(path) != data:
        env.atomic_write(path, json.dumps(data) + "\n", mode=0o600)


def ready(choice):
    from .daemon import running_pid
    done = _read(_file(".applied"))
    applied = state.read_json()
    return (done.get("revision") == choice.revision and done.get("until") == choice.until
            and done.get("ok") is True and bool(done.get("pid")) and done["pid"] == running_pid()
            and done.get("level") == applied.get("level") and not applied.get("hook_failures")
            and applied.get("until", 0) == choice.until and choice == current() and not env.bailed())


def settled(seconds=4):
    """The choice once Send has finished the change it is making. Just after the charger goes in, that takes a moment."""
    from .daemon import running_pid
    end = time.monotonic() + seconds
    while (not ready(now := current()) and running_pid() and not env.bailed()
           and not state.read_json().get("hook_failures") and time.monotonic() < end):
        time.sleep(0.05)
    return now


def _apply(before, pin, held, until, by):
    from .daemon import running_pid
    pid = running_pid()
    written = save(pin, held=held, until=until, by=by, expected=before)
    if not pid:
        return written, False
    try:
        os.kill(pid, signal.SIGHUP)
        end = time.monotonic() + 8
        while time.monotonic() < end:
            if current() != written:
                raise Changed
            done = _read(_file(".applied"))
            if done.get("revision") == written.revision and done.get("until") == written.until:
                break
            time.sleep(0.05)
        return written, ready(written)
    except OSError:
        return written, False


def change(before, pin, *, held=None, until=0, by=None):
    """Apply once and check the owner's receipt. Roll back only our own write."""
    if env.env_problems() or not ready(before):
        raise Changed
    written, ok = _apply(before, pin, held, until, by)
    if ok:
        return written
    try:
        _, restored = _apply(written, before.pin, before.held, before.until, before.by)
    except (Changed, OSError, ValueError):
        restored = False
    raise Unconfirmed(restored)
