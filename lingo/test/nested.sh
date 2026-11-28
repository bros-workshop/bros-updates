#!/usr/bin/env bash
# The HyprBro terminal for real, in a NESTED Hyprland (headless output HBRO 1920x1080):
#  - the shipped base keys + the Shortcuts registry are loaded, then lingo's 70-lingo.lua: SUPER+Return must be
#    exactly ONE bind, the HyprBro terminal; SUPER+ALT+Return the plain one; without the fragment (bail /
#    uninstall) SUPER+Return is the base's plain terminal again
#  - cold/warm launch timing: plain kitty vs the HyprBro terminal (time to window, time to first prompt)
#  - shots: the rainbow `bro` (kitty marker), a sentence lit up as valid, sentences running, the phrasebook, the
#    palette with sentences, a deck change recoloring the open terminal
# Everything runs in a sandbox HOME (all XDG dirs inside), a patched copy of bin/bro (lingo/patches) in a
# symlinked root, HYPRLAND_NO_SD_*, no Xwayland; only our own PIDs are killed; a canary checks the real home.
#   lingo/test/nested.sh
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
lingo="$(dirname "$here")"
repo="$(dirname "$lingo")"
export TMPDIR="${TMPDIR_LINGO:-$HOME/.cache/hyprbro/tmp/lingo}"
OUT="$TMPDIR/nested-$(date +%H%M%S)"
SB="$OUT/home"
mkdir -p "$OUT" "$SB/bin" "$lingo/shots"
pass=0 fail=0
ok() { pass=$((pass + 1)); printf '  ok   %s\n' "$*"; }
no() { fail=$((fail + 1)); printf '  FAIL %s\n' "$*"; }
nlog() { printf '[%(%H:%M:%S)T] %s\n' -1 "$*"; }

# ---- canary: what only an install writes into the real home
REAL_HOME="$(getent passwd "$(id -u)" | cut -d: -f6)"
canary() {
    local p
    # only what install/uninstall write: the live desktop's lingo hooks legitimately rewrite kitty.conf, the
    # rainbow and the histories at any time (lingo is installed live straight from this repo)
    for p in "$REAL_HOME/.config/hyprbro/lingo/bro.zsh" "$REAL_HOME/.config/hyprbro/lingo/bro.bash" "$REAL_HOME/.config/hypr/hyprbro/70-lingo.lua" \
        "$REAL_HOME/.local/share/fish/vendor_completions.d/bro.fish" "$REAL_HOME/.local/share/fish/vendor_conf.d/hyprbro-lingo.fish" \
        "$REAL_HOME/.local/share/bash-completion/completions/bro" "$REAL_HOME/.local/share/zsh/site-functions/_bro" \
        "$REAL_HOME/.cache/oh-my-zsh/completions/_bro" \
        "$REAL_HOME/.local/share/applications/hyprbro-term.desktop"; do
        if [ -e "$p" ]; then find "$p" -printf '%p %s %T@\n'; else echo "absent $p"; fi
    done | sort
}
canary >"$OUT/canary.before"

# ---- a root with core's bin/bro patched (sentences + bare-bro palette), everything else the real repo
PR="$OUT/root"; mkdir -p "$PR/bin"
for d in "$repo"/*/; do d="${d%/}"; [ "${d##*/}" = bin ] || ln -s "$d" "$PR/${d##*/}"; done
cp "$repo/bin/bro" "$PR/bin/bro"
if grep -q "is_sentence" "$PR/bin/bro" && grep -q "bro-say" "$PR/bin/bro"; then  # core carries it (applied, since edited by core)
    ok "core's bin/bro already carries the dispatcher patch"
else
    (cd "$PR" && patch -s -p1 <"$lingo/patches/core-bin-bro.patch") && ok "dispatcher patch applied in the test root" || no "patch failed"
fi

SBENV=(env -i HOME="$SB" XDG_CONFIG_HOME="$SB/.config" XDG_STATE_HOME="$SB/.local/state" XDG_CACHE_HOME="$SB/.cache"
       XDG_DATA_HOME="$SB/.local/share" XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}" PATH="$SB/bin:/usr/bin"
       LANG=C.UTF-8 TERM=xterm-kitty HYPRBRO_ROOT="$PR" SHELL=/usr/bin/fish)
