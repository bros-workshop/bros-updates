#!/bin/bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# peaceout/test/nested.sh - Peace Out in a NESTED Hyprland. Every action goes to a stub (PEACEOUT_ACTION_STUB);
# the binary refuses real actions in test mode anyway. Never touches the live session.
#
#   test/nested.sh [SCENARIO...]   flicker dial simple open keys shutdown holdout pointer do watchdog bail   (default: all)
# Frames + logs: $OUTROOT/<scenario>/ (default ~/.cache/hyprbro/tmp/peaceout/nested)
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
ZONE="$ROOT/../zone"
BIN="${PEACE_BIN:-$ROOT/build/hyprbro-peace}"
VIN="$ZONE/build/test/vinput"
OUTROOT="${OUTROOT:-$HOME/.cache/hyprbro/tmp/peaceout/nested}"
mkdir -p "$OUTROOT"
# shellcheck source=../../zone/test/lib-nested.sh
. "$ZONE/test/lib-nested.sh"
trap 'stop_nested' EXIT
[ -x "$BIN" ] && [ -x "$VIN" ] || { echo "build first: make && make -C ../zone test-tools"; exit 1; }
NESTED_OUTPUTS="ZN1 ZN2"

begin() {
    setup_sandbox "$OUTROOT/$1"
    rm -f "$OUT"/*.png "$OUT"/actions.log "$OUT"/*.log 2>/dev/null
    start_nested "$ZONE/test/nested.lua" ZONE_TEST_FRAGMENT_FILE="$ZONE/test/fragment-test.lua"
    cat >"$OUT/bin/stub" <<EOF
#!/bin/sh
echo "\$(date +%s.%N) \$*" >>"$OUT/actions.log"
[ ! -e "$OUT/refuse" ]
EOF
    chmod +x "$OUT/bin/stub"
}
end() { finish_shots; stop_nested; }
penv() { sbenv "$NSOCK" HYPRLAND_INSTANCE_SIGNATURE="$NSIG" PEACEOUT_ACTION_STUB="$OUT/bin/stub" PEACEOUT_CLOSE_TIMEOUT=2 "$@"; }
run_peace() { # args...  (background; sets PPID_)
    penv BRO_LOG=debug "$BIN" "$@" >>"$OUT/peace.log" 2>&1 &
    PP=$!
    BG_PIDS+=("$PP")
}
wait_exit() { # timeout_s -> RC
    RC=timeout
    for _ in $(seq 1 $(( $1 * 20 ))); do kill -0 "$PP" 2>/dev/null || break; sleep 0.05; done
    kill -0 "$PP" 2>/dev/null && return 0
    wait "$PP"; RC=$?
}
action_called() { grep -q " $1" "$OUT/actions.log" 2>/dev/null; }
nwin() { hc clients -j | python3 -c 'import json,sys; print(len(json.load(sys.stdin)))'; }
wait_layer() { for _ in $(seq 1 40); do layers_ns | grep -q "$1" && return 0; sleep 0.05; done; return 1; }

sc_open() { # opens fast, Esc closes, nothing happens
    begin open
    open_term termA; open_term termB
    local t0; t0=$(now_s)
    run_peace
    expect "menu layer maps" wait_layer hyprbro-peace
    local ms; ms=$(python3 -c "import time; print(round((time.time()-$t0)*1000))")
    log "  menu layer visible ${ms} ms after launch"
    sleep 0.15; shot 10-entrance
    sleep 0.6; shot 20-settled
    finish_shots
    check "settled menu frame is drawn (not black)" "$(python3 -c "
from PIL import Image; import numpy as np
a=np.asarray(Image.open('$OUT/20-settled.png').convert('L')); print('ok' if (a<12).mean()<0.35 else 'black %.0f%%'%((a<12).mean()*100))")"
    vin key:Right; sleep 0.35; shot 30-right
    vin key:Escape
    wait_exit 3
    check "Esc closes the menu (exit 0)" "$([ "$RC" = 0 ] && echo ok || echo "rc=$RC")"
    check "no action" "$([ -s "$OUT/actions.log" ] && cat "$OUT/actions.log" || echo ok)"
    check "layer gone" "$(layers_ns | grep -q hyprbro-peace && echo mapped || echo ok)"
    grep -h "first frame" "$OUT/peace.log"
    end
}

bright_desktop() { # a light window filling ZN1: any black frame stands out
    dsp 'hl.dsp.focus({ monitor = "ZN1" })'
    sbenv "$NSOCK" kitty --class bright -o background=#d4dae6 -o foreground=#1a1a1a -o font_size=14 \
        sh -c 'for i in $(seq 1 40); do echo "bright desktop line $i - any black frame stands out"; done; exec sleep 600' >/dev/null 2>&1 &
    CLIENT_PIDS+=($!)
    for _ in $(seq 1 80); do hc clients 2>/dev/null | grep -q "class: bright\$" && break; sleep 0.1; done
    sleep 0.6
    vin move:0.5,0.5; dsp 'hl.dsp.focus({ monitor = "ZN1" })'; sleep 0.2   # the menu opens where the focus is
}
record() { # start recording ZN1 (every frame the compositor produces, damage-driven)
    sbenv "$NSOCK" wf-recorder -y -o ZN1 -c libx264 -x yuv420p -f "$OUT/rec.mkv" >"$OUT/wf.log" 2>&1 &
    REC=$!
    BG_PIDS+=("$REC")
    sleep 0.8
}
stop_record() { kill -INT "$REC" 2>/dev/null; for _ in $(seq 1 50); do kill -0 "$REC" 2>/dev/null || break; sleep 0.1; done; }

sc_flicker() { # the user's bug: opening from the bar flickered black. Record 60 fps, scan every frame.
    begin flicker
    bright_desktop
    record
    run_peace                     # a bar click...
    local first=$PP
    sleep 0.05; run_peace         # ...that fires twice (press + release): must not open-then-close or double up
    sleep 1.2
    check "double fire: one menu stays open" "$(kill -0 "$first" 2>/dev/null && [ "$(layers_ns | tr ' ' '\n' | grep -c '^hyprbro-peace$')" = 1 ] && echo ok || echo "$(layers_ns)")"
    shot 10-open
    run_peace                     # a third click: closes it (toggle)
    sleep 0.8
    check "second click later = toggle closed" "$(kill -0 "$first" 2>/dev/null && echo 'still open' || echo ok)"
    run_peace; sleep 1.0          # open again, close with Esc
    vin key:Escape; sleep 0.6
    stop_record
    if python3 "$ROOT/test/frames.py" "$OUT/rec.mkv" "$OUT/frames" >"$OUT/frames.txt" 2>&1; then
        check "no black frame while opening/closing ($(cat "$OUT/frames.txt"))" ok
    else check "no black frame while opening/closing" "$(cat "$OUT/frames.txt")"; fi
    grep -h "another Peace Out\|toggle\|double fire\|first frame" "$OUT/peace.log"
    end
}

sc_dial() { # round 3: circle the pointer around the dial (virtual pointer), keys drive the same beam; no black frame
    begin dial
    bright_desktop
    record
    run_peace
    wait_layer hyprbro-peace; sleep 0.7
    # two turns around the dial at the tiles' radius (ZN1 is 1280x720 logical: S = 720)
    local pts; pts=$(python3 -c "
import math
out=[]
for i in range(145):
    a=2*math.pi*(i/72.0)+0.05
    out.append('move:%.4f,%.4f sleep:14' % (0.5+0.30*720*math.sin(a)/1280, 0.5-0.30*math.cos(a)))
print(' '.join(out))")
    ( sleep 0.5; shot 10-circling; sleep 0.6; shot 11-circling; finish_shots ) &
    # shellcheck disable=SC2086
    vin $pts
    sleep 3.5; shot 20-idle      # idle (>1.4 s without input): the beam breathes at 20 fps
    vin key:Right sleep:250 key:Right sleep:250 key:Right sleep:400
    shot 30-keys
    vin key:Escape; sleep 0.6
    stop_record
    if python3 "$ROOT/test/frames.py" "$OUT/rec.mkv" "$OUT/frames" >"$OUT/frames.txt" 2>&1; then
        check "dial sweep: no black frame ($(cat "$OUT/frames.txt"))" ok
    else check "dial sweep: no black frame" "$(cat "$OUT/frames.txt")"; fi
    local n; n=$(grep -c "debug: selected" "$OUT/peace.log")
    local uniq; uniq=$(grep "debug: selected" "$OUT/peace.log" | awk '{print $NF}' | sort -u | wc -l)
    check "circling selects every tile in turn ($n selections, $uniq distinct)" "$([ "$uniq" -ge 5 ] && [ "$n" -ge 10 ] && echo ok || echo no)"
    check "dial hover on (full-send)" "$(grep -q 'hover: dial' "$OUT/peace.log" && echo ok || echo 'simple?')"
    grep -h "menu: .* frames" "$OUT/peace.log"
    check "idle breathing ran at 20 fps (some idle frames, not 60 fps)" "$(grep -h 'menu: .* frames' "$OUT/peace.log" | tail -1 | python3 -c "
import re,sys
m=re.search(r'menu: (\d+) frames in ([\d.]+) s \((\d+) idle', sys.stdin.read())
print('ok' if m and int(m.group(3))>5 else 'no idle frames: %s'%(m.groups() if m else '?'))")"
    end
}

sc_simple() { # opt-out (and chill): the round-2 hover; circling only selects the tile under the pointer
    begin simple
    run_peace_env() { penv BRO_LOG=debug PEACEOUT_HOVER=simple "$BIN" "$@" >>"$OUT/peace.log" 2>&1 & PP=$!; BG_PIDS+=("$PP"); }
    run_peace_env
    wait_layer hyprbro-peace; sleep 0.6
    vin move:0.5,0.2 sleep:100 move:0.62,0.27 sleep:300 key:Escape
    wait_exit 3
    check "PEACEOUT_HOVER=simple: round-2 hover" "$(grep -q 'hover: simple' "$OUT/peace.log" && echo ok || echo dial)"
    check "simple: exits cleanly on Esc" "$([ "$RC" = 0 ] && echo ok || echo "rc=$RC")"
    end
}

sc_keys() { # L = lock right away (non-destructive)
    begin keys
    run_peace
    wait_layer hyprbro-peace; sleep 0.4
    vin type:l
    wait_exit 3
    check "L locks immediately" "$(action_called lock && echo ok || echo 'not called')"
    check "exit 0" "$([ "$RC" = 0 ] && echo ok || echo "rc=$RC")"
    end
}

sc_sleep() { # S: every screen switches off with "sweet dreams, BrOS.", no app closed, then the stub; inhibited = no show
    begin sleep
    open_term termA
    run_peace
    wait_layer hyprbro-peace; sleep 0.5
    vin type:s
    expect "sleep send-off layer maps" wait_layer hyprbro-peace-sendoff
    local t0; t0=$(now_s)
    local nmon; nmon=$(hc monitors -j | python3 -c 'import json,sys; print(len(json.load(sys.stdin)))')
    check "sleep send-off on every output" "$(n=$(layers_ns | tr ' ' '\n' | grep -c '^hyprbro-peace-sendoff$'); [ "$n" = "$nmon" ] && echo ok || echo "$n layers, $nmon outputs")"
    shots_at sl "$t0" 0.3 1.0
    wait_exit 6
    check "sleep stub called once" "$([ "$(grep -c ' sleep' "$OUT/actions.log" 2>/dev/null)" = 1 ] && echo ok || echo "$(cat "$OUT/actions.log" 2>/dev/null)")"
    check "sleep closes no app" "$([ "$(nwin)" = 1 ] && echo ok || echo "$(nwin) windows")"
    check "sleep: exit 0, overlay gone" "$([ "$RC" = 0 ] && ! layers_ns | grep -q hyprbro-peace && echo ok || echo "rc=$RC $(layers_ns)")"
    finish_shots
    check "sleep end frame: dark, with the line" "$(python3 -c "
from PIL import Image; import numpy as np
a=np.asarray(Image.open('$OUT/sl_001.0s.png').convert('L')).astype(float); h=a.shape[0]
band=a[int(h*.5):int(h*.62)]
print('ok' if a.mean()<10 and (band>70).sum()>150 else 'mean %.1f, text px %d'%(a.mean(),(band>70).sum()))")"
    # an app holds sleep back: the first pick asks, the second goes ahead with no show
    : >"$OUT/actions.log"
    penv BRO_LOG=debug PEACEOUT_TEST_WARN="T3 Code blocks sleep: Agents are working" "$BIN" >>"$OUT/peace.log" 2>&1 &
    PP=$!; BG_PIDS+=("$PP")
    wait_layer hyprbro-peace; sleep 0.5
    vin type:s; sleep 0.4; shot 20-held
    check "held sleep asks first" "$(! action_called sleep && grep -q 'asking about sleep: T3 Code blocks sleep' "$OUT/peace.log" && echo ok || echo "$(cat "$OUT/actions.log")")"
    vin type:s
    local seen=no; for _ in $(seq 1 20); do layers_ns | grep -q hyprbro-peace-sendoff && seen=yes; sleep 0.05; done
    wait_exit 4
    check "held sleep: the second pick goes ahead, no send-off" "$([ $seen = no ] && action_called 'sleep anyway' && echo ok || echo "send-off=$seen")"
    # logind refuses while the app holds its block: the person hears which app it is
    touch "$OUT/refuse"
    penv PEACEOUT_TEST_WARN="T3 Code blocks sleep: Agents are working" "$BIN" sleep >>"$OUT/peace.log" 2>&1 &
    PP=$!; BG_PIDS+=("$PP")
    wait_layer hyprbro-peace; sleep 0.5
    vin key:Return; wait_exit 4
    check "refused sleep names the app" "$(grep -q 'refused sleep: T3 Code blocks sleep: Agents are working' "$OUT/peace.log" && echo ok || echo 'no word')"
    rm "$OUT/refuse"
    grep -h "send-off\|confirmed\|asking\|resumed" "$OUT/peace.log"
    end
}

dropin_wordmark() { # Drop In's keyframe word in the sandbox, exactly as its hooks/deck writes it (boot panel 1920x1080)
    local ds="$SB/.local/state/hyprbro/dropin"
    mkdir -p "$ds"
    printf '{}\n' >"$OUT/deck.json"
    printf '{"panel": {"width": 1920, "height": 1080}}\n' >"$OUT/rig.json"
    env -i HOME="$SB" XDG_STATE_HOME="$SB/.local/state" PATH=/usr/bin HYPRBRO_RIG="$OUT/rig.json" \
        python3 "$ROOT/../dropin/lib/dropin_common.py" entrance-conf "$OUT/deck.json" "$ds/wordmark.pgm" >"$ds/entrance.conf"
}

sc_shutdown() { # P starts the countdown, Enter confirms: windows close, send-off, then the stub
    begin shutdown
    dropin_wordmark
    open_term termA; open_term termB ZN2
    check "two windows open" "$([ "$(nwin)" = 2 ] && echo ok || echo "$(nwin)")"
    run_peace
    wait_layer hyprbro-peace; sleep 0.5
    vin type:p; sleep 0.5; shot 10-countdown
    vin key:Return
    local t0; t0=$(now_s)
    shots_at a "$t0" 0.3 0.8
    expect "send-off layer maps on every output" wait_layer hyprbro-peace-sendoff
    t0=$(now_s)
    shots_at so "$t0" 0.05 0.2 0.35 0.6 0.9 1.3
    shot so-zn2 ZN2
    wait_exit 6
    check "windows were closed first" "$([ "$(nwin)" = 0 ] && echo ok || echo "$(nwin) left")"
    check "shutdown stub called once" "$([ "$(grep -c ' shutdown' "$OUT/actions.log" 2>/dev/null)" = 1 ] && echo ok || echo "$(cat "$OUT/actions.log" 2>/dev/null)")"
    check "exit 0" "$([ "$RC" = 0 ] && echo ok || echo "rc=$RC")"
    finish_shots
    for f in so_001.3s so-zn2; do   # the send-off ends on the ring keyframe on every output (not a black buffer)
        check "send-off end frame shows the ring ($f)" "$(python3 -c "
from PIL import Image; import numpy as np
a=np.asarray(Image.open('$OUT/$f.png').convert('RGB')).astype(float); s=a.max(axis=2)-a.min(axis=2)
n=int(((s>90)&(a.max(axis=2)>150)).sum()); print('ok' if n>400 else 'no ring (%d px)'%n)")"
    done
    # Drop In's "BrOS" inside the ring on the end frame (ZN1's buffer is the 1920x1080 boot panel size: 1:1)
    check "send-off end frame has Drop In's BrOS word in the ring (ZN1)" "$(python3 -c "
from PIL import Image; import numpy as np
a=np.asarray(Image.open('$OUT/so_001.3s.png').convert('RGB')).astype(float); h,w=a.shape[:2]; S=min(w,h)
box=a[h//2-int(.03*S):h//2+int(.03*S), w//2-int(.06*S):w//2+int(.06*S)]
n=int(((box.min(axis=2)>170)).sum()); print('ok' if n>60 else 'no word (%d white px)'%n)")"
    grep -h "send-off\|confirmed\|asking\|wordmark" "$OUT/peace.log"
    end
}

sc_holdout() { # a window that asks before closing stops the shutdown; confirming again forces it
    begin holdout
    dsp 'hl.dsp.focus({ monitor = "ZN1" })'
    sbenv "$NSOCK" kitty --class holdout -o confirm_os_window_close=1 sh -c 'echo unsaved work; exec sleep 600' >/dev/null 2>&1 &
    CLIENT_PIDS+=($!)
    for _ in $(seq 1 60); do hc clients 2>/dev/null | grep -q "class: holdout" && break; sleep 0.1; done
    sleep 0.5
    run_peace
    wait_layer hyprbro-peace; sleep 0.4
    vin type:p; sleep 0.2; vin key:Return; sleep 0.5; vin key:Escape
    wait_exit 1
    check "Esc while the apps close: stays, menu gone" "$([ "$RC" = 0 ] && ! [ -s "$OUT/actions.log" ] && echo ok || echo "rc=$RC")"
    run_peace
    wait_layer hyprbro-peace; sleep 0.4
    vin type:p; sleep 0.2; vin key:Return
    sleep 3.2; shot 10-holdout
    check "holdout: no action while a window asks" "$([ -s "$OUT/actions.log" ] && echo 'called!' || echo ok)"
    check "holdout: menu still up" "$(layers_ns | grep -q 'hyprbro-peace\b' && echo ok || echo gone)"
    vin type:p; sleep 0.2; vin key:Return
    wait_exit 6
    check "confirm again = force: shutdown stub called" "$(action_called shutdown && echo ok || echo 'not called')"
    grep -h "holdout\|confirmed" "$OUT/peace.log"
    end
}

sc_pointer() { # hover + press-and-hold on the reboot puck
    begin pointer
    vin move:0.5,0.5; dsp 'hl.dsp.focus({ monitor = "ZN1" })'; sleep 0.2
    run_peace
    wait_layer hyprbro-peace; sleep 0.6
    # reboot is item 1 of the available ones; find its position from the layout: angle = 1/n turn
    local n; n=$(penv "$BIN" actions | python3 -c 'import json,sys; print(len(json.load(sys.stdin)))')
    local fx fy
    read -r fx fy < <(python3 -c "
import math
W,H=1280,720; S=min(W,H); a=2*math.pi*1/$n
print(round((W/2+0.295*S*math.sin(a))/W,4), round((H/2-0.295*S*math.cos(a))/H,4))")
    # one vinput process for the whole gesture: its virtual pointer releases every button when it exits
    ( sleep 0.12; shot 10-hover; sleep 0.45; shot 20-holding; finish_shots ) &
    vin move:"$fx,$fy" sleep:150 down sleep:1000 up
    wait_exit 6
    check "press-and-hold confirms reboot" "$(action_called reboot && echo ok || echo "$(cat "$OUT/actions.log" 2>/dev/null)")"
    end
}

sc_do() { # `bro peace logout` without the menu (Noctalia's session button path)
    begin do
    open_term termA
    run_peace logout
    sleep 0.3; wait_layer hyprbro-peace-sendoff && shot 10-sendoff
    wait_exit 6
    check "do logout: stub called after the send-off" "$(action_called logout && echo ok || echo 'not called')"
    check "window closed" "$([ "$(nwin)" = 0 ] && echo ok || echo "$(nwin)")"
    end
}

sc_watchdog() { # the send-off process dies: the watchdog still performs the action
    begin watchdog
    run_peace reboot --no-close
    wait_layer hyprbro-peace-sendoff
    sleep 0.15
    kill -9 "$PP"
    local t0; t0=$(now_s)
    for _ in $(seq 1 100); do action_called reboot && break; sleep 0.05; done
    local dt; dt=$(python3 -c "import time; print(round(time.time()-$t0,2))")
    check "killed mid-send-off: watchdog ran reboot (${dt}s later)" "$(action_called reboot && echo ok || echo 'never')"
    end
}

sc_bail() { # bailed: no animation, straight to the action
    begin bail
    touch "$SB/.local/state/hyprbro/bailed"
    run_peace shutdown --no-close
    wait_exit 4
    check "bailed: shutdown stub called" "$(action_called shutdown && echo ok || echo 'not called')"
    check "bailed: no send-off layer ever" "$(grep -q 'no send-off: bailed' "$OUT/peace.log" && echo ok || echo animated)"
    end
}

ALL="flicker dial simple open keys sleep shutdown holdout pointer do watchdog bail"
for s in ${*:-$ALL}; do "sc_$s"; done
cat "$OUTROOT"/*/result.txt 2>/dev/null | sort | uniq -c | sort -rn | head -60
grep -h "^FAIL" "$OUTROOT"/*/result.txt 2>/dev/null && exit 1
exit 0
