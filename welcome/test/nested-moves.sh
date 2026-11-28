#!/usr/bin/env bash
# The moves tutorial releases each step. In a hidden nested Hyprland at 1280x720 logical, all ten steps are walked
# with persistent stand-ins of what the real moves open (kitty windows of the real classes under the base config's
# own window rules, layer surfaces of the real namespaces), and after each step:
#   - the window count is back to the baseline (only Welcome's own sample window may remain) and layers too,
#   - a window that was already open before the step (same class!) is never closed,
#   - while a step's window is up, the coach card is docked clear of it (test/layout_check.py --avoid),
#   - the cube step goes back to the workspace it started on.
# Then quitting mid-step, pausing mid-step and a crash of the UI (kill -9) each put away what the step had open.
#   test/nested-moves.sh          -> ~/.cache/hyprbro/tmp/welcome/moves/
set -u
here=$(cd "$(dirname "$0")" && pwd)
export TMPDIR="${TMPDIR_WELCOME:-$HOME/.cache/hyprbro/tmp/welcome}"; mkdir -p "$TMPDIR"
OUT="$TMPDIR/moves"; rm -rf "$OUT"; mkdir -p "$OUT/snap"
. "$here/nested-lib.sh"
. "$here/world.sh"
fails=0
ok() { printf '  ✓ %s\n' "$*"; }
no() { printf '  ✗ %s\n' "$*"; fails=$((fails + 1)); }
world_setup "$OUT/world"
canary "$OUT/canary.before"
nested_start "$OUT" "$SB" "$here/nested.lua" 1920x1080 1.5 || exit 1
STANDINS=()
cleanup() { for p in "${STANDINS[@]}"; do kill "$p" 2>/dev/null; done; nested_stop; }
trap cleanup EXIT
N=(WAYLAND_DISPLAY="$NSOCK" HYPRLAND_INSTANCE_SIGNATURE="$NSIG" HYPRBRO_HYPR_SIG="$NSIG" HYPRBRO_NO_LIVE=0 WELCOME_DEBUG_EVENTS=1
   WELCOME_SHELF_CLOSE='["bro","shelf","close"]')
