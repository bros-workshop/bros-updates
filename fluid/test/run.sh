#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# fluid/test/run.sh [SUITE...] — Fluid's offline tests. Everything runs from `env -i` in throwaway homes under
# ~/.cache/hyprbro/tmp/fluid/test: no Wayland, no Hyprland, no D-Bus, no real systemctl (a fake one records calls),
# HYPRBRO_NO_LIVE=1 except where the live path is tested against the fake.
# Renders use tools/lookbook (EGL surfaceless): no compositor, no window.
#   patches  the committed cursor-fluid.c == the patch script applied to the pre-looks source (and to upstream, if
#            ~/.local/src/cursor-fluid is here); the script is idempotent
#   classic  classic renders bit-identical to the pre-looks build (two cursor paths, 20 frames)
#   looks    every look renders, differs from classic, fades inside the idle bound (+ the soft end), resolves its keys
#   chain    config -> config.look -> config.level: the look wins over your file, Send's chill wins over the look
#   reload   the daemon's reload_config() mid-flow: grids kept, the new look drawn, nothing restarts
#   cli      bro plasma looks/get/set: values, validation, idempotence, your config untouched, classic removes the look
#   live     SIGHUP to a build that reloads, try-restart for one that can't, nothing for one that predates looks
#   hooks    deck re-colors a deck-following look, uninstall removes config.look, shellcheck
#   presets  trying settings on and what ends it; reset the named mouse presets without touching other effects, glass or Deck pairing
#   effects  the mouse-effect slot + Hackerman: manifest == C params, renders, settling, chill/covered, GPU budget,
#            config chain, bro mouse (deck pairing vs your pick, settings, validation), live preview, hooks, Studio page
set -u
here=$(cd "$(dirname "$0")" && pwd)
fluid=$(dirname "$here")
repo=$(dirname "$fluid")
export TMPDIR="$HOME/.cache/hyprbro/tmp/fluid/test"
rm -rf "$TMPDIR"
mkdir -p "$TMPDIR"
W="$TMPDIR"
PASS=0 FAIL=0 SKIP=0 SUITE=""
ok() { PASS=$((PASS + 1)); }
no() { FAIL=$((FAIL + 1)); printf '  FAIL [%s] %s\n' "$SUITE" "$*"; }
skip() { SKIP=$((SKIP + 1)); printf '  skip [%s] %s\n' "$SUITE" "$*"; }
check() { local d="$1"; shift; if "$@" >/dev/null 2>&1; then ok; else no "$d"; fi; }
suite() { SUITE="$1"; printf '== %s\n' "$1"; }
want() { [ ${#SUITES[@]} -eq 0 ] || [[ " ${SUITES[*]} " == *" $1 "* ]]; }
SUITES=("$@")

REAL_HOME=$(getent passwd "$(id -u)" | cut -d: -f6)

# a throwaway home with fluid "installed": your config = config.default, the repo build in $HYPRBRO_LIB
home_new() { # NAME -> path
    local h="$W/$1"
    rm -rf "$h"
    mkdir -p "$h/.config/cursor-fluid" "$h/.local/state/hyprbro/installed" "$h/.local/lib/hyprbro/fluid" "$h/bin" "$h/run"
    chmod 700 "$h/run"
    cp "$fluid/config.default" "$h/.config/cursor-fluid/config"
    echo "time=test" >"$h/.local/state/hyprbro/installed/fluid"
    [ -x "$fluid/cursor-fluid" ] && cp "$fluid/cursor-fluid" "$h/.local/lib/hyprbro/fluid/cursor-fluid"
    cp "$repo/longboard/decks/golden-era/deck.json" "$h/.local/state/hyprbro/deck.json"
    cat >"$h/bin/systemctl" <<'SH'
#!/bin/sh
# fake systemctl: records the call; `show` answers from FAKE_PID / FAKE_STATE
echo "systemctl $*" >>"$HOME/systemctl.log"
case "$*" in
    *show*MainPID*) printf 'ActiveState=%s\nMainPID=%s\n' "${FAKE_STATE:-inactive}" "${FAKE_PID:-0}" ;;
esac
exit 0
SH
    chmod +x "$h/bin/systemctl"
    echo "$h"
}
J() { # HOME CMD... — env -i, sandbox HOME + all XDG_*, fake systemctl first on PATH
    local h="$1"
    shift
    # shellcheck disable=SC2086  # XENV holds several VAR=value words
    env -i PATH="$h/bin:/usr/bin:/bin" HOME="$h" XDG_CONFIG_HOME="$h/.config" XDG_STATE_HOME="$h/.local/state" \
        XDG_DATA_HOME="$h/.local/share" XDG_CACHE_HOME="$h/.cache" XDG_RUNTIME_DIR="$h/run" HYPRBRO_ROOT="$repo" \
        HYPRBRO_NO_LIVE="${LIVE_NO:-1}" ${XENV:-} NO_COLOR=1 TERM=dumb "$@"
}

LB="$fluid/tools/lookbook"
have_egl=0
build() {
    [ -n "${BUILT:-}" ] && return 0
    BUILT=1
    if nice -n 10 make -s -C "$fluid" build lookbook >"$W/build.log" 2>&1; then
        J "$W" "$LB" --dump-config >/dev/null 2>&1 && have_egl=1
        mkdir -p "$W/probe"
        J "$W" "$LB" "$W/probe" --frames 2 --every 1 >/dev/null 2>&1 || have_egl=0
    else
        cat "$W/build.log"
        return 1
    fi
}
frame_differs() { ! cmp -s "$1" "$2"; }

# ---------------------------------------------------------------------------------------------------- patches
if want patches; then
    suite patches
    if git -C "$repo" cat-file -e e4fef06:fluid/cursor-fluid.c 2>/dev/null; then
        git -C "$repo" show e4fef06:fluid/cursor-fluid.c >"$W/pre-looks.c"   # the last commit before looks
        cp "$W/pre-looks.c" "$W/patched.c"
        check "patch script applies to the pre-looks source" python3 -I "$fluid/tools/apply-hyprbro-patches.py" "$W/patched.c"
        check "pre-looks + patches == committed cursor-fluid.c" cmp "$W/patched.c" "$fluid/cursor-fluid.c"
        cp "$W/patched.c" "$W/twice.c"
        python3 -I "$fluid/tools/apply-hyprbro-patches.py" "$W/twice.c" >/dev/null 2>&1
        check "patch script is idempotent" cmp "$W/patched.c" "$W/twice.c"
    else
        skip "not a git checkout with the pre-looks commit"
    fi
    up="$REAL_HOME/.local/src/cursor-fluid/cursor-fluid.c"
    if [ -r "$up" ]; then
        cp "$up" "$W/upstream.c"
        if python3 -I "$fluid/tools/apply-hyprbro-patches.py" "$W/upstream.c" >/dev/null 2>&1; then
            ok
            if cmp -s "$W/upstream.c" "$fluid/cursor-fluid.c"; then ok; else skip "upstream moved on since the last sync (tools/sync-from-src)"; fi
        else
            no "patches no longer apply to upstream cursor-fluid.c (anchor moved)"
        fi
    else
        skip "no upstream tree"
    fi
fi

# ---------------------------------------------------------------------------------------------------- classic
if want classic; then
    suite classic
    build || no "build"
    if [ "$have_egl" = 1 ] && git -C "$repo" cat-file -e e4fef06:fluid/cursor-fluid.c 2>/dev/null; then
        mkdir -p "$W/ref/tools"
        git -C "$repo" show e4fef06:fluid/cursor-fluid.c >"$W/ref/cursor-fluid.c"
        cp "$fluid/tools/lookbook.c" "$W/ref/tools/"
        # shellcheck disable=SC2046
        if nice gcc -O2 -std=gnu11 -DLB_COLOR_EVERY_LITERAL -DLB_COLOR_EVERY=0.1 -I"$fluid/proto" $(pkg-config --cflags wayland-client wayland-egl egl glesv2) \
            -o "$W/ref/lookbook" "$W/ref/tools/lookbook.c" "$fluid"/proto/*-protocol.c $(pkg-config --libs wayland-client wayland-egl egl glesv2 libpng) -lm \
            >"$W/ref/build.log" 2>&1; then
            h=$(home_new classic)
            n=0 bad=0
            for path in swoosh loop; do
                mkdir -p "$W/c-ref-$path" "$W/c-new-$path"
                J "$h" "$W/ref/lookbook" "$W/c-ref-$path" --path "$path" --frames 300 --every 30 --seed 7 >/dev/null 2>&1
                J "$h" "$LB" "$W/c-new-$path" --path "$path" --frames 300 --every 30 --seed 7 >/dev/null 2>&1
                for f in "$W/c-ref-$path"/*.rgba; do
                    n=$((n + 1))
                    cmp -s "$f" "$W/c-new-$path/$(basename "$f")" || bad=$((bad + 1))
                done
            done
            if [ "$n" -ge 20 ] && [ "$bad" = 0 ]; then ok; else no "classic differs from the pre-looks build in $bad of $n frames"; fi
        else
            no "pre-looks reference build"; tail -5 "$W/ref/build.log"
        fi
    else
        skip "no surfaceless EGL or no pre-looks commit"
    fi
fi

# ---------------------------------------------------------------------------------------------------- looks
if want looks; then
    suite looks
    build || no "build"
    looks=$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import plasma; print(" ".join(plasma.load_looks()))' "$fluid/lib")
    check "five looks, classic first" test "$looks" = "classic silk storm ink neon"
    if [ "$have_egl" = 1 ]; then
        h=$(home_new looks)
        mkdir -p "$W/lk-classic"
        J "$h" "$LB" "$W/lk-classic" --frames 105 --every 104 --from 104 --seed 99 >/dev/null 2>&1
        for lk in $looks; do
            J "$h" python3 -I "$fluid/lib/plasma.py" set look "$lk" >/dev/null 2>&1
            [ "$lk" = classic ] && { check "classic: no config.look" test ! -e "$h/.config/cursor-fluid/config.look"; continue; }
            mkdir -p "$W/lk-$lk"
            out=$(J "$h" "$LB" "$W/lk-$lk" --frames 105 --every 104 --from 104 --seed 99 2>/dev/null)
            f="$W/lk-$lk/f0104.rgba"
            check "$lk: renders a frame" test -s "$f"
            check "$lk: differs from classic" frame_differs "$f" "$W/lk-classic/f0104.rgba"
            check "$lk: shows something" python3 -I -c 'import sys; d = open(sys.argv[1], "rb").read(); sys.exit(0 if max(d[3::4]) > 64 else 1)' "$f"
            tail=$(sed -n 's/.*tail_s=\([0-9.-]*\).*/\1/p' <<<"$out")
            # the surface may live at most idle_seconds (9) after the last move; the soft end fades the rest
            check "$lk: fades within 12 s of the stroke ($tail s)" python3 -I -c 'import sys; sys.exit(0 if 0 < float(sys.argv[1]) <= 12 else 1)' "${tail:-0}"
            cfgd=$(J "$h" "$LB" --dump-config)
            case "$lk" in
                ink) check "ink: palette + smoked glass resolved" grep -q "palette=ff2bd6 7b2cff 00c8d7 .*body=0.9" <<<"$cfgd" ;;
                neon) check "neon: the deck's colors, vivid" grep -q "palette=ff1c1c ff8511 ffd81b 1cda55 16d8de 2063ff 972aff" <<<"$cfgd" ;;
                silk) check "silk: rainbow walk" grep -q "palette=rainbow color_every=0.1 color_walk=0.035" <<<"$cfgd" ;;
                storm) check "storm: original tone (clip)" grep -q "tone_hue=0" <<<"$cfgd" ;;
            esac
            check "$lk: grids unchanged (same frame cost)" grep -q "sim_resolution=256 dye_resolution=512" <<<"$cfgd"
        done
    else
        skip "no surfaceless EGL: renders skipped"
    fi
