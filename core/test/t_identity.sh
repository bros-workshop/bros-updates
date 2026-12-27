#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# BrOS system identity (core/brand/bros-identity.sh) on fake root filesystems: the real CachyOS files of the dev
# machine (os-release, lsb-release, /etc/default/limine; limine.conf = drop in's sanitized fixture shape), plain
# Arch (os-release is a symlink), CachyOS's own branding hook running after an update, opt-in boot entry rename.
T_NAME=identity
. "$(dirname "$0")/lib.sh"
set -u
t_world identity
S="$REPO/core/brand/bros-identity.sh"
FX="$REPO/core/test/fixtures/identity/cachyos"
mk() { rm -rf "$W/rfs"; cp -a "$FX" "$W/rfs"; mkdir -p "$W/rfs/etc/hyprbro"; printf 'BROS_VERSION=%s\nBROS_CODENAME=%s\n' 2026.11.0 "'Full Send'" >"$W/rfs/etc/hyprbro/bros-identity.conf"; }
id() { BROS_ROOTFS="$W/rfs" bash "$S" "$@"; }
snap() { (cd "$W/rfs" && find etc boot usr -type f -print0 | sort -z | xargs -0 sha256sum; find etc -type l -printf '%p -> %l\n') ; }
osr() { sed -n "s/^$1=//p" "$W/rfs/etc/os-release"; }
# what CachyOS's cachyos-hooks does after a `filesystem` update (/usr/share/libalpm/scripts/cachyos-branding)
cachyos_hook() { sed -i "$W/rfs/etc/os-release" -e 's|^NAME=.*$|NAME="CachyOS Linux"|' -e 's|^PRETTY_NAME=.*$|PRETTY_NAME="CachyOS"|' \
    -e 's|^ID=.*$|ID=cachyos|' -e 's|^ID_LIKE=.*$|ID_LIKE=arch|' -e 's|^LOGO=.*$|LOGO=cachyos|'; }

mk
snap >"$W/before"
id apply >"$W/a.out" 2>&1
check "apply: PRETTY_NAME is BrOS" test "$(osr PRETTY_NAME)" = '"BrOS"'
check "apply: keep compatibility IDs" test "$(osr ID)|$(osr ID_LIKE)" = "cachyos|arch"
check "apply: name" test "$(osr NAME)" = '"BrOS"'
check "apply: no vendor icon or URLs" test -z "$(grep -E '^(LOGO|[A-Z_]+_URL)=' "$W/rfs/etc/os-release")"
check "apply: VARIANT HyprBro, BROS_VERSION, BROS_CODENAME" bash -c "[ \"\$(sed -n 's/^VARIANT=//p' '$W/rfs/etc/os-release')\" = '\"HyprBro\"' ] && grep -qx 'BROS_VERSION=\"2026.11.0\"' '$W/rfs/etc/os-release' && grep -qx 'BROS_CODENAME=\"Full Send\"' '$W/rfs/etc/os-release'"
check "apply: still shell-sourceable (dkms sources it)" test "$(bash -c ". '$W/rfs/etc/os-release'; echo \"\$ID|\$ID_LIKE|\$PRETTY_NAME\"")" = "cachyos|arch|BrOS"
check "apply: lsb-release description BrOS, DISTRIB_ID kept" bash -c "grep -qx 'DISTRIB_DESCRIPTION=\"BrOS\"' '$W/rfs/etc/lsb-release' && grep -qx 'DISTRIB_ID=cachyos' '$W/rfs/etc/lsb-release'"
check "apply: Limine entry pinned by its real name (machine-id)" grep -qx 'TARGET_OS_NAME="CachyOS"' "$W/rfs/etc/default/limine"
if grep -q 'kernel-id=linux-cachyos' "$FX/boot/limine.conf"; then
    check "standard, spare and snapshot titles" bash -c "grep -q '^  //BrOS$' '$W/rfs/boot/limine.conf' && grep -q '^  //Spare BrOS$' '$W/rfs/boot/limine.conf' && grep -q '////BrOS$' '$W/rfs/boot/limine.conf'"
    check "a snapshot start is never remembered as the next default" bash -c "grep -qx 'remember_last_entry: no' '$W/rfs/boot/limine.conf' && ! grep -qx 'remember_last_entry: yes' '$W/rfs/boot/limine.conf'"
    cp "$W/rfs/boot/limine.conf" "$W/titles"
    sed 's|/Spare BrOS$|/BrOS, long-term version|' "$W/titles" >"$W/rfs/boot/limine.conf"
    id post
    check "post hook updates the previous spare title without touching boot paths" cmp -s "$W/titles" "$W/rfs/boot/limine.conf"
    cp "$FX/boot/limine.conf" "$W/rfs/boot/limine.conf"
    id post
    check "post hook handles regenerated snapshots" cmp -s "$W/titles" "$W/rfs/boot/limine.conf"
