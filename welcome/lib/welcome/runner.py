"""Running the owners' commands. One place, so tests can swap `bro` for a recording stand-in (WELCOME_BRO)."""
from __future__ import annotations

import ctypes
import json
import os
import signal
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import env


@dataclass
class Result:
    rc: int
    out: str
    err: str

    @property
    def ok(self) -> bool:
        return self.rc == 0

    def line(self) -> str:
        """The owner's own last stderr line (shown when a set fails), else stdout's."""
        for s in (self.err, self.out):
            lines = [x for x in (s or "").strip().splitlines() if x.strip()]
            if lines:
                return lines[-1].strip()
        return f"exit {self.rc}"


def resolve(argv: list[str]) -> list[str]:
    if argv and argv[0] == "bro":
        return [env.bro()] + list(argv[1:])
    return list(argv)


def log(msg: str) -> None:
    try:
        d = env.wstate()
        d.mkdir(parents=True, exist_ok=True)
        with open(d / "welcome.log", "a") as fh:
            import time
            fh.write(time.strftime("%H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def run_process(argv: list[str], timeout: float, *, cancel_with_parent: bool = False) -> Result:
    """Capture an argv without a shell, with optional cleanup when a Linux UI closes."""
    parent = os.getppid()
    canceled = False
    waiting = False

    class Canceled(Exception):
        pass

    def terminate(_sig, _frame):
        nonlocal canceled
        canceled = True
        if waiting:
            raise Canceled

    previous = None
    try:
        if cancel_with_parent:
            previous = signal.signal(signal.SIGTERM, terminate)
            # PR_SET_PDEATHSIG delivers SIGTERM even when the UI dies from SIGKILL.
            if ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGTERM, 0, 0, 0) != 0:
                return Result(127, "", f"cannot watch preview parent: {os.strerror(ctypes.get_errno())}")
            if parent == 1 or os.getppid() != parent or canceled:
                return Result(124, "", "Canceled")
        with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                              text=True, errors="replace", start_new_session=cancel_with_parent) as process:
            try:
                waiting = True
                if canceled:
                    raise Canceled
                stdout, stderr = process.communicate(timeout=timeout)
                return Result(process.returncode, stdout, stderr)
            except (subprocess.TimeoutExpired, Canceled, KeyboardInterrupt) as exc:
                waiting = False
                try:
                    if cancel_with_parent:
                        os.killpg(process.pid, signal.SIGKILL)
                    else:
                        process.kill()
                except ProcessLookupError:
                    pass
                process.wait()
                message = f"timed out after {timeout:.0f} s" if isinstance(exc, subprocess.TimeoutExpired) else "Canceled"
                return Result(124, "", message)
            finally:
                waiting = False
    except FileNotFoundError:
        return Result(127, "", f"{argv[0]}: not found")
    except OSError as exc:
        return Result(127, "", str(exc))
    finally:
        if previous is not None:
            ctypes.CDLL(None).prctl(1, 0, 0, 0, 0)
            signal.signal(signal.SIGTERM, previous)


def run(argv: list[str], timeout: float = 120, quiet: bool = False) -> Result:
    if not quiet:
        log("run " + " ".join(argv))
    result = run_process(resolve(argv), timeout)
    if not quiet and not result.ok:
        log(f"  -> {result.rc}: {result.line()}")
    return result


def spawn(argv: list[str]) -> int:
    """Start something that outlives the request (a preview window, Lift, the picker). Returns its pid."""
    real = resolve(argv)
    log("spawn " + " ".join(argv))
    d = env.wstate()
    try:
        d.mkdir(parents=True, exist_ok=True)
        out = open(d / "spawned.log", "a")
    except OSError:
        out = subprocess.DEVNULL
    try:
        p = subprocess.Popen(real, stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)
        return p.pid
    except OSError as e:
        log(f"  -> spawn failed: {e}")
        return -1


def hypr_eval(lua: str) -> Result:
    """A live `hyprctl eval` on the instance Welcome may talk to (never in tests unless HYPRBRO_HYPR_SIG)."""
    if not env.live_allowed():
        return Result(3, "", "live session not allowed here")
    sig = env.hypr_sig()
    cmd = [os.environ.get("HYPRBRO_HYPRCTL", "hyprctl")] + (["-i", sig] if sig else []) + ["eval", lua]
    return run(cmd, timeout=5, quiet=True)


def hypr_dispatch(lua: str) -> Result:
    if not env.live_allowed():
        return Result(3, "", "live session not allowed here")
    sig = env.hypr_sig()
    cmd = [os.environ.get("HYPRBRO_HYPRCTL", "hyprctl")] + (["-i", sig] if sig else []) + ["dispatch", lua]
    return run(cmd, timeout=5, quiet=True)


def which(name: str) -> str | None:
    for d in os.environ.get("PATH", "/usr/bin").split(":"):
        p = Path(d) / name
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    return None

def launcher_key() -> str:
    """Never teach a disabled binding or guess when the session is unavailable."""
    if not env.live_allowed():
        return ""
    sig = env.hypr_sig()
    cmd = [os.environ.get("HYPRBRO_HYPRCTL", "hyprctl")] + (["-i", sig] if sig else [])
    result = run(cmd + ["repl", "return HyprShortcuts and HyprShortcuts.dump() or ''"], timeout=3, quiet=True)
    if result.ok:
        try:
            for row in json.loads(result.out)["binds"]:
                if (row["slot"] == "launcher.open" and row.get("live") and not row.get("disabled")
                        and isinstance(row.get("effective"), str)):
                    return row["effective"]
        except (ValueError, KeyError, TypeError):
            pass
    return ""