fi

# ---------------------------------------------------------------------------------------------------- chain
if want chain; then
    suite chain
    build || no "build"
    h=$(home_new chain)
    J "$h" python3 -I "$fluid/lib/plasma.py" set look storm >/dev/null 2>&1
    printf 'fps = 30\ncovered_fps = 20\nfade_fps = 10\nidle_seconds = 5\n' >"$h/.config/cursor-fluid/config.level"   # Send's chill
    d=$(J "$h" "$LB" --dump-config)
    check "the look wins over your file (curl 85, not 50)" grep -q "curl=85 " <<<"$d"
    check "chill wins over the look (fps 30, idle 5)" grep -q "fps=30 fade_fps=10 covered_fps=20 idle_seconds=5 " <<<"$d"
    J "$h" python3 -I "$fluid/lib/plasma.py" set linger 12 >/dev/null 2>&1
    d=$(J "$h" "$LB" --dump-config)
    check "a long linger raises the bound, chill still caps it" grep -q "idle_seconds=5 " <<<"$d"
    rm -f "$h/.config/cursor-fluid/config.level"
    d=$(J "$h" "$LB" --dump-config)
    check "full-send: linger 12 -> idle bound 13.5" grep -q "idle_seconds=13.5 " <<<"$d"
    J "$h" python3 -I "$fluid/lib/plasma.py" set look classic >/dev/null 2>&1
    d=$(J "$h" "$LB" --dump-config)
    check "classic = your file (curl 50, splat 1, original shader)" grep -q "splat_radius=1 curl=50 .*styled=0 vis_opacity=1" <<<"$d"
