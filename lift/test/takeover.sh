#!/usr/bin/env bash
# lift/test/takeover.sh — the LIVE code path of `bro lift` (preflight, overlay, workspace takeover, restore
# file, abort on input, restore, unattended --wait-idle with resume) aimed at a nested, invisible Hyprland
# through the test-only `--instance SIG`. Your session is never targeted: input is a virtual pointer inside
# the nested instance, systemctl is a stub, HOME/XDG are a sandbox. ~2 min.
set -uo pipefail
LIFT=$(cd "$(dirname "$0")/.." && pwd)
REPO=$(dirname "$LIFT")
REAL_HOME="$HOME"
mkdir -p "$REAL_HOME/.cache/hyprbro/tmp/lift"
T=$(mktemp -d "$REAL_HOME/.cache/hyprbro/tmp/lift/takeover-XXXX")
[ -n "${WAYLAND_DISPLAY:-}" ] || { echo "needs a parent Wayland session"; exit 2; }
[ -x "$LIFT/build/lift-helper" ] || { echo "build first: make -C $LIFT"; exit 2; }
mkdir -p "$T/stubs" "$T/home"
printf '#!/bin/sh\necho "systemctl $*" >>"%s/systemctl.log"\nexit 3\n' "$T" >"$T/stubs/systemctl"
chmod +x "$T/stubs/systemctl"
H="$T/home"
# every hyprctl lift runs goes through a logging shim: proof that the live instance only ever got reads
mkdir -p "$T/shim"
printf '#!/bin/sh\necho "$*" >>"%s/hyprctl.log"\nexec /usr/bin/hyprctl "$@"\n' "$T" >"$T/shim/hyprctl"
chmod +x "$T/shim/hyprctl"
live_writes() {  # calls aimed at the live instance with a verb that isn't a read
    [ -n "$LIVE_SIG" ] && [ -f "$T/hyprctl.log" ] || return 0
    grep -E -- "(--instance|-i) $LIVE_SIG" "$T/hyprctl.log" |
        grep -Ev -- "(--instance|-i) $LIVE_SIG (-j )?(clients|monitors|version|instances|getoption|layers|activewindow|cursorpos|pacer|plugin list)( |$)" || true
}
canary() {
    find "$REAL_HOME/.config/hypr" "$REAL_HOME/.config/hyprbro" "$REAL_HOME/.local/state/hyprbro" \
        "$REAL_HOME/.local/lib/hyprbro" -printf '%p %T@\n' 2>/dev/null | grep -v '/__pycache__/' | sort
}
canary >"$T/canary.before"
env -i HOME="$H" USER="${USER:-lift}" LANG=C.UTF-8 PATH="$T/shim:$T/stubs:/usr/local/bin:/usr/bin:/bin" TMPDIR="$T" \
    XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" XDG_STATE_HOME="$H/.local/state" \
    XDG_CACHE_HOME="$H/.cache" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" WAYLAND_DISPLAY="$WAYLAND_DISPLAY" \
    HYPRBRO_ROOT="$REPO" LIFT_HELPER="$LIFT/build/lift-helper" \
    python3 -I - "$LIFT" "$T" <<'EOF'
import json, os, subprocess, sys, threading, time
from pathlib import Path
sys.path.insert(0, sys.argv[1] + "/lib")
from lift import nested
LIFT, T = sys.argv[1], Path(sys.argv[2])
REPO = str(Path(LIFT).parent)
helper = LIFT + "/build/lift-helper"
passed = failed = 0
def ok(c, msg):
    global passed, failed
    print(("ok   " if c else "FAIL ") + msg, flush=True)
    passed += bool(c); failed += (not c)

