#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Welcome end to end in a hidden nested Hyprland (special workspace, headless output WLC, never the live IPC):
# real picks change the nested compositor through the real LongBoard (sandbox HOME), the moves tutorial is driven
# by real Hyprland events (windows closing, fullscreen, workspace switches, windows and layers of the classes the
# real moves open), undo-all restores the overrides, and the best moments are captured.
#   test/nested.sh            -> ~/.cache/hyprbro/tmp/welcome/nested/ (+ shots with SHOTS=1 into welcome/shots/)
set -u
here=$(cd "$(dirname "$0")" && pwd)
export TMPDIR="${TMPDIR_WELCOME:-$HOME/.cache/hyprbro/tmp/welcome}"; mkdir -p "$TMPDIR"
OUT="$TMPDIR/nested"; rm -rf "$OUT"; mkdir -p "$OUT/frames"
. "$here/nested-lib.sh"
. "$here/world.sh"
fails=0
ok() { printf '  ✓ %s\n' "$*"; }
no() { printf '  ✗ %s\n' "$*"; fails=$((fails + 1)); }
world_setup "$OUT/world"
nested_start "$OUT" "$SB" "$here/nested.lua" "${SIZE:-1920x1080}" "${SCALE:-1}" || exit 1
trap 'nested_stop' EXIT
AQ="$SB/.local/state/fake-aq"
N=(WELCOME_APP_QUEUE="$here/fake-app-queue.py" FAKE_AQ_DIR="$AQ" WELCOME_DEBUG_EVENTS=1 WAYLAND_DISPLAY="$NSOCK" HYPRLAND_INSTANCE_SIGNATURE="$NSIG" HYPRBRO_HYPR_SIG="$NSIG" HYPRBRO_NO_LIVE=0)
wenv "${N[@]}" WELCOME_TEST_WALLPAPER="$REPO/longboard/decks/golden-era/wallpaper.jpg" qs -p "$here/bg/shell.qml" >"$OUT/bg.log" 2>&1 &
CLIENT_PIDS+=($!)
# LongBoard's first ride in a fresh sandbox writes its fragment and asks for a config reload (core's loader channel,
# which this test compositor doesn't watch); every later ride applies live. Prime it so the picks below are live.
wenv "${N[@]}" "$TR/bin/bro" deck ride golden-era >"$OUT/prime.log" 2>&1
QML="$REPO/welcome/ui/shell.qml"
wenv "${N[@]}" "$TR/bin/bro" welcome --route full --chapter hello >"$OUT/welcome.log" 2>&1 &
CLIENT_PIDS+=($!)
ipc() { wenv "${N[@]}" qs -p "$QML" ipc call welcome "$@" 2>>"$OUT/ipc.err"; }
where() { ipc where; }
jq_() { python3 -c "import json,sys; d=json.loads(sys.argv[1]); print(eval(sys.argv[2]))" "$1" "$2" 2>/dev/null; }
wait_opt() { # OPTION VALUE [TRIES]: the live value, once it equals VALUE (a deck ride applies at its batch end)
    local v; for _ in $(seq 1 "${3:-40}"); do v=$(opt "$1"); [ "$v" = "$2" ] && break; sleep 0.25; done; echo "$v"; }
opt() { nhc -j getoption "$1" 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("float", d.get("int", d.get("str", ""))))'; }
idle() { for _ in $(seq 1 60); do [ "$(jq_ "$(where)" 'd["busy"]')" = False ] && return 0; sleep 0.25; done; return 1; }
shot() { nested_shot "$OUT/$1.png"; }
film() { # NAME MS: grab frames for an animated webp
    local n=$1 t=$2 i=0 end; end=$(( $(date +%s%N) + t * 1000000 ))
    mkdir -p "$OUT/frames/$n"
    while [ "$(date +%s%N)" -lt "$end" ]; do nested_shot "$OUT/frames/$n/$(printf %04d $i).png"; i=$((i + 1)); done
    echo "$i" >"$OUT/frames/$n/count"
}
over() { # NAMESPACE MS: a stand-in layer surface
    wenv "${N[@]}" WELCOME_TEST_NS="$1" WELCOME_TEST_MS="$2" qs -p "$here/layer/shell.qml" >/dev/null 2>&1 &
}
win() { # CLASS: a stand-in window of that class (kitty; the step puts it away, test/nested-moves.sh checks that part)
    wenv "${N[@]}" kitty --class "$1" -o confirm_os_window_close=0 -o remember_window_size=no sh -c 'sleep 60' >/dev/null 2>&1 &
}
next_move() { sleep 1.2; ipc moveNext >/dev/null 2>&1; sleep 1.4; }   # past the step's "nailed it" linger

