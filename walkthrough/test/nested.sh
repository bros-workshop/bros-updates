#!/usr/bin/env bash
# Plays the tutorial for real in a HIDDEN nested Hyprland and keeps a screenshot of every explanation.
#
#   walkthrough/test/nested.sh [files|terminal|fixing|all] [SPEED]      SPEED < 1 plays faster (default 0.35)
#
# - the nested compositor starts on a silent special workspace of the live session (never focused, never on a
#   desktop), renders to a headless output HBRO 1920x1080, and runs under its own private D-Bus session;
# - a sandbox HOME (all XDG dirs inside) with a few folders to show; stubs first on PATH for pacman, systemctl,
#   journalctl, coredumpctl, bootctl, sudo and bro (system tools never run on the host from a test);
# - checks afterwards: the tutorial's windows are gone, the practice folder is gone, the guest Dolphin profile
#   never wrote into the sandbox's own Dolphin config, and the real home's Dolphin config is untouched.
# Artifacts: ${TMPDIR:-/tmp}/bros-walkthrough/nested-HHMMSS/{shots,contact.png,*.log}
set -uo pipefail
# The whole script is one block: bash reads all of it before running any, so an edit while it runs can't
# make bash run half a command (2026-12-04: a mid-run edit ran the tutorial outside its sandbox).
{
here="$(cd "$(dirname "$0")" && pwd)"
comp="$(dirname "$here")"
repo="$(dirname "$comp")"
WHAT="${1:-files}"
SPEED="${2:-0.35}"
BASE="${WALK_TEST_DIR:-${TMPDIR:-/tmp}/bros-walkthrough}"
OUT="$BASE/nested-$(date +%H%M%S)"
SB="$OUT/home"
mkdir -p "$OUT/shots" "$OUT/stubs" "$SB"
pass=0 fail=0
ok() { pass=$((pass + 1)); printf '  ok   %s\n' "$*"; }
no() { fail=$((fail + 1)); printf '  FAIL %s\n' "$*"; }
nlog() { printf '[%(%H:%M:%S)T] %s\n' -1 "$*"; }

REAL_HOME="$(getent passwd "$(id -u)" | cut -d: -f6)"
canary() { for p in "$REAL_HOME/.config/dolphinrc" "$REAL_HOME/.local/state/dolphinstaterc" "$REAL_HOME/.local/share/user-places.xbel"; do
    if [ -e "$p" ]; then stat -c '%n %s %Y' "$p"; else echo "absent $p"; fi; done; ls -d "$REAL_HOME"/bro-practice* 2>/dev/null; }
canary >"$OUT/canary.before"

# ---- sandbox home: folders worth showing
mkdir -p "$SB"/{Downloads,Documents,Pictures,Music,Videos,Desktop} "$SB/.config/hyprbro" "$SB/.config/fish" "$SB/.config/uwsm" \
         "$SB/.local/share/Steam/steamapps/common" "$SB/.local/state/hyprbro" "$SB/.cache"
printf 'Ride the deck.\n' >"$SB/Documents/readme.txt"
touch "$SB/Downloads/BrOS-poster.png" "$SB/Downloads/setlist.pdf" "$SB/Pictures/skatepark.jpg"
printf '{"deck": "golden-era"}\n' >"$SB/.config/hyprbro/deck-overrides.json"
printf 'export QT_QPA_PLATFORM="wayland;xcb"\nexport TERM=xterm-kitty\n' >"$SB/.config/uwsm/env"
printf 'set -g fish_greeting\nfunction fish_prompt; set_color brcyan; echo -n (prompt_pwd)" "; set_color magenta; echo -n "❯ "; set_color normal; end\n' >"$SB/.config/fish/config.fish"
echo full-send >"$SB/.local/state/hyprbro/send"
[ -r "$REAL_HOME/.config/kdeglobals" ] && cp "$REAL_HOME/.config/kdeglobals" "$SB/.config/"
[ -d "$REAL_HOME/.config/qt6ct" ] && cp -r "$REAL_HOME/.config/qt6ct" "$SB/.config/"
[ -r "$REAL_HOME/.config/dolphinrc" ] && cp "$REAL_HOME/.config/dolphinrc" "$SB/.config/"
[ -r "$REAL_HOME/.local/state/hyprbro/deck.json" ] && cp "$REAL_HOME/.local/state/hyprbro/deck.json" "$SB/.local/state/hyprbro/"
sbrc_before=$(sha256sum "$SB/.config/dolphinrc" 2>/dev/null | cut -c1-16)

# ---- stubs: system tools print a plausible answer, never touch the host
stub() { printf '#!/bin/sh\n%s\n' "$2" >"$OUT/stubs/$1"; chmod +x "$OUT/stubs/$1"; }
stub pacman 'case "$*" in *-Qi*) printf "Name            : kitty\nVersion         : 0.51.1-1.1\nDescription     : A modern, hackable, featureful, OpenGL-based terminal emulator\nArchitecture    : x86_64\n";; "-Q") i=0; while [ $i -lt 1312 ]; do echo "pkg$i 1.0-1"; i=$((i+1)); done;; *) echo "hyprland 0.57.2-2"; echo "kitty 0.51.1-1.1";; esac'
stub systemctl 'case "$*" in *show-environment*) echo "PATH=/home/you/.local/bin:/usr/local/bin:/usr/bin";; *--failed*) printf "  UNIT LOAD ACTIVE SUB DESCRIPTION\n\n0 loaded units listed.\n";; *status*) printf "● pipewire.service - PipeWire Multimedia Service\n     Loaded: loaded (/usr/lib/systemd/user/pipewire.service; enabled)\n     Active: active (running) since Thu 2026-12-04 09:12:33 PST; 5h ago\n";; esac'
stub journalctl 'printf "Dec 04 09:12:30 rig kernel: ACPI BIOS Error (bug): Could not resolve symbol\nDec 04 09:12:41 rig bluetoothd[811]: Failed to set mode: Failed (0x03)\n"'
stub coredumpctl 'printf "TIME                          PID  UID  GID SIG     COREFILE EXE\nWed 2026-12-03 21:04:11 PST  4193 1000 1000 SIGABRT none     /usr/bin/zsh\n"'
stub bootctl 'echo "bootctl: stub"'
stub sudo 'echo "sudo: not in a test" >&2; exit 1'
stub bro 'case "$*" in doctor*) printf "  ok  core      v2026.12.0\n  ok  longboard golden era\n  ok  lingo     sentences ok\nbro doctor: all good\n";; *) echo "bro $*";; esac'
STUBPATH="$OUT/stubs"

# ---- the nested compositor, hidden, with a private bus
[ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ] || { nlog "needs a live Hyprland to host the hidden nested one"; exit 3; }
if hyprctl -i "$HYPRLAND_INSTANCE_SIGNATURE" clients -j 2>/dev/null | grep -q '"class": "steam_app_'; then
    nlog "a Steam game is running in the live session - not starting a nested Hyprland"; exit 3
fi
NPID="" NSIG="" NSOCK=""
cleanup() {
    if [ -n "$NPID" ] && kill -0 "$NPID" 2>/dev/null; then
        hyprctl -i "$NSIG" dispatch 'hl.dsp.exit()' >/dev/null 2>&1
        for _ in $(seq 1 30); do kill -0 "$NPID" 2>/dev/null || break; sleep 0.1; done
        kill "$NPID" 2>/dev/null; sleep 0.3; kill -9 "$NPID" 2>/dev/null
    fi
    [ -n "${BUSPID:-}" ] && kill "$BUSPID" 2>/dev/null
}
trap cleanup EXIT
before=$(hyprctl instances -j 2>/dev/null | python3 -c 'import json,sys; print(" ".join(i["instance"] for i in json.load(sys.stdin)))')
cat >"$OUT/start-nested.sh" <<EOF
#!/bin/sh
echo \$\$ >"$OUT/bus.pid"
exec dbus-run-session -- env -u DISPLAY -u HYPRLAND_INSTANCE_SIGNATURE HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 \\
    HYPRBRO_GUARD=off HOME="$SB" XDG_CONFIG_HOME="$SB/.config" XDG_DATA_HOME="$SB/.local/share" \\
    XDG_STATE_HOME="$SB/.local/state" XDG_CACHE_HOME="$SB/.cache" PATH="$STUBPATH:/usr/bin" SHELL=/usr/bin/fish \\
    QT_QPA_PLATFORMTHEME=qt6ct HYPRBRO_ROOT="$repo" \\
    nice -n 10 Hyprland -c "$OUT/nested.lua" >"$OUT/hyprland.stdout" 2>&1
EOF
chmod +x "$OUT/start-nested.sh"
# the screen under test: WALK_MODE (physical pixels) and WALK_SCALE, e.g. the owner's laptop panel 1920x1080 at 1.5
sed -e "s/@MODE@/${WALK_MODE:-1920x1080}/" -e "s/@SCALE@/${WALK_SCALE:-1}/" "$here/nested.lua" >"$OUT/nested.lua"
hyprctl --instance "$HYPRLAND_INSTANCE_SIGNATURE" eval "hl.exec_cmd('$OUT/start-nested.sh', { float = true, no_initial_focus = true, no_focus = true, workspace = 'special:walktest silent', size = { 640, 360 } })" >/dev/null
for _ in $(seq 1 150); do
    read -r NSIG NSOCK NPID < <(hyprctl instances -j 2>/dev/null | python3 -c "
import json,sys
before=set('$before'.split())
for i in json.load(sys.stdin):
    if i['instance'] not in before: print(i['instance'], i['wl_socket'], i['pid'])" 2>/dev/null) || true
    [ -n "$NSIG" ] && [ -n "$NSOCK" ] && break
    sleep 0.1
done
[ -n "$NSIG" ] || { nlog "nested instance never appeared"; exit 1; }
[ "$NSOCK" != "${WAYLAND_DISPLAY:-}" ] || { nlog "nested socket equals the live one; refusing"; exit 1; }
BUSPID=$(cat "$OUT/bus.pid" 2>/dev/null)
nhc() { hyprctl -i "$NSIG" "$@"; }
for _ in $(seq 1 50); do nhc monitors 2>/dev/null | grep -q "^Monitor" && break; sleep 0.1; done
nhc output create headless HBRO >/dev/null
for _ in $(seq 1 50); do nhc monitors 2>/dev/null | grep -q "^Monitor HBRO" && break; sleep 0.1; done
nhc dispatch 'hl.dsp.focus({ monitor = "HBRO" })' >/dev/null
nhc dismissnotify >/dev/null 2>&1
BUS=$(tr '\0' '\n' </proc/"$NPID"/environ | sed -n 's/^DBUS_SESSION_BUS_ADDRESS=//p')
[ -n "$BUS" ] && ok "nested Hyprland $NPID on a private bus" || no "no private bus for the nested compositor"
nlog "nested Hyprland pid $NPID sig $NSIG socket $NSOCK"
# a wallpaper-ish backdrop so the spotlight has something to darken
[ -r "$REAL_HOME/.local/state/hyprbro/deck.json" ] && true

RUNENV=(env -i HOME="$SB" XDG_CONFIG_HOME="$SB/.config" XDG_DATA_HOME="$SB/.local/share" XDG_STATE_HOME="$SB/.local/state"
    XDG_CACHE_HOME="$SB/.cache" XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}" PATH="$STUBPATH:/usr/bin"
    LANG=C.UTF-8 WAYLAND_DISPLAY="$NSOCK" HYPRLAND_INSTANCE_SIGNATURE="$NSIG" HYPRBRO_HYPR_SIG="$NSIG"
    DBUS_SESSION_BUS_ADDRESS="$BUS" HYPRBRO_ROOT="$repo" QT_QPA_PLATFORMTHEME=qt6ct HYPRBRO_TERM=1)
if [ "$WHAT" = hold ]; then   # a test bed to poke at by hand: source $OUT/env.sh; rm $OUT/hold ends it (15 min max)
    printf '%q ' "${RUNENV[@]}" >"$OUT/env.sh"; touch "$OUT/hold"
    nlog "holding: run things with \$(cat $OUT/env.sh) CMD; rm $OUT/hold to end"
    for _ in $(seq 1 900); do [ -e "$OUT/hold" ] || break; sleep 1; done
    exit 0
fi

# ---- play it
nlog "playing: $WHAT at speed $SPEED"
if [ -n "${WALK_KEYS:-}" ]; then   # the overlay's keys: pause, resume, next, next, then Esc (focused surface = the overlay)
    ( sleep "${WALK_KEYS}"; for k in space space Right Right Escape; do
          nhc dispatch "hl.dsp.send_shortcut({ mods = \"\", key = \"$k\" })" >/dev/null 2>&1; sleep 1.2; done ) &
fi
REC=""
[ -n "${WALK_RECORD:-}" ] && SHOTDIR=""     # a recording plays at the real pace: no pauses for shots
if [ -n "${WALK_RECORD:-}" ] && command -v wf-recorder >/dev/null; then   # a clip of the whole run, for review
    WAYLAND_DISPLAY="$NSOCK" wf-recorder -o HBRO -c libx264 -p crf=24 -p preset=veryfast -r 30 -y -f "$WALK_RECORD" \
        >"$OUT/record.log" 2>&1 &
    REC=$!
    sleep 1
fi
t0=$(date +%s)
env -i HOME="$SB" XDG_CONFIG_HOME="$SB/.config" XDG_DATA_HOME="$SB/.local/share" XDG_STATE_HOME="$SB/.local/state" \
    XDG_CACHE_HOME="$SB/.cache" XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}" PATH="$STUBPATH:/usr/bin" \
    LANG=C.UTF-8 WAYLAND_DISPLAY="$NSOCK" HYPRLAND_INSTANCE_SIGNATURE="$NSIG" HYPRBRO_HYPR_SIG="$NSIG" \
    DBUS_SESSION_BUS_ADDRESS="$BUS" HYPRBRO_ROOT="$repo" HYPRBRO_WALK_SHOTS="${SHOTDIR-$OUT/shots}" HYPRBRO_WALK_SPEED="$SPEED" \
    HYPRBRO_WALK_ACT_SHOTS="${WALK_ACT_SHOTS:-root,lsl,lspci}" QT_QPA_PLATFORMTHEME=qt6ct HYPRBRO_TERM=1 \
    python3 -I "$comp/lib/walkthrough/__main__.py" "$WHAT" >"$OUT/run.log" 2>&1 </dev/null