fi

# ---------------------------------------------------------------------------------------------------- reload
if want reload; then
    suite reload
    build || no "build"
    if [ "$have_egl" = 1 ]; then
        h=$(home_new reload)
        J "$h" python3 -I "$fluid/lib/plasma.py" set look neon >/dev/null 2>&1
        cp "$h/.config/cursor-fluid/config.look" "$W/neon.look"
        J "$h" python3 -I "$fluid/lib/plasma.py" set look classic >/dev/null 2>&1
        mkdir -p "$W/rl" "$W/rl-plain"
        err=$(J "$h" "$LB" "$W/rl" --frames 121 --every 120 --from 120 --seed 99 --switch-at 60 "$W/neon.look" 2>&1 >/dev/null)
        check "reload message (the marker bro plasma looks for)" grep -q "cursor-fluid: config reloaded" <<<"$err"
        check "grids kept across the reload" grep -q "grids kept: sim 256 dye 512" <<<"$err"
        rm -f "$h/.config/cursor-fluid/config.look"
        J "$h" "$LB" "$W/rl-plain" --frames 121 --every 120 --from 120 --seed 99 >/dev/null 2>&1
        check "after the reload it draws the new look" frame_differs "$W/rl/f0120.rgba" "$W/rl-plain/f0120.rgba"
    else
        skip "no surfaceless EGL"
    fi
    check "the daemon handles SIGHUP" grep -q "signal(SIGHUP, on_hup)" "$fluid/cursor-fluid.c"
    check "the built daemon carries the reload marker" grep -aq "cursor-fluid: config reloaded" "$fluid/cursor-fluid"
fi

