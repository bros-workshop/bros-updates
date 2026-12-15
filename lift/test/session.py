"""Exercise the takeover in a private nested Hyprland with synthetic GPU and service state.

Run with --instance signature, an isolated HOME/XDG environment, LIFT_HELPER, and a
dedicated 1920x1080 headless output. Never runs on a display attached to a physical backend.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lift/lib"))

from lift import cli, env as E, probes as P, quiet, target


class Counter:
    name = "fixture"

    def begin(self):
        return None

    def end(self, _):
        return {"_procs": {}, "sample_marker": os.getpid()}

    def snapshot(self):
        return {}

    def delta(self, *_):
        base = E.state_dir() / "fixture"
        if (base / "service-active").exists():
            return {101: {"comm": "cursor-fluid", "gfx_ms_s": 10.0}}
        if (base / "busy-app").exists():
            return {102: {"comm": "kitty", "gfx_ms_s": 12.0}}
        return {}


class Probes:
    def __init__(self, *_):
        fixture = E.state_dir() / "fixture"
        self.h = P.Host(fixture / "sys", fixture / "proc")
        self.cpu = self.drm = Counter()
        self.active = [self.cpu]

    def detect(self):
        return {"fdinfo": {"available": True}}


def wait_for(condition, seconds=30):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if value := condition():
            return value
        time.sleep(0.05)
    raise AssertionError(f"timed out at {condition.__name__}")


def client(sig, args):
    # --instance normally skips user services. This fixture invokes quieting through
    # a stub limited to the scratch directory, while still targeting only the nested instance.
    P.ProbeSet = Probes
    pause = quiet.pause

    def pause_fixtures(t):
        t.manage_services = True
        pause(t)

    quiet.pause = pause_fixtures
    return cli.main(["--instance", sig, "--yes", *args])


def exercise(sig):
    E.require_sane_env()
    assert E.runtime_dir().resolve().is_relative_to(E.home().parent.resolve())
    assert not E.runtime_dir().resolve().is_relative_to("/run/user")
    helper = os.environ["LIFT_HELPER"]
    info = target.instance_info(sig)
    t = target.Live(sig, wl=info["wl_socket"], pid=info["pid"])
    monitors = t.monitors()
    assert len(monitors) == 1 and monitors[0]["hardwareDetails"]["backend"] == "headless", monitors
    assert not os.environ.get("DBUS_SESSION_BUS_ADDRESS"), "use a clean environment"
    fixture = E.state_dir() / "fixture"
    fixture.mkdir(parents=True)
    active = fixture / "service-active"
    active.touch()
    stubs = fixture / "bin"
    stubs.mkdir()
    stub = stubs / "systemctl"
    stub.write_text(
        "#!/bin/sh\n"
        "[ \"$1\" = --user ] || exit 99\n"
        "state=$(dirname \"$0\")/../service-active\n"
        "[ \"$3\" = cursor-fluid.service ] || { echo inactive; exit 3; }\n"
        "case \"$2\" in\n"
        "  is-active) if [ -f \"$state\" ]; then echo active; else echo inactive; exit 3; fi ;;\n"
        "  stop) rm -f \"$state\" ;;\n"
        "  start) touch \"$state\" ;;\n"
        "  *) exit 99 ;;\n"
        "esac\n"
    )
    stub.chmod(0o755)
    os.environ["PATH"] = f"{stubs}:{os.environ['PATH']}"
    workspace = lambda: t.monitors()[0]["activeWorkspace"]["name"]
    before = workspace(), t.getoption("animations.enabled")[0], t.getoption("cursor.inactive_timeout")[0]
    assert before[1], before
    log = fixture / "live.log"
    children = []

    def start(*args):
        with log.open("a") as out:
            proc = subprocess.Popen([sys.executable, "-IB", __file__, "client", sig, *args],
                                    stdout=out, stderr=out, stdin=subprocess.DEVNULL)
        children.append(proc)
        return proc

    def checkpoint():
        return E.read_json(cli.checkpoint_path(), {})

    def first_pair():
        history = checkpoint().get("records", {}).get("null", [])
        return history[0] if history else None

    def in_measurement():
        return workspace() == "lift" and not active.exists() and t.getoption("animations.enabled") == (0, True)

    def restored():
        return not E.restore_file().exists() and active.exists() and (
            workspace(), t.getoption("animations.enabled")[0], t.getoption("cursor.inactive_timeout")[0]
        ) == before and not any(c["class"].startswith("lift-") for c in t.clients())

    try:
        paused = start("--window", "0.25", "null")
        wait_for(in_measurement)
        saved = wait_for(first_pair)
        subprocess.run([helper, "poke", "--count", "2"], env=t.client_env(), check=True, stdout=subprocess.DEVNULL)
        assert paused.wait(timeout=15) == 3, log.read_text()
        wait_for(restored)
        assert checkpoint()["run"]["provisional"]
        assert not E.gains_file().exists(), "partial data replaced the completed gains"
        assert first_pair() == saved
        print("PASS stock effects quieted before the gate, input pauses, samples saved and desktop restored", flush=True)

        crashed = start("resume")
        wait_for(in_measurement)
        crashed.kill()
        assert crashed.wait(timeout=10) == -signal.SIGKILL
        wait_for(restored)
        assert first_pair() == saved
        print("PASS SIGKILL automatically restores options, workspace and service and keeps the saved pair", flush=True)

        busy = fixture / "busy-app"
        busy.touch()
        refused = start("resume")
        assert refused.wait(timeout=24) == 3, log.read_text()
        assert "kitty" in log.read_text(), log.read_text()
        wait_for(restored)
        assert first_pair() == saved
        print("PASS busy app named after quieting, run pauses by default", flush=True)

        resumed = start("--force", "resume")
        assert resumed.wait(timeout=35) == 0, log.read_text()
        assert not cli.checkpoint_path().exists()
        wait_for(restored)
        raw, = (E.runs_dir() / "runs").glob("*.json")
        run = json.loads(raw.read_text())
        windows = run["scenarios"]["null"]["windows"]
        assert [w["m"]["sample_marker"] for w in windows] == [paused.pid] * 2 + [resumed.pid] * 2, windows
        assert run["provisional"] and "Continued while other apps were busy" in run["provisional_why"]
        print("PASS resume reuses the first complete pair and measures only the remainder", flush=True)

        E.write_json(E.restore_file(), {"boot_id": "previous-boot", "sig": sig, "options": {"animations.enabled": False},
                                        "monitor": t.monitor, "workspace": "name:wrong-workspace",
                                        "services": ["cursor-fluid.service"]}, durable=True)
        assert cli.recover_live() == 0
        wait_for(restored)
        print("PASS a previous boot's journal cannot replay desktop changes", flush=True)
    finally:
        for p in children:
            if p.poll() is None:
                p.terminate()
                p.wait(timeout=15)


if __name__ == "__main__":
    if sys.argv[1] == "client":
        sys.exit(client(sys.argv[2], sys.argv[3:]))
    exercise(sys.argv[1])