rc=$?
t1=$(date +%s)
if [ -n "$REC" ]; then
    # wf-recorder finishes at its next frame, and a desktop with nothing moving sends none: nudge a redraw
    kill -INT "$REC" 2>/dev/null
    for i in $(seq 1 20); do kill -0 "$REC" 2>/dev/null || break; [ "$i" = 3 ] && nhc reload >/dev/null 2>&1; sleep 0.5; done
    kill -TERM "$REC" 2>/dev/null; wait "$REC" 2>/dev/null
    ok "recorded $WALK_RECORD ($(du -h "$WALK_RECORD" | cut -f1))"
fi
cp "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/hyprbro/walkthrough/director.log" "$OUT/" 2>/dev/null
cp "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/hyprbro/walkthrough/ui.log" "$OUT/" 2>/dev/null
[ $rc -eq 0 ] && ok "played $WHAT in $((t1 - t0)) s" || { no "the tutorial exited $rc"; tail -5 "$OUT/run.log"; }
n=$(ls "$OUT/shots" | wc -l); [ -n "${WALK_RECORD:-}${WALK_KEYS:-}" ] || { [ "$n" -gt 3 ] && ok "$n shots" || no "only $n shots"; }   # (a key test stops early)

# ---- afterwards
left=$(nhc clients -j 2>/dev/null | python3 -c "import json,sys; print(sum(1 for c in json.load(sys.stdin) if c['class'] in ('org.kde.dolphin','bro-tutorial-term')))")
[ "$left" = 0 ] && ok "its windows are put away" || no "$left tutorial windows left open"
ls -d "$SB"/bro-practice* >/dev/null 2>&1 && no "practice folder left behind" || ok "practice folder removed"
[ "$(sha256sum "$SB/.config/dolphinrc" 2>/dev/null | cut -c1-16)" = "$sbrc_before" ] && ok "your Dolphin settings untouched (guest profile)" || no "the sandbox dolphinrc changed"
layers=$(nhc layers -j 2>/dev/null | grep -c bro-tutorial)
[ "$layers" = 0 ] && ok "the overlay is gone" || no "overlay layer still mapped"
canary >"$OUT/canary.after"
diff -q "$OUT/canary.before" "$OUT/canary.after" >/dev/null && ok "real home untouched" || { no "real home changed"; diff "$OUT/canary.before" "$OUT/canary.after"; }
grep -E "using D-Bus|quit:" "$OUT/director.log" 2>/dev/null | head -5

# ---- a contact sheet
python3 - "$OUT" <<'PY' 2>/dev/null && ok "contact sheet $OUT/contact.png"
import sys, os, math
from PIL import Image, ImageDraw
out = sys.argv[1]; d = os.path.join(out, "shots")
names = sorted(os.listdir(d))
if not names: raise SystemExit(1)
W, H, cols = 480, 270, 4
rows = math.ceil(len(names) / cols)
sheet = Image.new("RGB", (W * cols, (H + 18) * rows), (12, 12, 16))
dr = ImageDraw.Draw(sheet)
for i, n in enumerate(names):
    im = Image.open(os.path.join(d, n)).convert("RGB").resize((W, H))
    x, y = (i % cols) * W, (i // cols) * (H + 18)
    sheet.paste(im, (x, y)); dr.text((x + 4, y + H + 2), n[:-4], fill=(200, 200, 210))
sheet.save(os.path.join(out, "contact.png"))
PY
echo "nested walkthrough: $pass passed, $fail failed (artifacts: $OUT)"
[ "$fail" -eq 0 ]
exit
}
