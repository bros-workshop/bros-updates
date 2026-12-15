#!/usr/bin/env python3
"""Run inside a fresh TS-1 cockpit test bed: topshelf/test/testbed.sh run python3 -B topshelf/test/frozen-meters.py.
Requires the Bouncer test binaries. Only the Noctalia and Hyprland owned by this sandbox may be used.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import pwd
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time

root = Path(__file__).resolve().parents[2]
home = Path.home().resolve()
rt = Path(os.environ["XDG_RUNTIME_DIR"])
if os.getenv("TOPSHELF_TESTBED") != "1" or home == Path(pwd.getpwuid(os.getuid()).pw_dir):
    sys.exit("needs a sandbox HOME and TOPSHELF_TESTBED")
for key in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
    if not Path(os.environ[key]).resolve().is_relative_to(home):
        sys.exit(f"{key} is outside the sandbox")
os.environ.update(HYPRBRO_ROOT=str(root), HYPRBRO_ONLY="topshelf", HYPRBRO_NOCTALIA_OK="1")
sys.dont_write_bytecode = True
sys.path.insert(0, str(root / "send/lib"))
from send.env import atomic_write, state_dir

def peer(path):
    with socket.socket(socket.AF_UNIX) as conn:
        conn.connect(str(path))
        pid, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    environ = Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
    if uid != os.getuid() or os.fsencode(f"HOME={home}") not in environ:
        sys.exit(f"socket {path} belongs to a different session")
    return pid

wl = os.environ["WAYLAND_DISPLAY"]
hp = peer(rt / wl)
npid = peer(rt / f"noctalia-{wl}.sock")
if peer(rt / "hypr" / os.environ["HYPRLAND_INSTANCE_SIGNATURE"] / ".socket.sock") != hp:
    sys.exit("Wayland display and hyprctl target differ")
state = state_dir()
if not state.resolve().is_relative_to(home):
    sys.exit("Send state outside sandbox")
diag = state / "topshelf"
diag.mkdir(parents=True, exist_ok=True)

def cmd(*args):
    return subprocess.check_output(args, text=True, timeout=12).strip()

def ipc(event, payload):
    result = cmd("noctalia", "msg", "plugin", "hyprbro/topshelf:pulse", "all", event, payload)
    assert result.startswith("ok:"), result

def health():
    with tempfile.NamedTemporaryFile(dir=diag, prefix="health.") as f:
        name = Path(f.name).name
        ipc("health", name)
        for _ in range(25):
            try:
                return json.loads(Path(f.name).read_text())
            except ValueError:
                time.sleep(.02)
        raise AssertionError("Pulse failed to answer")

def until(label, predicate, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            print("PASS", label, flush=True)
            return
        time.sleep(.15)
    raise AssertionError(label)

def write(level, component):
    atomic_write(state / "send", level + "\n")
    atomic_write(state / "send.json", json.dumps({"level": level, "components": {"topshelf": component}}))

def dispatch(expr):
    assert cmd("hyprctl", "dispatch", expr) == "ok", expr

def dpms(setting):
    dispatch(f'hl.dsp.dpms({{action="{setting}",monitor="TS-1"}})')

def helpers():
    result = {}
    for pid in subprocess.run(["pgrep", "-P", str(npid)], capture_output=True, text=True).stdout.split():
        proc = Path("/proc") / pid
        try:
            name = (proc / "comm").read_text().strip()
            args = (proc / "cmdline").read_bytes().split(b"\0")
            if name in ("dbus-monitor", "udevadm", "pactl") and args[1] in (b"--session", b"monitor", b"subscribe"):
                result[name] = int(pid)
        except (OSError, IndexError):
            pass
    return result

bro = root / "bin/bro"
cmd(bro, "hooks", "register", "topshelf")
assert cmd(bro, "hooks", "list", "send") == str(root / "topshelf")
dispatch('hl.dsp.focus({monitor="TS-1"})')
dispatch('hl.dsp.focus({workspace="name:gaming"})')
game = subprocess.Popen(["kitty", "--config", "NONE", "--class", "steam_app_2088570", "sleep", "120"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    until("game mapped", lambda: any(c["pid"] == game.pid for c in json.loads(cmd("hyprctl", "-j", "clients"))))
    dispatch('hl.dsp.window.fullscreen({mode="fullscreen", action="set"})')
    until("named workspace covers TS-1", lambda: health()["covered"].get("TS-1"))
    for _ in range(7):
        ipc("covered", "")
    write("locked-in", "locked-in")
    cmd(bro, "hooks", "run", "send", "locked-in")
    until("batch enters locked-in", lambda: health()["level"] == "locked-in")
finally:
    game.terminate()
    game.wait(timeout=5)

before = health()["tick"]
write("chill", "full-send")  # omit IPC; intentionally disagree with the global level
doctor = subprocess.run([root / "topshelf/hooks/doctor"], capture_output=True, text=True)
assert doctor.returncode == 1 and "differs from Send level" in doctor.stdout, doctor
until("missed atomic transition resumes sampling within one idle tick",
      lambda: (s := health())["level"] == "full-send" and s["tick"] > before and not s["covered"].get("TS-1"), 16.5)

# Bouncer's test build stubs authentication while exercising the actual session-lock protocol.
bouncer = root / "bouncer/build/bouncer-test"
forbidden = set(cmd("pgrep", "-x", "Hyprland").split()) - {str(hp)}
lockenv = dict(os.environ, BOUNCER_TEST_ALLOW="1", BOUNCER_TEST_FORBID_PID=",".join(forbidden),
               BOUNCER_NO_GL="1", BOUNCER_MAIN_OUTPUT="TS-1", BOUNCER_RUNTIME_DIR=str(home / "lock-run"))
Path(lockenv["BOUNCER_RUNTIME_DIR"]).mkdir(exist_ok=True)
subprocess.run([bouncer, "lock", "-d", "--no-anim"], check=True, env=lockenv, timeout=10)
try:
    until("test locker holds nested session", lambda: subprocess.run([bouncer, "status"], env=lockenv, capture_output=True, text=True).stdout.strip() == "locked")
    ipc("idle", "1")
    dpms("off")
    until("idle tick observes DPMS off", lambda: health()["covered"].get("TS-1"), 16.5)
finally:
    dpms("on")
    subprocess.run([root / "bouncer/build/test/vinput", "--output", "TS-1", "type:hunter2", "key:Return"],
                   check=True, env=lockenv, timeout=6)
until("stub unlocks nested session", lambda: subprocess.run([bouncer, "status"], env=lockenv, capture_output=True, text=True).stdout.strip() == "unlocked")
ipc("idle", "0")
until("uncovered meters healthy", lambda: (s := health())["covered"].get("TS-1") is None and not s["stale"])
old = helpers()
assert "dbus-monitor" in old, old
for pid in old.values():
    os.kill(pid, signal.SIGTERM)
until("helper replacement: " + ", ".join(sorted(old)), lambda: all(helpers().get(k) not in (None, v) for k, v in old.items()), 35)
write("full-send", "full-send")
cmd(bro, "hooks", "run", "send", "full-send")
print("PASS final batch and Pulse probe", health(), flush=True)
ipc("stall-clock", "")
until("doctor detects a stalled clock with Pulse still answering",
      lambda: "meters not ticking" in subprocess.run([root / "topshelf/hooks/doctor"],
                                                     capture_output=True, text=True).stdout, 9)
cmd("noctalia", "msg", "plugins", "disable", "hyprbro/topshelf")
try:
    doctor = subprocess.run([root / "topshelf/hooks/doctor"], capture_output=True, text=True)
    assert doctor.returncode == 1 and "meters not ticking" in doctor.stdout, doctor
    print("PASS doctor reports a stopped Pulse", flush=True)
finally:
    cmd("noctalia", "msg", "plugins", "enable", "hyprbro/topshelf")
