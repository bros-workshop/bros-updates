"""Run on a private display through nested-run and testguard. Pass the candidate hyprbro-zone."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import tempfile
import time


def wait_for(test, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if test():
            return
        time.sleep(.04)
    raise AssertionError(f"condition not met in {timeout} seconds")


def check(binary, runtime):
    display = Path(os.environ["XDG_RUNTIME_DIR"]) / os.environ["WAYLAND_DISPLAY"]
    if not display.is_socket() or not display.resolve().is_relative_to(runtime):
        raise SystemExit("requires a private testguard display")
    with tempfile.TemporaryDirectory(dir=runtime, prefix="zone-") as tmp:
        home = Path(tmp)
        config, suspended = home / "zone.toml", home / "would-suspend"
        config.write_text('[zone]\nlock = "/usr/bin/false"\n[ac]\nidle = 0\nsuspend = 0\n')
        env = dict(os.environ, ZONE_NO_SYSTEM_BUS="1", BRO_ON_AC="1", ZONE_TEST="1", HYPRBRO_RUNTIME=tmp,
                   ZONE_CONFIG=str(config), ZONE_SUSPEND_CMD="/usr/bin/touch " + shlex.quote(str(suspended)),
                   DBUS_SYSTEM_BUS_ADDRESS="unix:path=/nonexistent", DBUS_SESSION_BUS_ADDRESS="unix:path=/nonexistent")
        watcher = subprocess.Popen([binary, "watch"], env=env, start_new_session=True)
        try:
            wait_for((home / "zone.sock").is_socket, 4)

            def ctl(*command, success=True):
                result = subprocess.run([binary, *command], capture_output=True, text=True, timeout=3, env=env)
                assert result.returncode == int(not success), (command, result)
                return result.stdout

            def status():
                return json.loads(ctl("status"))["inhibit"]

            def hold(revision, ticket, seconds, success=True):
                ctl("inhibit", f"hold:{revision}:{ticket}:{seconds}", success=success)

            first = status()
            rev = first["revision"]
            assert rev > 0 and first["ticket"] == first["user_s"] == 0
            for value in ("-1", "0", "1.5", "86401", "600:0", "3x", "18446744073709551616"):
                hold(rev, 98, value, False)
            hold(rev, 0, 10, False)
            assert status() == first
            hold(rev, 101, 60)
            held = status()
            assert held["ticket"] == 101 and 58 <= held["user_s"] <= 60
            hold(rev, 102, 60, False)
            hold(held["revision"], 102, 0, False)
            hold(held["revision"], 102, 60, False)
            hold(held["revision"], 101, 0)
            assert status()["user_s"] == 0
            hold(held["revision"], 101, 0, False)

            # An equal manual timer and an indefinite hold must both outlive an old Put back.
            hold(status()["revision"], 123, 60)
            ours = status()
            ctl("inhibit", "60")
            hold(ours["revision"], 123, 0, False)
            manual = status()
            assert manual["user_s"] > 0 and not manual["ticket"]
            hold(manual["revision"], 123, 60, False)
            ctl("inhibit", "on")
            assert status()["user_s"] == -1
            ctl("inhibit", "toggle")
            assert status()["user_s"] == 0

            # No saver here. Let the suspend notification fire during the hold.
            # No status requests can wake the watcher between reload and the marker.
            hold(status()["revision"], 456, 3)
            config.write_text('[zone]\nlock = "/usr/bin/false"\n[ac]\nidle = 0\nsuspend = 1\n')
            ctl("reload")
            time.sleep(1.8)
            assert not suspended.exists()
            wait_for(suspended.exists, 5)
            assert not status()["user_s"] and not status()["ticket"]
            print("Zone accepted only the matching hold, expired it unaided and resumed the suspend countdown.")
        finally:
            if watcher.poll() is None:
                os.killpg(watcher.pid, signal.SIGTERM)
                try:
                    watcher.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    os.killpg(watcher.pid, signal.SIGKILL)
                    watcher.wait()
                    raise


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve(), Path(os.environ["HYPRBRO_TEST_RUNTIME"]).resolve())