ln -sf "$PR/bin/bro" "$SB/bin/bro"
mkdir -p "$SB/.local/state/hyprbro/installed" "$SB/.config/fish"
echo full-send >"$SB/.local/state/hyprbro/send"
for c in lingo longboard; do echo "time=test" >"$SB/.local/state/hyprbro/installed/$c"; done
printf 'function fish_prompt; set_color magenta; echo -n "❯ "; set_color normal; end\n' >"$SB/.config/fish/config.fish"
"${SBENV[@]}" HYPRBRO_NO_LIVE=1 "$PR/longboard/bin/bro-longboard" ride golden-era --only longboard >"$OUT/ride.log" 2>&1 \
    && ok "golden-era ridden in the sandbox" || { no "deck ride failed"; cat "$OUT/ride.log"; }
"${SBENV[@]}" HYPRBRO_NO_LIVE=1 HYPRBRO_COMPONENT=lingo "$lingo/hooks/install" >"$OUT/install.log" 2>&1 \
    && ok "lingo installed into the sandbox" || { no "lingo install failed"; cat "$OUT/install.log"; }
F1="$OUT/frag-early"; F2="$OUT/frag-late"; mkdir -p "$F1" "$F2"
cp "$SB/.config/hypr/hyprbro/20-longboard.lua" "$F1/" 2>/dev/null
cp "$SB/.config/hypr/hyprbro/70-lingo.lua" "$F2/" && ok "fragment 70-lingo.lua generated" || no "no fragment"
TERMCMD=$(sed -n 's/^local term = \[==\[\(.*\)\]==\].*/\1/p' "$F2/70-lingo.lua")
[ -n "$TERMCMD" ] && ok "terminal command: ${TERMCMD:0:90}…" || no "no terminal command in the fragment"

# ---- nested Hyprland with the base keys + registry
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
# Start the nested compositor on a silent special workspace and render to its headless HBRO output.
# Supply its full environment because Hyprland launches the command from the parent session.
cat >"$OUT/start-nested.sh" <<EOF
#!/bin/sh
exec env -u DISPLAY -u HYPRLAND_INSTANCE_SIGNATURE HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 HYPRBRO_GUARD=off \\
    HOME="$NHOME" XDG_CONFIG_HOME="$NHOME/.config" XDG_DATA_HOME="$NHOME/.local/share" XDG_STATE_HOME="$NHOME/.local/state" \\
    XDG_CACHE_HOME="$NHOME/.cache" HYPRBRO_TEST_REPO="$repo" HYPRBRO_TEST_FRAGMENTS="$F1" HYPRBRO_TEST_FRAGMENTS_LATE="$F2" \\
    nice -n 10 Hyprland -c "$here/nested-base.lua" >"$OUT/hyprland.stdout" 2>&1
EOF
chmod +x "$OUT/start-nested.sh"
NPID=""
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
nhc dismissnotify >/dev/null 2>&1   # "started without start-hyprland": expected for a test instance
nlog "nested Hyprland pid $NPID sig $NSIG socket $NSOCK"
errs=$(nhc configerrors 2>/dev/null | grep -v '^$' | head -3)
[ -z "$errs" ] && ok "base keys + registry + lingo fragment: no config errors" || no "config errors: $errs"
keyinfo() { # MODMASK KEY -> "count|descriptions"
    nhc binds -j 2>/dev/null | python3 -c "
import json, sys
b = [x for x in json.load(sys.stdin) if not x.get('submap') and x['modmask'] == $1 and x['key'] == '$2']
print(len(b), '|', ';'.join(x.get('description') or '(base)' for x in b))"
}
k=$(keyinfo 64 Return); [ "$k" = "1 | HyprBro terminal (bro term)" ] && ok "SUPER+Return: one bind, the HyprBro terminal" || no "SUPER+Return: $k"
k=$(keyinfo 72 Return); [ "$k" = "1 | Plain terminal" ] && ok "SUPER+ALT+Return: the plain terminal" || no "SUPER+ALT+Return: $k"
# without the fragment (what bail and uninstall do): the base config's plain terminal is back on SUPER+Return
mv "$F2/70-lingo.lua" "$OUT/70-lingo.lua.aside"; nhc reload >/dev/null 2>&1; sleep 1
k=$(keyinfo 64 Return); [ "$k" = "1 | (base)" ] && ok "fragment gone (bail/uninstall): SUPER+Return is the plain terminal again" || no "without fragment SUPER+Return: $k"
mv "$OUT/70-lingo.lua.aside" "$F2/70-lingo.lua"; nhc reload >/dev/null 2>&1; sleep 1
k=$(keyinfo 64 Return); [ "$k" = "1 | HyprBro terminal (bro term)" ] && ok "fragment back: SUPER+Return is the HyprBro terminal, still one bind" || no "after reload: $k"