# ---------------------------------------------------------------------------------------------------- cli
if want cli; then
    suite cli
    h=$(home_new cli)
    B() { J "$h" "$repo/bin/bro" plasma "$@"; }
    sha0=$(sha256sum <"$h/.config/cursor-fluid/config")
    check "looks lists five, classic marked" sh -c "$(declare -f J); h='$h' repo='$repo'; J '$h' '$repo/bin/bro' plasma looks | grep -c '^[* ] [a-z]' | grep -qx 5"
    check "get look: classic on a fresh machine" test "$(B get look)" = classic
    check "get swirl: your file's 50" test "$(B get swirl)" = 50
    check "get linger: 6.6 s for classic" test "$(B get linger)" = 6.6
    B set look silk >"$W/set1.txt" 2>&1
    check "set look silk" grep -q "plasma: silk" "$W/set1.txt"
    check "sandbox: not applied live" grep -q "not applied live" "$W/set1.txt"
    check "get look: silk" test "$(B get look)" = silk
    check "config.look written" grep -q "^# look = silk" "$h/.config/cursor-fluid/config.look"
    check "your config untouched" test "$(sha256sum <"$h/.config/cursor-fluid/config")" = "$sha0"
    m1=$(stat -c %Y.%s "$h/.config/cursor-fluid/config.look")
    B set look silk >"$W/set2.txt" 2>&1
    check "idempotent: already silk" grep -q "already silk" "$W/set2.txt"
    check "idempotent: file not rewritten" test "$(stat -c %Y.%s "$h/.config/cursor-fluid/config.look")" = "$m1"
    B set look tornado >"$W/bad.txt" 2>&1
    check "unknown look refused" test "$?" -ne 0
    check "unknown look: says which exist" grep -q "looks: classic, silk, storm, ink, neon" "$W/bad.txt"
    check "unknown look: file unchanged" test "$(stat -c %Y.%s "$h/.config/cursor-fluid/config.look")" = "$m1"
    B set swirl more >/dev/null 2>&1
    check "swirl more: 8 -> 23 on silk" test "$(B get swirl)" = 23
    check "knob kept in the file" grep -q "^# knob swirl = 23" "$h/.config/cursor-fluid/config.look"
    B set swirl less >/dev/null 2>&1
    check "swirl less: back to 8" test "$(B get swirl)" = 8
    B set brush bigger >/dev/null 2>&1
    check "brush bigger: 0.3 x 1.3" test "$(B get brush)" = 0.39
    B set brightness 150 >/dev/null 2>&1
    check "brightness 150 %" test "$(B get brightness)" = 150
    check "brightness 150 % = color_intensity 0.225" grep -q "^color_intensity = 0.225$" "$h/.config/cursor-fluid/config.look"
    B set linger 9 >/dev/null 2>&1
    check "linger 9 s" test "$(B get linger)" = 9.0
    B set brightness 400 >"$W/range.txt" 2>&1
    check "out of range refused" grep -q "brightness goes from 30 to 300" "$W/range.txt"
    B set swirl lots >"$W/word.txt" 2>&1
    check "not a number refused" grep -q "swirl takes a number" "$W/word.txt"
    B set curl 70 >/dev/null 2>&1
    check "alias curl = swirl" test "$(B get swirl)" = 70
    cp "$h/.config/cursor-fluid/config.look" "$W/adjusted"
    B unset curl >/dev/null 2>&1
    check "reset just swirl on Silk" test "$(B get swirl)" = 8
    check "other adjustments stay on Silk" test "$(B get look) $(B get brush) $(B get brightness) $(B get linger)" = "silk 0.39 150 9.0"
    check "swirl follows Silk again" sh -c "! grep -q '^# knob swirl' '$h/.config/cursor-fluid/config.look'"
    m1=$(stat -c %y "$h/.config/cursor-fluid/config.look")
    B unset swirl >/dev/null 2>&1
    check "a second reset does not rewrite" test "$(stat -c %y "$h/.config/cursor-fluid/config.look")" = "$m1"
    B unset something >"$W/invalid" 2>&1
    check "unknown reset refused" test "$?" -ne 0
    B unset look >/dev/null 2>&1
    check "reset base only" test "$(B get look) $(B get brush) $(B get swirl)" = "classic 0.39 50"
    B set look silk --knobs '{"swirl":70,"brush":0.39,"brightness":150,"linger":9}' >/dev/null 2>&1
    check "restore a customized look byte for byte" cmp "$W/adjusted" "$h/.config/cursor-fluid/config.look"
    for bad in 'null' '[]' 'bad' '{"brush":"more"}' '{"glow":85}' '{"swirl":true}' '{"brightness":301}' '{"linger":1,"brush":2}'; do
        B set look storm --knobs "$bad" >"$W/invalid" 2>&1
        check "reject invalid knob snapshot" test "$?" -ne 0
    done
    check "invalid restore changed nothing" cmp "$W/adjusted" "$h/.config/cursor-fluid/config.look"
    check "mirror matches the owner" test "$(B get --json)" = "$(cat "$h/.local/state/hyprbro/fluid/plasma.json")"
    B set look storm >/dev/null 2>&1
    check "a new look resets the knobs" sh -c "! grep -q '^# knob' '$h/.config/cursor-fluid/config.look'"
    check "get: storm's swirl" test "$(B get swirl)" = 85
    B get >"$W/get.txt" 2>&1
    check "get: every knob" test "$(grep -cE '^(look|brush|swirl|linger|brightness) ' "$W/get.txt")" = 5
    B set look classic >/dev/null 2>&1
    check "classic removes config.look" test ! -e "$h/.config/cursor-fluid/config.look"
    check "classic: your config untouched" test "$(sha256sum <"$h/.config/cursor-fluid/config")" = "$sha0"
    B set swirl 60 >/dev/null 2>&1
    check "a knob on classic writes only the knob" test "$(grep -cv '^#' "$h/.config/cursor-fluid/config.look")" = 1
    B unset swirl >/dev/null 2>&1
    check "last reset drops the generated overlay" test ! -e "$h/.config/cursor-fluid/config.look"
    check "resets never edit config" test "$(sha256sum <"$h/.config/cursor-fluid/config")" = "$sha0"
    rm -f "$h/.local/state/hyprbro/installed/fluid"
    B unset swirl >"$W/notinst.txt" 2>&1
    check "reset requires an installed owner" test "$?" -ne 0
    B set look silk >"$W/notinst.txt" 2>&1
    check "set refuses when fluid isn't installed" grep -q "isn't installed" "$W/notinst.txt"
    check "get works without an install" test "$(B get look)" = classic
    # split home (a half-sandboxed shell): refuse to write
    out=$(env -i PATH=/usr/bin:/bin HOME="$h" XDG_CONFIG_HOME="$W/elsewhere" HYPRBRO_NO_LIVE=1 python3 -I "$fluid/lib/plasma.py" set look silk 2>&1)
    check "XDG_CONFIG_HOME outside HOME: refused" grep -q "refusing to write" <<<"$out"
    check "XDG_CONFIG_HOME outside HOME: nothing written" test ! -e "$W/elsewhere"
fi

# ---------------------------------------------------------------------------------------------------- live
if want live; then
    suite live
    h=$(home_new live)
    if command -v gcc >/dev/null; then
        cat >"$W/fakefluid.c" <<'C'
/* stands in for a running cursor-fluid that reloads: carries the marker, records the SIGHUP */
#include <signal.h>
#include <stdio.h>
#include <unistd.h>
static const char *mark = "cursor-fluid: config reloaded";
static volatile sig_atomic_t hup = 0;
static void h(int s) { (void)s; hup = 1; }
int main(int argc, char **argv) {
    signal(SIGHUP, h);
    for (int i = 0; i < 500 && !hup; i++) usleep(10000);
    if (hup && argc > 1) { FILE *f = fopen(argv[1], "w"); if (f) { fputs(mark, f); fclose(f); } }
    return hup ? 0 : 1;
}
C
        gcc -O1 -o "$W/fakefluid" "$W/fakefluid.c"
        "$W/fakefluid" "$W/hup.txt" &
        fp=$!
        sleep 0.2
        out=$(LIVE_NO=0 XENV="HYPRBRO_HYPR_SIG=test FAKE_PID=$fp FAKE_STATE=active" J "$h" python3 -I "$fluid/lib/plasma.py" set look neon 2>&1)
        wait "$fp" 2>/dev/null
        check "a build that reloads gets SIGHUP" test -s "$W/hup.txt"
        check "says live, no restart" grep -q "live now (the plasma re-read its settings" <<<"$out"
        check "no restart for a reloading build" sh -c "! grep -q try-restart '$h/systemctl.log'"
        sleep 30 &
        sp=$!
        out=$(LIVE_NO=0 XENV="HYPRBRO_HYPR_SIG=test FAKE_PID=$sp FAKE_STATE=active" J "$h" python3 -I "$fluid/lib/plasma.py" set look ink 2>&1)
        kill "$sp" 2>/dev/null
        check "a build that can't reload is restarted cleanly" grep -q "systemctl --user try-restart cursor-fluid.service" "$h/systemctl.log"
        check "and the user is told" grep -q "restarted the plasma" <<<"$out"
        : >"$h/systemctl.log"
        out=$(LIVE_NO=0 XENV="HYPRBRO_HYPR_SIG=test FAKE_PID=0 FAKE_STATE=inactive" J "$h" python3 -I "$fluid/lib/plasma.py" set look silk 2>&1)
        check "not running: saved, nothing started" grep -q "isn't running right now" <<<"$out"
        check "not running: no restart" sh -c "! grep -q try-restart '$h/systemctl.log'"
        mkdir -p "$h/.local/state/hyprbro" && : >"$h/.local/state/hyprbro/bailed"
        out=$(LIVE_NO=0 XENV="HYPRBRO_HYPR_SIG=test FAKE_PID=1 FAKE_STATE=active" J "$h" python3 -I "$fluid/lib/plasma.py" set look storm 2>&1)
        check "bailed: saved, plasma left off" grep -q "you're bailed" <<<"$out"
        rm -f "$h/.local/state/hyprbro/bailed"
        printf 'an old cursor-fluid without looks\n' >"$h/.local/lib/hyprbro/fluid/cursor-fluid"
        : >"$h/systemctl.log"
        out=$(LIVE_NO=0 XENV="HYPRBRO_HYPR_SIG=test FAKE_PID=1 FAKE_STATE=active" J "$h" python3 -I "$fluid/lib/plasma.py" set look neon 2>&1)
        check "a build that predates looks: says rebuild" grep -q "predates looks" <<<"$out"
        check "a build that predates looks: no signal, no restart" test ! -s "$h/systemctl.log"
        out=$(J "$h" python3 -I "$fluid/lib/plasma.py" set look silk 2>&1)
        check "HYPRBRO_NO_LIVE=1: nothing live" sh -c "! grep -q 'live now' <<<'$out'"
    else
        skip "no gcc"
    fi
