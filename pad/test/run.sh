#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Run through nested-run -- nice -n 15 ionice -c3 tools/testguard run bash pad/test/run.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
export HYPRBRO_ROOT="$PWD" GIO_USE_VFS=local GTK_A11Y=none GSETTINGS_BACKEND=memory
export PATH="$PWD/bin:$PATH"  # GIO verifies that the desktop entry can launch bro.
test -z "$(find /run -type s -print -quit)"
pad/hooks/install
entry="$XDG_DATA_HOME/applications/org.bros.Pad.desktop"
grep -Fxq 'Exec=bro pad %f' "$entry"
grep -Fxq 'MimeType=text/plain;' "$entry"
cmp pad/hyprland/pad.lua "$XDG_CONFIG_HOME/hypr/hyprbro/73-pad.lua"
export GDK_BACKEND=broadway BROADWAY_DISPLAY=:27 GSK_RENDERER=cairo
gtk4-broadwayd -u "$XDG_RUNTIME_DIR/bw" :27 &
pid=$!
trap 'kill "$pid"; wait "$pid" || true' EXIT
for attempt in {1..100}; do
    [[ -S $XDG_RUNTIME_DIR/broadway28.socket ]] && break
    sleep .02
done
dbus-run-session -- python3 -IB pad/test/t_pad.py
pad/hooks/install --uninstall
test ! -e "$entry"
test ! -e "$XDG_CONFIG_HOME/hypr/hyprbro/73-pad.lua"
test -s "$XDG_DATA_HOME/hyprbro/pad/pages.sqlite3"
echo "Pad install and removal kept the notebook."
