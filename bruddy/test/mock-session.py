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


def until(check):
    end = time.monotonic() + 5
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
    worker = base / "worker"
    record = base / "worker.log"
    env.update(HYPRBRO_BRUDDY_SURFACE=str(worker), WORKER_LOG=str(record))
    worker.write_text("""#!/usr/bin/env python3
import os
import signal
import sys
out = open(os.environ["WORKER_LOG"], "a", buffering=1)
def stop(*args):
    print("stop", file=out)
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
print("start", file=out)
for line in sys.stdin:
    print(line.rstrip(), file=out)
stop()
""")
    worker.chmod(0o755)
    monitor = {"id": 1, "name": "Mock", "width": 1280, "height": 720, "scale": 1,
               "x": 0, "y": 0, "focused": True, "activeWorkspace": {"id": 1}}
    state_by_method = {b"j/monitors": [monitor], b"j/clients": [],
                       b"j/layers": {}, b"j/activewindow": {}}
    commands = listen(ipc / ".socket.sock")
    events = listen(ipc / ".socket2.sock")

    def serve():
        while True:
            try:
                client, _ = commands.accept()
                with client:
                    method = client.recv(512)
                    if not method:
                        continue
                    client.sendall(json.dumps(state_by_method[method]).encode())
            except OSError:
                return

    threading.Thread(target=serve, daemon=True).start()
    process = subprocess.Popen([sys.executable, "-IB", str(SOURCE/"desktop.py")], env=env)
    try:
        with events:
            events.settimeout(3)
            feed, _ = events.accept()
        with feed:
            def cli(*args):
                subprocess.run([sys.executable, "-IB", str(SOURCE/"cli.py"), *args], env=env, check=True)

            def count(word):
                return record.read_text().splitlines().count(word) if record.exists() else 0

            cli("set", "motion", "reduced")
            assert count("start") == 0
            cli("set", "enabled", "on")
            until(lambda: count("standing") == 1)
            feed.sendall(b"openlayer>>hyprbro-bruddy\n")
            cli("pick")
            until(lambda: count("held") == 1)
            assert count("start") == 1
            (state / "send").write_text("locked-in")
            until(lambda: count("stop") == 1)
            (state / "send").write_text("full-send")
            until(lambda: count("start") == 2)
            cli("hide")
            until(lambda: count("stop") == 2)
            cli("return")
            until(lambda: count("start") == 3)
            state_by_method[b"j/clients"] = [
                {"at": [20, 20], "size": [300, 160], "monitor": 1, "workspace": {"id": 1},
                 "address": "0xabc", "mapped": True, "fullscreen": 2}
            ]
            feed.sendall(b"fullscreen>>1\n")
            until(lambda: count("stop") == 3)
            state_by_method[b"j/clients"] = []
            feed.sendall(b"fullscreen>>0\n")
            until(lambda: count("start") == 4)
            cli("set", "enabled", "off")
            until(lambda: count("stop") == 4)
    finally:
        process.send_signal(signal.SIGTERM)
        process.wait(timeout=3)
        commands.close()
    print("Mock Bruddy session passed.")


if __name__ == "__main__":
    main()
