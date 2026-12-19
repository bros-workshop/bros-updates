#!/usr/bin/env bash
# root-hooks.sh [--uninstall] COMP... — run every listed component's hooks/install-root, as root, under the
# ONE sudo of `bro install` / `bro uninstall`. Called as:
#   sudo env HYPRBRO_ROOT=... HYPRBRO_USER=... HYPRBRO_USER_HOME=... [HYPRBRO_ADOPT=1] bash root-hooks.sh ...
# Output goes to stdout (the caller logs it as the user, so no root-owned files appear in your home).
# A failing hook is reported and does not stop the others; exit status = number of failures.
set -uo pipefail
: "${HYPRBRO_ROOT:?}" "${HYPRBRO_USER:?}"
[ "$(id -u)" = 0 ] || { echo "root-hooks: must run as root" >&2; exit 1; }
/usr/bin/python3 -IB "$HYPRBRO_ROOT/core/lib/root_guard.py" || exit 1
args=()
[ "${1:-}" = --uninstall ] && { args=(--uninstall); shift; }
fails=0
for comp in "$@"; do
    hook="$HYPRBRO_ROOT/$comp/hooks/install-root"
    [ -x "$hook" ] || continue
    echo "--- $comp: install-root ${args[*]:-}"
    if HYPRBRO_COMPONENT="$comp" HYPRBRO_COMPONENT_DIR="$HYPRBRO_ROOT/$comp" timeout --kill-after=10 600 "$hook" "${args[@]}"; then
        echo "--- $comp: ok"
    else
        echo "--- $comp: FAILED (exit $?)"
        fails=$((fails + 1))
    fi
done
exit "$fails"
