#!/usr/bin/python3 -I
"""Exercise mouse restoration against a private nested instance and disposable XDG tree.

Build lift, fluid and outline first, then pass a scratch directory to this script.
LIFT_OUTLINE_SO can point to a compatible Outline build.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lift/lib"))
from lift import env as E, nested

HELPER = ROOT / "lift/build/lift-helper"
BRO = ROOT / "bin/bro"
STATE = "lift/scn/fluid"


def until(predicate, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(0.1)
    raise RuntimeError("test condition timed out")


def check_restore(t, scratch):
    env = {**os.environ, "HYPRBRO_NO_LIVE": "0", "WAYLAND_DISPLAY": t.wl}
    live_code = [BRO, "lift", "--instance", t.sig, "--yes", "--force", "--no-overlay", "--profile", "dev",
                 "--rounds", "1", "--window", "0.25", "fluid.glass.held"]
    config = Path(os.environ["XDG_CONFIG_HOME"]) / "cursor-fluid/config.effect"
    config.parent.mkdir(parents=True)
    original = b"# preserve this comment and spacing\neffect  = zalgo\nglass_updates = every\n"
    config.write_bytes(original)
    config.chmod(0o600)
    badge = E.state_dir() / "bailed"
    state = E.state_dir() / STATE
    pass_file = E.runtime_dir() / "hyprbro" / f"fx-pass.{t.sig}"
    published = b"blur_fps 30\nblur_hold 0\n"
    pass_file.write_bytes(published)
    opts = ("cursor.no_warps", "decoration.blur.enabled", "decoration.blur.new_optimizations", "decoration.blur.xray")
    before = {name: t.getoption(name) for name in opts}
    workspace = t.monitors()[0]["activeWorkspace"]["name"]

    def effect_drawing():
        data = t.hyprctl("layers", js=True) or {}
        return any(layer["namespace"] == "cursor-fluid" for level in data.get(t.monitor, {}).get("levels", {}).values()
                   for layer in level)

    for kind, sig in (("input", None), ("SIGINT", signal.SIGINT), ("SIGTERM", signal.SIGTERM),
                      ("Bail", None), ("SIGKILL", signal.SIGKILL)):
        with (scratch / f"{kind}.log").open("w") as log, subprocess.Popen(
            live_code, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
        ) as run:
            try:
                until(effect_drawing, seconds=50)
                assert config.read_bytes() == original
                assert json.loads(E.restore_file().read_text())["hooks"] == ["fluid"]
                assert (state / "config/cursor-fluid/config.effect").is_file()
                until(lambda: pass_file.exists() and b"blur_hold 1" in pass_file.read_bytes())
                if kind == "input":
                    subprocess.run([HELPER, "poke", "--count", "1"], env=t.client_env(),
                                   stdout=subprocess.DEVNULL, check=True)
                elif kind == "Bail":
                    badge.touch()
                    subprocess.run([ROOT / "lift/hooks/bail"], check=True)
                else:
                    run.send_signal(sig)
                assert run.wait(timeout=15) == (-signal.SIGKILL if kind == "SIGKILL" else 3)
            finally:
                if run.poll() is None:
                    run.terminate()
        if kind == "SIGKILL":
            until(lambda: not E.restore_file().exists())
        badge.unlink(missing_ok=True)
        until(lambda: not effect_drawing())
        assert config.read_bytes() == original and config.stat().st_mode & 0o777 == 0o600
        assert pass_file.read_bytes() == published
        assert not (state / "config").exists() and not E.restore_file().exists()
        assert {name: t.getoption(name) for name in opts} == before
        assert t.monitors()[0]["activeWorkspace"]["name"] == workspace
        assert not any(c["class"].startswith("lift-") for c in t.clients())
        print(f"ok {kind}: config, pass policy, workspace and options restored", flush=True)


def main():
    parent = Path(os.environ["WAYLAND_DISPLAY"])
    if not parent.is_absolute():
        parent = Path(os.environ["XDG_RUNTIME_DIR"]) / parent
    lock = Path.home() / ".cache/hyprbro/qemu/vm.lock"
    lib = os.environ.get("LIFT_OUTLINE_SO")
    with lock.open("a") as lockfile, tempfile.TemporaryDirectory(prefix="lift-mouse-", dir=sys.argv[1]) as path:
        try:
            fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("nested lock already in use; waiting", flush=True)
            fcntl.flock(lockfile, fcntl.LOCK_EX)
        scratch = Path(path)
        runtime = scratch / "run"
        runtime.mkdir(mode=0o700)
        home = scratch / "home"
        home.mkdir()
        fd = os.open(runtime, os.O_RDONLY | os.O_DIRECTORY)
        stubs = scratch / "stubs"
        stubs.mkdir()
        systemctl = stubs / "systemctl"
        systemctl.write_text("#!/bin/sh\nexit 3\n")
        systemctl.chmod(0o755)
        env = {"HOME": str(home), "PATH": f"{stubs}:/usr/bin:/bin", "LANG": "C.UTF-8", "TMPDIR": str(scratch),
               "XDG_RUNTIME_DIR": f"/proc/{os.getpid()}/fd/{fd}", "XDG_CONFIG_HOME": str(home / ".config"),
               "WAYLAND_DISPLAY": str(parent), "HYPRBRO_ROOT": str(ROOT), "HYPRBRO_NO_LIVE": "1",
               "LIFT_HELPER": str(HELPER), "LIFT_CURSOR_FLUID": str(ROOT / "fluid/cursor-fluid"),
               "USER": os.environ.get("USER", "lift")}
        if lib:
            env["LIFT_OUTLINE_SO"] = lib
        os.environ.clear()
        os.environ.update(env)
        n = nested.NestedRun(workdir=scratch / "nested", plugins=("outline",))
        try:
            t = n.start()
            check_restore(t, scratch)
        except BaseException:
            for log in scratch.glob("*.log"):
                print(log.name, log.read_text()[-1800:], file=sys.stderr)
            raise
        finally:
            n.stop()
            os.close(fd)


if __name__ == "__main__":
    main()