fi
check "apply: /etc/default/limine still sources (ESP_PATH)" test "$(bash -c ". '$W/rfs/etc/default/limine'; echo \$ESP_PATH")" = /boot
cp "$W/rfs/etc/os-release" "$W/branded"
id apply --quiet >"$W/a2.out" 2>&1
check "apply twice: no change, nothing said" bash -c "cmp -s '$W/branded' '$W/rfs/etc/os-release' && [ ! -s '$W/a2.out' ]"
cachyos_hook
check "(CachyOS's hook after a filesystem update puts PRETTY_NAME back)" test "$(osr PRETTY_NAME)" = '"CachyOS"'
id apply --quiet
check "our hook after theirs: BrOS again, same file" cmp -s "$W/branded" "$W/rfs/etc/os-release"
id remove >"$W/r.out" 2>&1
snap >"$W/after"
check "remove: every file byte-identical to before ($(diff "$W/before" "$W/after" | head -n 3 | tr '\n' ' '))" cmp -s "$W/before" "$W/after"
check "remove: no backup dir left" test ! -e "$W/rfs/var/lib/hyprbro/backup/core/identity"

# Updating the package alone leaves the old loader on the startup partition.
mk
menu="$W/rfs/boot/limine.conf"
package="$W/rfs/usr/share/limine/BOOTX64.EFI"
loader="$W/rfs/boot/EFI/limine/limine_x64.efi"
mkdir -p "$(dirname "$loader")" "$(dirname "$package")"
printf 'House settings\0' >"$package"
printf 'EFI fallback\0' >"$loader"
id apply --quiet
check "wait for the installed loader" test "$(grep -c '^/House settings$' "$menu")" = 0
cp "$package" "$loader"
id post
check "post hook adds the house start once both loaders understand it" grep -qx '/House settings' "$menu"
id remove --quiet
check "undo takes the house entry off and restores the whole menu" cmp -s "$menu" "$FX/boot/limine.conf"

# remove after CachyOS's hook rewrote the file (sha differs): only our keys go
mk; snap >"$W/before"
id apply --quiet; cachyos_hook; id remove --quiet
snap >"$W/after"
check "remove after their hook ran: back to the original" cmp -s "$W/before" "$W/after"

# a TARGET_OS_NAME you set yourself is left alone
mk; echo 'TARGET_OS_NAME="My Box"' >>"$W/rfs/etc/default/limine"; cp "$W/rfs/etc/default/limine" "$W/lim0"
id apply >"$W/a3.out" 2>&1
check "user TARGET_OS_NAME: left alone, and said so" bash -c "cmp -s '$W/lim0' '$W/rfs/etc/default/limine' && grep -q 'set by you' '$W/a3.out'"
id remove --quiet
check "  …and still there after remove" cmp -s "$W/lim0" "$W/rfs/etc/default/limine"