NENV=("${SBENV[@]}" WAYLAND_DISPLAY="$NSOCK" HYPRLAND_INSTANCE_SIGNATURE="$NSIG")
shot() { WAYLAND_DISPLAY="$NSOCK" grim -o HBRO "$OUT/$1.png" 2>/dev/null && ok "shot $1" || no "shot $1"; }

# ---- launch timing: exec -> window mapped, exec -> first prompt (fish prompt event writes a timestamp)
count_class() { nhc clients -j 2>/dev/null | python3 -c "import json,sys; print(sum(1 for c in json.load(sys.stdin) if c['class']=='$1'))"; }
measure() { # LABEL CLASS COMMAND : prints "map_ms prompt_ms"
    local cls=$2 cmd=$3 stamp="$OUT/prompt-$1" n0 t0 tmap="" tp=""
    rm -f "$stamp"
    n0=$(count_class "$cls")
    local hook="function __lingo_t --on-event fish_prompt; date +%s%N > $stamp; functions -e __lingo_t; end"
    t0=$(date +%s%N)
    "${NENV[@]}" sh -c "$cmd -C '$hook'" >/dev/null 2>&1 &
    PIDS+=($!)
    for _ in $(seq 1 400); do
        [ -z "$tmap" ] && [ "$(count_class "$cls")" -gt "$n0" ] && tmap=$(( ($(date +%s%N) - t0) / 1000000 ))
        [ -s "$stamp" ] && { tp=$(( ($(cat "$stamp") - t0) / 1000000 )); break; }
        sleep 0.01
    done
    echo "${tmap:-?} ${tp:-?}"
}
read -r pm pp < <(measure plain1 lingoplain "kitty --class lingoplain fish")
read -r pm2 pp2 < <(measure plain2 lingoplain "kitty --class lingoplain fish")
read -r bm bp < <(measure brocold hyprbro-term "$TERMCMD")
read -r wm wp < <(measure browarm hyprbro-term "$TERMCMD")
read -r wm2 wp2 < <(measure browarm2 hyprbro-term "$TERMCMD")
{
    echo "launch timing in a nested Hyprland ($(date -Is)), ms from exec: window mapped / first prompt"
    echo "plain kitty+fish:            $pm / $pp   (again: $pm2 / $pp2)"
    echo "HyprBro terminal, cold:      $bm / $bp   (first in its instance: kitty starts, banner prints)"
    echo "HyprBro terminal, warm:      $wm / $wp   (again: $wm2 / $wp2; single-instance kitty already running)"
} | tee "$OUT/timing.txt"
cp "$OUT/timing.txt" "$lingo/shots/launch-timing.txt"
[ "$wp" != "?" ] && [ "$pp2" != "?" ] && [ "$wp" -le $(( pp2 + 60 )) ] && ok "warm HyprBro terminal is as fast as plain kitty (${wp} vs ${pp2} ms to prompt)" || no "warm terminal slower than plain ($wp vs $pp2)"
[ "$bp" != "?" ] && [ "$pp" != "?" ] && [ "$bp" -le $(( pp + 250 )) ] && ok "cold HyprBro terminal within 250 ms of cold plain kitty (${bp} vs ${pp} ms)" || no "cold terminal too slow ($bp vs $pp)"
pkill -f -- "--class lingoplain" 2>/dev/null; pkill -f -- "--instance-group hyprbro-term .*$SB" 2>/dev/null
pkill -f -- "--config $SB/.config/hyprbro/lingo/kitty.conf" 2>/dev/null
sleep 0.5

