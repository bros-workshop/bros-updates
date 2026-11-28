#!/usr/bin/env bash
# Send live test in a NESTED Hyprland: levels applied with hyprctl eval are read back, then bro-sendd follows
# the nested instance's socket2 and reacts to a fake game window (kitty --class steam_app_4242).
# Nothing touches the live session: sandbox HOME, HYPRBRO_HYPR_SIG = the nested signature, fake sysfs
# (AC online), no D-Bus, and the nested compositor from longboard/test/nested-lib.sh.
#   send/test/nested.sh
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
send="$(dirname "$here")"
repo="$(dirname "$send")"
export TMPDIR="${TMPDIR_SEND:-$HOME/.cache/hyprbro/tmp/send}"
OUT="$TMPDIR/nested-$(date +%H%M%S)"
mkdir -p "$OUT" "$send/shots"
. "$repo/longboard/test/nested-lib.sh"
. "$repo/longboard/test/canary.sh"
canary_start "$OUT/canary"
pass=0 fail=0 DPID=""
ok() { pass=$((pass + 1)); printf '  ok   %s\n' "$*"; }
no() { fail=$((fail + 1)); printf '  FAIL %s\n' "$*"; }
cleanup() { [ -n "$DPID" ] && kill "$DPID" 2>/dev/null; nested_stop; }
trap cleanup EXIT

SB="$OUT/home"
mkdir -p "$SB" "$OUT/sysfs/ADP0" "$SB/.local/state/hyprbro/installed"
for c in core longboard send; do echo "time=test" >"$SB/.local/state/hyprbro/installed/$c"; done
echo Mains >"$OUT/sysfs/ADP0/type"; echo 1 >"$OUT/sysfs/ADP0/online"
export HYPRBRO_TEST_FRAGMENTS="$SB/.config/hypr/hyprbro" HYPRBRO_TEST_RELOAD_DIR="$SB/.local/state/hyprbro/reload"
mkdir -p "$HYPRBRO_TEST_RELOAD_DIR"; date +%s.%N >"$HYPRBRO_TEST_RELOAD_DIR/stamp"   # exists before Hyprland arms the watch
nested_start "$OUT" || exit 1
nhc dispatch 'hl.dsp.focus({ monitor = "HBRO" })' >/dev/null
nested_term lbtA "kitty"
nested_term lbtB "notes"