# plain Arch: /etc/os-release is a symlink to /usr/lib/os-release (never edit the package file)
mk; rm -f "$W/rfs/etc/os-release" "$W/rfs/etc/default/limine" "$W/rfs/etc/lsb-release"; ln -s ../usr/lib/os-release "$W/rfs/etc/os-release"
snap >"$W/before"
id apply --quiet
check "Arch: PRETTY_NAME BrOS, ID arch" bash -c "[ \"\$(sed -n 's/^PRETTY_NAME=//p' '$W/rfs/etc/os-release')\" = '\"BrOS\"' ] && grep -qx ID=arch '$W/rfs/etc/os-release'"
check "Arch: /usr/lib/os-release (the package's file) untouched" cmp -s "$FX/usr/lib/os-release" "$W/rfs/usr/lib/os-release"
check "Arch: no limine pin on a non-Limine system" test ! -e "$W/rfs/etc/default/limine"
id remove --quiet
snap >"$W/after"
check "Arch: remove brings the symlink back, byte-identical" bash -c "cmp -s '$W/before' '$W/after' && [ -L '$W/rfs/etc/os-release' ]"

# opt-in boot entry rename: one line changes, pin follows, remove restores byte-identically
mk; printf "BROS_BOOT_ENTRY='BrOS'\n" >>"$W/rfs/etc/hyprbro/bros-identity.conf"; snap >"$W/before"
id apply --quiet
cp "$W/rfs/boot/limine.conf" "$W/pre-group"
id boot-entry apply >"$W/be.out" 2>&1
check "boot entry: /+CachyOS -> /+BrOS ($(tail -n1 "$W/be.out"))" grep -qx '/+BrOS' "$W/rfs/boot/limine.conf"
check "  …exactly one line differs" test "$(diff "$W/pre-group" "$W/rfs/boot/limine.conf" | grep -c '^[<>]')" = 2
check "  …machine-id comment still right above it" test "$(grep -A1 '^comment: machine-id=' "$W/rfs/boot/limine.conf" | tail -n1)" = "/+BrOS"
check "  …pin follows the new name" grep -qx 'TARGET_OS_NAME="BrOS"' "$W/rfs/etc/default/limine"
id apply --quiet
check "  …and a later apply (pacman hook) keeps the BrOS pin" grep -qx 'TARGET_OS_NAME="BrOS"' "$W/rfs/etc/default/limine"
id remove --quiet
snap >"$W/after"
check "boot entry: remove restores everything byte-identically" cmp -s "$W/before" "$W/after"
# shadowed config: refuse
mk; printf "BROS_BOOT_ENTRY='BrOS'\n" >>"$W/rfs/etc/hyprbro/bros-identity.conf"; mkdir -p "$W/rfs/boot/EFI/limine"; cp "$FX/boot/limine.conf" "$W/rfs/boot/EFI/limine/"
id boot-entry apply >"$W/be2.out" 2>&1
check "boot entry: refused when Limine reads another limine.conf first" bash -c "grep -q 'reads it first' '$W/be2.out' && cmp -s '$FX/boot/limine.conf' '$W/rfs/boot/limine.conf'"
# enrolled config checksum: re-enroll, and undo when that fails
mk; printf "BROS_BOOT_ENTRY='BrOS'\n" >>"$W/rfs/etc/hyprbro/bros-identity.conf"; echo 'ENABLE_ENROLL_LIMINE_CONFIG=yes' >>"$W/rfs/etc/default/limine"
mkdir -p "$W/bin"; printf '#!/bin/sh\necho enrolled >>"%s/enroll.log"\nexit "${FAKE_ENROLL_RC:-0}"\n' "$W" >"$W/bin/limine-enroll-config"; chmod +x "$W/bin/limine-enroll-config"
PATH="$W/bin:$PATH" id boot-entry apply >/dev/null 2>&1
check "enrolled: limine-enroll-config ran after the rename" bash -c "grep -q enrolled '$W/enroll.log' && grep -qx '/+BrOS' '$W/rfs/boot/limine.conf'"
mk; printf "BROS_BOOT_ENTRY='BrOS'\n" >>"$W/rfs/etc/hyprbro/bros-identity.conf"; echo 'ENABLE_ENROLL_LIMINE_CONFIG=yes' >>"$W/rfs/etc/default/limine"
FAKE_ENROLL_RC=1 PATH="$W/bin:$PATH" id boot-entry apply >"$W/be3.out" 2>&1
check "enroll failed: rename undone, Limine still boots the old config" bash -c "cmp -s '$FX/boot/limine.conf' '$W/rfs/boot/limine.conf' && grep -q 'undone' '$W/be3.out'"
# no readable ESP (or none at all): no rename AND no pin to a name the menu doesn't have
mk; printf "BROS_BOOT_ENTRY='BrOS'\n" >>"$W/rfs/etc/hyprbro/bros-identity.conf"; id apply --quiet; chmod 000 "$W/rfs/boot/limine.conf"
id boot-entry apply >"$W/be4.out" 2>&1; rc=$?
chmod 644 "$W/rfs/boot/limine.conf"
check "unreadable limine.conf: says what it would do, exits non-zero" bash -c "[ $rc -ne 0 ] && grep -q 'would rename' '$W/be4.out'"
check "  …and the pin keeps the real entry name" grep -qx 'TARGET_OS_NAME="CachyOS"' "$W/rfs/etc/default/limine"
mk; echo BROS_BOOT_ENTRY=auto >>"$W/rfs/etc/hyprbro/bros-identity.conf"
snap >"$W/before"
id apply --quiet; id apply --quiet
check "stock group and pin agree after updates" bash -c "grep -qx '/+BrOS' '$W/rfs/boot/limine.conf' && grep -qx 'TARGET_OS_NAME=\"BrOS\"' '$W/rfs/etc/default/limine'"
id remove --quiet; snap >"$W/after"
check "automatic labels restore original files" cmp -s "$W/before" "$W/after"
mk; id apply --quiet
echo 'EXTRA="keep me"' >>"$W/rfs/etc/os-release"
id remove --quiet
check "uninstall merges later fields with restored vendor links" bash -c "grep -q '^EXTRA=' '$W/rfs/etc/os-release' && grep -q '^HOME_URL=' '$W/rfs/etc/os-release' && grep -qx LOGO=cachyos '$W/rfs/etc/os-release'"
# Factory order is group, machine ID, then kernels. The updater locates
# existing entries by kernel-id, even after a snapshot menu was regenerated.
mk
cat >"$W/rfs/boot/limine.conf" <<MENU
/+BrOS
    comment: machine-id=$(cat "$W/rfs/etc/machine-id")
  //linux-cachyos
  comment: Kernel version: 7.3.5-2-cachyos
  comment: kernel-id=linux-cachyos
  protocol: linux
  path: boot():/unchanged/linux-cachyos/vmlinuz
