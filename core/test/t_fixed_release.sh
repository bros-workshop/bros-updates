#!/usr/bin/env bash
# Disposable package files, database and signing key in a networkless root namespace.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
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
bwrap --unshare-user --uid 0 --gid 0 --unshare-net --tmpfs / --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib /lib64 \
    --symlink usr/bin /bin --ro-bind "$sandbox/passwd" /etc/passwd --ro-bind "$here/.." /source --dev /dev --proc /proc --symlink /proc/self/mounts /etc/mtab \
    --tmpfs /run --bind "$sandbox" /run/fixed-test --bind "$sandbox" /tmp \
    --bind "$sandbox/separate-db" /run/fixed-test/split/root/var/lib/pacman \
    --clearenv --setenv PATH /usr/bin --setenv HOME /run/fixed-test/home \
    /usr/bin/bash -ec '
        /usr/bin/python3 -IB /source/test/t_fixed_release_successor.py
        /usr/bin/python3 -IB /source/test/t_fixed_release_bootstrap.py
        /usr/bin/python3 -IB /source/test/t_fixed_release.py /source/lib
    '
