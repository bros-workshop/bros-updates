#!/usr/bin/env bash
# bouncer/tools/noctalia-handoff.sh [--status | --apply | --revert]
# One locker only: Noctalia's own lock off, its session-menu "lock" rows run `bro lock`.
#   (no option)  print what to change (read-only)
#   --status     show Noctalia's current lock settings (read-only IPC)
#   --apply      LIVE: `noctalia msg config-set lockscreen.enabled false` (persists in Noctalia's settings.toml).
#                The two session-menu rows still need the `command =` lines below in config.toml (an array of
#                tables cannot be set over IPC) - the integrator edits that file.
#   --revert     LIVE: `noctalia msg config-set lockscreen.enabled true`
set -uo pipefail
# absolute path: Noctalia runs these through /bin/sh with its own PATH (which may lack ~/.local/bin)
# the release's bro (docs/COMPONENTS.md §10), never a working tree; the checkout's only before a first release
BRO="$HOME/.local/bin/bro"
[ -x "$BRO" ] || BRO="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)/bin/bro"
snippet() {
    cat <<TOML
# ~/.config/noctalia/config.toml  (validated with \`noctalia config validate\`)
[lockscreen]
enabled = false            # HyprBro Bouncer is the one locker (Noctalia's lock-before-sleep and
                           # lock-session handling move to \`bouncer watch\`)

# in the existing [[shell.session.actions]] rows:
#   action = "lock"              -> add:  command = "$BRO lock"
#   action = "lock_and_suspend"  -> add:  command = "$BRO lock --suspend"
TOML
}
case "${1:-}" in
--status)
    command -v noctalia >/dev/null || { echo "noctalia not installed"; exit 0; }
    echo "lockscreen.enabled = $(timeout 2 noctalia msg config-get lockscreen.enabled 2>/dev/null || echo '?')"
    timeout 2 noctalia msg config-get shell.session.actions 2>/dev/null | grep -E "action = '(lock|lock_and_suspend)'" | sed 's/^ */  /'
    ;;
--apply)
    noctalia msg config-set lockscreen.enabled false && echo "Noctalia's lock is off. Now add the two command lines:" && snippet ;;
--revert)
    noctalia msg config-set lockscreen.enabled true && echo "Noctalia's lock is back on (remove the command = lines too)" ;;
*)  snippet ;;
esac
