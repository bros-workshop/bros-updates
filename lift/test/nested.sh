#!/usr/bin/env bash
# lift/test/nested.sh — lift against a REAL Hyprland, nested and invisible: its own output on your
# session is disabled (no window appears there), it renders on a headless LIFT-1. Checks:
#   1. `bro lift --nested` runs scenarios end to end and writes provisional gains (sandbox HOME)
#   2. the effects show up where they must (compositor GPU time for the glass look, frames for the border)
#   3. the overlay comes up, waits for a quiet moment and stops at the first input — the input is a
#      virtual pointer INSIDE the nested instance (your real pointer never moves)
#   4. the live session is untouched: no new client, the same option values, nothing in the real home
# Needs: Hyprland, a parent Wayland session, `make -C lift` (lift-helper), ideally `make -C pacer build`.
# Takes ~3-4 min (MACHINE NOT QUIET is fine: this checks mechanics, not numbers).
set -uo pipefail
LIFT=$(cd "$(dirname "$0")/.." && pwd)
REPO=$(dirname "$LIFT")
REAL_HOME="$HOME"
mkdir -p "$REAL_HOME/.cache/hyprbro/tmp/lift"
T=$(mktemp -d "$REAL_HOME/.cache/hyprbro/tmp/lift/nested-XXXX")
H="$T/home"
mkdir -p "$H"
pass=0 fail=0
ok() { pass=$((pass + 1)); printf '[%(%H:%M:%S)T] ok   %s\n' -1 "$*"; }
no() { fail=$((fail + 1)); printf '[%(%H:%M:%S)T] FAIL %s\n' -1 "$*"; }
[ -n "${WAYLAND_DISPLAY:-}" ] || { echo "needs a parent Wayland session"; exit 2; }
[ -x "$LIFT/build/lift-helper" ] || { echo "build first: make -C $LIFT"; exit 2; }
LIVE_SIG=${HYPRLAND_INSTANCE_SIGNATURE:-}

SB=(env -i HOME="$H" USER="${USER:-lift}" LANG=C.UTF-8 PATH="$T/shim":/usr/local/bin:/usr/bin:/bin TMPDIR="$T"
    XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" XDG_STATE_HOME="$H/.local/state"
    XDG_CACHE_HOME="$H/.cache" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" WAYLAND_DISPLAY="$WAYLAND_DISPLAY"
    HYPRBRO_ROOT="$REPO" LIFT_HELPER="$LIFT/build/lift-helper" LIFT_NESTED_WARMUP=12)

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
        "$REAL_HOME/.local/lib/hyprbro" "$REAL_HOME/.config/cursor-fluid" -printf '%p %T@\n' 2>/dev/null |
        grep -v '/__pycache__/' | sort
}
live_state() {
    [ -n "$LIVE_SIG" ] || return 0
    hyprctl -i "$LIVE_SIG" clients -j | jq -r '[.[] | select(.class != "aquamarine") | .class] | sort | join(",")'
    for k in decoration:glow:enabled decoration:blur:passes plugin:pacer:border_period; do
        hyprctl -i "$LIVE_SIG" getoption "$k" -j 2>/dev/null | jq -c 'del(.set)' 2>/dev/null
    done
}
# a window of OUR nested instance on the live session = a client whose process runs lift's scene.lua
# (other threads' nested instances come and go: they are not ours)
watch_live() {
    [ -n "$LIVE_SIG" ] || return 0
    while :; do
        for pid in $(hyprctl -i "$LIVE_SIG" clients -j 2>/dev/null | jq -r '.[] | select(.class == "aquamarine") | .pid'); do
            grep -qa 'lift/nested/scene.lua' "/proc/$pid/cmdline" 2>/dev/null && echo "$(date +%T) pid $pid" >>"$T/our-windows.log"
        done
        sleep 2
    done
}
canary >"$T/canary.before"
live_state >"$T/live.before"

# ------------------------------------------------------------------------------------------- 1+2: a run
SCN="${LIFT_NESTED_SCENARIOS:-null look border window-fx}"
watch_live & WATCH=$!
# shellcheck disable=SC2086
"${SB[@]}" "$REPO/bin/bro" lift --nested --rounds 3 --window 4 $SCN >"$T/run.out" 2>"$T/run.err"
rc=$?
G="$H/.local/state/hyprbro/gains.json"
[ $rc = 0 ] && [ -f "$G" ] && ok "bro lift --nested ran ($(grep -c 'lift: ' "$T/run.err") log lines)" || { no "bro lift --nested rc=$rc"; tail -n 20 "$T/run.err"; }
if [ -f "$G" ]; then
    [ "$(jq -r '.provisional' "$G")" = true ] && [ "$(jq -r '[.runs[].target] | unique | join(",")' "$G")" = nested ] &&
        ok "gains: target nested, provisional" || no "gains flags: $(jq -c '.runs' "$G" | head -c 300)"
    v=$(jq -r '.scenarios.look.metrics.compositor_gpu_ms | "\(.verdict) \(.mean)"' "$G")
    case "$v" in "measured "*) awk -v m="${v#* }" 'BEGIN{exit !(m>1)}' && ok "look: compositor GPU +${v#* } ms/s (measured)" || no "look gpu: $v" ;;
        *) no "look: compositor GPU not measured ($v)" ;; esac
    if [ "$(jq -r '.scenarios.border.skipped // empty' "$G")" = "" ]; then
        fa=$(jq -r '.scenarios.border.metrics.fps.a // 0' "$G"); fb=$(jq -r '.scenarios.border.metrics.fps.b // 0' "$G")
        awk -v a="$fa" -v b="$fb" 'BEGIN{exit !(b > a + 8)}' && ok "border: frames/s $fa -> $fb (rotation renders ~15 fps)" || no "border fps $fa -> $fb"
    else
        no "border skipped: $(jq -r .scenarios.border.skipped "$G") (make -C pacer build)"
    fi
    ev=$(jq -r '.scenarios["window-fx"].events_per_window // 0' "$G")
    awk -v e="$ev" 'BEGIN{exit !(e >= 1)}' && ok "window-fx: $ev open/close cycles per window" || no "window-fx events: $ev"
    [ "$(jq -r '.scenarios.idle.kind // empty' "$G")" = absolute ] && ok "idle derived from the A/A windows" || no "idle missing"
    "${SB[@]}" "$REPO/bin/bro" lift report >"$T/report.txt" 2>&1 && grep -q PROVISIONAL "$T/report.txt" && ok "report says PROVISIONAL" || no "report: $(head -n 5 "$T/report.txt")"
    mkdir -p "$LIFT/evidence" && cp "$T/report.txt" "$LIFT/evidence/nested-report.txt"
