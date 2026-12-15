"""Temporary desktop changes. The recovery worker holds no desktop state of its own."""
import os
import re
from pathlib import Path
import signal
import subprocess
import time

from . import env as E


EFFECT_UNITS = ("cursor-fluid.service", "hyprbro-fx-rain.service", "hyprbro-bruddy.service")
SHELLS = {"noctalia", "noctalia-shell", "qoopa"}
ANIMATIONS = {"animations.enabled": False, "plugin.drip.enabled": False, "plugin.kickflip.enabled": False}
IDLE_EFFECTS = {"plugin.pacer.border_period": 0.0, "cursor.inactive_timeout": 1}


def boot_id():
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def systemctl(*args):
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=10)


def proc_identity(path):
    # The command in parentheses may itself contain spaces and parentheses.
    after = (path / "stat").read_text().rsplit(")", 1)[1].split()
    return after[19], after[0]


def signal_process(pid, start, sig):
    """Pin the process while checking its start time, including across PID reuse."""
    try:
        fd = os.pidfd_open(pid)
        try:
            if proc_identity(Path("/proc") / str(pid))[0] == start:
                signal.pidfd_send_signal(fd, sig)
        finally:
            os.close(fd)
    except (FileNotFoundError, ProcessLookupError):
        pass


def shell_processes(target):
    instance = f"HYPRLAND_INSTANCE_SIGNATURE={target.sig}".encode()
    display = f"WAYLAND_DISPLAY={target.wl}".encode()
    for path in Path("/proc").iterdir():
        if not path.name.isdecimal():
            continue
        try:
            if path.stat().st_uid != os.getuid() or (path / "comm").read_text().strip() not in SHELLS:
                continue
            if Path(os.readlink(path / "exe")).name not in SHELLS:
                continue
            env = (path / "environ").read_bytes().split(b"\0")
            if instance not in env and (not target.wl or display not in env):
                continue
            start, state = proc_identity(path)
        except OSError:
            continue
        if state in ("T", "t", "Z"):
            continue
        yield int(path.name), start


def bar_command(target, command, name, monitor):
    result = subprocess.run(["noctalia", "msg", command, name, monitor], capture_output=True, text=True,
                            env={**os.environ, **target.client_env()}, timeout=4)
    if result.returncode or result.stdout.strip() != "ok":
        raise RuntimeError(f"{name} on {monitor}: {(result.stderr or result.stdout).strip() or 'bar did not respond'}")


def pause_shell(target):
    shells = list(shell_processes(target))
    if not shells:
        return
    # Record each mapped bar before asking the shell to hide it. A zero-area layer has no visible bar.
    for monitor, info in (target.hyprctl("layers", js=True) or {}).items():
        for layers in info.get("levels", {}).values():
            for layer in layers:
                name = layer.get("namespace", "").removeprefix("noctalia-bar-")
                if (name == layer.get("namespace") or not re.fullmatch(r"[\w.-]+", name)
                        or not layer.get("w") or not layer.get("h")):
                    continue
                entry = [name, monitor, shells]
                if entry in target.hidden_bars:
                    continue
                target.hidden_bars.append(entry)
                target._persist()
                bar_command(target, "bar-hide", name, monitor)
    if target.hidden_bars:
        time.sleep(.45)       # Allow the bar's existing hide transition to finish before suspension.
    for pid, start in shells:
        target.paused_processes.append([pid, start])
        target._persist()
        signal_process(pid, start, signal.SIGSTOP)


def pause(target):
    if target.manage_services:
        for unit in EFFECT_UNITS:
            status = systemctl("is-active", unit)
            if status.stdout.strip() not in ("active", "activating", "reloading"):
                continue
            target.note_service(unit)
            stopped = systemctl("stop", unit)
            if stopped.returncode:
                raise RuntimeError(f"Could not pause {unit}. {stopped.stderr.strip()}")
        pause_shell(target)
    values = {k: v for k, v in (ANIMATIONS | IDLE_EFFECTS).items() if target.has_option(k)}
    if values:
        ok, detail = target.set(values)
        if not ok:
            raise RuntimeError(f"Could not pause desktop animations. {detail}")
        target.baseline.update(values)


def restore_effects(target):
    problems = []
    for pid, start in target.paused_processes:
        try:
            signal_process(pid, start, signal.SIGCONT)
        except OSError as exc:
            problems.append(f"desktop shell {pid}: {exc}")
    for name, monitor, shells in target.hidden_bars:
        try:
            if any(process_is_current(pid, start) for pid, start in shells):
                bar_command(target, "bar-show", name, monitor)
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            problems.append(f"bar {name}: {exc}")
    for unit in target.services:
        try:
            if (E.state_dir() / "bailed").exists():
                with (E.state_dir() / "bail-stopped-units").open("a") as units:
                    units.write(unit + "\n")
            else:
                result = systemctl("start", unit)
                if result.returncode:
                    problems.append(f"{unit}: {result.stderr.strip() or 'could not restart'}")
        except (OSError, subprocess.TimeoutExpired) as exc:
            problems.append(f"{unit}: {exc}")
    return problems


def process_is_current(pid, start):
    try:
        return proc_identity(Path("/proc") / str(pid))[0] == start
    except (FileNotFoundError, ProcessLookupError):
        return False
