"""Exercise the real controller with private Unix sockets and a fake surface worker."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time

SOURCE = Path(__file__).resolve().parents[1] / "src"


def until(check, timeout=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return
        time.sleep(.03)
    raise AssertionError("Bruddy session did not reach the expected state")


def listen(path):
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(path))
    listener.listen()
    return listener


def main():
    # Bound socket path length even when the caller uses nested scratch directories.
    with TemporaryDirectory(prefix="bruddy-") as temporary:
        top = Path(temporary)
        oldfd = os.open(".", os.O_RDONLY)
        os.chdir(top)
        try:
            run(Path(f"/proc/{os.getpid()}/cwd"))
        finally:
            os.fchdir(oldfd)
            os.close(oldfd)


def run(base):
    ipc = base / "hypr" / "fake"
    ipc.mkdir(parents=True)
    home = base / "home"
    config, state = home / "config", home / "state"
    config.mkdir(parents=True)
    state.mkdir()
    env = {**os.environ, "HOME": str(home), "HYPRBRO_CONFIG": str(config),
           "HYPRBRO_STATE": str(state), "XDG_RUNTIME_DIR": str(base),
           "HYPRLAND_INSTANCE_SIGNATURE": "fake", "HYPRBRO_NO_LIVE": "1"}
    # Local shell and capture probes. Never use the host audio server.
    shell = listen(base / "noctalia-wayland-test.sock")
    def dnd():
        while True:
            try:
                peer, _ = shell.accept()
                with peer:
                    assert peer.recv(128) == b"notification-dnd-status"
                    peer.sendall(b"off\n")
            except OSError:
                return
    threading.Thread(target=dnd, daemon=True).start()
    pactl = base / "pactl"
    pactl.write_text("#!/bin/sh\nexit 0\n")
    pactl.chmod(0o755)
    env["PATH"] = str(base) + ":" + env["PATH"]
    worker = base / "worker"
    record = base / "worker.log"
    env.update(HYPRBRO_BRUDDY_SURFACE=str(worker), WORKER_LOG=str(record))
    worker.write_text("""#!/usr/bin/env python3
import os
import signal
import sys
import time
assert os.environ["HYPRLAND_INSTANCE_SIGNATURE"] == "fake"
assert os.environ["WAYLAND_DISPLAY"] == "wayland-test"
out = open(os.environ["WORKER_LOG"], "a", buffering=1)
def stop(*args):
    # EOF and SIGTERM can arrive together. Do not reenter a buffered write.
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    os.write(out.fileno(), ("stopped %d\\n" % time.monotonic_ns()).encode())
    os.write(out.fileno(), b"stop\\n")
    os._exit(0)
signal.signal(signal.SIGTERM, stop)
print("visible", flush=True)
if os.path.basename(sys.argv[2]) == "speech":
    assert len(sys.argv) == 9, "desktop bubble must be on the bottom layer"
    print("bubble", file=out)
    print("bubble-pid", os.getpid(), file=out)
print("start", file=out)
print("tile", *sys.argv[3:7], file=out)
for line in sys.stdin:
    text = line.rstrip()
    if sys.argv[2].startswith("tiles:") and not text.startswith("+"):
        pose = text.split()[0]
        label, ident = pose.rsplit("_", 1)
        header = os.pread(int(sys.argv[2][6:]), 8, int(ident) & 0xffffffff)
        # On a busy machine this reader can be late, and then a newer drawing has the slot. surface.c skips that frame.
        kept = int.from_bytes(header, sys.byteorder)
        assert kept >= int(ident) and (kept ^ int(ident)) & 0xffffffff == 0
        if label != "terrain":
            text = label
    print(text, file=out)