fi

# ------------------------------------------------------------------------------------------- 3: overlay + abort
"${SB[@]}" python3 -I - "$LIFT" "$T" >"$T/overlay.out" 2>&1 <<'EOF'
import os, subprocess, sys, time
sys.path.insert(0, sys.argv[1] + "/lib")
from lift import nested
T = sys.argv[2]
helper = sys.argv[1] + "/build/lift-helper"
n = nested.NestedRun(workdir=T + "/ov", deck="golden-era", plugins=())
t = n.start()
rc = 1
try:
    e = t.client_env()
    load = subprocess.Popen([helper, "load", "--fps", "0", "--app-id", "lift-static"], env=e, stdin=subprocess.PIPE)
    time.sleep(1.0)
    ov = subprocess.Popen([helper, "overlay", "--until", "12:34", "--notice-seconds", "2", "--idle-ms", "800"],
                          env=e, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    lines = []
    def expect(word, timeout):
        end = time.time() + timeout
        while time.time() < end:
            l = ov.stdout.readline().strip()
            lines.append(l)
            if l == word:
                return True
        return False
    print("ready", expect("ready", 5))
    time.sleep(0.7)
    subprocess.run(["grim", "-o", "LIFT-1", T + "/overlay-notice.png"], env=e)
    print("idle", expect("idle", 5))
    time.sleep(2.0)
    subprocess.run(["grim", "-o", "LIFT-1", T + "/overlay-pill.png"], env=e)
    subprocess.run([helper, "poke", "--count", "3"], env=e, stdout=subprocess.DEVNULL)
    print("input", expect("input", 5))
    ov.wait(timeout=5)
    print("exit", ov.returncode)
    load.terminate()
finally:
    n.stop()
EOF
grep -q '^ready True' "$T/overlay.out" && ok "overlay up" || no "overlay ready: $(cat "$T/overlay.out")"
grep -q '^idle True' "$T/overlay.out" && ok "overlay waited for a quiet moment (idle)" || no "overlay idle"
grep -q '^input True' "$T/overlay.out" && grep -q '^exit 3' "$T/overlay.out" && ok "virtual-pointer input in the nested instance -> 'input', exit 3 (abort)" || no "abort: $(cat "$T/overlay.out")"
mkdir -p "$LIFT/shots"
for s in notice pill; do
    [ -f "$T/overlay-$s.png" ] && magick "$T/overlay-$s.png" -resize 50% "$LIFT/shots/overlay-$s.webp" 2>/dev/null && ok "shot: shots/overlay-$s.webp"
done

# ------------------------------------------------------------------------------------------- 4: untouched
kill "$WATCH" 2>/dev/null
[ ! -s "$T/our-windows.log" ] && ok "no window of lift's nested instance ever appeared on the live session (sampled every 2 s)" ||
    no "lift's nested instance showed a window on the live session: $(head -n 3 "$T/our-windows.log")"
w=$(live_writes); [ -z "$w" ] && ok "every hyprctl call lift made to the live instance was a read ($(grep -c . "$T/hyprctl.log" 2>/dev/null || echo 0) calls logged)" ||
    no "lift sent the live instance a non-read: $(head -n 3 <<<"$w")"
live_state >"$T/live.after"
if diff "$T/live.before" "$T/live.after" >"$T/live.diff"; then ok "live session: same clients, same option values"
else no "live session changed (another agent, or us?): $(head -n 6 "$T/live.diff")"; fi
canary >"$T/canary.after"
if diff "$T/canary.before" "$T/canary.after" >/dev/null; then ok "nothing in the real home changed"
else no "the real home changed during the test (another agent's live install, or a leak?): $(diff "$T/canary.before" "$T/canary.after" | grep '^>' | cut -c3- | cut -d' ' -f1 | head -n 6 | xargs)"; fi
pgrep -f "$T" >/dev/null && no "processes from this test still running: $(pgrep -af "$T" | head -3)" || ok "no leftover processes"
echo "lift nested: $pass passed, $fail failed (sandbox: $T)"
[ "$fail" -eq 0 ]