wenv "${N[@]}" WELCOME_TEST_WALLPAPER="$REPO/longboard/decks/golden-era/wallpaper.jpg" qs -p "$here/bg/shell.qml" >"$OUT/bg.log" 2>&1 &
CLIENT_PIDS+=($!)
QML="$REPO/welcome/ui/shell.qml"
UI=""
start_ui() { # CHAPTER (a fresh progress file, so every move is ahead again)
    rm -f "$SB/.local/state/hyprbro/welcome/state.json"
    wenv "${N[@]}" "$TR/bin/bro" welcome --chapter "$1" >>"$OUT/welcome.log" 2>&1 &
    UI=$!; CLIENT_PIDS+=("$UI")
    for _ in $(seq 1 120); do [ "$(jq_ "$(ipc where)" 'd["chapter"]')" = "$1" ] && return 0; sleep 0.25; done
    return 1
}
ipc() { wenv "${N[@]}" qs -p "$QML" ipc call welcome "$@" 2>>"$OUT/ipc.err"; }
jq_() { python3 -c "import json,sys; d=json.loads(sys.argv[1]); print(eval(sys.argv[2]))" "$1" "$2" 2>/dev/null; }
mv_() { jq_ "$(ipc moves)" "$1"; }
step() { mv_ 'd["step"]'; }
phase() { mv_ 'd["phase"]'; }
# windows other than Welcome's own sample windows (org.quickshell, title bro-welcome-sample-*)
others() { nhc -j clients | python3 -c 'import json,sys; print(sum(1 for c in json.load(sys.stdin) if not c["title"].startswith("bro-welcome-sample")))'; }
has_addr() { nhc -j clients | python3 -c "import json,sys; sys.exit(0 if any(c['address']=='$1' for c in json.load(sys.stdin)) else 1)"; }
layers() { nhc -j layers | python3 -c "import json,sys; d=json.load(sys.stdin); print(sum(1 for m in d.values() for lv in m['levels'].values() for l in lv if l['namespace']=='$1'))"; }
win() { # CLASS -> a persistent stand-in window of that class (kitty); echoes its address once mapped
    wenv "${N[@]}" kitty --class "$1" -o confirm_os_window_close=0 -o remember_window_size=no sh -c 'sleep 900' >/dev/null 2>&1 &
    STANDINS+=($!)
    local a=""
    for _ in $(seq 1 40); do
        a=$(nhc -j clients | python3 -c "import json,sys; c=[x for x in json.load(sys.stdin) if x['class']=='$1']; print(c[-1]['address'] if c else '')")
        [ -n "$a" ] && break; sleep 0.15
    done
    echo "$a"
}
over() { # NAMESPACE -> a persistent stand-in layer surface; its pid goes where fake `bro shelf close` looks
    "${WENV[@]}" "${N[@]}" WELCOME_TEST_NS="$1" WELCOME_TEST_MS=900000 qs -p "$here/layer/shell.qml" >/dev/null 2>&1 &
    STANDINS+=($!); echo $! >"$SB/.local/state/fake-shelf.pid"           # env execs qs: same pid
}
blink() { # NAMESPACE: a layer that comes and goes by itself (Peace Out closing, Bouncer's reveal)
    wenv "${N[@]}" WELCOME_TEST_NS="$1" WELCOME_TEST_MS=700 qs -p "$here/layer/shell.qml" >/dev/null 2>&1 &
}
wait_step() { # STEP: the next step is on (after a linger)
    for _ in $(seq 1 60); do [ "$(step)" = "$1" ] && [ "$(phase)" = try ] && return 0; sleep 0.25; done; return 1
}
clear_of() { # WINDOW-ADDRESS TAG: the docked card must not stand in front of that window
    local rect snap
    rect=$(nhc -j clients | python3 -c "
import json,sys
w=next(c for c in json.load(sys.stdin) if c['address']=='$1')
print(f\"{w['at'][0]-4000},{w['at'][1]},{w['size'][0]},{w['size'][1]}\")")
    snap="$OUT/snap/$2.json"; ipc measure >"$snap"; nested_shot "$OUT/$2.png"
    if [ "$(jq_ "$(cat "$snap")" 'd["docked"]')" = True ] && python3 -I "$here/layout_check.py" "$snap" --avoid "$rect" >"$OUT/snap/$2.txt"; then
        ok "$2: the card docked clear of the window ($rect)"
    else no "$2: card in the way: $(cat "$OUT/snap/$2.txt") docked=$(jq_ "$(cat "$snap")" 'd["docked"]')"; fi
}

start_ui moves || { no "Welcome did not open"; exit 1; }
sleep 2
BASE=$(others); BASEL=$(layers noctalia-panel)
echo "== walk all ten moves (baseline: $BASE other windows)"
[ "$(step)" = flames ] && ok "moves start at: flick it into the flames" || no "first move $(step)"
nested_shot "$OUT/00-flames.png"
nhc dispatch 'hl.dsp.focus({ window = "title:^(bro-welcome-sample-a)$" })' >/dev/null; sleep 0.3
nhc dispatch 'hl.dsp.window.close()' >/dev/null
wait_step closer && ok "1 flames: closing the sample window passed it" || no "after flames: $(step)/$(phase)"
[ "$(others)" = "$BASE" ] && ok "1 flames: windows back to baseline ($BASE)" || no "1 flames: $(others) windows"
for _ in $(seq 1 20); do nhc clients | grep -q bro-welcome-sample-a && break; sleep 0.2; done
nhc dispatch 'hl.dsp.focus({ window = "title:^(bro-welcome-sample-a)$" })' >/dev/null; sleep 0.3
nhc dispatch 'hl.dsp.window.fullscreen()' >/dev/null; sleep 0.8
[ "$(mv_ 'd["docked"]')" = True ] && ok "2 closer: the card docks while the sample window is fullscreen" || no "2 closer: not docked in fullscreen"
nested_shot "$OUT/02-closer-fullscreen.png"
nhc dispatch 'hl.dsp.window.fullscreen()' >/dev/null
wait_step cube && ok "2 closer: fullscreen in and out passed it" || no "after closer: $(step)"
ws0=$(nhc -j activeworkspace | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
nhc dispatch 'hl.dsp.focus({ workspace = 3 })' >/dev/null
sleep 0.8; [ "$(phase)" = nailed ] && ok "3 cube: a workspace switch passed it (nailed, lingering)" || no "3 cube: $(phase)"
wait_step search
ws1=$(nhc -j activeworkspace | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
[ "$ws1" = "$ws0" ] && ok "3 cube: back on workspace $ws0 after the step" || no "3 cube: left on workspace $ws1 (started on $ws0)"

# a window of the same class that was open BEFORE the step: never Welcome's to close
mine=$(win hypr-shortcuts); sleep 0.5
a=$(win hypr-search); sleep 1.2
[ "$(phase)" = nailed ] && ok "4 search: the search window passed it" || no "4 search: $(phase)"
clear_of "$a" 04-search-docked
wait_step shortcuts
has_addr "$a" && no "4 search: its window is still open" || ok "4 search: the step closed its window"
has_addr "$mine" && ok "4 search: a window opened before the step (class hypr-shortcuts) was left alone" || no "4 search: closed a window it didn't open"
nhc dispatch "hl.dsp.window.close({ window = \"address:$mine\" })" >/dev/null; sleep 0.5
a=$(win hypr-shortcuts); sleep 1.2
clear_of "$a" 05-shortcuts-docked
ipc measure >/dev/null
wait_step shelf
has_addr "$a" && no "5 shortcuts: its window is still open" || ok "5 shortcuts: the step closed the shortcut sheet"
[ "$(others)" = "$BASE" ] && ok "5 shortcuts: windows back to baseline ($BASE)" || no "5 shortcuts: $(others) windows (baseline $BASE)"
over noctalia-panel; sleep 1.5
[ "$(phase)" = nailed ] && ok "6 shelf: the shelf panel passed it" || no "6 shelf: $(phase)"
wait_step talk
sleep 0.6; [ "$(layers noctalia-panel)" = "$BASEL" ] && ok "6 shelf: the step put the shelf panel away" || no "6 shelf: $(layers noctalia-panel) panels still up"
a=$(win hyprbro-term); sleep 1.2
[ "$(mv_ 'd["docked"]')" = True ] && ok "7 talk: the card docks while the terminal is up" || no "7 talk: not docked"
clear_of "$a" 07-talk-docked
ipc moveDone talk; sleep 0.6
# keep it open, then go on by hand
ipc moves >/dev/null; wenv "${N[@]}" qs -p "$QML" ipc call welcome moveNext 2>/dev/null
wait_step dial
has_addr "$a" && no "7 talk: the terminal is still open" || ok "7 talk: next move closed the terminal"
blink hyprbro-peace; wait_step brb && ok "8 dial: Peace Out closing passed it" || no "after dial: $(step)"
blink hyprbro-bouncer; wait_step panic && ok "9 brb: the lock's reveal passed it" || no "after brb: $(step)"
[ "$(others)" = "$BASE" ] && ok "after nine moves: windows back to baseline ($BASE)" || no "after nine moves: $(others) windows"
ipc moveSkip; sleep 1.2
[ "$(others)" = "$BASE" ] && ok "10 panic (skipped): windows at baseline" || no "after panic: $(others)"

echo "== quit mid-step"
ipc go moves; sleep 1
ipc quit; sleep 1
start_ui moves; sleep 1.5
for _ in $(seq 1 6); do [ "$(step)" = search ] && break; ipc moveSkip; sleep 1.1; done
a=$(win hypr-search); sleep 1.2
[ "$(phase)" = nailed ] && has_addr "$a" && ok "search window up, step lingering" || no "setup: $(phase)"
ipc quit; sleep 2
has_addr "$a" && no "quit mid-step left its window open" || ok "quit mid-step: the step's window was closed"
[ "$(others)" = "$BASE" ] && ok "quit: windows back to baseline ($BASE)" || no "quit: $(others) windows"

echo "== pause mid-step"
start_ui moves; sleep 1.5
for _ in $(seq 1 8); do [ "$(step)" = shortcuts ] && break; ipc moveSkip; sleep 1.1; done
a=$(win hypr-shortcuts); sleep 1.2
ipc pause true; sleep 1.5
has_addr "$a" && no "pause left the step's window open" || ok "pause (Esc): the step's window was put away"
ipc pause false; sleep 0.5

echo "== crash mid-step (kill -9 of the UI)"
for _ in $(seq 1 8); do [ "$(step)" = talk ] && break; ipc moveSkip; sleep 1.1; done
a=$(win hyprbro-term); sleep 1.2
[ -n "$a" ] && has_addr "$a" && ok "terminal up during talk" || no "setup: no terminal"
qpid=$(cat "$SB/.local/state/hyprbro/welcome/ui.pid" 2>/dev/null)
kill -9 "$qpid" 2>/dev/null; sleep 3
has_addr "$a" && no "after a crash the step's window stayed open" || ok "crash: the janitor closed the step's window"
[ -s "$SB/.local/state/hyprbro/welcome/owned.json" ] && no "owned.json still lists things" || ok "crash: nothing left on Welcome's list"
[ "$(others)" = "$BASE" ] && ok "crash: windows back to baseline ($BASE)" || no "crash: $(others) windows"

grep -E "TypeError|ReferenceError|Cannot read|unavailable" "$OUT/welcome.log" | head -5 | while read -r l; do no "QML: $l"; done
grep "put away" "$SB/.local/state/hyprbro/welcome/welcome.log" >"$OUT/put-away.log" 2>/dev/null
canary "$OUT/canary.after"
cmp -s "$OUT/canary.before" "$OUT/canary.after" && ok "canary: the real home is untouched" || no "CANARY CHANGED"
echo
[ $fails = 0 ] && echo "welcome moves: all passed" || echo "welcome moves: $fails failed"
exit $((fails > 0))
