#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# topshelf/test/shoot.sh [SET...] - scripted captures in a running test bed (test/testbed.sh start first).
# Sets: scene profiles islands. Shots land in $SHOTS (default ~/.cache/hyprbro/tmp/topshelf/out/shots).
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
T="$HERE/testbed.sh"
OUT="${TS_OUT:-$HOME/.cache/hyprbro/tmp/topshelf/out}"
SHOTS="${SHOTS:-$OUT/shots}"
ART="$OUT/art.png"
crop() { magick "$SHOTS/$1.png" -crop "1920x${2:-150}+0+0" +repage "$SHOTS/$1-bar.png"; }
card() { # name kind [payload] [delay]
    "$T" focus TS-1
    "$T" msg plugin hyprbro/topshelf:pulse all demo "$2" ${3:+"$3"} >/dev/null
    sleep "${4:-0.7}"
    "$T" shot "$1" >/dev/null; crop "$1" 240
}
wait_closed() { sleep "${1:-3.2}"; }

scene() {
    # two translucent terminals + a fake MPRIS player on the private bus (media widget + island track cards)
    "$T" focus TS-1
    "$T" bg kitty --class ts-term -o background_opacity=0.75 -o font_size=11 sh -c 'fastfetch; exec sleep 3600'
    sleep 1.2
    "$T" bg kitty --class ts-term2 -o background_opacity=0.75 -o font_size=10 btop
    sleep 1.2
    "$T" bg python3 "$HERE/fake-mpris.py" "$ART"
    sleep 1.5
}

profiles() {
    for p in current cockpit hud island; do
        "$T" profile "$p" >/dev/null 2>&1
        sleep 7   # reload + a few meter ticks (sparklines)
        "$T" shot "profile-$p" >/dev/null; crop "profile-$p" 150
        if [ "${TWO:-0}" = 1 ]; then "$T" shot "profile-$p-wide" TS-2 >/dev/null; crop "profile-$p-wide" 100; fi
    done
}

islands() {
    "$T" profile cockpit >/dev/null 2>&1; sleep 5
    card isl-volume-mid volume "" 0.09
    card isl-volume volume "" 0.6; wait_closed
    card isl-mute mute "" 0.6; wait_closed
    card isl-brightness brightness "" 0.6; wait_closed
    card isl-media media "$ART" 0.8; wait_closed 4.5
    card isl-plugged plugged "" 0.6; wait_closed
    card isl-rec rec "" 0.7; wait_closed 3.5
    card isl-send send "" 0.7; wait_closed 3.5
    card isl-deck deck "" 0.7; wait_closed 3.5
    card isl-timer timer "" 0.6; wait_closed
    card isl-notify notify "" 0.8; wait_closed 5
}

record() {
    # the morph in motion: 9 s of TS-1 while cards fire (the recording itself is a real screencast session,
    # so after 1.5 s the island's REC card comes from the real Hyprland event path)
    "$T" profile cockpit >/dev/null 2>&1; sleep 4
    "$T" run timeout 9 wf-recorder -o TS-1 -r 30 -c libx264 -p crf=20 -f "$OUT/morph.mp4" -y >/dev/null 2>&1 &
    sleep 0.6
    "$T" msg plugin hyprbro/topshelf:pulse all demo volume >/dev/null; sleep 0.35
    "$T" msg plugin hyprbro/topshelf:pulse all demo volume >/dev/null; sleep 2.6
    "$T" msg plugin hyprbro/topshelf:pulse all demo media "$ART" >/dev/null
    wait
}

variants() {
    # another deck (blue "spirit" palette) and the Send levels as the bar shows them
    TB_DECK="$HERE/fixtures/deck-spirit.json" "$T" profile cockpit >/dev/null 2>&1; sleep 6
    "$T" shot variant-spirit >/dev/null; crop variant-spirit 150
    "$T" profile cockpit >/dev/null 2>&1; sleep 5
    "$T" msg plugin hyprbro/topshelf:pulse all send locked-in >/dev/null; sleep 1.5
    "$T" shot variant-locked-in >/dev/null; crop variant-locked-in 150
    "$T" msg plugin hyprbro/topshelf:pulse all send full-send >/dev/null; sleep 2.5
}

