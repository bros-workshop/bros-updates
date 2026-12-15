#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# The core preview calls the root hook without --dry-run, in a user namespace.
# Its theme trees can be mountpoints and its uid 0 cannot read the real root's private ESP.
set -euo pipefail
repo=$(cd "$(dirname "$0")/../.." && pwd)
work=$(mktemp -d "${TMPDIR:-/var/tmp}/dropin-preview.XXXXXX")
trap 'chmod -R u+rwX "$work"; rm -rf -- "$work"' EXIT
mkdir -p "$work"/{boot,etc/default,etc/fonts,home,installed,ply/hyprbro,sddm/hyprbro,shim}
echo old >"$work/installed/marker"
echo 'ESP_PATH=/boot' >"$work/etc/default/limine"
echo 'HOOKS=(base plymouth)' >"$work/etc/mkinitcpio.conf"
echo 'quiet splash' >"$work/cmdline"
echo '{"boot":{"loader":"limine","initramfs":"mkinitcpio"},"session":{"display_manager":"sddm"},"panel":{"width":640,"height":480}}' >"$work/rig.json"
cp "$repo/dropin/test/fixtures/cachyos-limine.conf" "$work/boot/limine.conf"
# The greeter's own fixture checks QML loading; here the real generators run.
cat >"$work/shim/sddm-greeter-qt6" <<'SH'
#!/bin/sh
printf 'Loading file://%s/Main.qml...\n' "$3"
printf 'Adding view for "" QRect(0,0 800x800)\n'
exit 124
SH
chmod +x "$work/shim/sddm-greeter-qt6"
run() {
    bwrap --unshare-all --uid 0 --gid 0 --cap-drop ALL --clearenv --die-with-parent \
        --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib /lib64 \
        --ro-bind "$repo" /src --ro-bind "$work/etc" /etc --ro-bind /etc/fonts /etc/fonts \
        --ro-bind "$work/ply" /usr/share/plymouth/themes --ro-bind "$work/installed" /usr/share/plymouth/themes/hyprbro \
        --ro-bind "$work/sddm" /usr/share/sddm/themes --ro-bind "$work/installed" /usr/share/sddm/themes/hyprbro \
        --ro-bind "$work/boot" /boot --bind "$work" /fixture --dir /var/tmp --tmpfs /tmp --proc /proc --dev /dev \
        --ro-bind "$work/cmdline" /proc/cmdline --setenv HYPRBRO_DRY_ROOT_PLAN /fixture/root-plan \
        --setenv PATH /fixture/shim:/usr/bin --setenv HOME /fixture/home --setenv HYPRBRO_USER root \
        --setenv HYPRBRO_USER_HOME /fixture/home --setenv HYPRBRO_DRY_RUN 1 --setenv HYPRBRO_IN_JAIL 1 \
        --setenv DROPIN_USER_RIG /fixture/rig.json --setenv DROPIN_VARLIB /fixture/varlib \
        --setenv DROPIN_BACKUP /fixture/backups /src/dropin/hooks/install-root "$@"
}
before=$(sha256sum "$work/boot/limine.conf")
run --only limine >"$work/readable.log"
grep -q 'entries before/after:' "$work/readable.log"
[[ $(sha256sum "$work/boot/limine.conf") == "$before" ]]
chmod 000 "$work/boot"
: >"$work/root-plan"
run >"$work/private.log"
grep -q 'limine:.*conditional.*root must verify the ESP' "$work/private.log"
if grep -q 'entries before/after:' "$work/private.log"; then echo 'claimed to inspect private entries' >&2; exit 1; fi
grep -q 'would install /usr/share/plymouth/themes/hyprbro/' "$work/private.log"
grep -q 'would install /usr/share/sddm/themes/hyprbro/' "$work/private.log"
grep -q 'permission denied reading /boot' "$work/root-plan"
grep -q 'would install /usr/share/sddm/themes/hyprbro/' "$work/root-plan"
run --uninstall --only limine >"$work/uninstall.log"
grep -q 'would remove the managed block and its artwork if installed' "$work/uninstall.log"
chmod 755 "$work/boot"
rm "$work/boot/limine.conf"
if run --only limine >"$work/missing.log"; then echo 'missing config accepted' >&2; exit 1; fi
grep -q 'FAILED: .*limine.conf' "$work/missing.log"
[[ $(cat "$work/installed/marker") == old && ! -e $work/varlib && ! -e $work/backups ]]
echo 'Drop In root preview: readable, inaccessible, genuinely missing and uninstall ESP cases; mounted themes planned without writes'
