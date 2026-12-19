"""Sampling and pointer driver for perf.sh, executed in its private session."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
from functools import cache
import os
from pathlib import Path
import re
import select
import signal
import socket
import subprocess
import sys
import time


def clean_compositors(scratch):
    # Called with the VM lock held. Match only this harness's private configs and environment.
    for proc in Path("/proc").iterdir():
        if not proc.name.isdecimal():
            continue
        try:
            with os.fdopen(os.pidfd_open(int(proc.name)), "rb") as pidfd:
                args = (proc / "cmdline").read_bytes().split(b"\0")
                if len(args) < 3 or Path(os.fsdecode(args[0])).name != "Hyprland" or args[1] != b"-c":
                    continue
                config = Path(os.fsdecode(args[2]))
                if not config.is_relative_to(scratch):
                    continue
                parts = config.relative_to(scratch).parts
                if len(parts) != 3 or not parts[0].startswith("run.") or not parts[1].isdecimal() or parts[2] != "test.lua":
                    continue
                if b"HYPRBRO_NO_LIVE=1" not in (proc / "environ").read_bytes().split(b"\0"):
                    continue
                print(f"Stopping leftover benchmark Hyprland (PID {proc.name})", file=sys.stderr)
                signal.pidfd_send_signal(pidfd.fileno(), signal.SIGTERM)
                stopped = select.poll()
                stopped.register(pidfd, select.POLLIN)
                if not stopped.poll(2000):
                    signal.pidfd_send_signal(pidfd.fileno(), signal.SIGKILL)
                if not stopped.poll(2000):
                    raise RuntimeError(f"Leftover benchmark Hyprland did not exit: {proc.name}")
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue


def snapshot(pid):
    proc = Path("/proc") / str(pid)
    stat = (proc / "stat").read_text().rsplit(")", 1)[1].split()
    cpu = (int(stat[11]) + int(stat[12])) / os.sysconf("SC_CLK_TCK")
    engines = {}
    for fd in (proc / "fdinfo").iterdir():
        try:
            fields = dict(line.split(":", 1) for line in fd.read_text().splitlines() if ":" in line)
        except (FileNotFoundError, PermissionError):
            continue
        if "drm-client-id" in fields and "drm-engine-render" in fields:
            client = fields.get("drm-pdev"), fields["drm-client-id"]
            engines[client] = int(fields["drm-engine-render"].split()[0])
    return cpu, engines


def usage(before, after, elapsed):
    cpu_before, gpu_before = before
    cpu_after, gpu_after = after
    common = gpu_before.keys() & gpu_after.keys()
    return {
        "cpu_ms_s": round(1000 * (cpu_after - cpu_before) / elapsed, 2),
        "gpu_ms_s": round(sum(gpu_after[k] - gpu_before[k] for k in common) / elapsed / 1e6, 2) if common else None,
    }


@cache
def nested_ipc():
    runtime = Path(os.environ["XDG_RUNTIME_DIR"])
    if os.environ.get("HYPRBRO_NO_LIVE") != "1" or runtime.resolve() != Path.cwd() / "run":
        raise RuntimeError("Pointer replay requires the private nested runtime")
    return str(runtime / "hypr" / os.environ["HYPRLAND_INSTANCE_SIGNATURE"] / ".socket.sock")


def move(x, y):
    # The same dispatch as hyprctl, without starting a new process for every pointer sample.
    with socket.socket(socket.AF_UNIX) as ipc:
        ipc.settimeout(2)
        ipc.connect(nested_ipc())
        ipc.sendall(f"/dispatch hl.dsp.cursor.move({{ x = {x}, y = {y} }})".encode())
        with ipc.makefile("r") as response:
            reply = response.read(256)
    if reply.strip() != "ok":
        raise RuntimeError(reply)


def drive(seconds, jitter=False, y_center=360):
    start = time.monotonic()
    deadline = start
    moves = 0
    while (now := time.monotonic()) < start + seconds:
        phase = ((now - start) % 1.6) / 0.8
        x = round(170 + 940 * (1 - abs(phase - 1)))
        y = round(y_center + (28 if y_center == 72 else 90) * (phase % 1 - 0.5))
        if jitter:
            x, y = 639 + moves % 3, y_center
        move(x, y)
        moves += 1
        deadline += 1 / 60
        time.sleep(max(0, deadline - time.monotonic()))
    return moves


def verify_output(client, case, output="WLC"):
    """Compare the last rendered scene with a complete redraw of the same frozen buffers."""
    from PIL import Image, ImageChops

    client.send_signal(signal.SIGSTOP)
    try:
        time.sleep(0.15)  # present already submitted buffers and let a deferred blur refresh finish

        def capture(mode):
            shot = Path("shot.ppm")
            shot.unlink(missing_ok=True)
            reply = subprocess.check_output(["hyprctl", "eval", f"hl.plugin.outlinecapture.{mode}({json.dumps(output)})"], text=True)
            assert reply.strip() == "ok", reply
            deadline = time.monotonic() + 2
            while not shot.is_file() and time.monotonic() < deadline:
                time.sleep(0.01)
            name = case.replace("/", ".")
            shot.rename(f"{name}.{mode}.ppm")
            return Image.open(f"{name}.{mode}.ppm")

        with capture("partial") as partial, capture("full") as full:
            difference = ImageChops.difference(partial, full)
            box = difference.getbbox()
            worst = max(high for _, high in difference.getextrema())
            tolerance = int(os.environ.get("PERF_PARITY_TOLERANCE", "0"))
            if worst > tolerance:
                pixels = sum(any(rgb) for rgb in zip(*[iter(difference.tobytes())] * 3))
                raise RuntimeError(f"{case}: {pixels} pixels differ in {box} after a full redraw (max channel difference {worst})")
            print(f"{case}: partial and full max RGB difference {worst} (tolerance {tolerance})", file=sys.stderr)
    finally:
        client.send_signal(signal.SIGCONT)


def verify_crossings(client, case, bar):
    if bar:
        x, edge = 640, 56
    else:
        tile = next(window for window in json.loads(Path("clients.json").read_text())
                    if window["class"] == "outline-test-window")
        x = tile["at"][0] + tile["size"][0] // 2
        edge = tile["at"][1]
        if edge < 2:
            raise RuntimeError("The tile needs a gap above it for a wallpaper crossing")

    outside, inside = max(0, edge - 7), edge + 40
    if bar:
        outside, inside = edge + 40, edge - 7
    for name, start, end in (("enter", outside, inside), ("exit", inside, outside)):
        move(x, start)
        for step in range(1, 13):
            move(x, round(start + (end - start) * step / 12))
            time.sleep(1 / 60)
        verify_output(client, f"{case}.{name}")


def frames(log):
    callbacks = set()
    done = 0
    for line in log.splitlines():
        match = re.search(r"\.frame\(new id wl_callback#(\d+)\)", line)
        if match:
            callbacks.add(match[1])
        match = re.search(r"wl_callback#(\d+)\.done\(", line)
        if match and match[1] in callbacks:
            callbacks.remove(match[1])
            done += 1
    return done


def damage_without_blur(events):
    samples = []
    pending = None
    rebuilt = False
    for event in events.splitlines():
        if event.startswith(b"perf pending "):
            pending = int(event.removeprefix(b"perf pending "))
            rebuilt = False
        elif event == b"perf blur rebuilt":
            rebuilt = True
        elif event == b"perf rendered" and pending is not None:
            if not rebuilt:
                samples.append(pending)
            pending = None
    return round(sum(samples) / len(samples)) if samples else None


def run():
    comp, binary, base_config, variant = sys.argv[1:]
    monitors = {mon["name"]: mon for mon in json.loads(Path("monitors.json").read_text())}
    monitor = monitors["WLC"]
    second = monitors.get("WLC2")
    assert (monitor["name"], monitor["width"], monitor["height"], monitor["scale"]) == ("WLC", 1920, 1080, float(os.environ["PERF_SCALE"])), monitor
    floating = os.environ["PERF_TILED"] == "0"
    assert any(window["class"] == "outline-test-window" and window["floating"] == floating
               for window in json.loads(Path("clients.json").read_text()))
    if second:
        assert any(window["class"] == "outline-test-window" and window["monitor"] == second["id"]
                   for window in json.loads(Path("clients.json").read_text()))
    assert not Path("configerrors").read_text().strip(), Path("configerrors").read_text()
    assert "hypr-outline" in Path("plugins").read_text(), Path("plugins").read_text()
    assert "bool: true" in Path("blur").read_text(), Path("blur").read_text()
    bar = os.environ["PERF_BAR"]
    y_center = {"0": 360, "1": 72, "2": 590}[bar]
    verify = os.environ["PERF_VERIFY"] == "1"
    record = os.environ["PERF_RECORD"] == "1"
    if bar != "0":
        assert "outline-test-bar" in Path("layers.json").read_text(), Path("layers.json").read_text()

    scenarios = os.environ["PERF_CASES"].split() or ("none", "plasma", "hellfire", "adhd/rest", "adhd/swipe")
    seconds = float(os.environ["PERF_SECONDS"])
    fps = os.environ.get("PERF_FPS")
    default_glass_updates = os.environ.get("PERF_GLASS_UPDATES")
    lifetime = Path(__file__).with_name("child.sh")
    cursor_theme = "default"
    for scenario in scenarios:
        workload, _, selected_policy = scenario.partition(":")
        case, _, rate = workload.partition("@")
        glass_updates = selected_policy or default_glass_updates
        if selected_policy and selected_policy not in ("every", "paced", "held"):
            raise ValueError(f"Unknown glass policy in {scenario}")
        effect = case.partition("/")[0]
        pilot = case.endswith("/pilot")
        resting = case.endswith("/rest") or pilot
        theme = "outline-perf" if resting and os.environ.get("XCURSOR_PATH") else "default"
        if theme != cursor_theme:
            subprocess.run(["hyprctl", "setcursor", theme, "32"], stdout=subprocess.DEVNULL, check=True)
            cursor_theme = theme
        config = Path(os.environ["XDG_CONFIG_HOME"]) / "cursor-fluid/config"
        override = "hellfire.pilot = 0.1\n" if case == "hellfire/pilot" else ""
        if glass_updates:
            override += f"glass_updates = {glass_updates}\n"
        if fps:
            override += f"fps = {int(fps)}\n"
        if rate:
            override += f"covered_fps = {int(rate)}\n"
        if verify and effect == "zalgo":
            # A frozen client leaves the compositor's datamosh history live across both captures.
            override += "zalgo.reduce_flashing = on\nzalgo.bursts = 0\nzalgo.drag = 0\n"
        config.write_text(Path(base_config).read_text() + f"\neffect = {effect}\n" + override)
        stem = scenario.replace("/", ".")
        log_path = Path(stem + ".wayland")
        with log_path.open("wb") as log:
            client = subprocess.Popen(
                [lifetime, str(os.getpid()), binary],
                stdout=log, stderr=log, env=os.environ | {"WAYLAND_DEBUG": "client", "OUTLINE_CHILD_SIGNAL": "KILL"},
            )
            recorder = None
            try:
                time.sleep(0.25)
                drive(1.6, y_center=y_center)
                if case == "adhd/jitter" or resting:
                    move(640, y_center)
                if resting or case == "adhd/jitter":
                    time.sleep(6.5 if pilot else 2.5)
                if record:
                    recorder = subprocess.Popen([
                        lifetime, str(os.getpid()), "nice", "-n", "10", "wf-recorder", "-o", "WLC", "-r", "60",
                        "-c", "libx264", "-p", "preset=ultrafast", "-p", "threads=2", "-f", stem + ".mp4",
                    ])
                    time.sleep(0.25)
                frame_log = Path("compositor.log")
                frame_start = frame_log.stat().st_size
                start_offset = log_path.stat().st_size
                start_comp, start_client = snapshot(comp), snapshot(client.pid)
                start = time.monotonic()
                host_load = os.getloadavg()[0]
                if resting:
                    time.sleep(seconds)
                    moves = 0
                else:
                    moves = drive(seconds, jitter=case == "adhd/jitter", y_center=y_center)
                elapsed = time.monotonic() - start
                end_comp, end_client = snapshot(comp), snapshot(client.pid)
                end_offset = log_path.stat().st_size
                with log_path.open("rb") as protocol_log:
                    protocol_log.seek(start_offset)
                    count = frames(protocol_log.read(end_offset - start_offset).decode(errors="replace"))
                with frame_log.open("rb") as compositor_log:
                    compositor_log.seek(frame_start)
                    events = compositor_log.read()
                damage = [int(value) for value in re.findall(rb"^perf pending (\d+)$", events, re.MULTILINE)]
                compositor = usage(start_comp, end_comp, elapsed)
                presented = events.count(b"perf presented\n")
                gpu = compositor["gpu_ms_s"]
                print(json.dumps({
                    "variant": variant,
                    "case": case,
                    "glass_updates": glass_updates or "auto",
                    "effect_fps": int(fps) if fps else None,
                    "covered_fps": int(rate) if rate else None,
                    "seconds": round(elapsed, 3),
                    "moves": moves,
                    "effect_frame_callbacks": count,
                    "compositor_rendered": events.count(b"perf rendered\n"),
                    "compositor_presented": presented,
                    "pending_damage_px_per_frame": round(sum(damage) / len(damage)) if damage else None,
                    "pending_damage_px_without_blur_rebuild": damage_without_blur(events),
                    "pending_full_damage_frames": damage.count(monitor["width"] * monitor["height"]),
                    "blur_rebuilds": events.count(b"perf blur rebuilt\n"),
                    "regional_blur_rebuilds": events.count(b"perf regional blur rebuilt\n"),
                    "host_load_1m": host_load,
                    "compositor_gpu_ms_per_present": round(gpu * elapsed / presented, 3) if gpu is not None and presented else None,
                    "compositor": compositor,
                    "fluid": usage(start_client, end_client, elapsed),
                }), flush=True)
                if verify and theme == "default":  # the animated cursor can change between captures
                    verify_output(client, scenario)
                    if os.environ.get("PERF_PARITY_CROSS") == "1":
                        verify_crossings(client, scenario, bar != "0")
                    if second:
                        for x in range(second["x"] - 120, second["x"] + 221, 20):
                            move(x, y_center)
                            time.sleep(1 / 60)
                        verify_output(client, scenario + ".primary", "WLC")
                        verify_output(client, scenario + ".secondary", "WLC2")
                if scenario == scenarios[0] and not record:
                    subprocess.run(["grim", "-o", "WLC", "scene.png"], check=True)
            finally:
                if recorder and recorder.poll() is None:
                    recorder.send_signal(signal.SIGINT)
                    try:
                        recorder.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        recorder.kill()
                        recorder.wait()
                if client.poll() is None:
                    client.terminate()
                client.wait(timeout=5)
            if record and not Path(stem + ".mp4").is_file():
                raise RuntimeError(f"wf-recorder did not record {scenario}")
            time.sleep(0.2)


if __name__ == "__main__":
    if sys.argv[1] == "clean":
        clean_compositors(Path(sys.argv[2]))
    else:
        run()