echo "== start"
for _ in $(seq 1 120); do [ "$(jq_ "$(where)" 'd["chapter"]')" = hello ] && break; sleep 0.25; done
w=$(where); [ "$(jq_ "$w" 'd["chapter"]')" = hello ] && ok "Welcome opened on hello" || no "not open: $w"
film hello 2200
shot hello
if ipc measure | python3 -I "$here/layout_check.py" --tour-frame "$OUT/hello.png"; then
    ok "Quick and Full are painted in their measured positions"
else
    no "opening route cards are missing or unreadable"
fi
[ "$(jq_ "$(where)" 'd["dontShow"]')" = True ] && ok "hello: \"don't show this again\" starts checked" || no "box state $(jq_ "$(where)" 'd["dontShow"]')"
ipc guide plain; sleep 1.2; shot hello-plain
ipc guide lilbro; sleep 1.2

echo "== apps first, Steam through its own window"
ipc next; sleep 3; idle
[ "$(jq_ "$(where)" 'd["chapter"]')" = apps ] && ok "next -> apps (before the look)" || no "next went to $(jq_ "$(where)" 'd["chapter"]')"
shot apps-first
ipc apps mike; sleep 0.8
mkdir -p "$AQ"; echo downloading >"$AQ/phase"
ipc apps install; sleep 4
[ "$(jq_ "$(where)" 'd["steam"].get("client_phase")')" = downloading ] && ok "release Steam warming up in the background (the backend's phases)" || no "steam: $(jq_ "$(where)" 'd["steam"]')"
shot apps-steam-warming
echo ready >"$AQ/phase"; sleep 3.5; shot apps-steam-ready
ipc steamSignIn; sleep 2
[ -e "$AQ/signed-in-window" ] && ok "sign in to Steam now -> app-queue sign-in (Steam's own window; no password in Welcome)" || no "sign-in not handed over"
grep -qi "pass" "$AQ/calls.log" && no "a password-like word reached the backend" || ok "the backend got no credential: $(tr '\n' ' ' <"$AQ/calls.log")"
mkdir -p "$SB/.local/share/Steam/config"; printf '"users"\n{\n "1" { "AccountName" "demo" }\n}\n' >"$SB/.local/share/Steam/config/loginusers.vdf"
sleep 3; shot apps-steam-signed-in
[ "$(jq_ "$(where)" 'd["steam"].get("signed_in")')" = True ] && ok "Steam card: signed in ✓ (read from Steam's own file, yes/no only)" || no "signed_in not seen"
rm -f "$SB/.local/share/Steam/config/loginusers.vdf"

echo "== the look, applied live"
ipc next; sleep 2.5; idle
[ "$(jq_ "$(where)" 'd["chapter"]')" = deck ] && ok "apps -> deck" || no "apps did not go to deck"
before_border=$(opt general:border_size)
ipc pick deck '"hellfire"'; sleep 1; idle
after_border=$(wait_opt general:border_size 3)
[ "$after_border" = 3 ] && ok "rode hellfire: border $before_border -> $after_border px in the nested compositor" || no "hellfire not applied (border $after_border)"
shot deck-hellfire
ipc guide plain; sleep 1.2; shot deck-plain; ipc guide lilbro; sleep 1.2; shot deck-lilbro
ipc pick deck '"golden-era"'; sleep 1; idle; wait_opt general:border_size 2 >/dev/null
ipc go glass; sleep 2.5
ipc pick opacity_active 0.9; sleep 1; idle; sleep 0.8
v=$(opt decoration:active_opacity); python3 -c "import sys; sys.exit(abs(float('$v')-0.9)>1e-3)" && ok "glass: active opacity 0.9 live ($v)" || no "active opacity $v"
shot glass-0.9
ipc undo; sleep 1; idle; sleep 1
v=$(opt decoration:active_opacity); python3 -c "import sys; sys.exit(abs(float('$v')-0.7)>1e-3)" && ok "put this chapter back: active opacity 0.7 again ($v)" || no "undo left $v"
ipc go borders; sleep 2.5; ipc pick width 4; sleep 1; idle; sleep 0.8
[ "$(opt general:border_size)" = 4 ] && ok "borders: 4 px live" || no "border $(opt general:border_size)"
shot borders-4
ipc go cube; sleep 2.5; ipc pick wrap true; sleep 1; idle; sleep 0.6; shot cube
python3 -c "import json,sys; d=json.load(open('$SB/.config/hyprbro/deck-overrides.json')); sys.exit(d['all']['kickflip']['wrap'] is not True)" && ok "cube: wrap written for every deck" || no "wrap not in overrides"
ipc go bar; sleep 2.5; ipc pick profile '"hud"'; sleep 1; idle
grep -q '"hud"' "$SB/.config/hyprbro/topshelf.json" && ok "bar: Top Shelf profile hud" || no "shelf profile"
shot bar-hud