fi

# ---------------------------------------------------------------------------------------------------- hooks
if want hooks; then
    suite hooks
    h=$(home_new hooks)
    J "$h" python3 -I "$fluid/lib/plasma.py" set look neon >/dev/null 2>&1
    check "neon starts in golden-era's colors" grep -q "^palette = ff1c1c" "$h/.config/cursor-fluid/config.look"
    J "$h" "$fluid/hooks/deck" "$repo/longboard/decks/hellfire/deck.json" >"$W/deck.txt" 2>&1
    check "deck hook: neon follows hellfire's reds" grep -q "^# palette = deck (hellfire" "$h/.config/cursor-fluid/config.look"
    check "deck hook: still neon" grep -q "^# look = neon" "$h/.config/cursor-fluid/config.look"
    m1=$(stat -c %Y.%s "$h/.config/cursor-fluid/config.look")
    J "$h" "$fluid/hooks/deck" "$repo/longboard/decks/hellfire/deck.json" >/dev/null 2>&1
    check "deck hook: same deck again changes nothing" test "$(stat -c %Y.%s "$h/.config/cursor-fluid/config.look")" = "$m1"
    J "$h" python3 -I "$fluid/lib/plasma.py" set look silk >/dev/null 2>&1
    s1=$(sha256sum <"$h/.config/cursor-fluid/config.look")
    J "$h" "$fluid/hooks/deck" "$repo/longboard/decks/hackerman/deck.json" >/dev/null 2>&1
    check "deck hook: a look with its own colors is left alone" test "$(sha256sum <"$h/.config/cursor-fluid/config.look")" = "$s1"
    # A Deck whose trail matches its pointer (plasma.palette = pointer)
    look="$h/.config/cursor-fluid/config.look"
    J "$h" python3 -I "$fluid/lib/plasma.py" set look classic >/dev/null 2>&1
    echo '{"name": "pair", "palette": {"accent": "#112233", "accent2": "#445566"}, "cursor": {"colors": ["#FF5A14", "#3a5cff"]}, "plasma": {"palette": "pointer"}}' >"$W/pair.json"
    J "$h" "$fluid/hooks/deck" "$W/pair.json" >/dev/null 2>&1
    check "trail: the pointer's two colors, kept apart" grep -Pzq "palette = ff5a14 3a5cff\ntone = pair\n" "$look"
    check "trail: two colors never pile up into a flat disc" grep -Pzq "color_intensity = 0.09\ncontrast = 1.4\ncore = 0.6\nsheen = 0.5\n" "$look"
    J "$h" python3 -I "$fluid/lib/plasma.py" set look silk >/dev/null 2>&1
    J "$h" "$fluid/hooks/deck" "$W/pair.json" >/dev/null 2>&1
    check "trail: silk keeps its own strength in two colors" grep -Pzq "color_intensity = 0.13\n(.*\n)*tone = pair\n" "$look"
    J "$h" python3 -I "$fluid/lib/plasma.py" set look classic >/dev/null 2>&1
    sed 's/, "cursor": [^]]*]}//' "$W/pair.json" >"$W/accents.json"
    J "$h" "$fluid/hooks/deck" "$W/accents.json" >/dev/null 2>&1
    check "trail: the accents when the Deck names no colors" grep -q "^palette = 112233 445566" "$look"
    J "$h" "$fluid/hooks/deck" "$repo/longboard/decks/hellfire/deck.json" >/dev/null 2>&1
    check "trail: another Deck gets classic back" test ! -e "$look"
    J "$h" python3 -I "$fluid/lib/plasma.py" set look storm >/dev/null 2>&1
    J "$h" "$fluid/hooks/deck" "$W/pair.json" >/dev/null 2>&1
    check "trail: storm keeps its electric blue" grep -q "^palette = 00e5ff" "$look"
    printf 'fps = 30\n' >"$h/.config/cursor-fluid/config.level"
    XENV="HYPRBRO_COMPONENT=fluid HYPRBRO_ADOPT=1" J "$h" "$fluid/hooks/install" --uninstall >"$W/uninst.txt" 2>&1
    check "uninstall removes config.look" test ! -e "$h/.config/cursor-fluid/config.look"
    check "uninstall removes config.level" test ! -e "$h/.config/cursor-fluid/config.level"
    check "uninstall keeps your config" test -e "$h/.config/cursor-fluid/config"
    J "$h" "$fluid/hooks/doctor" >"$W/doctor.txt" 2>&1
    check "doctor prints one line" test "$(wc -l <"$W/doctor.txt")" = 1
    if command -v shellcheck >/dev/null; then
        check "shellcheck fluid scripts" shellcheck -x -e SC1091 "$fluid"/hooks/{bail,deck,doctor,install,send,unbail} "$fluid/bin/bro-fluid" "$fluid/tools/sync-from-src" "$here/run.sh"
    else
        skip "shellcheck not installed"
    fi
    check "python compiles" python3 -I -m py_compile "$fluid/hooks/lift" "$fluid/lib/plasma.py" "$fluid/tools/lookbook-run.py"
    check "American spelling (fluid/)" python3 -I "$repo/core/tools/spellcheck.py" --root "$repo" --max 5 fluid lingo/catalog/fluid.toml
