#!/usr/bin/env bash
# The welcome is drawn ONCE, at the window's final size — in a real nested Hyprland set up like the desktop the
# "art draws twice, slightly over itself" bug was seen on: headless output 1920x1080 at scale 1.5 (1280x720
# logical), tiling, window-open animations on, real kitty, real fish with the system's prompt (CachyOS ships
# Pure in /usr/share/fish/vendor_functions.d; it is what the user's terminal runs), level full-send (the sweep).
# Each piece × each way of opening:
#   open   the terminal opens alone (tiled: the whole screen)
#   nudge  the window goes fullscreen right after it maps (resized a little while it opens: the gaps go)
#   split  a second window tiles in right after the map (the terminal is resized to half)
#   again  the same size a second time: the pre-drawn file is `cat` (no python before the prompt)
# Checks per run (after the light band has passed):
#   - text pieces: the screen text is the composed art exactly once, top-aligned, the prompt below it
#   - every piece: the window's pixels equal a single clean draw of the same art (drawn by hand afterwards in
#     the same window, kitty images deleted first) — a doubled image or a shifted sweep shows up here
#   - the trace (LINGO_WELCOME_TRACE): at most one graphics placement sent per draw, every placement carries
#     lingo's image id (a re-send replaces, never adds), the sweep never re-sends one, no cache entry for a
#     degenerate size
# Hidden: the live Hyprland starts the nested one floating, unfocused, on a silent special workspace.
#   lingo/test/nested_welcome.sh [piece ...]        SHOTS=1 also copies before/after captures to lingo/shots/
#   EXTRA_ENV="LINGO_NO_IMAGES=1" … : the same without kitty graphics (the text fallbacks); WAYS="open split" …
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
lingo="$(dirname "$here")"
repo="$(dirname "$lingo")"
export TMPDIR="${TMPDIR_LINGO:-$HOME/.cache/hyprbro/tmp/lingo}"
OUT="$TMPDIR/nwelcome-$(date +%H%M%S)"
SB="$OUT/home"
mkdir -p "$OUT" "$SB/bin"
pass=0 fail=0
ok() { pass=$((pass + 1)); printf '  ok   %s\n' "$*"; }
no() { fail=$((fail + 1)); printf '  FAIL %s\n' "$*"; }
nlog() { printf '[%(%H:%M:%S)T] %s\n' -1 "$*"; }
PIECES=("$@"); [ ${#PIECES[@]} -gt 0 ] || PIECES=(bros neon motif sunset cube)
read -ra WAYS <<<"${WAYS:-open nudge split again}"

REAL_HOME="$(getent passwd "$(id -u)" | cut -d: -f6)"
canary() {  # (not the real welcome cache: the live desktop's own terminals write it any time)
    local p
    for p in "$REAL_HOME/.config/hyprbro/lingo/welcome" "$REAL_HOME/.config/hyprbro/lingo/settings.json" \
        "$REAL_HOME/.config/hypr/hyprbro/70-lingo.lua" "$REAL_HOME/.local/share/fish/vendor_conf.d/hyprbro-lingo.fish"; do
        if [ -e "$p" ]; then find "$p" -maxdepth 0 -printf '%p %s %T@\n'; else echo "absent $p"; fi
    done | sort
}
canary >"$OUT/canary.before"

# ---- sandbox: everything in $SB, the real repo through a symlinked root
PR="$OUT/root"; mkdir -p "$PR/bin"
for d in "$repo"/*/; do d="${d%/}"; [ "${d##*/}" = bin ] || ln -s "$d" "$PR/${d##*/}"; done
cp "$repo/bin/bro" "$PR/bin/bro"
SBENV=(env -i HOME="$SB" XDG_CONFIG_HOME="$SB/.config" XDG_STATE_HOME="$SB/.local/state" XDG_CACHE_HOME="$SB/.cache"
       XDG_DATA_HOME="$SB/.local/share" XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}" PATH="$SB/bin:/usr/bin"
       LANG=C.UTF-8 TERM=xterm-kitty HYPRBRO_ROOT="$PR" SHELL=/usr/bin/fish)
ln -sf "$PR/bin/bro" "$SB/bin/bro"
mkdir -p "$SB/.local/state/hyprbro/installed" "$SB/.config/fish"
echo full-send >"$SB/.local/state/hyprbro/send"
for c in lingo longboard; do echo "time=test" >"$SB/.local/state/hyprbro/installed/$c"; done
: >"$SB/.config/fish/config.fish"   # the system prompt (Pure on CachyOS), as on the desktop
"${SBENV[@]}" HYPRBRO_NO_LIVE=1 "$PR/longboard/bin/bro-longboard" ride golden-era --only longboard >"$OUT/ride.log" 2>&1 \
    && ok "golden-era ridden in the sandbox" || { no "deck ride failed"; cat "$OUT/ride.log"; }
"${SBENV[@]}" HYPRBRO_NO_LIVE=1 HYPRBRO_COMPONENT=lingo "$lingo/hooks/install" >"$OUT/install.log" 2>&1 \
    && ok "lingo installed into the sandbox" || { no "lingo install failed"; cat "$OUT/install.log"; }
# what the deck hook leaves on a real desktop: the shells' rainbow file
"${SBENV[@]}" python3 -I -S -c "import sys; sys.path.insert(0, '$lingo/lib'); from lingo import brot; brot.write_rainbow()"
# what a terminal that has opened before leaves in the cache: the phrasebook's tip sentences
"${SBENV[@]}" "$lingo/bin/bro-lingo" welcome --prerender --cols 100 --rows 30 --reserve 2 >/dev/null 2>&1
rm -f "$SB/.cache/hyprbro/lingo/welcome/"next-*
PURE=$("${SBENV[@]}" fish -i -c 'set -q pure_version; and echo $pure_version' 2>/dev/null </dev/null)
nlog "fish prompt: ${PURE:+Pure $PURE}${PURE:-the system default}"

# ---- nested Hyprland, hidden
if [ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ] && hyprctl -i "$HYPRLAND_INSTANCE_SIGNATURE" clients -j 2>/dev/null | grep -q '"class": "steam_app_'; then
    nlog "a Steam game is running in the live session - not starting a nested Hyprland"; exit 3
fi
NPID="" NSIG="" NSOCK="" PIDS=()
cleanup() {
    for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null; done
    if [ -n "$NPID" ] && kill -0 "$NPID" 2>/dev/null; then
        hyprctl -i "$NSIG" dispatch 'hl.dsp.exit()' >/dev/null 2>&1
        for _ in $(seq 1 30); do kill -0 "$NPID" 2>/dev/null || break; sleep 0.1; done
        kill "$NPID" 2>/dev/null; sleep 0.3; kill -9 "$NPID" 2>/dev/null
    fi
}
trap cleanup EXIT
before=$(hyprctl instances -j 2>/dev/null | python3 -c 'import json,sys; print(" ".join(i["instance"] for i in json.load(sys.stdin)))')
NHOME="$OUT/nested-home"; mkdir -p "$NHOME/.config" "$NHOME/.local/share" "$NHOME/.local/state" "$NHOME/.cache"
cat >"$OUT/start-nested.sh" <<EOF
#!/bin/sh
exec env -u DISPLAY -u HYPRLAND_INSTANCE_SIGNATURE HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 HYPRBRO_GUARD=off \\
    HOME="$NHOME" XDG_CONFIG_HOME="$NHOME/.config" XDG_DATA_HOME="$NHOME/.local/share" XDG_STATE_HOME="$NHOME/.local/state" \\
    XDG_CACHE_HOME="$NHOME/.cache" nice -n 10 Hyprland -c "$here/nested-welcome.lua" >"$OUT/hyprland.stdout" 2>&1
EOF
chmod +x "$OUT/start-nested.sh"
if [ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]; then
    hyprctl --instance "$HYPRLAND_INSTANCE_SIGNATURE" eval "hl.exec_cmd('$OUT/start-nested.sh', { float = true, no_initial_focus = true, no_focus = true, workspace = 'special:lingotest silent', size = { 640, 360 } })" >/dev/null
else
    "$OUT/start-nested.sh" &
fi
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
nhc() { hyprctl -i "$NSIG" "$@"; }
for _ in $(seq 1 50); do nhc monitors 2>/dev/null | grep -q "^Monitor" && break; sleep 0.1; done
nhc output create headless HBRO >/dev/null
for _ in $(seq 1 50); do nhc monitors 2>/dev/null | grep -q "^Monitor HBRO" && break; sleep 0.1; done
nhc dispatch 'hl.dsp.focus({ monitor = "HBRO" })' >/dev/null
nhc dismissnotify >/dev/null 2>&1
nlog "nested Hyprland pid $NPID sig $NSIG socket $NSOCK"
nhc monitors -j | python3 -c "import json,sys; [print('  monitor', m['name'], m['width'], m['height'], 'scale', m['scale'], 'at', m['x'], m['y']) for m in json.load(sys.stdin)]"
NENV=("${SBENV[@]}" WAYLAND_DISPLAY="$NSOCK" HYPRLAND_INSTANCE_SIGNATURE="$NSIG")

# ---- the HyprBro terminal's own command line (its own kitty per run, with a remote-control socket for this test)
mapfile -t KARGV < <("${SBENV[@]}" LINGO_TERM_SINGLE=0 python3 -I -S -c "
import sys; sys.path.insert(0, '$lingo/lib')
from lingo import brot
argv, envx = brot.kitty_argv('/usr/bin/fish', None)
print('\n'.join('ENV:' + k + '=' + v for k, v in envx.items()))
print('\n'.join(argv))")
KENV=() KCMD=()
for a in "${KARGV[@]}"; do case "$a" in ENV:*) KENV+=("${a#ENV:}") ;; *) KCMD+=("$a") ;; esac; done
TRACE="$OUT/trace.log"
client() { # CLASS -> "x y w h" (logical) of that client, or nothing
    nhc clients -j 2>/dev/null | python3 -c "
import json,sys
for c in json.load(sys.stdin):
    if c['class'] == '$1': print(*c['at'], *c['size']); break"
}
SEED=4242
run_one() { # PIECE WAY N
    local piece=$1 way=$2 n=$3
    local cls="lingo-w$n" sock="$OUT/w$n.sock" stamp="$OUT/prompt-$n" name="$piece-$way"
    local hook="function __lingo_w --on-event fish_prompt; date +%s%N > $stamp; functions -e __lingo_w; end"
    local args=() a skip=0
    for a in "${KCMD[@]:1}"; do
        if [ $skip = 1 ]; then args+=("$cls"); skip=0; continue; fi
        [ "$a" = --class ] && skip=1
        args+=("$a")
    done
    local tailargs=(-C "$hook")
    if [ "${TYPESCRIPT:-0}" = 1 ]; then  # debugging: every byte the shell side writes, with timing (script -T)
        local i fc=""
        for i in "${!args[@]}"; do [ "${args[$i]}" = /usr/bin/fish ] && fc=$i; done
        if [ -n "$fc" ]; then
            local inner; inner=$(printf '%q ' "${args[@]:$fc}" -C "$hook")
            args=("${args[@]:0:$fc}" /usr/bin/script -q -f -T "$OUT/$name.timing" -O "$OUT/$name.typescript" -c "exec $inner")
            tailargs=()
        fi
    fi
    rm -f "$stamp"
    echo "=== $name" >>"$TRACE"
    "${NENV[@]}" "${KENV[@]}" ${EXTRA_ENV:-} LINGO_WELCOME_TRACE="$TRACE" LINGO_WELCOME_SEED=$SEED "${KCMD[0]}" -o allow_remote_control=socket-only \
        --listen-on "unix:$sock" "${args[@]}" "${tailargs[@]}" >"$OUT/kitty-$n.log" 2>&1 &
    local kpid=$! fpid=""
    PIDS+=("$kpid")
    for _ in $(seq 1 200); do [ -n "$(client "$cls")" ] && break; sleep 0.01; done
    case $way in
        nudge) nhc dispatch "hl.dsp.window.fullscreen({ mode = 'fullscreen', action = 'set' })" >"$OUT/nudge-$n.log" 2>&1 ;;
        split) "${NENV[@]}" kitty --class lingofill -o background_opacity=1 sh -c 'printf "\033[?25l"; exec sleep 60' >/dev/null 2>&1 &
               fpid=$!; PIDS+=("$fpid") ;;
    esac
    for _ in $(seq 1 200); do [ -s "$stamp" ] && break; sleep 0.025; done
    sleep 1.6   # open animation, the light band and the background prerender have all finished
    WAYLAND_DISPLAY="$NSOCK" grim -o HBRO "$OUT/$name.png" 2>/dev/null
    "${NENV[@]}" kitten @ --to "unix:$sock" get-text --extent screen >"$OUT/$name.txt" 2>/dev/null
    "${NENV[@]}" kitten @ --to "unix:$sock" ls >"$OUT/$name.ls.json" 2>/dev/null
    client "$cls" >"$OUT/$name.geom"
    # a single clean draw of the same art in the same window, for the pixel comparison: kitty's images deleted
    # first, then the welcome at the window's size with the reserve the shell used (from the trace)
    local cr reserve
    cr=$(python3 -c "
import json; w=json.load(open('$OUT/$name.ls.json'))[0]['tabs'][0]['windows'][0]; print(w['columns'], w['lines'])")
    reserve=$(awk -v n="=== $name" '$0==n{on=1;next} /^===/{on=0} on && /greeting/ {for(i=1;i<=NF;i++) if($i ~ /^reserve=/){split($i,a,"=");r=a[2]}} END{print r+0}' "$TRACE")
    [ "$reserve" -ge 1 ] 2>/dev/null || reserve=$( [ -n "$PURE" ] && echo 2 || echo 1)
    echo "$cr $reserve" >"$OUT/$name.size"
    "${NENV[@]}" kitten @ --to "unix:$sock" send-text \
        "printf '\\033_Ga=d,d=A\\033\\\\'; LINGO_WELCOME_SEED=$SEED $lingo/bin/bro-lingo welcome --piece $piece --cols ${cr% *} --rows ${cr#* } --reserve $reserve --seed $SEED; sleep 6"$'\r'
    sleep 1.4
    WAYLAND_DISPLAY="$NSOCK" grim -o HBRO "$OUT/$name.ref.png" 2>/dev/null
    "${NENV[@]}" kitten @ --to "unix:$sock" get-text --extent screen >"$OUT/$name.ref.txt" 2>/dev/null
    kill "$kpid" ${fpid:+"$fpid"} 2>/dev/null; sleep 0.5
}

