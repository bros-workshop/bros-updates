#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# dolphin.sh BUILD [PICTURES]: Space in the real Dolphin, drawn off screen, with a stand-in for the peek.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
build=$1 pictures=${2:-}
work=$(mktemp -d)
export HYPRBRO_LIB="$HOME/.local/lib/hyprbro"
mkdir -p "$HYPRBRO_LIB/peek" "$work/plugins/kf6/overlayicon" "$work/files/d folder"
printf '#!/bin/sh\nexec "%s" "$@"\n' "$here/fake-peek.py" >"$HYPRBRO_LIB/peek/hyprbro-peek"; chmod +x "$HYPRBRO_LIB/peek/hyprbro-peek"
cp "$build/hyprbropeek.so" "$build/driver.so" "$work/plugins/kf6/overlayicon/"
printf 'words\n' >"$work/files/b notes.txt"
printf 'x' >"$work/files/a one.bin"; printf 'x' >"$work/files/c two.bin"
export QT_PLUGIN_PATH="$work/plugins" QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software LC_ALL=C.UTF-8
# try NAME PEEK_KEYS PEEK_STEPS EXPECTED...   each must be in the log, in this order; "!WORD" must not be there at all
try() {
    local name=$1 keys=$2 steps=$3 dir rest want
    shift 3
    dir=$(mktemp -d "$work/case-XXXX")
    mkdir -p "$dir"/{config,state,cache,run}
    chmod 700 "$dir/run"
    [ -z "${off:-}" ] || { mkdir -p "$dir/config/hyprbro"; printf '{"space": false}\n' >"$dir/config/hyprbro/peek.json"; }
    printf '[General]\nRememberOpenedTabs=false\nVersion=202\n[MainWindow]\nMenuBar=Disabled\n' >"$dir/config/dolphinrc"
    XDG_CONFIG_HOME="$dir/config" XDG_STATE_HOME="$dir/state" XDG_CACHE_HOME="$dir/cache" \
        PEEK_LOG="$dir/log" PEEK_KEYS=$keys PEEK_STEPS=$steps timeout 40 dbus-run-session -- dolphin --new-window "$work/files" >"$dir/out" 2>&1 || true
    [ -f "$dir/log" ] || : >"$dir/log"
    rest=$(<"$dir/log")
    for want in "$@"; do
        if [[ $want == !* ]]; then
            [[ $rest != *"${want#!}"* ]] && continue
        elif [[ $rest == *"$want"* ]]; then
            rest=${rest#*"$want"}
            continue
        fi
        echo "FAIL $name: \"$want\" in:"; cat "$dir/log"; tail -3 "$dir/out"
        touch "$work/failed"
        return
    done
    echo "ok   $name"
}
try "Space shows the picked file and Dolphin moves with the arrows" "right right" "size right home space wait1500 mode" \
    "start --files" "show 0 " "d folder a one.bin" "show 1 " "a one.bin b notes.txt d folder" "show 2 " "b notes.txt c two.bin" "selection mode off" &
try "Space again closes it" "" "size right space wait700 space wait500 mode" "show 1 " "close" "selection mode off" &
wait
try "with nothing picked Space is still Dolphin's" "" "size space wait400 mode" "!start" "selection mode on" &
try "a space in a name being typed is part of the name" "" "size type:b wait50 space wait200 mode" "!start" "selection mode off" "done" &
wait
try "several picked: the arrows stay among them" "left left" "size right shiftright space wait1500" "show 1 2" "show 0 2" "show 0 2" &
off=1 try "with the Toggle off Space is Dolphin's" "" "size right space wait400 mode" "!start" "selection mode on" &
[ -z "$pictures" ] || try "a picture of Dolphin" "" "size home right grab:$pictures/dolphin.png" "done" &
wait
failed=0
[ ! -e "$work/failed" ] || failed=1
rm -rf -- "$work"
exit "$failed"
