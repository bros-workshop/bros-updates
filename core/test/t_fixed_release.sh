#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Disposable package files, database and signing key in a networkless root namespace.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
python3 -IB "$here/test_boot_identity.py"
python3 -IB "$here/test_fixed_release_boot_evidence.py"
if ! command -v bwrap pacman pacman-conf git ssh-keygen zstd >/dev/null ||
        ! bwrap --unshare-user --uid 0 --gid 0 --ro-bind / / /usr/bin/true 2>/dev/null; then
    echo "fixed release: skipped (Pacman and a writable user namespace are required)"
    exit 0
fi
scratch=${TMPDIR_TESTS:-${TMPDIR:-/tmp}}
[ -d "$scratch" ] || scratch=/tmp
sandbox=$(mktemp -d "$scratch/fixed-release-test.XXXXXXXX")
trap 'chmod -R u+rwX "$sandbox"; rm -rf -- "$sandbox"' EXIT
mkdir -m 700 "$sandbox/home" "$sandbox/separate-db"
printf "root:x:0:0:root:/run/fixed-test/home:/bin/bash\n" >"$sandbox/passwd"
# pacman chroots into the throwaway package root before it runs transaction hooks.
bwrap --unshare-user --uid 0 --gid 0 --cap-add CAP_SYS_CHROOT --unshare-net --tmpfs / --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib /lib64 \
    --symlink usr/bin /bin --ro-bind "$sandbox/passwd" /etc/passwd --ro-bind "$here/.." /source --ro-bind "$here/../../tools/testguard_check.py" /tools/testguard_check.py --ro-bind "$here/../../installer" /installer \
    --dev /dev --proc /proc --symlink /proc/self/mounts /etc/mtab \
    --tmpfs /run --bind "$sandbox" /run/fixed-test --bind "$sandbox" /tmp \
    --bind "$sandbox/separate-db" /run/fixed-test/split/root/var/lib/pacman \
    --bind "$HYPRBRO_TEST_SANDBOX" "$HYPRBRO_TEST_SANDBOX" --bind "$HYPRBRO_TEST_RUNTIME" "$HYPRBRO_TEST_RUNTIME" \
    --clearenv --setenv PATH /usr/bin --setenv HOME "$HYPRBRO_TEST_SANDBOX/home" \
    --setenv HYPRBRO_TEST_SANDBOX "$HYPRBRO_TEST_SANDBOX" --setenv HYPRBRO_TEST_RUNTIME "$HYPRBRO_TEST_RUNTIME" \
    --setenv XDG_CONFIG_HOME "$HYPRBRO_TEST_SANDBOX/home/.config" --setenv XDG_STATE_HOME "$HYPRBRO_TEST_SANDBOX/home/.local/state" \
    --setenv XDG_DATA_HOME "$HYPRBRO_TEST_SANDBOX/home/.local/share" --setenv XDG_CACHE_HOME "$HYPRBRO_TEST_SANDBOX/home/.cache" \
    --setenv XDG_RUNTIME_DIR "$HYPRBRO_TEST_RUNTIME" \
    /usr/bin/bash -ec '
        /usr/bin/python3 -IB /source/test/t_fixed_release_successor.py
        /usr/bin/python3 -IB /source/test/t_fixed_release_bootstrap.py
        /usr/bin/python3 -IB /source/test/t_fixed_release.py /source/lib
        /usr/bin/python3 -IB /source/test/t_fixed_release_retirements.py
        /usr/bin/python3 -IB /source/test/t_fixed_release_replacements.py
    '
