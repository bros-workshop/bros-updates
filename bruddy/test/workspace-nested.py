"""Verify a real Bruddy surface in a private headless Hyprland."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from contextlib import contextmanager
import json
import os
from pathlib import Path
import select
import signal
import socket
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from workspace_page import BLOCK_DOWN, BLOCK_UP, HEIGHT, PROTECTED, WIDTH, page

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "src"))
import motion_events

env = os.environ
build = Path(env["BRUDDY_TEST_BUILD"])
lab = Path(env["BRUDDY_TEST_HOME"])
signature = env["HYPRLAND_INSTANCE_SIGNATURE"]
assert Path(env["XDG_RUNTIME_DIR"]).resolve() == lab / "run" and env["HYPRBRO_NO_LIVE"] == "1"
mode = sys.argv[1]
config = lab / "config" / "bruddy.json"
actor_log = lab / f"actor-{mode}.log"


def hc(*args):
    return subprocess.check_output([env.get("BRUDDY_HYPRCTL", "/usr/bin/hyprctl"), "--instance", signature, *args],
                                   text=True, timeout=2).strip()


def until(check, reason, seconds=4):
    stop = time.monotonic()+seconds
    while time.monotonic() < stop:
        result = check()
        if result:
            return result
        time.sleep(.06)
    raise AssertionError(reason)


@contextmanager
def process(args, filename, **options):
    with filename.open("wb") as log:
        child = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT, **options)
        try:
            yield child
        finally:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=3)


def configure(values):
    temp = config.with_suffix(".new")
    temp.write_text(json.dumps(values))
    temp.replace(config)


def active(title):
    window = json.loads(hc("-j", "activewindow"))
    return window if window.get("title") == title and window["size"][0] > 1000 else None


def overlay():
    layers = json.loads(hc("-j", "layers"))
    return next((entry for m in layers.values() for level, entries in m["levels"].items()
                 if mode == "geometry" or level == "3" for entry in entries
                 if entry["namespace"] == "hyprbro-bruddy"), None)


def clear(berth, window, obstacles):
    x, y = window["at"]
    w, h = window["size"]
    left, top = berth["x"], berth["y"]
    right, bottom = left+berth["w"], top+berth["h"]
    assert x <= left < right <= x+w and y <= top < bottom <= y+h, berth
    for a, b, c, d in obstacles:
        rect = x+a*w/WIDTH, y+b*h/HEIGHT, x+c*w/WIDTH, y+d*h/HEIGHT
        assert not (left < rect[2] and top < rect[3] and right > rect[0] and bottom > rect[1]), (berth, rect)


def pointer(x, y):
    assert hc("dispatch", f"hl.dsp.cursor.move({{x={x}, y={y}}})") == "ok"


def packet(client, name, seconds=4):
    end = time.monotonic()+seconds
    while time.monotonic() < end:
        try:
            data = json.loads(client.recv(4096))
        except TimeoutError:
            continue
        if data["name"] == name:
            return data
    raise AssertionError(f"missing {name}")


pages = (page(), page(96, typing=True), page(96, BLOCK_UP, True), page(96, BLOCK_DOWN, True))
for i, image in enumerate(pages):
    image.save(lab / f"page-{i}.png")
assert hc("configerrors") == ""
assert ("hypr-bruddy" in hc("plugin", "list")) == (mode == "sampler")
options = {"enabled": "on", "idle_moments": "on", "interactivity": "camp"}
if mode == "sampler":
    options["motion"] = "reduced"
configure(options)
title = "Synthetic conversation / Field notes"
with process([build / "workspace-client", lab, title], lab / "workspace-client.log", stdin=subprocess.PIPE) as scene:
    window = until(lambda: active(title), "synthetic workspace not mapped")
    pointer(595, 620)
    args = ["python3", "-IB", str(root / "src/desktop.py")]
    if mode == "geometry":
        if runner := env.get("BRUDDY_WORKSPACE_RUNNER"):
            args = [runner]
        else:
            args.append("--camp-here")
    with process(args, actor_log, env={**env, "WAYLAND_DEBUG": "client", "HYPRBRO_BRUDDY_DEBUG": "1"}) as actor:
        if mode == "geometry":
            # A tiled app surrounded by 14 px gaps has no safe wallpaper.
            # Scrolling or an opening panel must not conjure a guessed seat.
            for change in (b"0", b"1", b"2", b"3"):
                scene.stdin.write(change)
                scene.stdin.flush()
                time.sleep(.35)
                assert actor.poll() is None and not overlay()
            actor.send_signal(signal.SIGINT)
            assert actor.wait(timeout=3) == 0
            print("geometry: narrow wallpaper gaps stayed clear through layout changes")
            sys.exit(0)
        first = until(overlay, "no camp surface in the focused workspace")
        clear(first, window, PROTECTED)
        print("First camp", first["x"], first["y"], flush=True)
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as subscriber:
            subscriber.settimeout(.3)
            subscriber.connect(motion_events.address(signature))
            note = packet(subscriber, "window_context")
            assert note["app"].casefold() == "com.t3tools.t3code"
            assert note["title"] == title and note["kind"] == "conversation"
            assert note["expires"] > note["t"] and "address" not in note
            configure({**options, "screen_awareness": "off"})
            packet(subscriber, "window_context_clear")
            assert overlay() == first
            configure(options)
            packet(subscriber, "window_context")
            scene.stdin.write(b"1")
            scene.stdin.flush()
            time.sleep(1.2)
            assert overlay() == first, "scrolling the center or editing the composer moved the camp"
            upper = first["y"] < 300
            # Revocation retires the surface process. Its replacement may
            # already be mapped by the time the next layer query returns.
            old_surface = os.pidfd_open(first["pid"])
            try:
                scene.stdin.write(b"2" if upper else b"3")
                scene.stdin.flush()
                assert select.select([old_surface], [], [], 2.5)[0], "camp did not vacate"
            finally:
                os.close(old_surface)
            blocked = [BLOCK_UP if upper else BLOCK_DOWN]
            second = until(lambda: (o := overlay()) and o["pid"] != first["pid"] and o,
                           "camp did not return to a safe berth", seconds=5)
            assert second != first, (first, second)
            clear(second, window, [*PROTECTED, *blocked])
            print("Relocated", second["x"], second["y"], flush=True)
            # Allow the first buffer to settle. Reduced motion must remain
            # still for a complete breath. Normal motion must actually draw.
            time.sleep(.3)
            before = actor_log.read_text().count(".damage_buffer")
            time.sleep(4.3)
            assert actor_log.read_text().count(".damage_buffer") == before, "idle loop in reduced motion"
            assert overlay() == second, "reduced motion moved the layer anchor"
            configure({**options, "motion": "normal"})
            # A motion change can remap the surface with a new PID.
            until(lambda: actor_log.read_text().count(".damage_buffer") > before, "normal motion never drew")
            normal = until(overlay, "missing normal motion surface")
            clear(normal, window, [*PROTECTED, *blocked])
            assert all(normal[k] == second[k] for k in ("x", "y", "w", "h")), (second, normal)
            before = actor_log.read_text().count(".damage_buffer")
            until(lambda: actor_log.read_text().count(".damage_buffer") >= before+12,
                  "camp idle never drew a sequence", seconds=16)
            assert overlay() == normal, "camp idle moved the layer anchor"
            soak = float(env.get("BRUDDY_WORKSPACE_SOAK", "0"))
            if soak:
                scene.stdin.write(b"1")
                scene.stdin.flush()
                packet(subscriber, "window_context")
                end = time.monotonic()+soak
                transactions = 0
                while time.monotonic() < end:
                    scene.stdin.write(b"0" if transactions % 2 == 0 else b"1")
                    scene.stdin.flush()
                    time.sleep(.5)
                    assert actor.poll() is None and scene.poll() is None
                    note = packet(subscriber, "window_context", seconds=2)
                    assert note["kind"] == "conversation"
                    transactions += 1
                print(f"{soak:g} s sampler soak: {transactions} page changes with live actor and context", flush=True)
        actor.send_signal(signal.SIGTERM)
        assert actor.wait(timeout=3) == 0
        until(lambda: not overlay(), "stopping the actor left a surface")

if mode == "sampler":
    protected = "Protected synthetic workspace"
    with process([build / "workspace-client", lab, protected], lab / "workspace-protected.log",
                 stdin=subprocess.PIPE):
        until(lambda: active(protected), "protected synthetic workspace not mapped")
        with process(["python3", "-IB", str(root / "src/desktop.py")], actor_log) as actor:
            feed = Path(env["XDG_RUNTIME_DIR"]) / "hypr" / signature / "bruddy-terrain.json"
            snapshot = until(lambda: json.loads(feed.read_text()) if feed.exists() else None, "feed missing")
            assert protected not in feed.read_text()
            assert json.loads(hc("bruddycontext", str(snapshot["focus"]))) == {}
            time.sleep(1.1)
            assert not overlay(), "a protected workspace got an interior camp"
assert ("hypr-bruddy" in hc("plugin", "list")) == (mode == "sampler")
print(f"{mode}: placement, relocation, camp idle, local context on/off and teardown passed", flush=True)
