#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Exercise the real Limine install and removal paths with a disposable ESP and signing tools.
set -euo pipefail
repo=$(cd "$(dirname "$0")/../.." && pwd)
work=$(mktemp -d "${TMPDIR:-/var/tmp}/dropin-enroll.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$work"/{boot,etc/default,etc/fonts,home,shim,signer}
mkdir -p "$work/boot/EFI/limine"
printf 'original loader codeCONFIG_B2SUM_SIGNATURE++%0128dend of loader\n' 0 >"$work/boot/EFI/limine/limine_x64.efi"
cp "$work/boot/EFI/limine/limine_x64.efi" "$work/original.efi"
printf 'ESP_PATH=/boot\nENABLE_ENROLL_LIMINE_CONFIG=yes\n' >"$work/etc/default/limine"
printf '%s\n' '{"boot":{"loader":"limine","initramfs":"mkinitcpio"},"panel":{"width":640,"height":480}}' >"$work/rig.json"
cp "$repo/dropin/test/fixtures/cachyos-limine.conf" "$work/boot/limine.conf"
cp "$work/boot/limine.conf" "$work/original.conf"
# Each command observes the config actually on the simulated ESP.
cat >"$work/shim/limine-enroll-config" <<'ENROLL'
#!/bin/sh
echo enroll >>/fixture/events
if [ -e /fixture/fail-enroll ]; then rm /fixture/fail-enroll; exit 1; fi
sha256sum /boot/limine.conf >/fixture/enrolled
python3 -I - <<'PY'
import hashlib
from pathlib import Path

loader = Path("/boot/EFI/limine/limine_x64.efi")
image = loader.read_bytes()
marker = b"CONFIG_B2SUM_SIGNATURE++"
assert image.count(marker) == 1
field = image.index(marker) + len(marker)
checksum = hashlib.blake2b(Path("/boot/limine.conf").read_bytes()).hexdigest().encode()
loader.write_bytes(image[:field] + checksum + image[field + 128:])
PY
ENROLL
printf '#!/bin/sh\nprintf "Limine 12.11.3\\n"\n' >"$work/shim/limine"
cat >"$work/signer/refresh-secure-boot" <<'SIGN'
#!/bin/sh
echo refresh >>/fixture/events
if [ -e /fixture/fail-refresh ]; then rm /fixture/fail-refresh; exit 1; fi
sha256sum -c /fixture/enrolled >/dev/null || exit 1
cp /fixture/enrolled /fixture/signed
SIGN
chmod 755 "$work/shim/limine" "$work/shim/limine-enroll-config" "$work/signer/refresh-secure-boot"
run() {
    bwrap --unshare-all --uid 0 --gid 0 --clearenv --die-with-parent \
        --ro-bind /usr /usr --overlay-src /usr/lib --tmp-overlay /usr/lib \
        --ro-bind "$work/signer" /usr/lib/bros-install --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib /lib64 \
        --ro-bind "$repo" /src --ro-bind "$work/etc" /etc --ro-bind /etc/fonts /etc/fonts \
        --bind "$work/boot" /boot --bind "$work" /fixture --dir /var/tmp --tmpfs /tmp --proc /proc --dev /dev \
        --setenv PATH /fixture/shim:/usr/bin --setenv HOME /fixture/home --setenv HYPRBRO_USER root \
        --setenv HYPRBRO_USER_HOME /fixture/home --setenv DROPIN_USER_RIG /fixture/rig.json \
        --setenv DROPIN_VARLIB /fixture/varlib --setenv DROPIN_BACKUP /fixture/backups \
        --setenv BROS_VERIFIED_SYSTEM_INSTALL "${verified:-0}" --setenv BROS_REPAIR_LIMINE_ENROLLMENT "${stale:-0}" \
        /src/dropin/hooks/install-root --only limine "$@" >"$work/last.log" 2>&1
}
events() { [[ $(paste -sd' ' "$work/events") == "$*" ]] || { cat "$work/events" "$work/last.log" >&2; exit 1; }; : >"$work/events"; }
matches() { [[ $(cut -d' ' -f1 "$work/signed") == "$(sha256sum "$work/boot/limine.conf" | cut -d' ' -f1)" ]]; }
: >"$work/events"
run --dry-run
events
grep -q 'would run: limine-enroll-config' "$work/last.log"
grep -q 'would run: /usr/lib/bros-install/refresh-secure-boot' "$work/last.log"
for failure in enroll refresh; do
    touch "$work/fail-$failure"
    if run; then echo "accepted a broken $failure" >&2; exit 1; fi
    if [[ $failure == enroll ]]; then events enroll enroll refresh; else events enroll refresh enroll refresh; fi
    cmp "$work/original.conf" "$work/boot/limine.conf"; matches
done
run; events enroll refresh; matches
cp "$work/boot/limine.conf" "$work/installed.conf"
run; events
loader="$work/boot/EFI/limine/limine_x64.efi"
cp "$loader" "$work/enrolled.efi"
cp "$work/original.efi" "$loader"
verified=1 stale=1 run; events enroll refresh; matches
grep -Eq '^   limine: +ok \(unchanged\)$' "$work/last.log"
cmp "$work/installed.conf" "$work/boot/limine.conf"
cmp "$work/enrolled.efi" "$loader"
touch "$work/fail-refresh"
if run --uninstall; then echo 'accepted a broken uninstall signature' >&2; exit 1; fi
events enroll refresh enroll refresh; matches
cmp "$work/installed.conf" "$work/boot/limine.conf"
[[ -s "$work/boot/hyprbro/dropin-wallpaper.png" ]]
jq -e '.stages.limine == "installed"' "$work/varlib/installed.json" >/dev/null
run --uninstall; events enroll refresh; matches
cmp "$work/original.conf" "$work/boot/limine.conf"
run --uninstall; events
chmod 644 "$work/signer/refresh-secure-boot"
run; events enroll
sed -i 's/CONFIG=yes/CONFIG=no/' "$work/etc/default/limine"
run --uninstall; events
echo 'Limine fixture passed: initial enrollment, stale enrollment on a no-op, failure recovery, removal, optional signer, and enrollment disabled.'
