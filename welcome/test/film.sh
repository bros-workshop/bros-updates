#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Short clips of Welcome's best moments, recorded from the hidden nested Hyprland (wf-recorder on the headless
# output) and turned into animated WebP for welcome/shots/. Never touches the live session.
#   test/film.sh [SCENE…]   scenes: hello deck glass moves cheer done (default: all)
set -u
here=$(cd "$(dirname "$0")" && pwd)
export TMPDIR="${TMPDIR_WELCOME:-$HOME/.cache/hyprbro/tmp/welcome}"; mkdir -p "$TMPDIR"
OUT="$TMPDIR/film"; rm -rf "$OUT"; mkdir -p "$OUT"
SHOTS="${SHOTS:-$here/../shots}"
. "$here/nested-lib.sh"
. "$here/world.sh"
world_setup "$OUT/world"
nested_start "$OUT" "$SB" "$here/nested.lua" || exit 1
trap 'nested_stop' EXIT
N=(WAYLAND_DISPLAY="$NSOCK" HYPRLAND_INSTANCE_SIGNATURE="$NSIG" HYPRBRO_HYPR_SIG="$NSIG" HYPRBRO_NO_LIVE=0)
wenv "${N[@]}" WELCOME_TEST_WALLPAPER="$REPO/longboard/decks/golden-era/wallpaper.jpg" qs -p "$here/bg/shell.qml" >/dev/null 2>&1 &
CLIENT_PIDS+=($!)
wenv "${N[@]}" "$TR/bin/bro" deck ride golden-era >/dev/null 2>&1
QML="$REPO/welcome/ui/shell.qml"
ipc() { wenv "${N[@]}" qs -p "$QML" ipc call welcome "$@" 2>/dev/null; }
rec_start() { "${WENV[@]}" "${N[@]}" wf-recorder -o WLC -r 30 -f "$OUT/$1.mp4" -y >"$OUT/$1.rec.log" 2>&1 & REC=$!; sleep 0.6; }
rec_stop() { kill -INT "$REC" 2>/dev/null; wait "$REC" 2>/dev/null; }
webp() { # NAME [WIDTH] [FPS]
    ffmpeg -loglevel error -y -i "$OUT/$1.mp4" -vf "fps=${3:-20},scale=${2:-960}:-1:flags=lanczos" -loop 0 -q:v 70 -compression_level 6 \
        "$SHOTS/$1.webp" && echo "$SHOTS/$1.webp $(du -k "$SHOTS/$1.webp" | cut -f1) KB"
}
scenes="${*:-hello deck glass moves cheer done}"
for s in $scenes; do
    case $s in
        hello)
            rec_start 40-hello-entrance
            wenv "${N[@]}" "$TR/bin/bro" welcome --chapter hello >"$OUT/welcome.log" 2>&1 &
            CLIENT_PIDS+=($!)
            sleep 4.2; rec_stop; webp 40-hello-entrance ;;
        deck)
            ipc go deck; sleep 2.5
            rec_start 41-deck-ride-live
            ipc pick deck '"hellfire"'; sleep 4.5; ipc pick deck '"hyperborea"'; sleep 4.5
            rec_stop; webp 41-deck-ride-live
            ipc pick deck '"golden-era"'; sleep 4 ;;
        glass)
            ipc go glass; sleep 2.5
            rec_start 42-glass-live
            for v in 0.65 0.6 0.55 0.6 0.7 0.8 0.9 0.95 0.9; do ipc pick opacity_active "$v"; sleep 0.7; done
            sleep 1; rec_stop; webp 42-glass-live
            ipc undo; sleep 2 ;;
        moves)
            ipc go moves; sleep 3
            nhc dispatch 'hl.dsp.focus({ window = "title:^(bro-welcome-sample-lesson)$" })' >/dev/null; sleep 0.3
            rec_start 43-moves-flames
            nhc dispatch 'hl.dsp.window.close()' >/dev/null; sleep 3.5
            rec_stop; webp 43-moves-flames ;;
        cheer)
            rec_start 44-lilbro-cheer
            ipc cheer; sleep 1.6; ipc cheer; sleep 1.6
            rec_stop; webp 44-lilbro-cheer 640 30 ;;
        done)
            ipc go "done"; sleep 3
            rec_start 45-done-welcome-home
            ipc next; sleep 3.2
            rec_stop; webp 45-done-welcome-home ;;
    esac
done
