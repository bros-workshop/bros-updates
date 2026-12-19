# SPDX-License-Identifier: MIT
"""Drive the watcher's real D-Bus callback on a private bus."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os
import select
import signal
import socket
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path


def read_line(process):
    if not select.select([process.stdout], [], [], 5)[0]:
        raise RuntimeError(f"timed out waiting for {process.args[0]}")
    line = process.stdout.readline().strip()
    if not line:
        raise RuntimeError(f"{process.args[0]} exited without a result")
    return line


def stop(process):
    if process.poll() is None:
        process.kill()
    process.communicate()


def crash_tests(root, env, regression, production):
    trace = root / "attempts"
    marker = root / "bouncer.lock"
    control = root / "notify"
    env = env | {"BOUNCER_TRACE": str(trace), "NOTIFY_SOCKET": str(control)}
    notice = root / "notice"
    stub = root / "notify-send"
    stub.write_text('#!/bin/sh\necho "$@" >> "$BOUNCER_RUNTIME_DIR/notice"\n')
    stub.chmod(0o700)
    env["PATH"] = str(root)
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.bind(str(control))
        sock.settimeout(1)
        for case in ({"BOUNCER_DIE": "1"}, {}, {"BOUNCER_REFUSED": "1"},
                     {"BOUNCER_DONE": "1"}, {"BOUNCER_ONCE":"1", "BOUNCER_DONE":"1"}):
            trace.unlink(missing_ok=True)
            extra = ["--recover"] if "BOUNCER_REFUSED" in case else []
            run = subprocess.run([regression, "lock", "--owner", "--sleep", *extra],
                                 env=env | case, timeout=6, stderr=subprocess.PIPE)
            assert sock.recv(100) == b"READY=1"
            attempts = trace.read_text().splitlines()
            if "BOUNCER_ONCE" in case:
                assert f"locker died from signal {int(signal.SIGALRM)}".encode() in run.stderr, run.stderr
                assert len(attempts) == 2 and "--recover" in attempts[1]
            if "BOUNCER_DONE" in case:
                assert run.returncode == 0 and not marker.read_bytes(), run.stderr
                continue
            # SIGKILL and even a clean exit without the unlock record fail closed.
            assert run.returncode == 4 and marker.read_bytes(), run.stderr
            assert not notice.exists()
            assert len(attempts) == 5 and ("--recover" in attempts[0]) == bool(extra)
            assert "--plain" not in attempts[1]
            assert "--plain" in attempts[2] and "--safe" not in attempts[2]
            assert "--safe" in attempts[3] and "--plain" in attempts[3]
            for args in attempts[1:]:
                assert all(flag in args for flag in ("--sleep", "--recover", "--locked-pam custom"))
    assert len(notice.read_text().splitlines()) == 1
    stub = root / "systemd-run"
    stub.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    stub.chmod(0o700)
    for args in ([], ["-d"], ["--sleep"], ["--suspend"], ["--recover", "-d"]):
        result = subprocess.check_output([production, "lock", *args],
                                         env=env | {"PATH": str(root)}, text=True).splitlines()
        assert "--user" in result and "--unit=hyprbro-lock.service" in result
        assert "--property=RestartForceExitStatus=SIGTERM SIGINT" in result
        assert "--setenv=XDG_SESSION_ID" not in result
        assert "--service-type=notify" in result and ("--wait" in result) == (not args)
        assert result[result.index("--owner") + 1:] == args
    print("PASS transient ownership, readiness, PAM continuity, bounded crash retries and explicit unlock")


def main():
    fake, bouncer, regression, production = sys.argv[1:]
    bus = os.environ["DBUS_SESSION_BUS_ADDRESS"]
    with tempfile.TemporaryDirectory(prefix="bouncer-resume-", dir=os.environ["HYPRBRO_TEST_RUNTIME"]) as tmp, ExitStack() as stack:
        root = Path(tmp)
        env = {
            "PATH": os.environ["PATH"],
            "HOME": tmp,
            "XDG_CACHE_HOME": str(root / "cache"),
            "DBUS_SYSTEM_BUS_ADDRESS": bus,
            "BOUNCER_RUNTIME_DIR": tmp,
            "HYPRBRO_STATE": str(root / "state"),
            "BOUNCER_TEST_ALLOW": "1",
            "BOUNCER_TEST_TALLY": str(root / "tally"),
        }

        def launch(args, stdin=None):
            process = subprocess.Popen(args, env=env, stdin=stdin, stdout=subprocess.PIPE, text=True)
            stack.callback(stop, process)
            return process

        crash_tests(root, env, regression, production)
        logind = launch([fake, bus], stdin=subprocess.PIPE)
        assert read_line(logind) == "ready"
        launch([bouncer, "watch"])
        assert read_line(logind).startswith("inhibit sleep delay")
        test = launch([regression])
        for _ in range(2):
            assert read_line(test) == "step"
            logind.stdin.write("wake\n")
            logind.stdin.flush()
            assert read_line(logind) == "woke"
        print(read_line(test))
        test.wait(timeout=5)
        assert test.returncode == 0


if __name__ == "__main__":
    main()