rec() {
    # REC detection through the real Hyprland screencast events: 3 single screenshots must NOT count as
    # recording; a 6 s wf-recorder run must (card after ~1.6 s), and "stopped" must follow ~3 s after it ends.
    local log="$HOME/.cache/hyprbro/tmp/topshelf/home/.cache/noctalia/noctalia.log"
    local before; before=$(grep -ac 'topshelf card rec' "$log")
    for i in 1 2 3; do "$T" run grim -o TS-1 /dev/null >/dev/null 2>&1; sleep 0.7; done
    sleep 2.5
    local mid; mid=$(grep -ac 'topshelf card rec' "$log")
    "$T" run timeout 6 wf-recorder -o TS-1 -r 30 -f "$OUT/rec-test.mp4" -y >/dev/null 2>&1
    sleep 4.5
    grep -a 'topshelf card' "$log" | tail -4
    echo "screenshots -> rec cards: $((mid - before)) (want 0); recorder -> $(( $(grep -ac 'topshelf card rec' "$log") - mid )) (want 2: rec + rec-stop)"
}

events() {
    # real event paths that need no live-session changes:
    #  1. MPRIS: the fake player (private bus) skips a track -> PropertiesChanged -> dbus-monitor -> media card
    #  2. fullscreen: a nested window goes fullscreen on TS-1 -> socket2 -> covered -> TS-1 racks freeze, then resume
    local log="$HOME/.cache/hyprbro/tmp/topshelf/home/.cache/noctalia/noctalia.log"
    "$T" profile cockpit >/dev/null 2>&1; sleep 5
    local pid; pid=$(pgrep -f "^python3 $HERE/fake-mpris.py" | head -n1)
    [ -n "$pid" ] && kill -USR1 "$pid"; sleep 1.2
    "$T" shot evt-media >/dev/null; crop evt-media 240
    "$T" hc dispatch 'hl.dsp.window.fullscreen({ action = "set", window = "class:^(ts-term)$" })' >/dev/null; sleep 1.5
    "$T" hc dispatch 'hl.dsp.window.fullscreen({ action = "unset", window = "class:^(ts-term)$" })' >/dev/null; sleep 1.5
    grep -a -E 'topshelf (card media|rack TS-1)' "$log" | tail -4
}

jitter() {
    # Jitter proof: 30 volume events 40 ms apart (like a held key: 0.30 -> 0.88, then 9 % and 100 % to stress the
    # number width), then 30 brightness events, recorded at 60 fps; tools/jitter-check.py measures the pill edges
    # and the LED bar position in every frame.
    "$T" profile cockpit >/dev/null 2>&1; sleep 4
    "$T" focus TS-1
    "$T" msg plugin hyprbro/topshelf:pulse all event recording off >/dev/null 2>&1   # the capture itself records
    "$T" run timeout 9 wf-recorder -o TS-1 -r 60 -c libx264 -p crf=12 -f "$OUT/jitter${JTAG:-}.mp4" -y >/dev/null 2>&1 &
    sleep 0.8
    local i v
    for i in $(seq 0 29); do
        case $i in 27) v=0.09 ;; 28) v=1.0 ;; 29) v=0.55 ;; *) v=$(awk "BEGIN{printf \"%.2f\", 0.30 + $i * 0.02}") ;; esac
        "$T" msg plugin hyprbro/topshelf:pulse all demo volume "$v" >/dev/null &
        sleep 0.04
    done
    sleep 2.4
    for i in $(seq 0 29); do
        v=$(awk "BEGIN{printf \"%.2f\", 0.95 - $i * 0.03}")
        "$T" msg plugin hyprbro/topshelf:pulse all demo brightness "$v" >/dev/null &
        sleep 0.04
    done
    wait
    "$T" msg plugin hyprbro/topshelf:pulse all event recording on >/dev/null 2>&1
    echo "$OUT/jitter${JTAG:-}.mp4"
}

