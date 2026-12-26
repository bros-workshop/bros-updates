#!/usr/bin/env python3
"""Isolated checks for the desktop bro and doctor producers. Pass a disposable scratch directory."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from pathlib import Path
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import threading

repo = Path(__file__).resolve().parents[2]
scratch = Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory(dir=scratch, prefix="producer-") as out:
    out = Path(out)
    home = out / "home"
    runtime = out / "run"
    checkout = out / "release"
    home.mkdir()
    runtime.mkdir()
    paths = ["bin/bro", "core/lib/hooks.sh", "core/lib/release-path.sh", "core/libexec/bros-notice-send",
             "core/libexec/bro-doctor", "bouncer/bin/bro-lock", "core/lib/notices/model.py", "core/lib/notices/send.py"]
    for name in paths:
        path = checkout / name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(repo / name, path)
    # Exercise real doctor local checks with the system/boot probes stubbed out and no installed components.
    (checkout / "core/lib/doctor-health.sh").write_text(
        "doctor_session() { add 1 session 'Isolated fixture session needs attention'; }\n"
        "doctor_secure_boot() { :; }\ndoctor_encryption() { :; }\n")
    (checkout / "VERSION").write_text("fixture\n")
    tools = out / "bin"
    tools.mkdir()
    for name in ("bash", "cat", "cut", "dirname", "getent", "grep", "head", "id", "jq", "python3",
                 "readlink", "sed", "sort", "tail", "xargs"):
        (tools / name).symlink_to(shutil.which(name))
    bro = checkout / "bin/bro"
    env = dict(PATH=str(tools), HOME=str(home), HYPRBRO_ROOT=str(checkout), XDG_RUNTIME_DIR=str(runtime),
               HYPRLAND_INSTANCE_SIGNATURE="fixture", HYPRBRO_HYPR_SIG="fixture")
    rows = []
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as server:
        server.bind(str(runtime / "bros-notices-fixture.sock"))
        server.listen()
        server.settimeout(.5)
        done = threading.Event()
        def serve():
            while not done.is_set():
                try:
                    client, _ = server.accept()
                except TimeoutError:
                    continue
                with client:
                    rows.append(json.loads(client.recv(16384)))
                    client.sendall(b"ok")
        wait = threading.Thread(target=serve, daemon=True)
        wait.start()
        def invoke(*args, **overrides):
            return subprocess.run([bro, *args], env={**env, **overrides}, capture_output=True, text=True)
        result = invoke("lock", HYPRBRO_DESKTOP_NOTICE="1")
        assert result.returncode == 1 and "no other locker" in result.stderr, result
        assert [row["source"] for row in rows] == ["bro"], rows
        result = invoke("lock")
        assert result.returncode == 1 and "no other locker" in result.stderr
        result = invoke("lock", HYPRBRO_DESKTOP_NOTICE="1", HYPRBRO_NO_LIVE="1")
        assert result.returncode == 1
        result = invoke("doctor", "--json", HYPRBRO_DESKTOP_NOTICE="1")
        assert json.loads(result.stdout)["status"] == "broken", result
        result = invoke("doctor")
        assert result.returncode == 2 and "Doctor says" in result.stdout, result
        assert [row["source"] for row in rows] == ["bro"], rows
        result = invoke("doctor", HYPRBRO_DESKTOP_NOTICE="1")
        assert result.returncode == 2 and "Doctor says" in result.stdout, result
        assert [row["source"] for row in rows] == ["bro", "doctor"], rows
        assert rows[-1]["severity"] == "error" and "config: no " in rows[-1]["raw"], rows
        done.set()
        wait.join()
    print("Real bro lock absence failure and desktop doctor issue routed, terminal/redirected/JSON/no-live commands stayed silent")