stop()
""")
    worker.chmod(0o755)
    monitor = {"id": 1, "name": "Mock", "width": 1920, "height": 1080, "scale": 1,
               "x": 0, "y": 0, "focused": True, "activeWorkspace": {"id": 1}}
    bar = dict(namespace="noctalia-bar-default", x=0, y=0, w=1920, h=61)
    state_by_method = {b"bruddyspeech 1 0": {"pointer": [400, 400]}, b"j/cursorpos": {"x": 400, "y": 400}, b"j/monitors": [monitor], b"j/layers": {"Mock": {"levels": {"2": [bar]}}}}
    commands = listen(ipc / ".socket.sock")
    feed = ipc / "bruddy-terrain.json"
    calls = []
    loaded = threading.Event()

    def snapshot(windows, clear=False):
        incoming = feed.with_suffix(".new")
        incoming.write_text(json.dumps({"monitor": 1, "focus": 0 if clear else 1, "layers": 1,
                                        "windows": windows, "speech_clear": clear}))
        incoming.replace(feed)

    def serve():
        while True:
            try:
                client, _ = commands.accept()
                with client:
                    method = client.recv(512)
                    if not method:
                        continue
                    calls.append(method)
                    if method == b"bruddywatch on":
                        if not loaded.is_set():
                            client.sendall(b"unknown request")
                            continue
                        snapshot([])
                    elif method == b"bruddywatch off":
                        feed.unlink(missing_ok=True)
                    if method.startswith((b"bruddywatch ", b"bruddyworld ", b"bruddyturn ")):
                        client.sendall(b"ok")
                    else:
                        client.sendall(json.dumps(state_by_method[method]).encode())
            except OSError:
                return

    threading.Thread(target=serve, daemon=True).start()
    # Cold login can start the service before either variable reaches systemd.
    cold = env.copy()
    cold.pop("HYPRLAND_INSTANCE_SIGNATURE")
    cold.pop("WAYLAND_DISPLAY", None)
    display = listen(base / "wayland-test")
    process = subprocess.Popen([sys.executable, "-IB", str(SOURCE/"desktop.py")], env=cold)
    try:
        (ipc / "hyprland.lock").write_text(f"{os.getpid()}\nwayland-test\n")

        def cli(*args):
            subprocess.run([sys.executable, "-IB", str(SOURCE/"cli.py"), *args], env=env, check=True)

        def count(word):
            return record.read_text().splitlines().count(word) if record.exists() else 0

        assert count("start") == 0 and not calls
        stamp = state / "reload/stamp"
        assert not stamp.exists()
        cli("set", "enabled", "on")
        until(lambda: b"bruddywatch on" in calls)
        first = stamp.read_text()
        # The command becomes available after On. No loader or settings
        # change follows. The first window arrives on the same subscription.
        loaded.set()
        started = time.monotonic()
        until(lambda: count("tile 1804 970 108 102") == 1 and "terrain_" in record.read_text())
        assert time.monotonic()-started < 2
        # One geometry publication. Every placement and withdrawal below
        # goes through the actual anonymous datagram socket and selector.
        snapshot([{"box": [0, 0, 1920, 1080], "id": 1, "fullscreen": True}])
        until(lambda: count("stop") == 1)
        token = next(c.split()[-1] for c in calls if c.startswith(b"bruddyworld camp 72 "))
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as vision:
            vision.connect(b"\0bruddy-world-"+token)
            for i, cue in enumerate((b"camp 1 1 180 670 column 144 216 hide 0",
                                     b"camp 1 1 850 670 room 760 912 hide 0",
                                     b"camp 1 1 960 550 fold"), 2):
                vision.send(cue)
                until(lambda: count("start") == i and "terrain_" in record.read_text().split("start\n")[-1])
                vision.send(b"hush 1 1")
                vision.send(b"yield 1 2")
                time.sleep(.08)
                assert count("stop") == i-1
                stamp_ns = time.monotonic_ns()
                vision.send(b"yield 1 1")
                until(lambda: count("stop") == i)
                stopped = [int(row.split()[1]) for row in record.read_text().splitlines() if row.startswith("stopped ")]
                delay = (stopped[-1]-stamp_ns)/1e6
                print("Cue to worker stop (ms)", cue.split()[5], round(delay, 2))
                assert 0 <= delay < 500
            assert count("start") == 4
        assert calls.count(b"bruddywatch on") >= 2
        cli("set", "enabled", "off")
        until(lambda: count("stop") == 4 and not feed.exists())
        record.write_text("")
        cli("set", "motion", "reduced")
        cli("set", "interactivity", "edges")
        cli("set", "enabled", "on")
        until(lambda: count("standing") == 1)
        # The desktop cube has to know that he takes a turn calmly now.
        assert [c for c in calls if c.startswith(b"bruddyturn ")] == [b"bruddyturn on "+token+b" 72 "+calm for calm in (b"0", b"1")]
        cli("pick")
        until(lambda: count("held") == 1)
        assert count("start") == 1
        (state / "send").write_text("locked-in")
        until(lambda: count("stop") == 1 and not feed.exists())
        (state / "send").write_text("full-send")
        until(lambda: count("start") == 2)
        cli("hide")
        until(lambda: count("stop") == 2)
        cli("return")
        until(lambda: count("start") == 3)
        snapshot([{"box": [0, 0, 1280, 720], "id": 1, "fullscreen": True}])
        until(lambda: count("start") == 4 and "terrain_" in record.read_text())
        snapshot([])
        until(lambda: count("start") == 5)
        cli("set", "enabled", "off")
        until(lambda: count("stop") == 5 and not feed.exists())
        # Exercise a fresh, clear desktop through the real selector, speech
        # clock and companion process. No window or compositor on the host.
        assert not count("bubble")
        cli("set", "talk", "chatty")
        cli("set", "enabled", "on")
        until(lambda: count("start") == 6)
        snapshot([], clear=True)
        until(lambda: count("bubble") == 1 and "p0_" in record.read_text(), timeout=23)
        cli("set", "talk", "off")
        pid = next(line.split()[1] for line in record.read_text().splitlines() if line.startswith("bubble-pid "))
        until(lambda: not Path(f"/proc/{pid}").exists(), timeout=2)
        cli("set", "enabled", "off")
        until(lambda: count("stop") == 6 and not feed.exists())
        assert stamp.read_text() != first
        assert all(c.startswith((b"bruddyworld camp 72 ", b"bruddyturn on ")) or c in {
            b"bruddywatch on", b"bruddywatch off", b"j/monitors", b"j/layers", b"j/cursorpos", b"bruddyspeech 1 0"
        } for c in calls)
    finally:
        process.send_signal(signal.SIGTERM)
        status = process.wait(timeout=3)
        shell.close()
        commands.close()
        display.close()
    assert status == 0, f"Bruddy controller exited with status {status}"
    print("Mock Bruddy session passed.")


if __name__ == "__main__":
    main()