fakebat() { # STATUS CAPACITY [POWER_UW]
    mkdir -p "$OUT/fake-bat"
    printf 'POWER_SUPPLY_STATUS=%s\nPOWER_SUPPLY_CAPACITY=%s\nPOWER_SUPPLY_ENERGY_NOW=%s\nPOWER_SUPPLY_ENERGY_FULL=51000000\nPOWER_SUPPLY_POWER_NOW=%s\n' \
        "$1" "$2" $(( 510000 * $2 )) "${3:-9000000}" > "$OUT/fake-bat/uevent"
    "$T" msg plugin hyprbro/topshelf:cell all refresh >/dev/null 2>&1
}
deckfix() { # write a deck fixture with topshelf keys (JSON object body) -> path
    local f="$OUT/deck-$1.json"; printf '{"name":"%s","title":"Golden Era","topshelf":%s}\n' "$1" "$2" > "$f"; echo "$f"
}

r2bar() {
    # power button per Send level, battery skins (segments / hearts / potion) discharging + charging
    "$T" profile cockpit >/dev/null 2>&1; sleep 5
    fakebat Discharging 64 9000000; sleep 1.5
    for lv in full-send chill locked-in; do
        "$T" msg plugin hyprbro/topshelf:pulse all send "$lv" >/dev/null; sleep 1.2
        "$T" shot "r2-power-$lv" >/dev/null; crop "r2-power-$lv" 60
    done
    "$T" msg plugin hyprbro/topshelf:pulse all send full-send >/dev/null
    for skin in segments hearts potion; do
        TB_DECK=$(deckfix "$skin" "{\"battery_skin\":\"$skin\"}") "$T" profile cockpit >/dev/null 2>&1; sleep 5
        fakebat Discharging 47 11000000; sleep 1.5
        "$T" shot "r2-skin-$skin-47" >/dev/null; crop "r2-skin-$skin-47" 60
        fakebat Charging 82 22000000; sleep 1.5
        "$T" shot "r2-skin-$skin-chg" >/dev/null; crop "r2-skin-$skin-chg" 60
        fakebat Discharging 19 11000000; sleep 1.5
        "$T" shot "r2-skin-$skin-19" >/dev/null; crop "r2-skin-$skin-19" 60
    done
    "$T" profile cockpit >/dev/null 2>&1; sleep 4
}

r2charge() {
    # the charging animation in motion (segments: sweep every 8 s), 10 s recorded
    "$T" profile cockpit >/dev/null 2>&1; sleep 4
    fakebat Charging 64 22000000; sleep 1
    "$T" run timeout 10 wf-recorder -o TS-1 -r 30 -c libx264 -p crf=14 -f "$OUT/charge.mp4" -y >/dev/null 2>&1
    fakebat Discharging 64 9000000
}

r2notify() {
    "$T" profile cockpit >/dev/null 2>&1; sleep 4
    "$T" focus TS-1
    "$T" msg plugin hyprbro/topshelf:pulse all event recording off >/dev/null   # the capture itself is a recording
    "$T" run timeout 9 wf-recorder -o TS-1 -r 60 -c libx264 -p crf=14 -f "$OUT/notify.mp4" -y >/dev/null 2>&1 &
    sleep 0.6
    "$T" run notify-send -a Thunderbird -i thunderbird -h string:desktop-entry:org.mozilla.Thunderbird "Workspace demo" "Workspace switch complete" >/dev/null 2>&1
    sleep 0.15
    "$T" run notify-send -a Discord "skate crew" "session at 9, bring the long board" >/dev/null 2>&1
    "$T" run notify-send -a Firefox "Download finished" "hyprbro-usb.img" >/dev/null 2>&1
    sleep 0.9; "$T" shot r2-notify-queue >/dev/null; crop r2-notify-queue 200
    wait
    sleep 8
    "$T" run notify-send -u critical -a "battery" "Battery at 4 %" "plug in or it's peace out" >/dev/null 2>&1
    sleep 1.2; "$T" shot r2-notify-critical >/dev/null; crop r2-notify-critical 200
    sleep 6; "$T" shot r2-notify-critical-held >/dev/null; crop r2-notify-critical-held 200
    "$T" msg plugin hyprbro/topshelf:pulse all island-clear >/dev/null
    "$T" msg plugin hyprbro/topshelf:pulse all event recording on >/dev/null
}