echo "== the moves (real events)"
ipc go moves; sleep 3
step() { jq_ "$(where)" 'd["move"]'; }
[ "$(step)" = flames ] && ok "moves start at: flick it into the flames" || no "first move $(step)"
film moves-intro 900
nhc dispatch 'hl.dsp.focus({ window = "title:^(bro-welcome-sample-lesson)$" })' >/dev/null; sleep 0.4
nhc dispatch 'hl.dsp.window.close()' >/dev/null; sleep 1.6
[ "$(step)" = closer ] && ok "closing the sample window passed move 1" || no "after close: $(step)"
shot moves-2
for _ in $(seq 1 20); do nhc clients | grep -q bro-welcome-sample-lesson && break; sleep 0.2; done
nhc dispatch 'hl.dsp.focus({ window = "title:^(bro-welcome-sample-lesson)$" })' >/dev/null; sleep 0.3
nhc dispatch 'hl.dsp.window.fullscreen()' >/dev/null; sleep 0.6; nhc dispatch 'hl.dsp.window.fullscreen()' >/dev/null; sleep 1.6
[ "$(step)" = cube ] && ok "fullscreen in and out passed move 2" || no "after fullscreen: $(step)"
r=$(nhc dispatch 'hl.dsp.focus({ workspace = 3 })'); echo "    (dispatch: $r)"; next_move
[ "$(step)" = launcher ] && ok "a workspace switch passed move 3" || no "after workspace: $(step)"
ipc moveSkip; sleep 1.2
win hypr-search; next_move
[ "$(step)" = shortcuts ] && ok "the search window (class hypr-search) passed move 4" || no "after search: $(step)"
win hypr-shortcuts; next_move
[ "$(step)" = shelf ] && ok "the shortcut sheet (class hypr-shortcuts) passed move 5" || no "after shortcuts: $(step)"
over noctalia-panel 700; sleep 2
[ "$(step)" = talk ] && ok "the shelf panel (layer noctalia-panel) passed move 6" || no "after shelf: $(step)"
win hyprbro-term; sleep 2.5; shot moves-talk
ipc moveDone talk; next_move
[ "$(step)" = dial ] && ok "the terminal opened -> 'I typed it' passed move 7" || no "after talk: $(step)"
over hyprbro-peace 700; sleep 2
[ "$(step)" = brb ] && ok "the power menu (layer hyprbro-peace) passed move 8" || no "after dial: $(step)"
over hyprbro-bouncer 700; sleep 2
[ "$(step)" = panic ] && ok "the lock's reveal (layer hyprbro-bouncer) passed move 9" || no "after brb: $(step)"
shot moves-panic
[ "$(cat "$SB/.local/state/hyprbro/welcome/lesson" 2>/dev/null)" = panic ] && ok "the panic lesson is marked for the bail hook" || no "lesson marker"
ipc cheer; film cheer 1300

echo "== the rest"
for c in wallpaper glass borders motion effects cursor icons lock saver plasma power; do ipc go $c; sleep 2.6; shot "$c"; done
ipc go "done"; sleep 4; shot "done"
ipc pause true; sleep 1; shot pause; ipc pause false

echo "== put everything back"
ipc go deck; sleep 2
wenv HYPRBRO_NO_LIVE=0 HYPRBRO_HYPR_SIG="$NSIG" "$TR/bin/bro" welcome undo all >"$OUT/undo.log" 2>&1 && ok "bro welcome undo all: $(tail -1 "$OUT/undo.log")" || { no "undo all"; cat "$OUT/undo.log"; }
python3 - "$SB/.config/hyprbro/deck-overrides.json" "$SB/.config/hyprbro/topshelf.json" <<'PY' && ok "overrides and Top Shelf options are back to the start" || no "something stayed changed"
import json, sys
def leaves(o, p=()):
    out = {}
    for k, v in (o or {}).items():
        if isinstance(v, dict): out.update(leaves(v, p + (k,)))
        elif p + (k,) != ("version",): out[p + (k,)] = v
    return out
o = json.load(open(sys.argv[1])); s = json.load(open(sys.argv[2]))
sys.exit(1 if leaves(o) or s.get("profile") else 0)
PY
[ "$(wait_opt general:border_size 2)" = 2 ] && ok "the nested desktop shows golden-era's 2 px border again" || no "border $(opt general:border_size)"
ipc quit >/dev/null 2>&1; sleep 0.5
grep -E "TypeError|ReferenceError|Cannot read" "$OUT/welcome.log" | head -5 | while read -r l; do no "QML: $l"; done
echo
[ $fails = 0 ] && echo "welcome nested: all passed" || echo "welcome nested: $fails failed"
exit $((fails > 0))