n = nested.NestedRun(workdir=str(T / "n"), deck="golden-era", plugins=("pacer",))
t = n.start()
try:
    time.sleep(10)
    e = t.client_env()
    keys = ["plugin:pacer:border_period", "plugin:pacer:idle_pause_seconds", "decoration:glow:enabled"]
    def opts():  # values only: Hyprland's "set" flag stays true for an option lift touched (harmless, see README)
        return {k: {a: b for a, b in (t.hyprctl("getoption", k, js=True) or {}).items() if a != "set"} for k in keys}
    def ws():
        return [m["activeWorkspace"]["name"] for m in t.monitors() if m["name"] == "LIFT-1"]
    before, ws0 = opts(), ws()
    st = Path(os.environ["XDG_STATE_HOME"]) / "hyprbro"
    rf = st / "lift/restore.json"

    def poke_when_running(delay, shots=None):
        end = time.time() + 120
        while time.time() < end and not rf.exists():
            time.sleep(0.2)
        time.sleep(delay)
        during.append(ws())
        if shots:
            subprocess.run(["grim", "-o", "LIFT-1", str(T / shots)], env=e)
        subprocess.run([helper, "poke", "--count", "2"], env=e, stdout=subprocess.DEVNULL)

    during = []
    base = [REPO + "/bin/bro", "lift", "--instance", t.sig, "--force", "--profile", "dev", "--rounds", "3", "--window", "3"]
    # 1. attended run, input mid-scenario -> stop, restore, partial results saved
    # after the A/A floor (2 rounds x 2 windows of 3+2 s + warm-up): the input lands inside `border`
    th = threading.Thread(target=poke_when_running, args=(27, "takeover.png")); th.start()
    r = subprocess.run(base + ["--yes", "border"], capture_output=True, text=True, timeout=300)
    th.join()
    (T / "attended.err").write_text(r.stderr)
    ok(r.returncode == 3, f"attended: input stops the run (rc {r.returncode})")
    ok(during and during[0] == ["lift"], f"attended: the monitor was on workspace 'lift' during the run ({during})")
    ok("you touched something" in r.stderr, "attended: says why it stopped")
    ok(not rf.exists(), "attended: restore file gone (everything put back)")
    ok(opts() == before, "attended: options read back identical to before")
    ok(ws() == ws0, f"attended: workspace back ({ws()} == {ws0})")
    ok(not [c for c in t.clients() if c["class"].startswith("lift-")], "attended: lift windows closed")
    ok(not [l for l in t.hyprctl("layers", js=True).get("LIFT-1", {}).get("levels", {}).get("3", []) if l.get("namespace") == "hyprbro-lift"],
       "attended: overlay gone")
    runs = sorted((st / "lift/runs").glob("*.json"))
    j = json.loads(runs[-1].read_text()) if runs else {}
    ok(any("aborted" in w for w in j.get("provisional_why", [])), "attended: partial run saved, marked aborted")
    # 2. unattended: waits for idle, an interruption restores + waits again + resumes, then completes
    th = threading.Thread(target=poke_when_running, args=(7,)); th.start()
    r = subprocess.run(base + ["--wait-idle", "0.05", "--max-aborts", "3", "border"], capture_output=True, text=True, timeout=400)
    th.join()
    (T / "unattended.err").write_text(r.stderr)
    runs = sorted((st / "lift/runs").glob("*.json"))
    j = json.loads(runs[-1].read_text()) if runs else {}
    ok(r.returncode == 0, f"unattended: completes after an interruption (rc {r.returncode})")
    ok(j.get("interruptions") == 1, f"unattended: 1 interruption recorded ({j.get('interruptions')})")
    b = j.get("scenarios", {}).get("border", {})
    ok("metrics" in b and b.get("rounds", 0) >= 3, "unattended: border measured after the resume")
    ok("waiting for the next quiet moment" in r.stderr, "unattended: said it waits again")
    o1, w1 = opts(), ws()
    ok(o1 == before and w1 == ws0 and not rf.exists(),
       "unattended: everything put back" + ("" if o1 == before and w1 == ws0 and not rf.exists() else
                                            f" — opts {o1} vs {before}, ws {w1} vs {ws0}, restore file {rf.exists()}"))
    sl = T / "systemctl.log"
    ok(not sl.exists() or "stop" not in sl.read_text(), "no user service was stopped (--instance never manages services)")
finally:
    n.stop()
print(f"RESULT {passed} {failed}")
sys.exit(1 if failed else 0)
EOF
rc=$?
LIVE_SIG=${HYPRLAND_INSTANCE_SIGNATURE:-}
w=$(live_writes); if [ -z "$w" ]; then echo "ok   the live instance only ever got reads"; else echo "FAIL non-read sent to the live instance: $(head -n 3 <<<"$w")"; rc=1; fi
canary >"$T/canary.after"
if diff "$T/canary.before" "$T/canary.after" >"$T/canary.diff"; then echo "ok   nothing in the real home changed"
else echo "FAIL the real home changed (another agent's live install, or a leak?): $(grep '^>' "$T/canary.diff" | cut -c3- | cut -d' ' -f1 | head -n 6 | xargs)"; rc=1; fi
if [ -f "$T/takeover.png" ]; then
    mkdir -p "$LIFT/shots" && magick "$T/takeover.png" -resize 50% "$LIFT/shots/takeover-nested.webp" && echo "shot: shots/takeover-nested.webp"
fi
echo "sandbox: $T"
exit $rc
