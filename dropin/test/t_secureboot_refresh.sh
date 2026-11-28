#!/usr/bin/env bash
# Exercise the real Limine install and removal paths with a disposable ESP and signing tools.
set -euo pipefail
repo=$(cd "$(dirname "$0")/../.." && pwd)
work=$(mktemp -d "${TMPDIR:-/var/tmp}/dropin-enroll.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$work"/{boot,etc/default,etc/fonts,home,shim,signer}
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
ENROLL
cat >"$work/signer/refresh-secure-boot" <<'SIGN'
#!/bin/sh
echo refresh >>/fixture/events
if [ -e /fixture/fail-refresh ]; then rm /fixture/fail-refresh; exit 1; fi
sha256sum -c /fixture/enrolled >/dev/null || exit 1
cp /fixture/enrolled /fixture/signed
SIGN
chmod 755 "$work/shim/limine-enroll-config" "$work/signer/refresh-secure-boot"
run() {
    bwrap --unshare-all --uid 0 --gid 0 --clearenv --die-with-parent \
        --ro-bind /usr /usr --overlay-src /usr/lib --tmp-overlay /usr/lib \
        --ro-bind "$work/signer" /usr/lib/bros-install --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib /lib64 \
        --ro-bind "$repo" /src --ro-bind "$work/etc" /etc --ro-bind /etc/fonts /etc/fonts \
        --bind "$work/boot" /boot --bind "$work" /fixture --dir /var/tmp --tmpfs /tmp --proc /proc --dev /dev \
        --setenv PATH /fixture/shim:/usr/bin --setenv HOME /fixture/home --setenv HYPRBRO_USER root \
        --setenv HYPRBRO_USER_HOME /fixture/home --setenv DROPIN_USER_RIG /fixture/rig.json \
        --setenv DROPIN_VARLIB /fixture/varlib --setenv DROPIN_BACKUP /fixture/backups \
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
echo 'Limine fixture passed: dry plan, enrollment before refresh, repeat, failures and restored signatures, removal, optional signer, enrollment disabled'