fi

# ---------------------------------------------------------------------------------------------------- effects
# the mouse-effect slot (EFFECTS.md) and Hackerman: manifest == C params, headless renders, settling, Send/coverage,
# config chain, bro mouse (pick vs deck pairing, settings, validation, no file for the plasma), live preview, hooks
if want presets; then
    suite presets
    if python3 -IB "$here/test_mouse_preview.py"; then ok; else no "mouse preview settings"; fi
    if python3 -IB "$here/test_effect_store.py"; then ok; else no "mouse recovery and undo"; fi
    if python3 -IB "$here/test_tryon.py"; then ok; else no "trying settings on"; fi
    h=$(home_new presets)
    preset_mouse() { J "$h" python3 -I "$fluid/lib/mouse.py" "$@"; }
    preset_mouse set glass held >/dev/null
    preset_mouse set hackerman.density 0.8 >/dev/null
    baseline=$(preset_mouse get --json)
    while read -r effect pick default; do
        check "$effect: apply a different preset" preset_mouse set "$effect.preset" "$pick"
        check "$effect: read the changed preset" test "$(preset_mouse get "$effect.preset")" = "$pick"
        check "$effect: reset from Studio" preset_mouse reset "$effect.preset"
        check "$effect: restore the named default" test "$(preset_mouse get "$effect.preset")" = "$default"
        check "$effect: restore only that effect" test "$(preset_mouse get --json)" = "$baseline"
    done <<'PRESETS'
dryice whisper stage
hellfire hearth hellfire
adhd slices cruise
zalgo steady zalgo
PRESETS
    if preset_mouse reset hackerman.preset >/dev/null 2>&1; then no "invented preset accepted"; else ok; fi
    check "a refused reset keeps custom settings" test "$(preset_mouse get --json)" = "$baseline"
fi

if want effects; then
    suite effects
    build || no "build"
    FXB="$fluid/tools/fxbook"
    if nice -n 10 make -s -C "$fluid" fxbook hackerman-glyphs.bin >"$W/fxbuild.log" 2>&1; then ok; else no "fxbook / atlas build"; cat "$W/fxbuild.log"; fi
    # manifest params == compiled params (name, type, default, range, choices)
    if python3 -I - "$fluid" <<'PY' >"$W/params.txt" 2>&1; then ok; else no "effects/*.toml and the compiled params disagree"; cat "$W/params.txt"; fi
import subprocess, sys, tomllib, glob, os
fluid = sys.argv[1]
c = {}
for line in subprocess.run([os.path.join(fluid, "tools/fxbook"), "--params"], capture_output=True, text=True, check=True).stdout.splitlines():
    k, typ, *rest = line.split()
    c[k] = (typ, rest)
bad = 0
for f in glob.glob(os.path.join(fluid, "effects/*.toml")):
    d = tomllib.loads(open(f).read())
    for p in d.get("param", []):
        k = "%s.%s" % (d["name"], p["name"])
        if k not in c:
            print("missing in C:", k); bad += 1; continue
        typ, rest = c[k]
        if p["type"] == "colors":
            if typ != "colors":
                print("differs:", k, typ); bad += 1
            continue
        if p["type"] == "num":
            want = [float(p["default"]), float(p["min"]), float(p["max"])]
            if typ != "num" or [float(x) for x in rest] != want:
                print("differs:", k, typ, rest, want); bad += 1
        else:
            words = [x[0] for x in p["choices"]]
            if typ != "choice" or rest[1].split("|") != words or int(rest[0]) != words.index(p["default"]):
                print("differs:", k, rest, words); bad += 1
