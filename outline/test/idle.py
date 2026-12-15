"""Measure or record parked effects in perf.sh's private compositor."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import os
from pathlib import Path
import re
import runpy
import signal
import subprocess
import sys
import time


def record(lifetime, name):
    recorder = subprocess.Popen([
        lifetime, str(os.getpid()), "nice", "-n", "10", "wf-recorder", "-o", "WLC", "-r", "30",
        "-c", "libx264", "-p", "preset=ultrafast", "-p", "threads=2", "-f", name,
    ])
    try:
        time.sleep(5)
    finally:
        if recorder.poll() is None:
            recorder.send_signal(signal.SIGINT)
            try:
                recorder.wait(timeout=5)
            except subprocess.TimeoutExpired:
                recorder.kill()
                recorder.wait()
    if recorder.returncode or not Path(name).is_file():
        raise RuntimeError(f"Failed to record {name}")


def run():
    if os.environ.get("HYPRBRO_NO_LIVE") != "1" or not Path("monitors.json").is_file():
        raise RuntimeError("Use perf.sh to launch the private nested display")
    compositor, binary, defaults, variant = sys.argv[1:]
    compositor = int(compositor)
    mode = os.environ["PERF_IDLE"]
    if mode not in ("measure", "clips", "owner", "trace"):
        raise ValueError("PERF_IDLE expects measure, clips, owner or trace")
    tools = runpy.run_path(str(Path(__file__).with_name("perf.py")))
    snapshot, usage = tools["snapshot"], tools["usage"]
    move, drive = tools["move"], tools["drive"]
    lifetime = str(Path(__file__).with_name("child.sh"))
    bar = os.environ["PERF_BAR"] == "1"
    y = 72 if bar else 360
    if mode != "clips":
        subprocess.run(["hyprctl", "setcursor", "outline-perf", "32"], check=True, stdout=subprocess.DEVNULL)
    config = Path(os.environ["XDG_CONFIG_HOME"]) / "cursor-fluid/config"
    frame_log = Path("compositor.log")
    defaults = Path(defaults).read_text()
    cases = os.environ["PERF_CASES"].split()
    if not cases or not set(cases) <= {"none", "plasma/rest", "hellfire/pilot", "hellfire/rest", "zalgo/rest", "adhd/rest"}:
        raise ValueError("Set PERF_CASES to none or a parked Plasma, Hellfire, Zalgo or ADHD case")

    for case in cases:
        effect = case.split("/")[0]
        extra = "\nidle_seconds = 25\n" if effect == "adhd" else ""
        if case == "hellfire/pilot":
            extra = "\nhellfire.pilot = 0.1\n"
        elif case == "hellfire/rest":
            extra = "\nhellfire.pilot = 0\n"

        def write_config(policy, rate):
            temp = config.with_suffix(".next")
            temp.write_text(defaults + f"\neffect = {effect}\nsend_level = full-send\nglass_updates = {policy}\nglass_idle_fps = {rate}\n" + extra)
            temp.replace(config)

        # Zalgo changes from its turning phase to its shimmer near the one-minute mark.
        # Give each owner measurement a fresh instance at the same age.
        owner_zalgo = mode == "owner" and effect == "zalgo"
        owner_policy = "held" if variant == "b" else "auto"
        write_config(owner_policy if owner_zalgo else "every", 2)
        process = subprocess.Popen([lifetime, str(os.getpid()), binary],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   env=os.environ | {"OUTLINE_CHILD_SIGNAL": "KILL"})
        try:
            time.sleep(.3)
            drive(1.6, y_center=y)
            move(640, y)
            parked = time.monotonic()
            ages = (9,)
            if case == "plasma/rest":
                ages = (12,)
            if effect == "zalgo" and mode != "clips":
                ages = (60, 180) if mode == "measure" else (60,)
            for age in ages:
                time.sleep(max(0, parked + age - time.monotonic()))
                if owner_zalgo:
                    policies = ((owner_policy, 2),)
                elif mode == "owner":
                    policies = (("auto", 2), ("held", 2))
                    if variant == "b":
                        policies = policies[::-1]
                elif mode in ("measure", "trace"):
                    policies = (("every", 2), ("auto" if mode == "trace" else "paced", 2), ("held", 2))
                else:
                    policies = (("paced", 1), ("paced", 2), ("paced", 5), ("held", 2))
                for policy, rate in policies:
                    write_config(policy, rate)
                    policy_set_ms = round(time.monotonic() * 1000)
                    process.send_signal(signal.SIGHUP)
                    time.sleep(.85)
                    if mode == "clips":
                        name = f"{case.replace('/', '.')}.{policy}{rate if policy == 'paced' else ''}.mp4"
                        record(lifetime, name)
                        continue
                    if effect in ("none", "plasma"):
                        monitors = json.loads(subprocess.check_output(["hyprctl", "layers", "-j"]))
                        if any(layer["namespace"] == "cursor-fluid" for monitor in monitors.values()
                               for layers in monitor["levels"].values() for layer in layers):
                            raise RuntimeError(f"{case} still has an effect layer while parked")
                    offset = frame_log.stat().st_size
                    before = snapshot(compositor)
                    start = time.monotonic()
                    time.sleep(float(os.environ["PERF_SECONDS"]))
                    elapsed = time.monotonic() - start
                    gpu = usage(before, snapshot(compositor), elapsed)["gpu_ms_s"]
                    with frame_log.open("rb") as log:
                        log.seek(offset)
                        events = log.read()
                    damage = [int(px) for px in re.findall(rb"^perf pending (\d+)$", events, re.MULTILINE)]
                    rebuilds = events.count(b"perf blur rebuilt\n")
                    print(json.dumps({
                        "variant": variant, "scene": "bar" if bar else "tile", "case": case, "target_age_s": age,
                        "start_age_s": round(start - parked, 1), "policy": policy, "idle_fps": rate,
                        "policy_set_ms": policy_set_ms, "sample_start_ms": round(start * 1000),
                        "seconds": round(elapsed, 3), "rebuilds": rebuilds, "rebuilds_per_s": round(rebuilds / elapsed, 2),
                        "pending_px_per_frame": round(sum(damage) / len(damage)) if damage else None,
                        "presented": events.count(b"perf presented\n"), "compositor_gpu_ms_per_s": gpu,
                    }), flush=True)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


if __name__ == "__main__":
    run()
