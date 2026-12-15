#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Root and package operations stay in a user namespace against a disposable database.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
if ! command -v bwrap bsdtar gpg pacman pacman-conf vercmp zstd >/dev/null ||
        ! bwrap --unshare-user --uid 0 --gid 0 --ro-bind / / /usr/bin/true 2>/dev/null; then
    echo "packages: skipped (Pacman and a writable user namespace are required)"
    exit 0
fi
sandbox=$(mktemp -d "${TMPDIR_TESTS:-${TMPDIR:-/tmp}}/packages.XXXXXXXX")
trap 'rm -rf -- "$sandbox"' EXIT
mkdir -m 700 -p "$sandbox/test/signer"
args=(--unshare-user --uid 0 --gid 0 --unshare-net --ro-bind / / --dev /dev --proc /proc
      --bind "$sandbox" /tmp --bind "$sandbox" /var/tmp --bind "$HYPRBRO_TEST_RUNTIME" "$HYPRBRO_TEST_RUNTIME")
if bwrap "${args[@]}" /usr/bin/python3 -IB "$here/test_system_packages.py" "$here/../lib" >"$sandbox/run.log" 2>&1; then
    tail -1 "$sandbox/run.log"
else
    cat "$sandbox/run.log" >&2
    exit 1
fi
