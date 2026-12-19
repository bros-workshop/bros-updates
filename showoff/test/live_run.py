"""The NEW show through `bro show off`, short, on a HOST compositor of the test's own (never the live desktop).

    python3 -I showoff/test/live_run.py OUTDIR        (from test/run.sh: throwaway HOME, vm.lock held)

Like host_run.py: a nested Hyprland with a headless output plays "your desktop". The show's files are stand-ins made
here (test-pattern clips, a silent score, flat light-bar data) with a file list of their own, the mixer and the
pointer tool are built into OUTDIR, and sound is off twice over (HYPRBRO_SHOWOFF_QUIET and a silent score): this
test must never make a sound on a real session. Two runs of bars 1-12 (the cold open, the boot clips, the first deck
arriving by a Prism wipe out of a clip):
  1. as it should go: fullscreen and focused, the cold open on screen, a clean ending, nothing left behind;
  2. a key pressed on the host ten seconds in: the show ends at once, cleanly;
  3. with no deck stage able to start: the show must still run to its end, and say so in its log, never stop.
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
BARS = "1-12"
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

# ---- stand-in files for the bars this test plays, and their own file list
sys.path.insert(0, str(COMP / "film"))
import sheet  # noqa: E402
shots = sheet.load()
a0, a1 = (int(x) for x in BARS.split("-"))
src = out / "files"
(src / "clips").mkdir(parents=True, exist_ok=True)
for s in shots["shots"]:
    name = s.get("as_clip") or s.get("clip")
    if not name or s["bar"] > a1 or s["bar"] + s["bars"] <= a0:
        continue
    f = src / "clips" / f"{name}.mp4"
    if not f.is_file():
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=640x360:r=30:d={s['bars'] * 2 + 0.5:.2f}",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(f)], check=True, timeout=120)
secs = a1 * 2.0
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={secs}", "-c:a", "libopus", "-b:a", "24k",
                str(src / (sheet.score_name(shots) + ".opus"))], check=True, timeout=60)
n = int((secs + 4) * 60)
(src / ("spectrum" + sheet.score_name(shots)[5:] + ".json")).write_text(json.dumps({"fps": 60, "bands": 24, "pre": 3.0, "seconds": secs, "marks": [],
                                               "frames": [[0.2] * 24] * n, "peaks": [[0.3] * 24] * n}))
manifest = out / "files.manifest"
assets.write_manifest(src, manifest)

host = stagemod.Stage(size=(1280, 720), headless=True, run_dir=out / "host")
host.home = out / "host-home"
run = Path(os.environ["HOME"]) / ".cache/hyprbro/showoff/run"


def play(tag: str, extra: dict, key_at: float | None = None) -> dict:
    e = dict(os.environ)
    e.update(WAYLAND_DISPLAY=host.wl, HYPRLAND_INSTANCE_SIGNATURE=host.sig, HYPRBRO_MOTION="full", HYPRBRO_SHOWOFF_QUIET="1",
             HYPRBRO_SHOWOFF_ASSETS=str(src), HYPRBRO_SHOWOFF_MANIFEST=str(manifest), HYPRBRO_SHOWOFF_BARS=BARS,
             HYPRBRO_SHOWOFF_MIXER=str(build / "hypr-showoff-mixer.so"), HYPRBRO_SHOWOFF_STAGEHAND=str(build / "stagehand"),
             HYPRBRO_SHOWOFF_PRESENTER=str(build / "presenter"), HYPRBRO_SHOWOFF_HEADLESS=str(build / "headless.so"), **extra)
    log = open(out / f"{tag}.out", "w")
    t0 = time.time()
    show = subprocess.Popen([str(COMP / "bin" / "bro-show"), "off"], env=e, stdout=log, stderr=subprocess.STDOUT)
    seen = None
    for _ in range(120):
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
    for at, name in ((7.0, "coldopen"), (16.0, "clip")):       # the wordmark (film 4 s or so), then a boot clip
        if key_at is not None and at > key_at:
            break
        time.sleep(max(0.0, t0 + at - time.time()))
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
        d["late"] = text.count("LATE ")
        d["decks_ready"] = text.count(" ready in ")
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
    if a.get("clip_png_bytes", 0) < 20000:
        fails.append(f"good: no clip on screen ({a.get('clip_png_bytes')} bytes)")
    if a.get("decks_ready", 0) < 1:
        fails.append("good: the first deck's stage never came up")
    if a.get("left_on_host") or a.get("stage_processes_left") not in ("0", ""):
        fails.append(f"good: left behind: {a.get('left_on_host')}, {a.get('stage_processes_left')} processes")

    k = res["key"] = play("key", {}, key_at=10.0)
    if k.get("ended_after_key_s") is None or k.get("rc") != 0 or k.get("end") != ["interrupt:key"] \
            or "Show's over" not in " ".join(k.get("said", [])):
        fails.append(f"key: a key press did not end the show cleanly ({k.get('ended_after_key_s')} s, rc {k.get('rc')}, end {k.get('end')})")
    if k.get("left_on_host") or k.get("stage_processes_left") not in ("0", ""):
        fails.append(f"key: left behind: {k.get('left_on_host')}, {k.get('stage_processes_left')} processes")

    for tag in ("good", "key"):                               # both of those went through the presenter
        if "presenter: pid" not in (out / f"{tag}.show.log").read_text():
            fails.append(f"{tag}: the show did not go through the presenter")

    # ...and this one through the stage's own window (the fallback path), with no deck stage able to start
    b = res["no_decks"] = play("nodecks", {"HYPRBRO_SHOWOFF_NO_DECKS": "1", "HYPRBRO_SHOWOFF_NO_PRESENTER": "1"})
    if b.get("rc") != 0 or b.get("end") != ["done"]:
        fails.append(f"no decks: the show did not run to its end (rc {b.get('rc')}, end {b.get('end')})")
    if b.get("late", 0) < 1:
        fails.append("no decks: the log does not say a stage was late")
    if b.get("clip_png_bytes", 0) < 20000:
        fails.append(f"no decks: the picture went away ({b.get('clip_png_bytes')} bytes)")
    if b.get("left_on_host") or b.get("stage_processes_left") not in ("0", ""):
        fails.append(f"no decks: left behind: {b.get('left_on_host')}, {b.get('stage_processes_left')} processes")
finally:
    host.stop()
res["fails"] = fails
(out / "live-result.json").write_text(json.dumps(res, indent=1))
print(json.dumps({"good": {k: res.get("good", {}).get(k) for k in ("rc", "end", "seconds", "late", "decks_ready")},
                  "key": {k: res.get("key", {}).get(k) for k in ("rc", "end", "ended_after_key_s")},
                  "no_decks": {k: res.get("no_decks", {}).get(k) for k in ("rc", "end", "late")}, "fails": fails}))
sys.exit(1 if fails else 0)