/+Other
  //linux-cachyos
  comment: kernel-id=linux-cachyos
MENU
echo 'TARGET_OS_NAME="BrOS"' >>"$W/rfs/etc/default/limine"
cp "$W/rfs/boot/limine.conf" "$W/stock"
id apply --quiet; id post
menu="$W/rfs/boot/limine.conf"
check "factory order and foreign group isolation" test "$(grep -c '^  //BrOS$' "$menu")|$(grep -c '^  //linux-cachyos$' "$menu")" = '1|1'
check "visible caption, original kernel match and image path" bash -c "grep -q 'comment: Linux 7.3.5-2$' '$menu' && grep -q 'Kernel version: 7.3.5-2-cachyos' '$menu' && grep -q 'unchanged/linux-cachyos/vmlinuz' '$menu'"
id remove --quiet
check "factory order round trip" cmp -s "$menu" "$W/stock"
sed -i 's/kernel-id=linux-cachyos/kernel-id=another-kernel/' "$menu"
cp "$menu" "$W/mismatch"
id apply --quiet
check "unrecognized kernel IDs keep their titles" cmp -s "$menu" "$W/mismatch"
cp "$W/stock" "$menu"
echo 'ENABLE_ENROLL_LIMINE_CONFIG=yes' >>"$W/rfs/etc/default/limine"
FAKE_ENROLL_RC=1 PATH="$W/bin:$PATH" id post >"$W/post-failure" 2>&1; rc=$?
check "failed kernel label enrollment restores exact bytes and fails" bash -c "[ $rc -ne 0 ] && cmp -s '$menu' '$W/stock'"
t_done
