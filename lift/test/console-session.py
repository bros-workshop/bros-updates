"""Capture the production Lift console in a disposable nested session with synthetic sensors."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import pty
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lift/lib"))

from lift import cli, env as E, probes as P, target

DELTAS = {"border": .32, "border-30fps": .52, "glow": .64, "shadow": .40, "blur": .95,
          "look": 1.05, "plasma": 1.55, "window-fx": 2.1}
DRIFT = (0.0, .01, -.012, .007, .005, -.009)


class FixtureSensors:
    name = "battery"

    def __init__(self, *_):
        out = Path(os.environ["XDG_STATE_HOME"])
        self.trace = out / "console.trace"
        self.samples = out / "sample-commits.log"
        self.h = P.Host(out / "sys", out / "proc")
        pack = self.h.sys / "class/power_supply/BAT0"
        pack.mkdir(parents=True, exist_ok=True)
        for name, value in {"type": "Battery", "status": "Discharging", "energy_now": "50000000"}.items():
            (pack / name).write_text(value)
        self.cpu = self.drm = self
        self.active = [self]
        self.window = -1
        self.by_stage = {}
        self.desktop = os.environ.get("LIFT_FIXTURE") == "standard"

    def detect(self):
        return {"fdinfo": {"available": True, "drivers": ["i915", "nvidia-drm"]},
                "battery": {"available": True},
                "nvidia": {"available": True, "gpus": ["0000:01:00.0 (nvidia, fixture)"]}}

    def commits(self):
        try:
            return self.trace.read_bytes().count(b".commit()")
        except FileNotFoundError:
            return 0

    def begin(self):
        self.window += 1
        resume = E.read_json(cli.checkpoint_path(), {})
        completed = resume.get("run", {}).get("scenarios", {})
        sid = next((sid for sid in resume.get("ids", ()) if sid not in completed), "idle")
        if self.window == 0:
            sid = "preflight"
        call = self.by_stage.get(sid, 0)
        self.by_stage[sid] = call + 1
        # The normal Runner drives and validates each real scene. The probe feeds its A/A and
        # alternating A/B windows synthetic battery readings, with repeatable sample variation.
        effect = DELTAS.get(sid, .65) if sid not in ("preflight", "null", "idle") and call % 4 in (1, 2) else 0
        variation = {"border": .6, "look": 1.35, "plasma": 2.2, "window-fx": 3.5}.get(sid, 1)
        watts = 7.25 + DRIFT[call % len(DRIFT)] * variation + effect
        return sid, self.commits(), watts

    def end(self, state):
        sid, before, watts = state
        after = self.commits()
        with self.samples.open("a") as f:
            f.write(f"{sid} console commits {before} to {after}\n")
        assert before == after, f"console redrew during a {sid} sample"
        if self.desktop:
            return {"battery_w": watts}
        return {"battery_w": watts, "dgpu_awake": 1.0, "nvidia_w": 11.2}

    def snapshot(self):
        return {}

    def delta(self, *_):
        if self.desktop and self.window == 0:
            return {50: {"comm": "kitty", "gfx_ms_s": 9.5}, 51: {"comm": "firefox", "gfx_ms_s": 6.0}}
        return {}


class Cpu:
    def begin(self):
        return None

    def end(self, _):
        return {"_procs": {}}


def wait_for(test, timeout=100):
    ends = time.monotonic() + timeout
    while time.monotonic() < ends:
        if result := test():
            return result
        time.sleep(.04)
    raise RuntimeError("Timed out waiting for the isolated console")


def verify_target(sig):
    E.require_sane_env()
    assert E.runtime_dir().resolve().is_relative_to(E.home().parent.resolve())
    assert not os.environ.get("DBUS_SESSION_BUS_ADDRESS")
    assert not E.runtime_dir().resolve().is_relative_to("/run/user")
    info = target.instance_info(sig)
    assert info["wl_socket"] == os.environ["WAYLAND_DISPLAY"]
    t = target.Live(sig, wl=info["wl_socket"], pid=info["pid"])
    outputs = t.monitors()
    assert len(outputs) == 1 and outputs[0]["hardwareDetails"]["backend"] == "headless", outputs
    t.monitor = outputs[0]["name"]
    return t


def client(sig, args):
    verify_target(sig)
    P.context = lambda host: {"ac": False}
    class Probes(FixtureSensors):
        def __init__(self, *args):
            super().__init__(*args)
            self.cpu = Cpu()
    P.ProbeSet = Probes
    return cli.main(["--instance", sig, *args])


def exercise(sig, kind, folder):
    t = verify_target(sig)
    folder.mkdir(exist_ok=True)
    trace = Path(os.environ["XDG_STATE_HOME"]) / "console.trace"
    trace.parent.mkdir(parents=True, exist_ok=True)
    for path in (trace, cli.checkpoint_path()):
        assert not path.exists(), "use an empty state directory"
    log = folder / f"{kind}.log"
    env = os.environ | {"LIFT_FIXTURE": kind}
    args = [] if kind == "standard" else ["deep", "--rounds", "2", "--window", "0.35"]
    master, slave = pty.openpty()
    with log.open("w") as out:
        p = subprocess.Popen([sys.executable, "-IB", __file__, "client", sig, *args], stdin=slave,
                             stdout=out, stderr=out, env=env)
    os.close(slave)

    def key(name):
        subprocess.run([os.environ["LIFT_WTYPE"], "-s", "200", "-k", name], env=t.client_env(), check=True)

    def photo(name):
        subprocess.run(["grim", "-o", t.monitor, str(folder / f"{name}.png")], env=t.client_env(), check=True)

    def running_console():
        return any(layer["namespace"] == "hyprbro-lift" for group in t.hyprctl("layers", js=True)[t.monitor]["levels"].values()
                   for layer in group)

    def log_has(text):
        assert p.poll() is None, log.read_text()
        return text in log.read_text()

    # A real desktop has its keyboard before Lift starts. Each key() brings a new one, which would wake a deaf console.
    keyboard = subprocess.Popen([os.environ["LIFT_WTYPE"], "-s", "3600000"], env=t.client_env())
    try:
        wait_for(lambda: log_has("[y/N]"))
        subprocess.run([os.environ["LIFT_HELPER"], "poke", "--count", "1"], env=t.client_env(),
                       stdout=subprocess.DEVNULL, check=True)
        os.write(master, b"y\n")
        if kind == "standard":
            wait_for(lambda: log_has("Apps are still busy."))
            wait_for(running_console)
            time.sleep(.5)
            assert b".get_keyboard(" in trace.read_bytes(), "the console never asked for the keyboard"
            photo("standard-busy")
            key("Return")
            for sid in ("null", "border", "look", "plasma", "window-fx"):
                wait_for(lambda: log_has(f"lift: {sid} ..."))
                time.sleep(.30)
                photo(f"standard-{sid}")
            wait_for(lambda: log_has("lift: run saved:"))
            time.sleep(.65)
            photo("standard-done")
            key("Return")
            assert p.wait(timeout=15) == 0, log.read_text()
            run_file, = (E.runs_dir() / "runs").glob("*.json")
            run = json.loads(run_file.read_text())
            assert all(not run["scenarios"][sid].get("skipped") for sid in ("null", "border", "look", "plasma", "window-fx")), run
            print("PASS all five standard stages measured and the production console accepted both Enter choices.")
        else:
            wait_for(lambda: log_has("lift: border-30fps ..."), timeout=150)
            time.sleep(.32)
            photo("deep-small-midrun")
            wait_for(lambda: log_has("lift: glow ..."), timeout=150)
            time.sleep(.32)
            photo("deep-small-later")
            time.sleep(2)
            subprocess.run([os.environ["LIFT_HELPER"], "poke", "--count", "2"], env=t.client_env(),
                           stdout=subprocess.DEVNULL, check=True)
            wait_for(lambda: log_has("Lift paused."))
            time.sleep(.65)
            subprocess.run([os.environ["LIFT_HELPER"], "poke", "--count", "1"], env=t.client_env(),
                           stdout=subprocess.DEVNULL, check=True)
            time.sleep(.3)
            photo("deep-small-paused")
            key("Down")
            time.sleep(.35)
            photo("deep-small-browsed")
            key("Escape")
            assert p.wait(timeout=15) == 3, log.read_text()
            print("PASS the long Deep Lift list and paused state rendered on the small output.")
        assert not running_console() and not E.restore_file().exists()
        samples = trace.with_name("sample-commits.log").read_text().splitlines()
        assert len(samples) >= 10
        print(f"PASS zero console surface commits during all {len(samples)} instrumented samples.")
    finally:
        keyboard.kill()
        keyboard.wait()
        os.close(master)
        if p.poll() is None:
            p.terminate()
            p.wait(timeout=15)


if __name__ == "__main__":
    if sys.argv[1] == "client":
        sys.exit(client(sys.argv[2], sys.argv[3:]))
    exercise(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