# ---- the desktop: a borderless kitty showing the deck wallpaper
wall=$(python3 -c "import json; print(json.load(open('$SB/.local/state/hyprbro/deck.json')).get('wallpaper',''))")
"${NENV[@]}" kitty --class lingowall -o background_image="$wall" -o background_image_layout=cscaled -o background_opacity=1 \
    -o window_padding_width=0 sh -c 'printf "\033[?25l"; exec sleep 900' >/dev/null 2>&1 &
PIDS+=($!)
for _ in $(seq 1 60); do nhc clients 2>/dev/null | grep -q "class: lingowall" && break; sleep 0.1; done

# ---- the HyprBro terminal with a remote-control socket for this test only (to type into it)
SOCK="$OUT/kitty.sock"
mapfile -t KARGV < <("${SBENV[@]}" LINGO_TERM_SINGLE=0 python3 -I -S -c "
import sys; sys.path.insert(0, '$lingo/lib')
from lingo import brot
argv, envx = brot.kitty_argv('/usr/bin/fish', None)
print('\n'.join('ENV:' + k + '=' + v for k, v in envx.items()))
print('\n'.join(argv))")
KENV=() KCMD=()
for a in "${KARGV[@]}"; do case "$a" in ENV:*) KENV+=("${a#ENV:}") ;; *) KCMD+=("$a") ;; esac; done
"${NENV[@]}" "${KENV[@]}" "${KCMD[0]}" -o allow_remote_control=socket-only --listen-on "unix:$SOCK" "${KCMD[@]:1}" >"$OUT/kitty.log" 2>&1 &
KPID=$!
PIDS+=("$KPID")
for _ in $(seq 1 80); do nhc clients 2>/dev/null | grep -q "class: hyprbro-term" && break; sleep 0.1; done
nhc clients 2>/dev/null | grep -q "class: hyprbro-term" && ok "HyprBro terminal window is up" || no "terminal window missing"
k() { "${NENV[@]}" kitten @ --to "unix:$SOCK" "$@" >/dev/null 2>&1; }
run() { k send-text "$1"$'\r'; sleep "${2:-1.2}"; }
sleep 2.5
nhc clients -j >"$OUT/clients.json" 2>&1
run 'bro sup' 1.5
k send-text 'bro ride the hellfire deck'; sleep 1.0
shot highlight-valid
k send-key ctrl+u; sleep 0.2; k send-text 'bro rid'; sleep 0.8
shot highlight-partial
k send-key ctrl+u; sleep 0.2
run 'clear; bro why is my fan loud' 2.5
shot sentence-heat
run 'clear; bro how much battery is left; bro what changed' 2.0
shot sentence-battery
run 'clear; FORCE_COLOR=3 bro what can i say 2>/dev/null | head -33' 1.8
shot phrasebook
run 'clear' 0.4
k send-key ctrl+space; sleep 0.9
k send-text 'why is'; sleep 0.8
shot palette-sentences
k send-key escape; sleep 0.4
# a sentence that changes things: the deck rides, the open terminal recolors (deck hook -> SIGUSR1, this session only)
run 'clear; bro ride the hellfire deck' 3.5
grep -q "deck 'hellfire'" "$SB/.config/hyprbro/lingo/kitty.conf" && ok "the sentence rode hellfire; the terminal profile followed" || no "profile not rewritten"
run 'clear; bro lingo motd --static; bro sup' 1.8
shot term-hellfire

# ---- fish's shimmer rotates the actual foreground of the typed command, then restores it
mk() {
    "${NENV[@]}" kitten @ --to "unix:$SOCK" get-text --ansi |
        python3 -c 'import re, sys; line = sys.stdin.read().splitlines()[-1]; m = re.search(r"(38[:;]2[:;][0-9:;]+)mb", line); print(m[1] if m else "")'
}
k send-text bro; sleep 0.15; base=$(mk)
k send-key space; sleep 0.12; mid=$(mk); sleep 0.5; after=$(mk)
k send-key ctrl+u
echo "  shimmer: configured $base, mid-shimmer $mid, after $after"
[ -n "$base" ] && [ "$mid" != "$base" ] && [ "$after" = "$base" ] && ok "fish: typing bro shimmers the rainbow once (kitty timer), then stops" || no "no shimmer ($base / $mid / $after)"

