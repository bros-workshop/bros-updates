#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Signing out ends the desktop's own service when the desktop doesn't answer, and only ever this desktop.
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
t=$(mktemp -d "${TMPDIR:-/tmp}/peace-out.XXXXXX")
trap 'rm -rf -- "$t"' EXIT
make -s -C "$here" BUILD="$t/build" "$t/build/hyprbro-peace" > "$t/make.log" 2>&1 || { tail -20 "$t/make.log"; exit 1; }
mkdir -p "$t/tools"
printf '#!/bin/sh\nshift\nexec "%s" "$@"\n' "$here/bin/bro-peace" > "$t/tools/bro"
cat > "$t/tools/systemctl" <<'SH2'
#!/bin/sh
echo "$*" >> "$CALLS"
if [ "$2" = whoami ]; then echo "$UNIT"; fi
SH2
chmod +x "$t/tools/"*
export PATH="$t/tools:/usr/bin" CALLS="$t/calls" HYPRLAND_INSTANCE_SIGNATURE=test
export WAYLAND_DISPLAY="$XDG_RUNTIME_DIR/missing-display" DBUS_SYSTEM_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/missing-system-bus"
unset DISPLAY WAYLAND_SOCKET PEACEOUT_TEST HYPRBRO_TEST
desktop=$XDG_RUNTIME_DIR/hypr/test
mkdir -p "$desktop"
sign_out() { # ANSWER: what the desktop says to the request, or nothing; UNIT is what it runs in
    : > "$CALLS"
    python3 -I - "$desktop" "$1" <<'PY' &
import socket, sys, time
s = socket.socket(socket.AF_UNIX)
s.bind(sys.argv[1] + "/.socket.sock")
s.listen()
open(sys.argv[1] + "/listening", "w").close()
client = s.accept()[0]
print("asked:", client.recv(99).decode(), flush=True)
if sys.argv[2]:
    client.sendall(sys.argv[2].encode())
    client.close()
time.sleep(60)
PY
    local pid=$!
    printf '%s\nwayland-9\n' "$pid" > "$desktop/hyprland.lock"
    until [ -e "$desktop/listening" ]; do sleep 0.02; done
    "$t/build/hyprbro-peace" logout --force --no-close
    alive=no; sleep 0.1
    if kill -0 "$pid" 2>/dev/null; then alive=yes; kill "$pid"; fi
    wait "$pid" 2>/dev/null || :
    rm -- "$desktop/.socket.sock" "$desktop/listening"
}
export UNIT=wayland-wm@hyprland.desktop.service
sign_out ok
[ ! -s "$CALLS" ]
sign_out ""
[ "$(tail -n1 "$CALLS")" = "--user --no-block stop $UNIT" ] && [ "$alive" = yes ]
sign_out "error: no"
[ "$(tail -n1 "$CALLS")" = "--user --no-block stop $UNIT" ]
UNIT=app-terminal.scope   # a desktop started by hand, perhaps inside another one
sign_out ""
if grep -q stop "$CALLS" || [ "$alive" = yes ]; then echo "it ended something else" >&2; exit 1; fi
# Without the menu's program
UNIT=wayland-wm@hyprland.desktop.service
: > "$CALLS"
HYPRBRO_LIB=$t/none HYPRBRO_ROOT=$t/none bro peace logout
[ "$(tail -n1 "$CALLS")" = "--user --no-block stop $UNIT" ]
echo "ok signing out ends the desktop's own service, and no other desktop"
