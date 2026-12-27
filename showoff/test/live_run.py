"""The NEW show through `bro show off`, short, on a HOST compositor of the test's own (never the live desktop).

    python3 -I showoff/test/live_run.py OUTDIR        (from test/run.sh: throwaway HOME, vm.lock held)

A nested compositor plays the host desktop. The actual bundled score is muted.
Exercise the presenter, an interrupt and the missing-stage cards.
Skips (exit 0, one line) when the mixer cannot be built here or ffmpeg is missing.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

COMP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(COMP / "lib"))
from showoff import assets, stage as stagemod  # noqa: E402

out = Path(sys.argv[1]).resolve()
out.mkdir(parents=True, exist_ok=True)
BARS = "1-22"
fails: list[str] = []
res: dict = {}


def skip(why: str) -> None:
    print(json.dumps({"skipped": why}))
    sys.exit(0)


if not shutil.which("ffmpeg"):
    skip("ffmpeg is not installed")
build = out / "build"
r = subprocess.run(["make", "-s", "-C", str(COMP), f"BUILD={build}", "build", "tools"], capture_output=True, text=True, timeout=600)
if r.returncode != 0 or not (build / "hypr-showoff-mixer.so").is_file():
    (out / "build.log").write_text(r.stdout + r.stderr)
    skip(f"the mixer could not be built here (log: {out / 'build.log'})")

src = COMP / "media"
manifest = COMP / "assets.manifest"
secs = 44

host = stagemod.Stage(size=(1280, 720), headless=True, run_dir=out / "host")
host.home = out / "host-home"
run = Path(os.environ["HOME"]) / ".cache/hyprbro/showoff/run"


def show_memory(pid: int) -> float:
    """MiB in this show's process tree, excluding the test host and shared graphics buffers."""
    def size(value: str) -> float:
        count, *unit = value.split()
        return int(count) * {"B": 1/1024, "KiB": 1, "MiB": 1024, "GiB": 1024**2}[unit[0] if unit else "KiB"]

    todo = [Path("/proc") / str(pid)]
    clients = set()
    kib = 0.
    while todo:
        proc = todo.pop()
        try:
            for children in proc.glob("task/*/children"):
                todo.extend(Path("/proc") / child for child in children.read_text().split())
            for line in (proc / "smaps_rollup").read_text().splitlines():
                if line.startswith("Pss_Anon:"):
                    kib += int(line.split()[1])
            for fd in (proc / "fd").iterdir():
                try:
                    if "renderD" not in os.readlink(fd):
                        continue
                    fields = dict(line.split(":", 1) for line in (proc / "fdinfo" / fd.name).read_text().splitlines()
                                  if line.startswith("drm-"))
                except OSError:
                    continue
                client = fields.get("drm-client-id")
                if not client or client in clients:
                    continue
                clients.add(client)
                kib += max(0, size(fields.get("drm-resident-system0", "0")) - size(fields.get("drm-shared-system0", "0")))
        except OSError:
            continue  # a helper finished between samples
    return kib / 1024


def play(tag: str, extra: dict, key_at: float | None = None, bars: str = BARS) -> dict:
    e = dict(os.environ)
    # The film shares the login shader cache between stages. Give this
    # test its own shared cache inside the directory the canary permits.
    e.update(MESA_SHADER_CACHE_DIR=str(run.parent), __GL_SHADER_DISK_CACHE_PATH=str(run.parent))
    e.update(WAYLAND_DISPLAY=host.wl, HYPRLAND_INSTANCE_SIGNATURE=host.sig, HYPRBRO_MOTION="full", HYPRBRO_SHOWOFF_QUIET="1",
             HYPRBRO_SHOWOFF_ASSETS=str(src), HYPRBRO_SHOWOFF_MANIFEST=str(manifest), HYPRBRO_SHOWOFF_BARS=bars,
             HYPRBRO_SHOWOFF_STAGEHAND=str(build / "stagehand"),
             HYPRBRO_SHOWOFF_PRESENTER=str(build / "presenter"), HYPRBRO_SHOWOFF_HEADLESS=str(build / "headless.so"), **extra)
    if not Path("/usr/lib/bros-halfpipe").is_dir():            # Halfpipe loads only the mixer of its own package
        e["HYPRBRO_SHOWOFF_MIXER"] = str(build / "hypr-showoff-mixer.so")
    log = open(out / f"{tag}.out", "w")
    t0 = time.time()
    show = subprocess.Popen([str(COMP / "bin" / "bro-show"), "off"], env=e, stdout=log, stderr=subprocess.STDOUT)
    seen = None
    for _ in range(380):
        time.sleep(0.1)
        try:
            ws = json.loads(host.ctl("-j", "activeworkspace"))["id"]
            seen = next((c for c in host.clients() if c.get("fullscreen") and c["workspace"]["id"] == ws), None)
        except (OSError, ValueError, KeyError):
            pass
        if seen or show.poll() is not None:
            break
    d: dict = {"fullscreen": bool(seen)}
    if seen:
        d["focused"] = json.loads(host.ctl("-j", "activewindow")).get("address") == seen["address"]
    t0 = time.time()
    shots = [(4.0, "coldopen"), (16.0, "studio")]
    if tag == "good":
        shots.extend([(24.0, None), (44.0, None)])  # bar 12 and the first Deck change
    for at, name in shots:
        if key_at is not None and at > key_at:
            break
        if tag == "good":
            while show.poll() is None and time.time() < t0 + at:
                key = "peak_mib" if at <= 24 else "swap_peak_mib"
                d[key] = max(d.get(key, 0), round(show_memory(show.pid), 1))
                time.sleep(max(0, min(.5, t0 + at - time.time())))
        else:
            time.sleep(max(0.0, t0 + at - time.time()))
        if name is None:
            continue
        shot = out / f"{tag}-{name}.png"
        if show.poll() is None and host.capture(shot):
            d[f"{name}_png_bytes"] = shot.stat().st_size
    if key_at is not None:                                     # a real key press on "your desktop", as a person would
        time.sleep(max(0.0, t0 + key_at - time.time()))
        host.dispatch('hl.dsp.send_shortcut({ mods = "", key = "space" })')
        tk = time.time()
        try:
            show.wait(timeout=10)
            d["ended_after_key_s"] = round(time.time() - tk, 2)
        except subprocess.TimeoutExpired:
            d["ended_after_key_s"] = None
    try:
        show.wait(timeout=secs + 60)
    except subprocess.TimeoutExpired:
        d["timeout"] = True
        show.terminate()
        show.wait(timeout=20)
    d["rc"], d["seconds"] = show.returncode, round(time.time() - t0, 1)
    d["said"] = (out / f"{tag}.out").read_text().strip().splitlines()[-1:]
    time.sleep(0.5)
    d["left_on_host"] = [c.get("title") for c in host.clients() if c.get("title") != "other-app"]
    d["stage_processes_left"] = subprocess.run(["pgrep", "-fc", str(run / "rt")], capture_output=True, text=True).stdout.strip()
    try:
        text = (run / "show.log").read_text()
        (out / f"{tag}.show.log").write_text(text)
        d["late"] = text.count("V4 bar=")
        d["decks_ready"] = text.count("initial=True")
        d["end"] = [ln.split("end: ")[1] for ln in text.splitlines() if "end: " in ln][-1:]
    except OSError:
        d["log"] = "missing"
    return d