sys.exit(1 if bad else 0)
PY
    h=$(home_new effects)
    E() { J "$h" "$FXB" "$@"; }
    rm -rf "$W/fx" && mkdir -p "$W/fx"
    if [ "$have_egl" = 1 ]; then
        out=$(E hackerman "$W/fx" --path sweep --frames 720 --every 30 2>&1)
        check "hackerman renders a sweep" grep -q "drawn=" <<<"$out"
        nz=$(python3 -I -c 'import sys,zlib
from PIL import Image
im=Image.open(sys.argv[1]).convert("RGBA"); print(sum(1 for p in im.getdata() if p[3]>40))' "$W/fx/f0030.png" 2>/dev/null || echo 0)
        check "the sweep leaves visible glyphs ($nz px)" test "${nz:-0}" -gt 2000
        set=$(grep -o 'settled_s=[0-9.-]*' <<<"$out" | cut -d= -f2)
        check "it settles after the pointer stops (settled at ${set}s, idle 9 s + tail)" awk -v s="$set" 'BEGIN{exit !(s>3 && s<14)}'
        st=$(E hackerman "$W/fx" --path still --frames 600 --every 100000 2>&1)
        un=$(grep -o 'unchanged=[0-9]*' <<<"$st" | cut -d= -f2)
        check "a resting pointer: frames between glyph steps are not redrawn ($un unchanged)" test "${un:-0}" -gt 20
        full=$(E hackerman "$W/fx" --path loop --frames 300 --every 100000 | grep -o ' drawn=[0-9]*' | cut -d= -f2)
        chill=$(E hackerman "$W/fx" --path loop --frames 300 --every 100000 --chill | grep -o ' drawn=[0-9]*' | cut -d= -f2)
        cov=$(E hackerman "$W/fx" --path loop --frames 300 --every 100000 --covered | grep -o ' drawn=[0-9]*' | cut -d= -f2)
        check "chill draws fewer frames ($chill < $full)" test "${chill:-999}" -lt "${full:-0}"
        check "covered draws fewer frames ($cov < $full)" test "${cov:-999}" -lt "${full:-0}"
        # A frame's time means something only on a real graphics card. The test sandbox has none.
        if [ -e /dev/dri ]; then
            repeat=9
            budget() { check "$@"; }
        else
            repeat=1
            budget() { echo "  skip $1: needs a graphics card"; }
        fi
        cost=$(E hackerman "$W/fx" --path sweep --frames 300 --every 100000 --cost --repeat "$repeat" | grep -o 'gpu_ms_p95=[0-9.]*' | cut -d= -f2)
        budget "GPU p95 per frame at 1920x1080 within 2.5 ms (${cost} ms, warm)" awk -v c="$cost" 'BEGIN{exit !(c>0 && c<2.5)}'
        a=$(E hackerman "$W/fx" --path sweep --frames 41 --from 40 --every 1000 --rgba --set hackerman.palette=amber >/dev/null 2>&1; sha256sum <"$W/fx/f0040.rgba")
        b=$(E hackerman "$W/fx" --path sweep --frames 41 --from 40 --every 1000 --rgba --set hackerman.palette=classic >/dev/null 2>&1; sha256sum <"$W/fx/f0040.rgba")
        check "palettes change the image" test "$a" != "$b"
        for g in hex binary bro; do
            check "glyph set $g renders" sh -c "'$FXB' hackerman '$W/fx' --path sweep --frames 41 --from 40 --every 1000 --set hackerman.glyphs=$g >/dev/null"
        done
        if python3 -IB "$here/test_sparkles.py"; then ok; else no "Sparkles"; fi
        if python3 -IB "$here/test_blackhole.py"; then ok; else no "Black hole"; fi
        check "the probe effect renders" sh -c "'$FXB' probe '$W/fx' --path sweep --frames 60 --every 1000 >/dev/null"
        check "fxbook refuses the plasma (lookbook draws it)" sh -c "! '$FXB' plasma '$W/fx' --frames 2 >/dev/null 2>&1"
        check "fxbook refuses an unknown setting" sh -c "! '$FXB' hackerman '$W/fx' --set hackerman.nope=1 >/dev/null 2>&1"
        check "Studio's one-shot preview writes a PNG" sh -c "'$FXB' hackerman preview density 0.9 --output '$W/fx/p.png' && test -s '$W/fx/p.png'"
    else
        skip "no surfaceless EGL"
    fi
    # bro mouse: pairing, picks, settings
    M() { J "$h" python3 -I "$fluid/lib/mouse.py" "$@"; }
    cp "$repo/longboard/decks/hackerman/deck.json" "$h/.local/state/hyprbro/deck.json"
    check "the Hackerman deck pairs Hackerman" test "$(M get effect)" = hackerman
    check "...as the deck's pick" test "$(M get source)" = deck
    cp "$repo/longboard/decks/golden-era/deck.json" "$h/.local/state/hyprbro/deck.json"
    check "Golden Era pairs the plasma" test "$(M get effect)" = plasma
    M deck-sync >/dev/null 2>&1
    check "the plasma on a deck without a signature effect writes no config.effect" test ! -e "$h/.config/cursor-fluid/config.effect"
    M set effect hackerman >/dev/null 2>&1
    check "your pick wins" test "$(M get effect)" = hackerman
    check "...and says so" test "$(M get source)" = yours
    check "config.effect names it" grep -q "^effect = hackerman" "$h/.config/cursor-fluid/config.effect"
    check "golden-era colors resolved (deck palette)" grep -q "^hackerman.colors = e8ecf4 " "$h/.config/cursor-fluid/config.effect"
    cp "$repo/longboard/decks/hackerman/deck.json" "$h/.local/state/hyprbro/deck.json"
    M deck-sync >/dev/null 2>&1
    check "a deck ride re-colors it (the Hackerman deck greens)" grep -q "^hackerman.colors = c9ffd9 " "$h/.config/cursor-fluid/config.effect"
    M set density 0.8 >/dev/null 2>&1
    check "a bare setting means the effect in use" test "$(M get hackerman.density)" = 0.8
    M set hackerman.length more >/dev/null 2>&1
    check "more steps a setting" test "$(M get hackerman.length)" = 15
    check "bad values are refused" sh -c "! env -i PATH=/usr/bin:/bin HOME='$h' XDG_CONFIG_HOME='$h/.config' XDG_STATE_HOME='$h/.local/state' HYPRBRO_NO_LIVE=1 python3 -I '$fluid/lib/mouse.py' set hackerman.palette purple 2>/dev/null"
    check "out of range is refused" sh -c "! env -i PATH=/usr/bin:/bin HOME='$h' XDG_CONFIG_HOME='$h/.config' XDG_STATE_HOME='$h/.local/state' HYPRBRO_NO_LIVE=1 python3 -I '$fluid/lib/mouse.py' set hackerman.speed 99 2>/dev/null"
    check "the refused value changed nothing" test "$(M get hackerman.speed)" = 16
    m1=$(sha256sum <"$h/.config/cursor-fluid/config.effect")
    M set hackerman.density 0.8 >/dev/null 2>&1
    check "the same value again writes nothing" test "$(sha256sum <"$h/.config/cursor-fluid/config.effect")" = "$m1"
    if [ "$have_egl" = 1 ]; then  # the config chain reaches the renderer (and so the daemon: same load_config)
        M set hackerman.palette amber >/dev/null 2>&1
        E hackerman "$W/fx" --path sweep --frames 41 --from 40 --every 1000 --rgba >/dev/null 2>&1
        hue=$(python3 -I -c 'import sys
d=open(sys.argv[1],"rb").read(); r=g=b=0
for i in range(0,len(d),4):
    if d[i+3]>150: r+=d[i]; g+=d[i+1]; b+=d[i+2]
print("amber" if r>g>b else "other")' "$W/fx/f0040.rgba")
        check "config.effect reaches the renderer (amber from bro mouse set)" test "$hue" = amber
        M set hackerman.palette deck >/dev/null 2>&1
    fi
    M set effect none >/dev/null 2>&1
    check "none: config.effect says none" grep -q "^effect = none" "$h/.config/cursor-fluid/config.effect"
    M set effect deck-default >/dev/null 2>&1
    check "deck-default: the deck's pick again" test "$(M get source)" = deck
    check "settings survive switching effects" test "$(M get hackerman.density)" = 0.8
    M reset hackerman.density >/dev/null 2>&1
    check "reset one setting" test "$(M get hackerman.density)" = 0.6
    # glass: how often what moves behind frosted glass catches up (cursor-fluid's glass_updates); one setting for all
    C="$h/.config/cursor-fluid/config.effect"
    check "glass starts on paced" test "$(M get glass)" = paced
    M set effect hackerman >/dev/null 2>&1
    M set glass held >/dev/null 2>&1
    check "glass held is written into config.effect" grep -qx "glass_updates = held" "$C"
    M set effect dryice >/dev/null 2>&1
    check "...and survives switching effects" sh -c "grep -qx 'glass_updates = held' '$C' && grep -qx 'effect = dryice' '$C'"
    cp "$repo/longboard/decks/golden-era/deck.json" "$h/.local/state/hyprbro/deck.json"
    M set effect default >/dev/null 2>&1
    M deck-sync >/dev/null 2>&1
    check "...and a deck ride to the plasma: config.effect holds only the glass line" sh -c "grep -qx 'glass_updates = held' '$C' && ! grep -q '^effect' '$C'"
    M set glass smooth >/dev/null 2>&1
    check "plain words: smooth means every" test "$(M get glass)" = every
    check "a word that is not a glass choice is refused" sh -c "! env -i PATH=/usr/bin:/bin HOME='$h' XDG_CONFIG_HOME='$h/.config' XDG_STATE_HOME='$h/.local/state' HYPRBRO_NO_LIVE=1 python3 -I '$fluid/lib/mouse.py' set glass purple 2>/dev/null"
    check "Studio reads it (get --json)" python3 -I -c 'import json,sys; sys.exit(0 if json.loads(sys.argv[1])["glass"] == "every" else 1)' "$(M get --json)"
    if [ "$have_egl" = 1 ]; then
        check "cursor-fluid's config chain takes it (fxbook reads the same files, no complaint)" sh -c "! J '$h' '$FXB' probe '$W/fx' --path still --frames 2 2>&1 | grep -q glass_updates"
    fi
    M set glass auto >/dev/null 2>&1
    check "the old word auto means the default and writes nothing: on the plasma config.effect is gone" test ! -e "$C"
    M set effect hackerman >/dev/null 2>&1
    M set glass held >/dev/null 2>&1
    M reset glass >/dev/null 2>&1
    check "reset glass: back to paced, the line removed" sh -c "test \"\$(env -i PATH=/usr/bin:/bin HOME='$h' XDG_CONFIG_HOME='$h/.config' XDG_STATE_HOME='$h/.local/state' HYPRBRO_NO_LIVE=1 python3 -I '$fluid/lib/mouse.py' get glass)\" = paced && ! grep -q glass_updates '$C'"
    cp "$repo/longboard/decks/hackerman/deck.json" "$h/.local/state/hyprbro/deck.json"   # back where the next checks expect
    M set effect default >/dev/null 2>&1
    M deck-sync >/dev/null 2>&1
    check "your own config is never touched" cmp -s "$fluid/config.default" "$h/.config/cursor-fluid/config"
    out=$(M live T1 hackerman.glow 1 2>/dev/null)
    check "live preview: a frame for the candidate" python3 -I -c 'import json,sys,os; r=json.loads(sys.argv[1]); sys.exit(0 if r.get("ok") and os.path.exists(r["image"]) else 1)' "$out"
    out=$(M live T1 hackerman.speed 999 2>/dev/null)
    check "live preview: a bad candidate is an error, not a crash" python3 -I -c 'import json,sys; r=json.loads(sys.argv[1]); sys.exit(0 if r.get("ok") is False else 1)' "$out"
    M live T1 --close >/dev/null 2>&1
    check "live preview: close removes the session" test ! -e "$h/run/hyprbro-mouse-preview/T1"
    # hooks: deck ride re-pairs; uninstall removes config.effect; Send's chill tells effects
    cp "$repo/longboard/decks/golden-era/deck.json" "$h/.local/state/hyprbro/deck.json"
    J "$h" "$fluid/hooks/deck" "$repo/longboard/decks/hackerman/deck.json" >/dev/null 2>&1
    check "deck hook: riding the Hackerman deck brings Hackerman" grep -q "^effect = hackerman" "$h/.config/cursor-fluid/config.effect"
    XENV="HYPRBRO_COMPONENT=fluid" J "$h" "$fluid/hooks/send" chill >/dev/null 2>&1
    check "chill tells the effects (send_level)" grep -q "^send_level = chill" "$h/.config/cursor-fluid/config.level"
    XENV="HYPRBRO_COMPONENT=fluid HYPRBRO_ADOPT=1" J "$h" "$fluid/hooks/install" --uninstall >/dev/null 2>&1
    check "uninstall removes config.effect" test ! -e "$h/.config/cursor-fluid/config.effect"
    check "the Studio page is valid JSON with every Hackerman setting" python3 -I -c 'import json,sys,tomllib
p=json.load(open(sys.argv[1])); keys={o["key"] for s in p["sections"] for o in s["options"]}
t=tomllib.load(open(sys.argv[2],"rb")); want={"hackerman."+x["name"] for x in t["param"]}|{"effect"}
missing=want-keys; print(missing); sys.exit(1 if missing else 0)' "$fluid/customize/mouse.json" "$fluid/effects/hackerman.toml"
    check "every preview the page names exists" python3 -I -c 'import json,sys,os,re
s=open(sys.argv[1]).read(); paths=re.findall(r"\{root\}/([^\"]+)", s)
miss=[p for p in paths if not os.path.exists(os.path.join(sys.argv[2], p))]; print(miss); sys.exit(1 if miss else 0)' "$fluid/customize/mouse.json" "$repo"
    check "python compiles (mouse)" python3 -I -m py_compile "$fluid/lib/mouse.py" "$fluid/tools/fxshots.py" "$fluid/tools/fxpreviews.py" "$fluid/tools/bake-glyphs.py"
    command -v shellcheck >/dev/null && check "shellcheck bro-mouse" shellcheck -x -e SC1091 "$fluid/bin/bro-mouse"
    rm -rf "$W/fx"
fi

if want preview; then
    suite preview
    h=$(home_new preview)
    if J "$h" "$fluid/hooks/install" >"$W/preview-install.log" 2>&1 && J "$h" python3 -I "$here/preview.py"; then
        ok
    else
        no "installed candidate previews"
    fi
fi

find "$fluid/lib" -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null
printf 'fluid tests: %d passed, %d failed, %d skipped\n' "$PASS" "$FAIL" "$SKIP"
[ "$FAIL" = 0 ]