r2panels() {
    # before: stock look; config: house config only; after: the replacement panels
    "$T" msg plugin hyprbro/topshelf:pulse all island-clear >/dev/null
    openshot() { # name panel-open args...
        local name=$1; shift
        "$T" focus TS-1; sleep 0.3
        "$T" msg panel-open "$@" >/dev/null; sleep 1.6
        "$T" shot "$name" >/dev/null
        "$T" msg panel-close >/dev/null; sleep 1.2
    }
    TB_DECK=$(deckfix keep '{"panels":"keep","replace_panels":false}') "$T" profile cockpit >/dev/null 2>&1; sleep 5
    for tab in audio network home notifications; do openshot "r2-panel-stock-$tab" control-center "$tab"; done
    openshot r2-panel-stock-session session
    "$T" profile cockpit >/dev/null 2>&1; sleep 5
    for tab in audio network home notifications; do openshot "r2-panel-house-$tab" control-center "$tab"; done
    for p in audio wifi shelf; do openshot "r2-panel-new-$p" "hyprbro/topshelf:$p"; done
}

panelsnow() {
    # the panels as the bed was started (PANEL_TAG=stock|house): Noctalia's own ones, then (house) Top Shelf's
    local tag=${PANEL_TAG:-house}
    "$T" msg plugin hyprbro/topshelf:pulse all island-clear >/dev/null
    openshot() { local name=$1; shift; "$T" focus TS-1; sleep 0.3; "$T" msg panel-open "$@" >/dev/null; sleep 1.6
        "$T" shot "$name" >/dev/null; "$T" msg panel-close >/dev/null; sleep 1.2; }
    for tab in audio network home notifications; do openshot "r2-panel-$tag-$tab" control-center "$tab"; done
    openshot "r2-panel-$tag-session" session
    if [ "$tag" = house ]; then for p in audio wifi shelf; do openshot "r2-panel-new-$p" "hyprbro/topshelf:$p"; done; fi
}

r3panels() {
    # round 3: Top Shelf's own panels only, tagged (R3_TAG=before|after); fixture data (no real SSIDs in shots)
    local tag=${R3_TAG:-after}
    "$T" msg plugin hyprbro/topshelf:pulse all island-clear >/dev/null
    for p in audio wifi shelf; do
        "$T" focus TS-1; sleep 0.3
        "$T" msg panel-open "hyprbro/topshelf:$p" >/dev/null; sleep 1.6
        "$T" shot "r3-panel-$tag-$p" >/dev/null
        "$T" msg panel-close >/dev/null; sleep 1.2
    done
}

r3motion() {
    # the staggered spring open of the shelf, recorded at 60 fps (frames are pulled out by tools/compose-r3.sh)
    "$T" msg plugin hyprbro/topshelf:pulse all island-clear >/dev/null
    "$T" focus TS-1; sleep 0.3
    "$T" run timeout 3 wf-recorder -o TS-1 -r 60 -c libx264 -p crf=12 -f "$OUT/r3-shelf-open.mp4" -y >/dev/null 2>&1 &
    sleep 0.8
    "$T" msg panel-open "hyprbro/topshelf:shelf" >/dev/null
    wait
    "$T" msg panel-close >/dev/null; sleep 1
}

r3interact() {
    # hover (the NESTED compositor's cursor over the Bluetooth tile) and a press (test-bed IPC, the same closure a click
    # runs) recorded at 60 fps; tools/compose-r3.sh pulls frames out
    "$T" msg plugin hyprbro/topshelf:pulse all island-clear >/dev/null
    "$T" focus TS-1; sleep 0.3
    "$T" msg panel-open "hyprbro/topshelf:shelf" >/dev/null; sleep 1.4
    local ox; ox=$("$T" hc monitors -j 2>/dev/null | python3 -I -c 'import json,sys; print(next(m["x"] for m in json.load(sys.stdin) if m["name"]=="TS-1"))')
    "$T" hc dispatch "hl.dsp.cursor.move({ x = $((ox + 627)), y = 133 })" >/dev/null 2>&1
    "$T" msg plugin hyprbro/topshelf:shelf all hover "Bluetooth" >/dev/null   # no pointer device in a headless bed
    sleep 0.6; "$T" shot r3-panel-hover >/dev/null
    "$T" run timeout 4 wf-recorder -o TS-1 -r 60 -c libx264 -p crf=12 -f "$OUT/r3-shelf-press.mp4" -y >/dev/null 2>&1 &
    sleep 1.6
    "$T" msg plugin hyprbro/topshelf:shelf all press "Caffeine" >/dev/null
    wait
    "$T" hc dispatch "hl.dsp.cursor.move({ x = $((ox + 1200)), y = 600 })" >/dev/null 2>&1
    "$T" msg panel-close >/dev/null; sleep 1
}