try:
    host.start()
    other = out / "other.qml"
    other.write_text('import QtQuick\nimport Quickshell\nShellRoot { FloatingWindow { title: "other-app"; color: "#203040"; '
                     'implicitWidth: 400; implicitHeight: 300 } }\n')
    host.spawn(["qs", "-p", str(other)])
    time.sleep(1.2)

    a = res["good"] = play("good", {})
    if not a.get("fullscreen") or not a.get("focused"):
        fails.append("good: the stage window was not fullscreen and focused")
    if a.get("rc") != 0 or a.get("end") != ["done"] or "That's BrOS" not in " ".join(a.get("said", [])):
        fails.append(f"good: it did not end well (rc {a.get('rc')}, end {a.get('end')}, said {a.get('said')})")
    if a.get("coldopen_png_bytes", 0) < 6000:                  # a black 1280x720 PNG is about 2 kB
        fails.append(f"good: nothing on screen during the cold open ({a.get('coldopen_png_bytes')} bytes)")
    if a.get("studio_png_bytes", 0) < 20000:
        fails.append(f"good: no desktop on screen ({a.get('studio_png_bytes')} bytes)")
    if a.get("decks_ready", 0) < 2 or a.get("late") or "vamp " in (out / "good.show.log").read_text():
        fails.append("good: both stages must paint on time")
    # Allow sampling and graphics buffer variation, but catch both the
    # old 2.5 GiB opening and moving its peak just beyond the tray shot.
    for key, limit in (("peak_mib", 1700), ("swap_peak_mib", 1900)):
        if not 0 < a.get(key, 0) <= limit:
            fails.append(f"good: {key} outside budget ({a.get(key)} MiB, limit {limit})")
    if a.get("left_on_host") or a.get("stage_processes_left") not in ("0", ""):
        fails.append(f"good: left behind: {a.get('left_on_host')}, {a.get('stage_processes_left')} processes")

    k = res["key"] = play("key", {}, key_at=34.0)
    if k.get("ended_after_key_s") is None or k.get("rc") != 0 or k.get("end") != ["interrupt:key"] \
            or "Show's over" not in " ".join(k.get("said", [])):
        fails.append(f"key: a key press did not end the show cleanly ({k.get('ended_after_key_s')} s, rc {k.get('rc')}, end {k.get('end')})")
    if k.get("left_on_host") or k.get("stage_processes_left") not in ("0", ""):
        fails.append(f"key: left behind: {k.get('left_on_host')}, {k.get('stage_processes_left')} processes")

    for tag in ("good", "key"):                               # both of those went through the presenter
        if "presenter: pid" not in (out / f"{tag}.show.log").read_text():
            fails.append(f"{tag}: the show did not go through the presenter")

    b = res["no_decks"] = play("nodecks", {"HYPRBRO_SHOWOFF_NO_DECKS": "1"}, bars="1-12")
    if b.get("rc") != 0 or b.get("end") != ["done"]:
        fails.append(f"no decks: the show did not run to its end (rc {b.get('rc')}, end {b.get('end')})")
    if b.get("late", 0) < 1:
        fails.append("no decks: the log does not say a stage was late")
    if b.get("studio_png_bytes", 0) < 20000:
        fails.append(f"no decks: the picture went away ({b.get('studio_png_bytes')} bytes)")
    if b.get("left_on_host") or b.get("stage_processes_left") not in ("0", ""):
        fails.append(f"no decks: left behind: {b.get('left_on_host')}, {b.get('stage_processes_left')} processes")
finally:
    host.stop()
res["fails"] = fails
(out / "live-result.json").write_text(json.dumps(res, indent=1))
print(json.dumps({"good": {k: res.get("good", {}).get(k) for k in ("rc", "end", "seconds", "late", "decks_ready", "peak_mib", "swap_peak_mib")},
                  "key": {k: res.get("key", {}).get(k) for k in ("rc", "end", "ended_after_key_s")},
                  "no_decks": {k: res.get("no_decks", {}).get(k) for k in ("rc", "end", "late")}, "fails": fails}))
sys.exit(1 if fails else 0)
