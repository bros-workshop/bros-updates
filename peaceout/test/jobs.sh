#!/bin/bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# The direct path must not close a session, even if it can't display the warning.
set -euo pipefail
bin=${1:?path to the freshly built hyprbro-peace}
export PEACEOUT_TEST=1 HYPRBRO_TEST=1
export PEACEOUT_TEST_JOB="Backing up Documents"
export PEACEOUT_ACTION_STUB="$HOME/peace-action-stub" WAYLAND_DISPLAY="$XDG_RUNTIME_DIR/missing-display"
export DBUS_SYSTEM_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/missing-system-bus"
unset DISPLAY HYPRLAND_INSTANCE_SIGNATURE WAYLAND_SOCKET
printf '%s\n' '#!/bin/sh' 'printf "%s\n" "$1" >>"$HOME/stub-actions"' >"$PEACEOUT_ACTION_STUB"
chmod +x "$PEACEOUT_ACTION_STUB"
"$bin" actions | python3 -IB -c '
import json, sys
items = {a["id"]:a.get("warn","") for a in json.load(sys.stdin)}
assert items["logout"] == "Backing up Documents. Signing out stops the copy."
assert "Backing up Documents" in items["sleep"] and "Backing up Documents" in items["shutdown"]
assert not items["lock"]'
if "$bin" logout --no-close; then echo "Sign-out skipped the copy warning" >&2; exit 1; fi
test ! -f "$HOME/stub-actions"
"$bin" logout --force --no-close
test "$(cat "$HOME/stub-actions")" = logout
for action in sleep shutdown reboot; do   # an app holds these back: nothing goes ahead before the person was asked
    if "$bin" "$action" --no-close 2>"$HOME/why"; then echo "$action did not ask first" >&2; exit 1; fi
    grep -q "Confirm again to .* anyway" "$HOME/why"
done
test "$(cat "$HOME/stub-actions")" = logout
unset PEACEOUT_TEST_JOB
"$bin" logout --no-close
test "$(wc -l <"$HOME/stub-actions")" = 2
echo "Direct sign-out warns before closing apps. Explicit force and ordinary sign-out reached only the stub."

# The soft option stays next to Restart, even when a pending update
# disables it. A missing system helper omits the option altogether.
for state in "" ready "ready T3 Code is open. Its agents will stop." kernel; do
    PEACEOUT_SOFT="$state" PEACEOUT_TEST_WINDOWS=test PEACEOUT_CAN_FIRMWARE=yes "$bin" actions |
        python3 -IB -c '
import json, sys
state = sys.argv[1]
items = json.load(sys.stdin)
assert len(items) <= 8 and items[1]["id"] == "reboot"
if state:
    soft = items[2]
    assert soft["id"] == "soft" and soft["key"] == "t" and soft["destructive"]
    assert soft["label"] == soft["plain"] == "Soft Reset"
    assert soft["can"] == ("no" if state == "kernel" else "yes")
    assert soft.get("warn", "") == ("An update needs a full Restart." if state == "kernel" else state[6:])
else:
    assert all(item["id"] != "soft" for item in items)
' "$state"
done

# A private mock compositor records every request. In particular, an
# unavailable action must never query or close a window, even with --force.
python3 -IB - "$bin" <<'PY'
import json, os, pathlib, socket, subprocess, sys, threading
bin = sys.argv[1]
stub = pathlib.Path.home() / "stub-actions"
requests = []
os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = "peace-test"
ipc = pathlib.Path(os.environ["XDG_RUNTIME_DIR"]) / "hypr/peace-test/.socket.sock"
ipc.parent.mkdir(parents=True, exist_ok=True)
with socket.socket(socket.AF_UNIX) as server:
    server.bind(str(ipc))
    server.listen()
    def serve():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                requests.append(conn.recv(2048).decode())
                conn.sendall(b'ok')
    threading.Thread(target=serve, daemon=True).start()
    def run(*args, **overrides):
        env = dict(os.environ, PEACEOUT_TEST_WINDOWS="", PEACEOUT_SOFT="")
        env.update(overrides)
        return subprocess.run([bin, *args], env=env, capture_output=True, text=True, timeout=5)
    before = stub.read_text()
    for args, env, why in [
        (["windows"], {}, "find Windows"),
        (["windows", "--force"], {}, "find Windows"),
        (["--check-windows"], {}, "find Windows"),
        (["bootmenu"], {}, "startup menu"),
        (["firmware"], {}, "firmware settings"),
        (["soft"], {}, "Soft Reset"),
        (["soft"], {"PEACEOUT_SOFT": "kernel"}, "An update needs a full Restart."),
        (["sleep"], {"PEACEOUT_CAN_SLEEP":"no"}, "sleep"),
        (["reboot"], {"PEACEOUT_CAN_REBOOT":"no"}, "restart"),
        (["shutdown"], {"PEACEOUT_CAN_SHUTDOWN":"no"}, "shut down"),
    ]:
        requests.clear()
        r = run(*args, **env)
        assert r.returncode == 1 and why in r.stderr, (args, r)
        assert len(requests) == 1 and requests[0].startswith("notify ") and why in requests[0], requests
        assert stub.read_text() == before
    dual = dict(PEACEOUT_TEST_WINDOWS="windows.conf", PEACEOUT_CAN_BOOTMENU="yes")
    assert run("--check-windows", **dual).returncode == 0 and stub.read_text() == before
    assert "windows" not in [x["id"] for x in json.loads(run("actions").stdout)]
    tiles = {x["id"] for x in json.loads(run("actions", **dual).stdout)}
    assert "windows" in tiles and "bootmenu" not in tiles
    for action in ["windows", "bootmenu", "soft"]:
        r = run(action, **dual, PEACEOUT_SOFT="ready")
        assert r.returncode == 0 and stub.read_text().splitlines()[-1] == action, (action,r)
ipc.unlink()
print("Direct actions refused safely. Windows and the unlisted startup menu each reached only the correct stub.")
PY
