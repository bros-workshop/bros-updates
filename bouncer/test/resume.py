# SPDX-License-Identifier: MIT
"""Drive the watcher's real D-Bus callback on a private bus."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os
import select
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


def main():
    fake, bouncer, regression = sys.argv[1:]
    bus = os.environ["DBUS_SESSION_BUS_ADDRESS"]
    with tempfile.TemporaryDirectory(prefix="bouncer-resume-") as tmp, ExitStack() as stack:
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
