#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Plays Show Me Around with real key presses on a private, software-drawn Sway (topshelf/test/sway-bed.sh), where the
# desktop's own shortcuts are bound to a log: a key the tour holds must never show up in it.
#   nested-run --limit 420 -- tools/testguard run --write-dir OUT \
#       bash topshelf/test/sway-bed.sh ARCHIVES -- bash walkthrough/test/house.sh OUT      OUT gets screenshots and logs
# Covers: every turn by its own shortcut, none of them reaching the real thing; leaving half way; playing only this
# chapter again with a place saved in Linux 101; going on to that place; less motion on a laptop-size screen.
# A second word plays only some of it: 1 rooms, 2 leaving, 3 again, 4 laptop, 5 no turns, 6 Bruddy's voice on
# a private sound server whose only speaker is a file in OUT (default 123456).
# Not covered: Hyprland itself (its shortcut hold is hypr/test/t_bail_inhibit.sh; its workspace turn is Kickflip's).
set -uo pipefail
{
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
[ -n "${TS_SWAY_OUTPUT:-}" ] && [ -S "${SWAYSOCK:-}" ] || { echo "house.sh: run it inside topshelf/test/sway-bed.sh"; exit 3; }
out=$(realpath -m "${1:?a folder for the screenshots}")
mkdir -p "$out"
parts=${2:-123456}
T=$(mktemp -d "$HYPRBRO_TEST_SANDBOX/house.XXXXXX")
pass=0 fail=0
ok() { pass=$((pass + 1)); printf '  ok   %s\n' "$*"; }
no() { fail=$((fail + 1)); printf '  FAIL %s\n' "$*"; }
is() { if [ "$2" = "$3" ]; then ok "$1"; else no "$1 (got '$2', want '$3')"; fi; }

msg() { python3 -I -c 'import os,socket,struct,sys
b=sys.argv[1].encode(); s=socket.socket(socket.AF_UNIX); s.connect(os.environ["SWAYSOCK"])
s.sendall(b"i3-ipc"+struct.pack("=II",len(b),0)+b); r=s.recv(4096); sys.exit(0 if b"\"success\": true" in r or b"\"success\":true" in r else 1)' "$1"; }
gone() { ! kill -0 "$1" 2>/dev/null; }
until_() { local n=$(( $1 * 10 )); shift; while (( n-- > 0 )); do "$@" >/dev/null 2>&1 && return 0; sleep 0.1; done; return 1; }
PIDS=()
cleanup() { for p in "${PIDS[@]}"; do kill -TERM -- "-$p" 2>/dev/null; done; }
trap cleanup EXIT

mkdir -p "$T/home/.config/hyprbro" "$T/home/.local/state/hyprbro" "$T/home/.local/share" "$T/home/.cache" "$T/stubs" "$T/probe"
# the practice terminal may call these; nothing here may run them
for n in sudo pacman systemctl journalctl coredumpctl bootctl bro; do printf '#!/bin/sh\necho "stub %s $*" >>"%s"\n' "$n" "$T/real.log" >"$T/stubs/$n"; chmod +x "$T/stubs/$n"; done
: >"$T/real.log"
cp "$repo/longboard/decks/golden-era/deck.json" "$T/home/.local/state/hyprbro/deck.json"
ENV=(env -i PATH="$T/stubs:/usr/bin" LANG=C.UTF-8 HOME="$T/home" USER=bro SHELL=/bin/sh XDG_CONFIG_HOME="$T/home/.config"
    XDG_STATE_HOME="$T/home/.local/state" XDG_DATA_HOME="$T/home/.local/share" XDG_CACHE_HOME="$T/home/.cache"
    XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" WAYLAND_DISPLAY="$WAYLAND_DISPLAY" SWAYSOCK="$SWAYSOCK" LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2
    HYPRBRO_TEST_SANDBOX="$HYPRBRO_TEST_SANDBOX" HYPRBRO_TEST_RUNTIME="$HYPRBRO_TEST_RUNTIME" HYPRBRO_ROOT="$repo"
    HYPRBRO_HYPRCTL="$here/sway_hyprctl.py" HYPRBRO_HYPR_SIG=sway HYPRBRO_NO_LIVE=1 QT_QPA_PLATFORM=wayland)

# the key presser is the shortcut registry's own probe
src=/usr/share/wayland-protocols
for f in "$src/unstable/keyboard-shortcuts-inhibit/keyboard-shortcuts-inhibit-unstable-v1.xml" "$repo/bouncer/test/proto/virtual-keyboard-unstable-v1.xml" "$src/stable/xdg-shell/xdg-shell.xml"; do
    b=$(basename "$f" .xml); wayland-scanner client-header "$f" "$T/probe/$b-client-protocol.h" && wayland-scanner private-code "$f" "$T/probe/$b-protocol.c"
done
# shellcheck disable=SC2046  # pkg-config prints several flags
cc -O1 -std=gnu11 -I"$T/probe" $(pkg-config --cflags wayland-client xkbcommon) -o "$T/probe/press" "$repo/hypr/test/shortcut-probe.c" \
    "$T"/probe/*-protocol.c $(pkg-config --libs wayland-client xkbcommon) || { echo "house.sh: could not build the key presser"; exit 3; }

# a desktop always has a keyboard; without one here, each press would arrive as "already down" and not count
setsid "${ENV[@]}" SHORTCUT_PROBE_ALLOW=1 "$T/probe/press" chord Pause --hold 1200000 >/dev/null 2>&1 &
PIDS+=($!)

# the desktop's own keys: Kickflip is real, the rest write their name
msg 'bindsym Mod4+Ctrl+Right workspace next_on_output'; msg 'bindsym Mod4+Ctrl+Left workspace prev_on_output'
while read -r chord name; do msg "bindsym $chord exec echo $name >>$T/real.log"; done <<'K'
Mod4+s studio
Mod4+t toggles
Mod4+Shift+h hardware
Mod1+e files
Mod4+e files-old
K
log=$XDG_RUNTIME_DIR/hyprbro/walkthrough/director.log
pos=$T/home/.local/state/hyprbro/walkthrough/position.json
space() { "${ENV[@]}" "$here/sway_hyprctl.py" -j monitors | jq '.[0].activeWorkspace.id'; }
TOUR=""
play() { # NAME SPEED WORDS... : start a run, shots in $out/NAME
    local name=$1 speed=$2; shift 2
    shots=$out/$name; mkdir -p "$shots"
    : >"$T/real.log"
    rm -f -- "$log"
    setsid "${ENV[@]}" HYPRBRO_WALK_SPEED="$speed" HYPRBRO_WALK_SHOTS="$shots" HYPRBRO_MOTION="${MOTION:-full}" \
        python3 -I "$repo/walkthrough/lib/walkthrough/__main__.py" "$@" >"$out/$name.run.log" 2>&1 </dev/null &
    TOUR=$!
    PIDS+=("$TOUR")
}
finish() { # wait for the run to end, keep its logs
    until_ "${2:-15}" gone "$TOUR" || no "$1: still running"
    cp "$log" "$out/$1.director.log" 2>/dev/null; cp "${log%director.log}ui.log" "$out/$1.ui.log" 2>/dev/null
}
saw() { until_ "${2:-25}" test -s "$shots/$1.png" || { no "never reached $1"; return 1; }; sleep 0.3; }
key() { "${ENV[@]}" SHORTCUT_PROBE_ALLOW=1 "$T/probe/press" chord "$1" >/dev/null 2>&1 || no "could not press $1"; }
more_turns() { [ "$(grep -c 'turn done by the person' "$log")" -gt "$1" ]; }
turn() { # BEAT KEY... : at that turn press the keys; it must count as done by the person
    local id=$1 before k; shift
    saw "$(printf 'house-%s-turn' "$id")" || return
    before=$(grep -c 'turn done by the person' "$log")
    for k in "$@"; do key "$k"; sleep 0.35; done
    until_ 4 more_turns "$before" && ok "$id: $*" || no "$id: $* was not heard"
}
next() { saw "house-$1" && key Right; }

# ---- 1. every room, by its own keys
msg 'output * scale 1 bg #24304a solid_color'
for n in 1 2 3; do
    msg "workspace number $n"
    setsid "${ENV[@]}" kitty -o "background=$(sed -n "${n}p" <<<$'#1b2738\n#2b1f3a\n#16302c')" -o confirm_os_window_close=0 sh -c 'printf "\n\n   a window of yours\n"; sleep 900' >/dev/null 2>&1 &
    PIDS+=($!); sleep 1.5
done
msg 'workspace number 2'; sleep 0.5
is "starts on workspace 2" "$(space)" 2
if [[ $parts == *1* ]]; then
play full 1 house
next 00-intro
next 01-kickflip
turn 02-kick_go SUPER+CTRL+Right
is "Kickflip really goes to the next workspace" "$(space)" 3
next 02-kick_go
turn 03-kick_back SUPER+CTRL+Left
is "and back" "$(space)" 2
next 03-kick_back
turn 04-studio_open SUPER+S;  next 04-studio_open
saw house-05-studio_try-turn; key Down; key Down; sleep 1; grim "$shots/house-05-studio_try-trying.png"
turn 05-studio_try Return;  next 05-studio_try
turn 06-toggles_open SUPER+T; next 06-toggles_open
next 07-headset
turn 08-hardware_open SUPER+SHIFT+H
turn 09-hardware_pick Down Down Down Return
turn 10-output_move Down Return; next 10-output_move
next 11-keys
saw house-12-keys_files-turn; key SUPER+E; sleep 0.8
grim "$shots/house-12-keys_files-miss.png"
turn 12-keys_files ALT+E;     next 12-keys_files
saw house-13-end && key Escape
finish full
is "no shortcut reached the real thing" "$(cat "$T/real.log")" ""
is "ends where it started" "$(space)" 2
is "no place saved in Linux 101" "$(jq -r '.chapter + "/" + (.done | join(","))' "$pos")" "/house"
key SUPER+S; sleep 0.5
grep -qx studio "$T/real.log" && ok "afterward Super+S is the real one again" || no "Super+S still held after the tour"

fi

# ---- 2. leaving half way, from the other workspace
if [[ $parts == *2* ]]; then
play leave 1 house
next 00-intro; next 01-kickflip
saw house-02-kick_go-turn && key SUPER+CTRL+Right
saw house-02-kick_go; is "on the other workspace" "$(space)" 3
key Escape
finish leave
is "Esc brings you home" "$(space)" 2
grep -q 'bro show me around starts the tour again' "$out/leave.run.log" && ok "it says how to start again" || no "leave: $(cat "$out/leave.run.log")"

fi

# ---- 3. only this chapter again, hands off, with a place saved in Linux 101; then go on to that place
if [[ $parts == *3* ]]; then
beat=$(python3 -c "import tomllib;print([b['id'] for b in tomllib.load(open('$repo/walkthrough/data/terminal.toml','rb'))['beat'] if b.get('run')][2])")
printf '{"chapter": "terminal", "beat": "%s", "done": ["files"], "at": "x"}\n' "$beat" >"$pos"
play again 0.2 house again
saw house-13-end 150
is "a replay leaves your place alone" "$(jq -r '.chapter + "/" + .beat + "/" + (.done | join(","))' "$pos")" "terminal/$beat/files,house"
is "hands off, it still ends at home" "$(space)" 2
key Return
until_ 25 grep -q "beat terminal/" "$log" && is "going on opens that chapter at that place" "$(grep -o 'beat terminal/[a-z_0-9-]*' "$log" | head -1)" "beat terminal/$beat" || no "the Linux chapter did not open"
sleep 2; key Escape
finish again
is "the Linux chapter keeps your place" "$(jq -r .chapter "$pos")" terminal
is "its windows are gone" "$("${ENV[@]}" "$here/sway_hyprctl.py" -j clients | jq '[.[] | select(.class=="bro-tutorial-term")] | length')" 0

fi

# ---- 4. less motion, a 1920x1080 laptop panel at 1.5
if [[ $parts == *4* ]]; then
msg "output * scale 1.5"; sleep 0.5
MOTION=less play laptop 0.3 house
saw house-13-end 150 && key Escape
finish laptop

fi

# ---- 5. your turns switched off: it does every step itself and never asks
if [[ $parts == *5* ]]; then
play noturns 0.2 house --no-turns
saw house-13-end 150 && key Escape
finish noturns
is "with turns off it never asks" "$(find "$shots" -name '*-turn.png' | wc -l)" 0
is "and still ends at home" "$(space)" 2
fi

# ---- 6. his voice. The only sound server here is this one, and its only speaker is a null sink we record.
if [[ $parts == *6* ]]; then
mkdir -p "$T/home/.config/pipewire/pipewire.conf.d"
cat >"$T/home/.config/pipewire/pipewire.conf.d/50-tour.conf" <<'CONF'
context.objects = [ { factory = adapter args = { factory.name = support.null-audio-sink node.name = tour-null
    media.class = Audio/Sink audio.position = [ FL FR ] monitor.passthrough = true } } ]
CONF
[ ! -e /dev/snd ] || { echo "house.sh: refusing to start a sound server where a sound card is visible"; exit 3; }
setsid "${ENV[@]}" dbus-run-session -- sh -c 'pipewire & sleep 1; wireplumber --profile=policy & pipewire-pulse & wait' >"$out/sound.log" 2>&1 &
PIDS+=($!)
vol() { "${ENV[@]}" wpctl "$1" @DEFAULT_AUDIO_SINK@ "${@:2}"; }
until_ 15 vol get-volume || { cat "$out/sound.log"; echo "house.sh: the private sound server did not start"; exit 3; }
setsid "${ENV[@]}" pw-record --raw --format s16 --rate 16000 --channels 1 --target tour-null -P '{ stream.capture.sink = true }' "$out/heard.raw" >>"$out/sound.log" 2>&1 &
PIDS+=($!)
level() { python3 -I -c 'import array,sys                  # the loudest 20 ms of the last N seconds, out of 32767
n=int(float(sys.argv[2])*16000)*2; f=open(sys.argv[1],"rb"); f.seek(0,2); e=f.tell()//2*2; f.seek(max(0,e-n)); a=array.array("h",f.read(n))
print(int(max([(sum(x*x for x in a[i:i+320])/320)**.5 for i in range(0,len(a)-319,320)] or [0])))' "$out/heard.raw" "$1"; }
talks() { [ "$(level 0.5)" -gt 300 ]; }
hush() { [ "$(level 0.4)" -lt 20 ]; }          # nothing at all for the last 0.4 s
at() { mark=$(( $(stat -c %s "$out/heard.raw") / 32 )); }       # where the recording is now, in ms: call it before the key
stops() { # every line here has seconds left to run, so quiet this soon means he was cut
    until_ 2 hush || { no "$1 (level $(level 0.4))"; return; }
    ok "$1 (quiet $(python3 -I -c 'import array,sys
a=array.array("h",open(sys.argv[1],"rb").read()[int(sys.argv[2])*32:]); n=[i for i in range(0,len(a)-159,160) if max(map(abs,a[i:i+160]))>60]
print((n[-1]+160)//16 if n else 0)' "$out/heard.raw" "$mark") ms after)"; }
speaks() { until_ 6 talks && ok "$1" || no "$1"; }
choice() { jq -r .voice "$T/home/.config/hyprbro/walkthrough/settings.json"; }
overlay_up() { pgrep -u "$UID" -f -- '-p [^ ]*/walkthrough/ui'; }
msg "output * scale 1"; sleep 0.5
play voice 1 house
saw house-00-intro; speaks "he talks on the opening"
at; key space; stops "Space pauses him"
sleep 1; key space; speaks "and he goes on"
grim "$shots/voice-on.png"
at; key V; stops "V stops him mid-word"; is "and that's remembered" "$(choice)" false
grim "$shots/voice-off.png"
key Right; saw house-01-kickflip; sleep 1; hush && ok "off stays off in the next room" || no "off did not last"
key V; speaks "V again and he talks"; is "that too" "$(choice)" true
key Right; saw house-02-kick_go-turn; speaks "he asks for the turn"
key SUPER+CTRL+Right; saw house-02-kick_go; speaks "and answers it"
key Left; sleep 2; speaks "back says the last one again"
at; key Escape; stops "Esc stops him"; finish voice
play killed 1 house
saw house-00-intro; speaks "he talks again"
at; kill -KILL "$(cat "$XDG_RUNTIME_DIR/hyprbro/walkthrough/director.pid")"
stops "killing the tour stops him"; overlay_up >/dev/null && no "the overlay stayed" || ok "and nothing is left running"
finish killed
play alone 0.1 house
saw house-13-end 240; sleep 12; key Escape; finish alone
is "hands off, he finishes every line" "$(grep -c 'voice line over' "$out/alone.director.log")" "$(grep -c ' voice [a-z_0-9]* [0-9]' "$out/alone.director.log")"
vol set-mute 1
play muted 0.1 house
saw house-13-end 90; key Escape; finish muted
is "muted, the tour doesn't wait for him" "$(grep -c ' voice ' "$out/muted.director.log")" 0
fi

grep -hE 'ERROR|WARN.*(House|shell|LilBro|Glyph|SignalArt)|ReferenceError|TypeError' "$out"/*.ui.log | sort | uniq -c | head
echo "house tour: $pass passed, $fail failed ($out)"
[ "$fail" -eq 0 ]
exit
}
