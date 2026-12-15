#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Run a private test child with kernel-enforced lifetime. Check the parent after setting the
# signal so a parent that died between fork and prctl cannot leave an orphan.
set -euo pipefail
exec setpriv --pdeathsig "${OUTLINE_CHILD_SIGNAL:-TERM}" bash -c '
    [[ $PPID == "$1" ]] || exit 125
    shift
    exec "$@"
' bash "$@"
