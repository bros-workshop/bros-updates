"""The real window path, on a HOST compositor of the test's own (never the live desktop): a nested Hyprland with a
headless output plays "your desktop"; `bro show off` runs against it like it would against yours, so the stage
window appears there, goes fullscreen on the focused workspace and takes focus. Then focus moves to another window
and the show must end ("focus"), with the host's settings untouched and no stage process left.

    python3 -I showoff/test/host_run.py OUTDIR        (from test/stage.sh: throwaway HOME, vm.lock held)
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from showoff import stage as stagemod  # noqa: E402

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
COMP = Path(__file__).resolve().parents[1]
host = stagemod.Stage(size=(1280, 720), headless=True, run_dir=out / "host")
host.home = out / "host-home"
fails = []
try:
    host.start()
    e = host.client_env()
    other = out / "other.qml"
    other.write_text('import QtQuick\nimport Quickshell\nShellRoot { FloatingWindow { title: "other-app"; color: "#203040"; '
                     'implicitWidth: 400; implicitHeight: 300 } }\n')
    host.spawn(["qs", "-p", str(other)])
    time.sleep(1.2)
    before = host.ctl("-j", "getoption", "general:gaps_out")
    show_env = {k: v for k, v in os.environ.items()}
    show_env.update(WAYLAND_DISPLAY=host.wl, HYPRLAND_INSTANCE_SIGNATURE=host.sig)
    log = open(out / "show.out", "w")
    show = subprocess.Popen([str(COMP / "bin" / "bro-show"), "off", "--short"], env=show_env, stdout=log, stderr=subprocess.STDOUT)
    seen = None
    for _ in range(100):
        time.sleep(0.1)
        for c in host.clients():
            if c.get("fullscreen") and c["workspace"]["id"] == json.loads(host.ctl("-j", "activeworkspace"))["id"]:
                seen = c
        if seen:
            break
    if not seen:
        fails.append("the stage window never went fullscreen on the active workspace")
    else:
        act = json.loads(host.ctl("-j", "activewindow"))
        if act.get("address") != seen["address"]:
            fails.append("the stage window did not get focus")
    for i, t in enumerate((3.0, 7.0, 12.0)):
        time.sleep(t - (0 if i == 0 else (3.0 if i == 1 else 7.0)))
        host.capture(out / f"host-{t:04.1f}s.png")
    host.dispatch('hl.dsp.focus({ window = "title:^(other-app)$" })')
    t0 = time.monotonic()
    try:
        show.wait(timeout=8)
    except subprocess.TimeoutExpired:
        fails.append("the show kept running after the stage lost focus")
        show.terminate()
        show.wait()
    ended = time.monotonic() - t0
    text = (out / "show.out").read_text()
    if "Show's over" not in text:
        fails.append(f"unexpected goodbye: {text.strip()[-200:]}")
    time.sleep(0.5)
    left = [c for c in host.clients() if c.get("pid") != host.children[0].pid]
    if left:
        fails.append(f"windows left on the host: {[c['title'] for c in left]}")
    if host.ctl("-j", "getoption", "general:gaps_out") != before:
        fails.append("the host's settings changed")
    stage_cfg = str(Path(os.environ["HOME"]) / ".cache/hyprbro/showoff/run/stage.lua")
    if subprocess.run(["pgrep", "-f", stage_cfg], capture_output=True).stdout.strip():
        fails.append("a stage process survived")
    res = {"fullscreen": bool(seen), "ended_after_focus_s": round(ended, 2), "rc": show.returncode, "fails": fails}
    (out / "host-result.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res))
finally:
    host.stop()
sys.exit(1 if fails else 0)
