#!/usr/bin/bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
set -euo pipefail
comp=$(dirname "$(dirname "$(realpath "$0")")")
lower=$(mktemp -d)
trap 'rm -rf -- "$lower"' EXIT
mkdir -p "$lower/lib/hyprbro" "$lower/share/polkit-1"
bwrap --unshare-all --uid 0 --gid 0 --ro-bind / / --overlay-src /usr --overlay-src "$lower" \
    --tmp-overlay /usr --tmpfs /usr/lib/hyprbro --tmpfs /usr/share/polkit-1 \
    --dir /usr/share/polkit-1/actions --dir /usr/share/polkit-1/rules.d \
    --tmpfs /var --dev /dev --tmpfs /run --chdir "$comp" -- /usr/bin/bash -eu -c '
    path=/usr/share/polkit-1/actions/org.hyprbro.roam.policy
    echo original > "$path"
    hooks/install-root --enable
    hooks/install-root --enable
    /usr/lib/hyprbro/roam invalid && exit 1
    cmp "$path" org.hyprbro.roam.policy
    cmp /usr/share/polkit-1/rules.d/49-hyprbro-roam.rules 49-hyprbro-roam.rules
    hooks/install-root --uninstall
    grep -qx original "$path"
    test ! -e /usr/lib/hyprbro/roam
    test ! -e /usr/share/polkit-1/rules.d/49-hyprbro-roam.rules
    test ! -e /var/lib/hyprbro/backup/roam
    hooks/install-root --uninstall
'