r3sparks() {
    # sparkline treatments (deck options spark_style x net_spark), seeded history, bar crops for the options board
    local combo
    for combo in rainbow:split rainbow:mirror time:split accent:accent; do
        local ss=${combo%%:*} ns=${combo#*:}
        TB_DECK=$(deckfix "spark-$ss-$ns" "{\"spark_style\":\"$ss\",\"net_spark\":\"$ns\"}") "$T" profile cockpit >/dev/null 2>&1
        sleep 6
        "$T" msg plugin hyprbro/topshelf:rack all seed >/dev/null; sleep 0.6
        "$T" shot "r3-spark-$ss-$ns" >/dev/null
    done
    "$T" profile cockpit >/dev/null 2>&1
}

r4spaces() {
    # workspace gems / cube following Kickflip-shaped event streams (kfplay replays begin/progress/end through the
    # socket2 handler): adjacent swipes, both wraps, a dragged swipe released where it started, and the fallback
    local style
    for style in gems cube; do
        TB_DECK=$(deckfix "spaces-$style" "{\"workspaces\":\"$style\"}") "$T" profile cockpit >/dev/null 2>&1
        sleep 6
        sp() { "$T" msg plugin hyprbro/topshelf:spaces all "$@" >/dev/null; }
        sp fake; sp wrap on; sp kickflip on; sleep 0.5
        "$T" focus TS-1
        "$T" run timeout 14 wf-recorder -o TS-1 -r 60 -c libx264 -p crf=10 -f "$OUT/r4-spaces-$style.mp4" -y >/dev/null 2>&1 &
        sleep 1.0
        sp kfplay "1>2"; sleep 1.4; sp kfplay "2>3"; sleep 1.4; sp kfplay "3>1:wrap"; sleep 1.6
        sp kfplay "1>3:wrap"; sleep 1.6; sp kfplay drag; sleep 1.6
        sp kickflip off; sp switch "3>1"; sleep 1.5
        wait
    done
    "$T" profile cockpit >/dev/null 2>&1
}

r4customize() {
    # HyprBro Customize pages: Decks (tiles from bro deck list), Cube, Effects (per-app rules), Terminal (lingo's own
    # page), the Lock screen stand-in (16:9 tiles + try buttons, Bouncer's shape), Top Shelf
    "$T" msg plugin hyprbro/topshelf:pulse all island-clear >/dev/null
    "$T" focus TS-1; sleep 0.3
    "$T" msg panel-open "hyprbro/topshelf:customize" >/dev/null; sleep 1.6
    local spec
    for spec in longboard:1 longboard:2 kickflip:1 kickflip:2 drip:1 drip:2 lingo:1 bouncer:1 bouncer:2 topshelf:1; do
        "$T" msg plugin hyprbro/topshelf:customize all page "${spec%%:*}" >/dev/null; sleep 0.9
        "$T" msg plugin hyprbro/topshelf:customize all section "${spec#*:}" >/dev/null; sleep 1.4
        "$T" shot "r4-customize-${spec%%:*}-${spec#*:}" >/dev/null
    done
    "$T" msg panel-close >/dev/null; sleep 1
}

r3new() {
    # round 3 click map: the new house panels and the in-place modes (fixture data, no real SSIDs/devices)
    "$T" msg plugin hyprbro/topshelf:pulse all island-clear >/dev/null
    "$T" run notify-send -a Thunderbird -i thunderbird "Workspace demo" "Workspace switch complete" >/dev/null 2>&1
    "$T" run notify-send -a Discord "skate crew" "session at 9, bring the long board" >/dev/null 2>&1
    "$T" run notify-send -u critical -a battery "Battery at 4 %" "plug in or it's peace out" >/dev/null 2>&1
    sleep 1.5; "$T" msg plugin hyprbro/topshelf:pulse all island-clear >/dev/null; sleep 1
    openp() { # name panel [press...]
        local name=$1 p=$2; shift 2
        "$T" focus TS-1; sleep 0.3
        "$T" msg panel-open "hyprbro/topshelf:$p" >/dev/null; sleep 1.4
        for b in "$@"; do "$T" msg plugin "hyprbro/topshelf:$p" all press "$b" >/dev/null; sleep 1.2; done
        "$T" shot "$name" >/dev/null
        "$T" msg panel-close >/dev/null; sleep 1.0
    }
    openp r3-panel-notifications notifications
    openp r3-panel-calendar calendar
    openp r3-panel-media media
    openp r3-panel-customize customize
    openp r3-panel-mixer audio "full mixer"
    openp r3-panel-network wifi "network settings"
}

vizstill() {
    # spectrum placed, no audio playing: one still render, then nothing
    TB_DECK=$(deckfix viz '{"viz":true}') "$T" profile cockpit >/dev/null 2>&1; sleep 12
    "$T" shot r2-viz-still >/dev/null; crop r2-viz-still 60
    grep -a 'topshelf viz render' "$HOME/.cache/hyprbro/tmp/topshelf/home/.cache/noctalia/noctalia.log" | tail -3
    "$T" profile cockpit >/dev/null 2>&1
}

commits() {
    # bar renders per 10 s at full-send 2 s ticks (test bed started with TB_IDLE_PROFILE=1): one shared tick should give
    # ~5 rack renders per 10 s on the TS-1 bar (plus the clock's minute flip), not 10-12 as with two independent racks
    local log="$HOME/.cache/hyprbro/tmp/topshelf/home/.cache/noctalia/noctalia.log"
    "$T" profile cockpit >/dev/null 2>&1
    "$T" msg plugin hyprbro/topshelf:pulse all send full-send >/dev/null
    local from; from=$(wc -l < "$log")
    sleep 42
    echo "== commits: bar surface renders per 10 s window (TS-1 bar):"
    tail -n +"$from" "$log" | grep -a 'idle profile surface' | grep -a -i 'bar' | grep -a 'TS-1' | sed -E 's/.*surface ([^:]+):.*renders=([0-9]+).*/\1 renders=\2/' | head -8
    tail -n +"$from" "$log" | grep -a 'idle profile surface' | head -3 | cut -c1-200
}

smoke() {
    # load every entry and path once; report Luau load/runtime errors from the test Noctalia's log
    local log="$HOME/.cache/hyprbro/tmp/topshelf/home/.cache/noctalia/noctalia.log"
    local from; from=$(wc -l < "$log")
    "$T" profile cockpit >/dev/null 2>&1; sleep 4
    "$T" focus TS-1
    for k in volume brightness mute media plugged unplugged rec send deck timer notify; do
        "$T" msg plugin hyprbro/topshelf:pulse all demo "$k" >/dev/null; sleep 0.5
    done
    "$T" run notify-send -u critical -a smoke "critical" "smoke test" >/dev/null 2>&1; sleep 1
    for p in audio wifi shelf; do "$T" msg panel-toggle "hyprbro/topshelf:$p" >/dev/null; sleep 1; "$T" msg panel-close >/dev/null; sleep 0.3; done
    for skin in hearts potion segments; do
        TB_DECK=$(deckfix "$skin" "{\"battery_skin\":\"$skin\",\"viz\":true}") "$T" profile cockpit >/dev/null 2>&1; sleep 3
        fakebat Charging 55 20000000; sleep 2; fakebat Discharging 20 9000000; sleep 1
    done
    for lv in chill locked-in full-send; do "$T" msg plugin hyprbro/topshelf:pulse all send "$lv" >/dev/null; sleep 0.6; done
    "$T" profile cockpit >/dev/null 2>&1; sleep 2
    echo "== smoke: errors since start of the set:"
    tail -n +"$from" "$log" | grep -a -E 'luau_load failed|\[ERR\]|error in|attempt to|runtime error|unknown (prop|control)|stack traceback' | grep -v -E 'brightness|logind|storage|secret' | sort | uniq -c | head -30
    echo "== smoke done"
}

sets=("$@"); [ ${#sets[@]} -eq 0 ] && sets=(scene profiles islands variants record)
for s in "${sets[@]}"; do "$s"; done
echo "$SHOTS"