n=0
for piece in "${PIECES[@]}"; do
    "${SBENV[@]}" "$lingo/bin/bro-term" art "$piece" >/dev/null
    rm -f "$SB/.cache/hyprbro/lingo/welcome/"next-*
    for way in "${WAYS[@]}"; do
        n=$((n + 1))
        run_one "$piece" "$way" "$n"
        python3 "$here/welcome_check.py" "$OUT" "$piece-$way" "$piece" "$TRACE" "$lingo" >"$OUT/$piece-$way.check" 2>&1
        rc=$?
        sed 's/^/      /' "$OUT/$piece-$way.check"
        [ $rc -eq 0 ] && ok "welcome $piece ($way): drawn once, at the final size" || no "welcome $piece ($way)"
    done
done
ls "$SB/.cache/hyprbro/lingo/welcome/" >"$OUT/cache.ls" 2>/dev/null
python3 - "$OUT/cache.ls" <<'PY' && ok "no cache entry for a degenerate window size" || no "degenerate sizes were cached: $(tr '\n' ' ' <"$OUT/cache.ls")"
import re, sys
bad = [l for l in open(sys.argv[1]).read().split() if (m := re.match(r"next-(\d+)x(\d+)-", l)) and (int(m[1]) < 20 or int(m[2]) < 5)]
sys.exit(1 if bad else 0)
PY

kill -0 "$NPID" 2>/dev/null && ok "nested Hyprland survived" || no "nested Hyprland died"
canary >"$OUT/canary.after"
cmp -s "$OUT/canary.before" "$OUT/canary.after" && ok "canary: the real home's lingo files untouched" || { no "canary changed"; diff "$OUT/canary.before" "$OUT/canary.after" | head; }
if [ "${SHOTS:-0}" = 1 ]; then
    python3 "$here/welcome_check.py" --shots "$OUT" "$lingo/shots" "${SHOTS_PREFIX:-r6}"
fi
echo "nested welcome: $pass passed, $fail failed  (artifacts: $OUT)"
[ "$fail" -eq 0 ]
