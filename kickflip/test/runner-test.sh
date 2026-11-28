#!/usr/bin/env bash
# kickflip/test/runner-test.sh — the integrator's exact commands, in a throwaway world:
#   bro install   --home <sandbox> --only kickflip --yes   (core + kickflip: build, test, install, fragment)
#   bro uninstall --home <sandbox> --only kickflip --yes   (kickflip out, core stays)
# Safety (CHARTER incident 2026-11-25): `env -i`, HOME + all four XDG dirs + XDG_RUNTIME_DIR in the sandbox (no live
# sockets reachable), stubs for sudo/pacman/systemctl/hyprctl/loginctl/notify-send first on PATH (they only log),
# HYPRBRO_NO_LIVE=1, and a canary of the real home compared before/after. No compositor is started.
set -uo pipefail
REPO=$(cd "$(dirname "$0")/../.." && pwd)
base="${TMPDIR:-$HOME/.cache/hyprbro/tmp/kickflip}"
mkdir -p "$base"
W=$(mktemp -d "$base/runner-XXXX")
H="$W/home" RUN="$W/run" STUB="$W/stub"
REAL_HOME=$(getent passwd "$(id -u)" | cut -d: -f6)
pass=0 fail=0
log() { printf '[%(%H:%M:%S)T] %s\n' -1 "$*"; }
ok() { pass=$((pass + 1)); log "ok   $*"; }
no() { fail=$((fail + 1)); log "FAIL $*"; }

canary() { find "$REAL_HOME/.config/hypr" "$REAL_HOME/.local/lib/hyprbro" "$REAL_HOME/.local/state/hyprbro" "$REAL_HOME/.local/bin" -maxdepth 2 -printf '%p %T@ %s\n' 2>/dev/null | sort; }
before=$(canary)

mkdir -p "$H/.config" "$RUN" "$STUB" "$W/tmp" && chmod 700 "$RUN"
for c in sudo pacman systemctl hyprctl loginctl notify-send yay paru; do
    printf '#!/bin/sh\necho "%s $*" >>"%s/calls.log"\nexit 0\n' "$c" "$W" >"$STUB/$c"
    chmod +x "$STUB/$c"
done
J=(env -i HOME="$H" USER="$USER" LOGNAME="$USER" LANG=C.UTF-8 TERM=dumb PATH="$STUB:/usr/local/bin:/usr/bin:/bin"
    XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" XDG_STATE_HOME="$H/.local/state" XDG_CACHE_HOME="$H/.cache"
    XDG_RUNTIME_DIR="$RUN" TMPDIR="$W/tmp" HYPRBRO_NO_LIVE=1)

lib="$H/.local/lib/hyprbro/kickflip"
frag="$H/.config/hypr/hyprbro/50-kickflip.lua"

log "bro install --home <sandbox> --only kickflip (builds and tests kickflip: 1-2 minutes)..."
"${J[@]}" "$REPO/bin/bro" install --home "$H" --only kickflip --yes >"$W/install.log" 2>&1
rc=$?
[ "$rc" = 0 ] && ok "bro install exit 0" || no "bro install exit $rc (log: $W/install.log)"
[ -f "$H/.config/hypr/hyprbro.lua" ] && ok "core loader in place" || no "no core loader"
[ -f "$lib/current" ] && [ -f "$lib/$(head -n1 "$lib/current")" ] && ok "kickflip build installed: $(cat "$lib/current")" || no "no kickflip build in $lib"
[ -f "$frag" ] && luac -p "$frag" && ok "fragment 50-kickflip.lua written and compiles" || no "no fragment"
grep -q 'HyprBro.load_plugin("kickflip")' "$frag" 2>/dev/null && ok "fragment loads through HyprBro.load_plugin (the gate)" || no "fragment does not use the gate"
if grep -qE '^(sudo|pacman|yay|paru) ' "$W/calls.log" 2>/dev/null; then no "root/package calls attempted: $(grep -E '^(sudo|pacman|yay|paru) ' "$W/calls.log" | head -3)"; else ok "no sudo/pacman calls"; fi

log "bro uninstall --home <sandbox> --only kickflip..."
"${J[@]}" "$REPO/bin/bro" uninstall --home "$H" --only kickflip --yes >"$W/uninstall.log" 2>&1
rc=$?
[ "$rc" = 0 ] && ok "bro uninstall exit 0" || no "bro uninstall exit $rc (log: $W/uninstall.log)"
[ ! -e "$frag" ] && ok "fragment removed" || no "fragment still there"
[ ! -e "$lib/current" ] && ok "kickflip build removed" || no "build still in $lib"
[ -f "$H/.config/hypr/hyprbro.lua" ] && ok "core stays installed" || no "core went away with --only kickflip"

after=$(canary)
[ "$before" = "$after" ] && ok "real home untouched (canary)" || no "REAL HOME CHANGED (another agent or the integrator?): $(diff <(echo "$before") <(echo "$after") | head -5)"
log "runner: $pass ok, $fail failed (world $W; calls: $(wc -l <"$W/calls.log" 2>/dev/null || echo 0))"
[ "$fail" = 0 ]