# ---- round 3: the welcome — every piece at three window sizes; the prompt must land on the last line
k quit 2>/dev/null; kill "$KPID" 2>/dev/null; sleep 0.5
WELCOME_SHOTS=()
wlaunch() { # PIECE SIZECLASS : open a HyprBro terminal of that size class on that piece, wait for its prompt
    local piece=$1 cls=$2 stamp="$OUT/wprompt-$1-$2" sock="$OUT/w-$1-${2#lingo-w}.sock"
    "${SBENV[@]}" "$lingo/bin/bro-term" art "$piece" >/dev/null
    rm -rf "$SB/.cache/hyprbro/lingo/welcome" "$stamp"
    local hook="function __lingo_w --on-event fish_prompt; date +%s%N > $stamp; functions -e __lingo_w; end"
    local args=() a skip=0
    for a in "${KCMD[@]:1}"; do
        if [ $skip = 1 ]; then args+=("$cls"); skip=0; continue; fi
        [ "$a" = --class ] && skip=1
        args+=("$a")
    done
    "${NENV[@]}" "${KENV[@]}" "${KCMD[0]}" -o allow_remote_control=socket-only --listen-on "unix:$sock" "${args[@]}" -C "$hook" >/dev/null 2>&1 &
    WPID=$!
    for _ in $(seq 1 100); do [ -s "$stamp" ] && break; sleep 0.05; done
    sleep 0.9   # the light band (full-send) has passed
}
for piece in bros neon motif sunset cube; do
    for sz in full half tiny; do
        wlaunch "$piece" "lingo-w$sz"
        shot "welcome-$piece-$sz"
        WELCOME_SHOTS+=("welcome-$piece-$sz")
        if [ "$sz" = full ] || [ "$sz" = tiny ]; then
            # the screen as text: the art fills every row above, the prompt is the last line
            "${NENV[@]}" kitten @ --to "unix:$OUT/w-$piece-$sz.sock" get-text --extent screen >"$OUT/w-$piece-$sz.txt" 2>/dev/null
            python3 - "$OUT/w-$piece-$sz.txt" "$piece" "$sz" <<'PYW' && ok "welcome $piece ($sz): the prompt is on the last line, nothing wrapped or scrolled" || no "welcome $piece ($sz): $(tail -c 300 "$OUT/w-$piece-$sz.txt" | tr '\n' '|')"
import sys
lines = open(sys.argv[1]).read().split("\n")
while lines and lines[-1] == "":
    lines.pop()
assert lines and lines[-1].lstrip().startswith("❯"), "last line is not the prompt: %r" % lines[-1:]
assert any(l.strip() for l in lines[:-1]), "no art above the prompt"
PYW
        fi
        kill "$WPID" 2>/dev/null; sleep 0.3
    done
done
"${SBENV[@]}" "$lingo/bin/bro-term" art random >/dev/null

kill -0 "$NPID" 2>/dev/null && ok "nested Hyprland survived" || no "nested Hyprland died"
canary >"$OUT/canary.after"
cmp -s "$OUT/canary.before" "$OUT/canary.after" && ok "canary: lingo's real-home install targets untouched" || { no "canary changed"; diff "$OUT/canary.before" "$OUT/canary.after" | head; }
cp "${XDG_RUNTIME_DIR}/hypr/$NSIG/hyprland.log" "$OUT/hyprland.log" 2>/dev/null

python3 - "$OUT" "$lingo/shots" <<'PY'
import sys, os
from PIL import Image
out, dst = sys.argv[1], sys.argv[2]
for n in ("highlight-valid", "highlight-partial", "sentence-heat", "sentence-battery", "phrasebook", "palette-sentences", "term-hellfire"):
    f = os.path.join(out, n + ".png")
    if os.path.exists(f):
        Image.open(f).convert("RGB").save(os.path.join(dst, "r2-" + n + ".webp"), quality=88)
for f in sorted(os.listdir(out)):
    if f.startswith("welcome-") and f.endswith(".png"):
        Image.open(os.path.join(out, f)).convert("RGB").save(os.path.join(dst, "r3-" + f[:-4] + ".webp"), quality=88)
PY
echo "nested lingo: $pass passed, $fail failed  (artifacts: $OUT, shots: $lingo/shots/r2-*.webp, r3-welcome-*.webp)"
[ "$fail" -eq 0 ]
