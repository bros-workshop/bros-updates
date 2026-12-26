#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# bro screenshot makes the very calls the screenshot keys make. Nothing is captured: it only says what it would run.
T_NAME=screenshot
. "$(dirname "$0")/lib.sh"
set -u
t_world screenshot
binds="$REPO/hypr/config/binds.lua"
part=$(sed -n 's/^local regionShot = noctCall \.\. "\(.*\)"$/\1/p' "$binds")
copy=$(sed -n 's/^local copyRegionShot = regionShot \.\. "\(.*\)"$/\1/p' "$binds")
save=$(sed -n "s/.*regionShot \.\. '\(.*\)').*/\1/p; s/.*regionShot \.\. '\(.*\)'),\$/\1/p" "$binds" | head -n1)
save=${save//\"/}
runs() { HYPRBRO_ROOT="$REPO" "$REPO/core/libexec/bro-screenshot" "$@"; }
check "the bindings were found" test -n "$part" -a -n "$copy" -a -n "$save"
check "bro screenshot is Print" test "$(runs)" = "(would run: noctalia msg $part$copy)"
check "bro screenshot save is Shift+Print" test "$(runs save)" = "(would run: noctalia msg $part${save/\$HOME/$HOME})"
check "bro screenshot screen is Super+Print" test "$(runs screen)" = "(would run: noctalia msg screenshot-fullscreen)"
check "the full-screen key is still that call" grep -q '" + Print", hl.dsp.exec_cmd(noctCall .. "screenshot-fullscreen")' "$binds"
check_not "another word is refused" runs movie
t_done