# a test root with only core + longboard + send: no other component's hooks can run from this test
TR="$OUT/root"; mkdir -p "$TR"
for c in core longboard send; do ln -s "$repo/$c" "$TR/$c"; done
export HYPRBRO_ROOT="$TR" HYPRLAND_INSTANCE_SIGNATURE="$NSIG"
BL="$TR/longboard/bin/bro-longboard"
BS="$TR/send/bin/bro-send"
# WAYLAND_DISPLAY = the nested compositor: `noctalia msg` derives its socket from it, and with the shell's live
# display it reached the LIVE Noctalia (incident 2026-11-25 07:29, this script). No Noctalia runs on the nested
# display, so rides here write the baseline only; HYPRBRO_TEST makes the IPC guard strict as well.
run() { WAYLAND_DISPLAY="$NSOCK" HYPRBRO_TEST=1 HYPRBRO_HYPR_SIG="$NSIG" HYPRBRO_NO_LIVE=0 HYPRBRO_SEND_DBUS=0 HYPRBRO_SEND_SYSFS="$OUT/sysfs" "$@"; }
opt() { nested_opt "$1"; }
bopt() { nhc -j getoption "$1" | python3 -c 'import json,sys; print(str(json.load(sys.stdin).get("bool")).lower())'; }
# every knob of Send's fragment for LEVEL, read back from the nested compositor (keys this build lacks are
# skipped, like the fragment's own hl.get_config guard does)
readback() {
    local lv="$1" key want got n=0 skip=0 bad=""
    while read -r key want; do
        got=$(nhc -j getoption "${key//./:}" 2>/dev/null | python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
except ValueError:
    sys.exit(1)
for k in ("bool", "int", "float"):
    if k in d:
        v = d[k]
        print(str(v).lower() if isinstance(v, bool) else f"{float(v):g}")
        break
else:
    sys.exit(1)') || { skip=$((skip + 1)); continue; }
        n=$((n + 1))
        [ "$got" = "$want" ] || bad+=" $key=$got(want $want)"
    done < <(run "$BS" --home "$SB" hypr "$lv" | python3 -c '
import re, sys
for k, v in re.findall(r"\{ \"([a-z_.]+)\", ([^ }]+) \}", sys.stdin.read()):
    print(k, v if v in ("true", "false") else f"{float(v):g}")')
    if [ -z "$bad" ] && [ "$n" -ge 12 ]; then ok "$lv: all $n knobs read back as Send wrote them ($skip not in this build)"
    else no "$lv read-back ($n read, $skip skipped):$bad"; fi
}

run "$BL" --home "$SB" ride golden-era --only longboard send >"$OUT/ride.log" 2>&1
grep -q "Noctalia not reachable\|not sent" "$OUT/ride.log" && ! grep -q "noctalia msg .*: ok" "$OUT/ride.log" \
    && ok "rides here send no Noctalia IPC (no Noctalia on the nested display)" || no "a ride talked to a Noctalia: $(grep -i noctalia "$OUT/ride.log" | head -2)"
echo "== levels applied live (deck golden-era)"
run "$BS" --home "$SB" full-send --force >"$OUT/l1.log" 2>&1
[ "$(opt decoration:blur:passes)" = 4 ] && ok "full-send: blur passes 4 (deck)" || no "full-send passes $(opt decoration:blur:passes)"
[ "$(bopt decoration:motion_blur:enabled)" = true ] && ok "full-send: motion blur on" || no "full-send motion blur $(bopt decoration:motion_blur:enabled)"
readback full-send
nested_shot "$OUT/full-send.png"
run "$BS" --home "$SB" chill >"$OUT/l2.log" 2>&1
[ "$(opt decoration:blur:passes)" = 3 ] && [ "$(opt decoration:blur:size)" = 5 ] && ok "chill: blur 5×3 (deck 5×4)" \
    || no "chill blur $(opt decoration:blur:size)×$(opt decoration:blur:passes)"
[ "$(opt decoration:glow:range)" = 14 ] && ok "chill: glow range 14 kept (no measured saving)" || no "chill glow $(opt decoration:glow:range)"
[ "$(bopt decoration:motion_blur:enabled)" = true ] && [ "$(bopt decoration:wobble:enabled)" = true ] && [ "$(bopt decoration:shadow:enabled)" = true ] \
    && ok "chill: motion blur, wobble, shadow kept" || no "chill dropped a kept knob"
[ "$(opt decoration:active_opacity)" = 0.7 ] && ok "chill: the deck's glass opacity" || no "chill opacity $(opt decoration:active_opacity)"
[ "$(bopt decoration:blur:special)" = false ] && ok "chill: special-workspace blur off" || no "chill special blur on"
[ "$(bopt animations:enabled)" = true ] && ok "chill: animations still on" || no "chill animations off"
nhc animations | grep -A4 'name: windowsIn$' | grep -q 'bezier: bro_quick' && ok "chill: springs swapped for a short bezier" || no "chill: windowsIn curve not trimmed"
readback chill
nested_shot "$OUT/chill.png"
run "$BS" --home "$SB" locked-in >"$OUT/l3.log" 2>&1
[ "$(bopt decoration:blur:enabled)" = false ] && ok "locked-in: blur off" || no "locked-in blur on"
[ "$(bopt decoration:glow:enabled)" = false ] && ok "locked-in: glow off" || no "locked-in glow on"
[ "$(bopt decoration:wobble:enabled)" = false ] && ok "locked-in: wobble off" || no "locked-in wobble on"
[ "$(bopt animations:enabled)" = false ] && ok "locked-in: animations off" || no "locked-in animations on"
[ "$(opt decoration:active_opacity)" = 1.0 ] && ok "locked-in: opaque windows" || no "locked-in opacity $(opt decoration:active_opacity)"
readback locked-in
nested_shot "$OUT/locked-in.png"
run "$BS" --home "$SB" full-send >"$OUT/l4.log" 2>&1
[ "$(opt decoration:blur:passes)" = 4 ] && [ "$(bopt animations:enabled)" = true ] && [ "$(opt decoration:active_opacity)" = 0.7 ] \
    && ok "back to full-send restores the deck look" || no "full-send restore: passes $(opt decoration:blur:passes) opacity $(opt decoration:active_opacity)"
# deck change while chill: the deck sets the look, send keeps scaling it
run "$BS" --home "$SB" chill >/dev/null 2>&1
run "$BL" --home "$SB" ride hellfire --only longboard send >"$OUT/ride2.log" 2>&1
[ "$(opt decoration:rounding)" = 6 ] && [ "$(opt decoration:blur:passes)" = 3 ] && [ "$(opt decoration:blur:size)" = 6 ] \
    && ok "new deck while chill: hellfire look, its own 6×3 blur kept (already chill's cost class)" \
    || no "deck under chill: rounding $(opt decoration:rounding) blur $(opt decoration:blur:size)×$(opt decoration:blur:passes)"
readback chill
errs=$(nhc configerrors 2>/dev/null | grep -v '^$' | head -3)
[ -z "$errs" ] && ok "no config errors" || no "config errors: $errs"

echo "== bro-sendd following the nested instance"
run "$BS" --home "$SB" auto >/dev/null 2>&1
mkdir -p "$SB/.config/hyprbro"
printf '[timing]\ngame_exit_s = 2.0\nmin_dwell_s = 0.5\n' >"$SB/.config/hyprbro/send.toml"
( export HOME="$SB" XDG_CONFIG_HOME="$SB/.config" XDG_DATA_HOME="$SB/.local/share" XDG_STATE_HOME="$SB/.local/state" XDG_CACHE_HOME="$SB/.cache"
  unset HYPRBRO_CONFIG HYPRBRO_STATE HYPRBRO_DECK HYPRBRO_HYPR HYPRBRO_LIB
  exec env HYPRBRO_HYPR_SIG="$NSIG" HYPRBRO_NO_LIVE=0 HYPRBRO_SEND_DBUS=0 HYPRBRO_SEND_SYSFS="$OUT/sysfs" \
      HYPRBRO_SEND_UEVENT="$OUT/uevent.sock" "$TR/send/bin/bro-sendd" ) >"$OUT/sendd.log" 2>&1 &
DPID=$!
lvl() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["level"])' "$SB/.local/state/hyprbro/send.json" 2>/dev/null; }
waitlvl() { for _ in $(seq 1 "$2"); do [ "$(lvl)" = "$1" ] && return 0; sleep 0.1; done; return 1; }
for _ in $(seq 1 150); do grep -q "following Hyprland" "$OUT/sendd.log" 2>/dev/null && break; sleep 0.1; done
grep -q "following Hyprland" "$OUT/sendd.log" && ok "daemon up, following the nested socket2" || no "daemon never connected"
waitlvl full-send 40 && ok "daemon: on AC -> full-send" || no "daemon start level $(lvl)"
env -u DISPLAY WAYLAND_DISPLAY="$NSOCK" HOME="$NHOME" XDG_CONFIG_HOME="$NHOME/.config" XDG_DATA_HOME="$NHOME/.local/share" \
    XDG_STATE_HOME="$NHOME/.local/state" XDG_CACHE_HOME="$NHOME/.cache" kitty --class steam_app_4242 --title "Totally A Game" -o confirm_os_window_close=0 sh -c 'sleep 600' >/dev/null 2>&1 &
GPID=$!
CLIENT_PIDS+=($GPID)
waitlvl locked-in 80 && ok "daemon: steam_app window -> locked-in" || no "daemon did not lock in ($(lvl))"
sleep 0.4
[ "$(bopt decoration:blur:enabled)" = false ] && ok "locked-in applied to the compositor by the daemon" || no "daemon level not applied live"
nested_shot "$OUT/daemon-locked-in.png"
kill "$GPID" 2>/dev/null
sleep 1.0
[ "$(lvl)" = locked-in ] && ok "game closed: hysteresis holds locked-in" || no "left locked-in too early"
waitlvl full-send 60 && ok "game gone for 2 s -> full-send" || no "never left locked-in ($(lvl))"
[ "$(opt decoration:blur:passes)" = 3 ] && ok "full look of the riding deck (hellfire: 3 passes) restored live" || no "restore: passes $(opt decoration:blur:passes)"
kill "$DPID" 2>/dev/null; wait "$DPID" 2>/dev/null; DPID=""
for f in full-send chill locked-in; do
    python3 -c "
from PIL import Image
Image.open('$OUT/$f.png').convert('RGB').resize((960, 540), Image.LANCZOS).save('$send/shots/nested-$f.webp', quality=85)" 2>/dev/null
done
kill -0 "$NPID" 2>/dev/null && ok "nested Hyprland alive" || no "nested Hyprland died"
canary_check "$OUT/canary" && ok "canary: real home untouched" || no "canary: real home changed"
echo "nested send: $pass passed, $fail failed  (artifacts: $OUT)"
[ "$fail" -eq 0 ]
