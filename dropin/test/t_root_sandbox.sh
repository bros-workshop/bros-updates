#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# t_root_sandbox.sh [WORKDIR] — run dropin/hooks/install-root for real, as "root" inside a bwrap user
# namespace, against scratch copies of every system path it writes:
#   /boot (fixture limine.conf + whatever limine-mkinitcpio adds), /etc/plymouth, /usr/share/plymouth/themes,
#   /usr/share/sddm/themes, /etc/sddm.conf.d, /etc/systemd/system, /var/lib/hyprbro, /tmp, /var/tmp
# The real tools run inside (plymouth-set-default-theme, limine-mkinitcpio → mkinitcpio + limine-entry-tool).
# The host's real files are bind-mounted read-only or hidden; nothing outside WORKDIR can change.
# Test-only shim: `findmnt` reports vfat for /boot (limine's FAT32 check; the scratch dir is on btrfs).
# The fixture includes a nested boot entry tree, a third-party wallpaper and old initramfs images
# for two other splash themes in the simulated ESP.
# Then: install → check → `--only limine,plymouth` again (greeter already installed: must be a no-op) →
# uninstall → compare with the originals. FIXTURE=<limine.conf> picks another fixture.
set -uo pipefail
here=$(dirname "$(readlink -f "$0")")
dropin=$(dirname "$here")
W=${1:-${TMPDIR:-/var/tmp}/dropin-root-sandbox}
mkdir -p "$W"; W=$(readlink -f "$W")
rm -rf "$W/root"; mkdir -p "$W/root"/{boot,etc_plymouth,plythemes,sddmthemes,sddmconf,systemd,lib,varlib,tmp,vartmp,shim,home}
R=$W/root
mid=0123456789abcdef0123456789abcdef
printf '%s\n' "$mid" > "$R/machine-id"
cp -- "${FIXTURE:-$here/fixtures/real-cachyos-limine.conf}" "$R/boot/limine.conf"
# the rest of a real-shaped ESP: a third-party wallpaper and limine-snapper-sync's history with old splash themes
printf 'not-really-a-png\n' > "$R/boot/limine-splash.png"
mkdir -p "$R/boot/$mid/limine_history"
mk_fake_img() { # THEME OUT: a tiny valid zstd cpio initramfs whose plymouthd.conf names THEME
    local d; d=$(mktemp -d "$W/img.XXXX"); mkdir -p "$d/etc/plymouth"
    printf '[Daemon]\nTheme=%s\n' "$1" > "$d/etc/plymouth/plymouthd.conf"
    (cd "$d" && bsdtar --format newc -cf - etc) | zstd -q -c > "$2"; rm -rf "$d"
}
mk_fake_img cachyos-bootanimation "$R/boot/$mid/limine_history/initramfs_sha256_11112222"
mk_fake_img abstract_ring_alt "$R/boot/$mid/limine_history/initramfs_sha256_33334444"
printf '{}\n' > "$R/boot/$mid/limine_history/snapshots.json"
# current kernels' images as limine-mkinitcpio left them before the install (what the backup must keep)
for k in $(pacman -Qqo /usr/lib/modules/*/modules.builtin 2>/dev/null); do
    mkdir -p "$R/boot/$mid/$k"; mk_fake_img spinner "$R/boot/$mid/$k/initramfs"
done
hist() { (cd "$R/boot/$mid/limine_history" && sha256sum ./*); }
hist > "$W/history.sha"
# the desktop user's side, scratch too: a deck, and a `bro dropin shuffle orbit,verbose` override in
# ~/.config/hyprbro/dropin.json that root must honor (and hash) like the user's doctor does
U=$R/home/bro
mkdir -p "$U/.local/state/hyprbro" "$U/.config/hyprbro"
printf '{"name":"sandbox","palette":{"bg":"#0b0d12"},"dropin":{"plymouth":"shuffle"}}\n' > "$U/.local/state/hyprbro/deck.json"
printf '{"rotation":["orbit","verbose"]}\n' > "$U/.config/hyprbro/dropin.json"
# plymouthd.conf from a fixture (CachyOS's shape, theme = plymouth's own "spinner"), never the live file: the
# dev machine's /etc/plymouth may already name hyprbro
cp "$here/fixtures/plymouthd.conf" "$R/etc_plymouth/plymouthd.conf"
# Plymouth uses the installed distro's spinner assets when restoring the fixture.
for theme in spinner text details; do
    if [ -d "/usr/share/plymouth/themes/$theme" ]; then
        cp -a -- "/usr/share/plymouth/themes/$theme" "$R/plythemes/$theme"
    fi
done
mkdir -p "$R/sddmthemes/fixture"
printf '[SddmGreeterTheme]\nName=Fixture\n' > "$R/sddmthemes/fixture/metadata.desktop"
printf '[General]\nDisplayServer=wayland\n' > "$R/sddmconf/10-fixture.conf"
ln -s /usr/lib/systemd/system/sddm.service "$R/systemd/display-manager.service"
mkdir -p "$R/systemd/sddm.service.d"
printf '[Service]\nEnvironment=DROPIN_FIXTURE=1\n' > "$R/systemd/sddm.service.d/10-fixture.conf"
cat > "$R/shim/findmnt" <<'EOF'
#!/bin/sh
# test shim: the scratch ESP is a bind mount, tell limine's check it is FAT
for a in "$@"; do [ "$a" = /boot ] && { echo vfat; exit 0; }; done
exec /usr/bin/findmnt "$@"
EOF
chmod +x "$R/shim/findmnt"
# test shim: the startup partition check needs a real FAT partition beside the system one. It has its own tests
# (core/test/test_boot_identity.py); here a stand-in that agrees is bound over it, and over the one this PC may have
# installed, which its own limine hook runs.
: > "$R/shim/boot_identity.py"
installed=()
[ -f /usr/local/lib/hyprbro/boot_identity.py ] &&
    installed=(--ro-bind "$R/shim/boot_identity.py" /usr/local/lib/hyprbro/boot_identity.py)
# test shim: /usr/bin/mount.nfs is setuid and unreadable to us, so mkinitcpio's filesystems hook could not copy
# it inside the namespace; a stand-in file is bind-mounted over it for the test only
printf '#!/bin/sh\nexit 1\n' > "$R/shim/mount.nfs"; chmod +x "$R/shim/mount.nfs"
# test shim: uid 0 inside a user namespace cannot chown to the host's (unmapped) root, so mkinitcpio's
# `cp --preserve=mode,ownership` would fail; a wrapper bound over /usr/bin/cp drops ownership preservation
# (mkinitcpio resets PATH, so a PATH shim would not reach it). Real root has no such problem.
cp /usr/bin/cp "$R/shim/cp.real"
sed "/testguard\.sh/d; s#@CPREAL@#$R/shim/cp.real#" "$here/shim-cp-wrapper.sh" > "$R/shim/cp-wrapper"; chmod +x "$R/shim/cp-wrapper"
snap() { # what install-root may touch, as a comparable listing
    (cd "$R" && find boot etc_plymouth plythemes sddmthemes sddmconf systemd/sddm.service.d -type f \
        -not -path 'boot/'"$mid"'/*' -print0 2>/dev/null | sort -z | xargs -0 sha256sum)
}
snap > "$W/before.sha"
box() {
    bwrap --unshare-all --unshare-user --uid 0 --gid 0 --die-with-parent \
        --ro-bind / / --dev /dev --proc /proc --tmpfs /run --ro-bind "$R/machine-id" /etc/machine-id \
        --bind "$R/boot" /boot --bind "$R/etc_plymouth" /etc/plymouth \
        --bind "$R/plythemes" /usr/share/plymouth/themes --bind "$R/sddmthemes" /usr/share/sddm/themes \
        --bind "$R/sddmconf" /etc/sddm.conf.d --bind "$R/systemd" /etc/systemd/system --bind "$R/lib" /usr/lib/hyprbro \
        --ro-bind "$R/shim/mount.nfs" /usr/bin/mount.nfs --ro-bind "$R/shim/cp-wrapper" /usr/bin/cp \
        --ro-bind "$R/shim/boot_identity.py" "$(dirname "$dropin")/core/lib/boot_identity.py" "${installed[@]}" \
        --bind "$R/tmp" /tmp --bind "$R/vartmp" /var/tmp --bind "$W" "$W" \
        --setenv DROPIN_VARLIB "$R/varlib/hyprbro/dropin" --setenv DROPIN_BACKUP "$R/varlib/hyprbro/backup/dropin" \
        --setenv PATH "$R/shim:/usr/local/sbin:/usr/local/bin:/usr/bin" \
        --setenv HYPRBRO_ROOT "$(dirname "$dropin")" --setenv HYPRBRO_USER "$(id -un)" --setenv HYPRBRO_USER_HOME "$U" --unsetenv XDG_CONFIG_HOME --unsetenv HYPRBRO_CONFIG --setenv TMPDIR /usr \
        "$@"
}
fails=0
ok() { echo "ok   $*"; }
bad() { echo "FAIL $*"; fails=$((fails + 1)); }

echo "--- install"
box "$dropin/hooks/install-root" > "$W/install1.log" 2>&1; rc=$?
sed 's/^/    /' "$W/install1.log" | tail -45
[ $rc = 0 ] && ok "install-root exit 0" || bad "install-root exit $rc"
grep -q 'smoke test in the installed Plymouth engine: ok' "$W/install1.log" && ok "the splash was tried in the real engine first" ||
    bad "the splash check did not run"
# TMPDIR is set to /usr above (exists, read-only), like an inherited TMPDIR root cannot write to
grep -q 'Failed to create temporary working directory' "$W/install1.log" && bad "unwritable TMPDIR reached mkinitcpio" ||
    ok "unwritable inherited TMPDIR: install-root fell back to /var/tmp"
grep -q '^Theme=hyprbro' "$R/etc_plymouth/plymouthd.conf" && ok "plymouthd.conf names hyprbro" || bad "plymouthd.conf"
image=$(find "$R/boot/$mid" -name 'initramfs*' -not -path '*limine_history*' | head -1)
mkdir -p "$W/image" && (cd "$W/image" && lsinitcpio --cpio -x "$image" etc/plymouth/plymouthd.conf >/dev/null 2>&1)
sed -n '/^\[Daemon\]$/,/^#/p' "$R/etc_plymouth/plymouthd.conf" | grep -Fxq UseSimpledrm=1 &&
    [ "$(grep -c UseSimpledrm "$R/etc_plymouth/plymouthd.conf")" = 1 ] &&
    grep -q '^# Administrator customizations' "$R/etc_plymouth/plymouthd.conf" &&
    cmp -s "$W/image/etc/plymouth/plymouthd.conf" "$R/etc_plymouth/plymouthd.conf" &&
    ok "the splash may use the firmware's screen, in the start image too, and the rest of the file is still there" || bad "early splash"
grep -q '^# >>> hyprbro dropin' "$R/boot/limine.conf" && ok "limine.conf has the managed block after the rebuild" || bad "block missing"
[ -f "$R/boot/hyprbro/dropin-wallpaper.png" ] && ok "wallpaper on the ESP" || bad "wallpaper missing"
fh=$(b2sum "$R/boot/hyprbro/dropin-font.bin" 2>/dev/null | cut -d' ' -f1)
[ -n "$fh" ] && grep -q "^term_font: boot():/hyprbro/dropin-font.bin#$fh\$" "$R/boot/limine.conf" && [ -s "$R/boot/hyprbro/dropin-font-OFL.txt" ] &&
    [ "$(stat -c %s "$R/boot/hyprbro/dropin-font.bin")" = 4096 ] &&
    ok "house font on the ESP (4096 bytes, its OFL next to it), limine.conf names it with the right BLAKE2b" || bad "house font"
looks_ok() { # every picture of the drawn menu is there with the checksum the menu gives, and no other is
    local n=0 name sum
    while IFS='#' read -r name sum; do
        n=$((n + 1)); name=${name#bros_look: boot():/}
        [ "$(b2sum "$R/boot/$name" 2>/dev/null | cut -d' ' -f1)" = "$sum" ] || return 1
    done < <(grep '^bros_look: ' "$R/boot/limine.conf")
    [ "$n" = "$1" ] && [ "$(find "$R/boot/hyprbro" -name 'look-*' | wc -l)" = "$1" ]
}
n_looks=$(grep -c '^bros_look: ' "$R/boot/limine.conf")
[ "$n_looks" -ge 1 ] && looks_ok "$n_looks" && ! grep -q '@' <(grep '^bros_look' "$R/boot/limine.conf") &&
    grep -q 'Inter Project Authors' "$R/boot/hyprbro/dropin-font-OFL.txt" &&
    ok "the drawn menu's $n_looks pictures on the ESP with the right BLAKE2b, and the letters' license" || bad "drawn menu"
grep -q '^term_background: ff' "$R/boot/limine.conf" && ok "terminal background fully transparent (the scene shows as drawn)" || bad "term_background"
python3 "$dropin/lib/limineconf.py" check "$R/boot/limine.conf" > "$W/check.json" && ok "limine.conf parses" || bad "limine.conf check"
grep -c '"/' "$W/check.json" | xargs -I{} echo "     entries now: {}"
[ -f "$R/sddmconf/zz-hyprbro-dropin.conf" ] && ok "sddm conf written" || bad "sddm conf"
[ -x "$R/lib/bros-signin" ] && cmp -s "$R/lib/bros-signin" "$dropin/lib/bros_signin.py" &&
    ok "sign-in helper installed" || bad "sign-in helper"
[ -d "$R/sddmthemes/hyprbro" ] && ok "sddm theme installed" || bad "sddm theme"
[ -f "$R/varlib/hyprbro/backup/dropin/original/plymouthd.conf" ] && ok "original plymouthd.conf saved" || bad "original plymouthd.conf"
[ -f "$R/varlib/hyprbro/backup/dropin/original/limine.conf" ] && ok "original limine.conf saved" || bad "original limine.conf"
grep -q -E '^   limine: +ok$' "$W/install1.log" && grep -q -E '^   plymouth: +ok$' "$W/install1.log" && grep -q -E '^   greeter: +ok$' "$W/install1.log" &&
    ok "stage results: limine ok, plymouth ok, greeter ok" || bad "stage results: $(grep -E '^   (limine|plymouth|greeter|handover):' "$W/install1.log" | tr -s ' ' | tr '\n' ';')"
want_hash=$(env -i PATH=/usr/bin HOME="$U" HYPRBRO_CONFIG="$U/.config/hyprbro" \
    python3 -I "$dropin/lib/dropin_common.py" boot-hash "$U/.local/state/hyprbro/deck.json" "$U/.config/hyprbro/rig.json")
have_hash=$(jq -r .boot_hash "$R/varlib/hyprbro/dropin/installed.json" 2>/dev/null)
[ -n "$want_hash" ] && [ "$have_hash" = "$want_hash" ] && ok "recorded boot_hash = the user's (doctor will say current): $have_hash" ||
    bad "boot_hash: root recorded '$have_hash', the user computes '$want_hash'"
s=$R/plythemes/hyprbro/hyprbro.script
grep -q '^cfg.n_rotation = 2;' "$s" && grep -q 'cfg.rotation\[1\] = "verbose";' "$s" &&
    ok "the user's dropin.json rotation (orbit, verbose) is what the splash shuffles" || bad "user rotation not honored"
metrics_unit="$R/systemd/hyprbro-boot-metrics.service"
metrics_link="$R/systemd/sysinit.target.wants/hyprbro-boot-metrics.service"
metrics_target=../hyprbro-boot-metrics.service
cmp -s "$metrics_unit" "$dropin/plymouth/hyprbro-boot-metrics.service" &&
    [ "$(readlink "$metrics_link")" = "$metrics_target" ] && [ -x "$R/plythemes/hyprbro/boot-metrics" ] &&
    ok "Verbose shuffle installs the collector, unit, and sysinit link" || bad "metrics installation"
grep -q 'limine_history: 2 older images' "$W/install1.log" && ok "limine_history images listed as information, not checked" || bad "history not reported"
grep -q '^comment: machine-id=' "$R/boot/limine.conf" && [ "$(grep -m1 -A1 '^comment: machine-id=' "$R/boot/limine.conf" | tail -1)" = "/+CachyOS" ] &&
    ok "global 'comment: machine-id=...' still active, still right above /+CachyOS" || bad "machine-id comment moved or lost"
grep -q '^#hyprbro-dropin-was# wallpaper: boot():/limine-splash.png$' "$R/boot/limine.conf" && grep -q 'conflict with the block' "$W/install1.log" &&
    ok "third-party theme lines reported as conflicts and commented out" || bad "conflicts not handled"
[ -z "$(find "$R/varlib/hyprbro/backup/dropin/original/initramfs" -name '*limine_history*' 2>/dev/null)" ] && ok "no history images copied into the backup" || bad "history images were backed up"
nk=$(pacman -Qqo /usr/lib/modules/*/modules.builtin 2>/dev/null | wc -l)
nb=$(find "$R/varlib/hyprbro/backup/dropin/original/initramfs" -name "${mid}_*_initramfs" 2>/dev/null | wc -l)
[ "$nk" -gt 0 ] && [ "$nb" = "$nk" ] && ok "pre-install images of all $nk kernels backed up" || bad "kernel image backups: $nb of $nk"

echo "--- --only limine,plymouth again, greeter already installed (must be a no-op for the initramfs)"
box "$dropin/hooks/install-root" --only limine,plymouth > "$W/install2.log" 2>&1; rc=$?
[ $rc = 0 ] && ok "second run exit 0" || bad "second run exit $rc"
grep -q -E '^   greeter: +not run' "$W/install2.log" && ok "greeter left alone by --only" || bad "greeter result on --only"
grep -q 'no initramfs rebuild needed' "$W/install2.log" && ok "second run skipped the rebuild" || bad "second run rebuilt"
grep -q 'already up to date' "$W/install2.log" && ok "limine.conf unchanged on the second run" || bad "limine.conf rewritten on the second run"

echo "--- the early splash: added when it is missing, never over someone's choice, not with an encrypted drive"
cp -- "$R/etc_plymouth/plymouthd.conf" "$W/ours.conf"
cp -a -- /etc/mkinitcpio.conf.d "$W/hooks.d"
printf 'HOOKS+=(sd-encrypt)\n' > "$W/hooks.d/zz-encrypted.conf"
early() { box "$@" "$dropin/hooks/install-root" --dry-run --only plymouth > "$W/early.log" 2>&1; }
sed -i '/UseSimpledrm/d' "$R/etc_plymouth/plymouthd.conf"
early env && grep -q 'would run: sed .*UseSimpledrm=1' "$W/early.log" && grep -q 'would run: limine-mkinitcpio' "$W/early.log" &&
    ok "an unchanged splash still gets it, with a new start image" || bad "early splash on an update"
early --ro-bind "$W/hooks.d" /etc/mkinitcpio.conf.d && grep -q 'no initramfs rebuild needed' "$W/early.log" &&
    ok "an encrypted drive keeps the screen it had" || bad "early splash on an encrypted drive"
sed 's/UseSimpledrm=1/UseSimpledrm=0/' "$W/ours.conf" > "$R/etc_plymouth/plymouthd.conf"
early env && grep -q 'no initramfs rebuild needed' "$W/early.log" && ok "someone's own choice stays" || bad "early splash over a choice"
cp -- "$W/ours.conf" "$R/etc_plymouth/plymouthd.conf"

echo "--- another screen: its own pictures, none of the last one's"
printf '{"boot_panel":{"width":1024,"height":768}}\n' > "$U/.config/hyprbro/rig.json"
box "$dropin/hooks/install-root" --only limine > "$W/screen.log" 2>&1; rc=$?
rm -- "$U/.config/hyprbro/rig.json"
[ $rc = 0 ] && looks_ok 2 && [ -f "$R/boot/hyprbro/look-1024x768.gz" ] && ok "only 1024x768 and 800x600 are left" ||
    bad "pictures after another screen: exit $rc, $(find "$R/boot/hyprbro" -name 'look-*' -printf '%f ')"

echo "--- a splash the engine cannot read stays out"
theme() { (cd "$R/plythemes/hyprbro" && find . -type f -print0 | sort -z | xargs -0 sha256sum); }
theme > "$W/theme.sha"
sed '40s/^/fun broken( { /' "$dropin/plymouth/hyprbro.script.in" > "$W/broken.script.in"
box --ro-bind "$W/broken.script.in" "$dropin/plymouth/hyprbro.script.in" \
    "$dropin/hooks/install-root" --only plymouth > "$W/broken-splash.log" 2>&1; rc=$?
[ "$rc" -ne 0 ] && grep -q 'the splash draws nothing' "$W/broken-splash.log" && theme | cmp -s - "$W/theme.sha" &&
    ok "the splash from before is still there" || bad "broken splash protection"
echo "--- repair missing metrics link without rebuilding"
rm -f -- "$metrics_link"
box "$dropin/hooks/install-root" --only plymouth > "$W/metrics-repair.log" 2>&1; rc=$?
[ $rc = 0 ] && [ "$(readlink "$metrics_link")" = "$metrics_target" ] &&
    grep -q 'no initramfs rebuild needed' "$W/metrics-repair.log" &&
    ok "retry repairs the link without rebuilding" || bad "metrics retry"
echo "--- protect foreign metrics files"
cp -- "$metrics_unit" "$W/ours.service"
printf '[Unit]\nDescription=Foreign metrics fixture\n' > "$W/foreign.service"
cp -- "$W/foreign.service" "$metrics_unit"
box "$dropin/hooks/install-root" --only plymouth > "$W/metrics-foreign-unit.log" 2>&1; rc=$?
[ "$rc" -ne 0 ] && cmp -s "$metrics_unit" "$W/foreign.service" &&
    [ "$(readlink "$metrics_link")" = "$metrics_target" ] &&
    grep -q 'will not replace a foreign unit at' "$W/metrics-foreign-unit.log" &&
    ok "foreign service and its link preserved" || bad "foreign service protection"
cp -- "$W/ours.service" "$metrics_unit"
rm -- "$metrics_link"
ln -s ../foreign.service "$metrics_link"
box "$dropin/hooks/install-root" --only plymouth > "$W/metrics-foreign-link.log" 2>&1; rc=$?
[ "$rc" -ne 0 ] && [ "$(readlink "$metrics_link")" = ../foreign.service ] &&
    cmp -s "$metrics_unit" "$W/ours.service" &&
    grep -q 'will not replace a foreign unit link at' "$W/metrics-foreign-link.log" &&
    ok "foreign link and the current service preserved" || bad "foreign link protection"
rm -- "$metrics_link"
ln -s "$metrics_target" "$metrics_link"

echo "--- disable the BrOS splash, sign-in theme, and boot menu artwork"
printf '%s\n' '{"plymouth":"off","greeter":false,"limine":{"wallpaper":false}}' > "$W/disabled.json"
box env DROPIN_SETTINGS_FILE="$W/disabled.json" "$dropin/hooks/install-root" > "$W/disabled.log" 2>&1; rc=$?
[ $rc = 0 ] && ok "disabled options applied" || bad "disabling boot options exited $rc"
grep -q '^Theme=spinner' "$R/etc_plymouth/plymouthd.conf" && [ ! -e "$R/plythemes/hyprbro" ] &&
    ok "Off restores the prior system splash" || bad "BrOS splash remained active"
[ ! -e "$metrics_unit" ] && [ ! -L "$metrics_link" ] &&
    ok "Off removes the metrics unit and link" || bad "metrics service still installed"
[ ! -e "$R/sddmconf/zz-hyprbro-dropin.conf" ] && [ ! -e "$R/sddmthemes/hyprbro" ] &&
    ok "Off restores the prior sign-in theme" || bad "BrOS sign-in theme remained active"
[ "$(magick identify -format '%wx%h' "$R/boot/hyprbro/dropin-wallpaper.png")" = 1x1 ] &&
    ok "Off replaces the boot menu artwork with its background color" || bad "boot menu still uses the artwork"
looks_ok 0 && ok "Off leaves the text menu, without the drawn one's pictures" || bad "drawn menu still there"

echo "--- uninstall"
box "$dropin/hooks/install-root" --uninstall > "$W/uninstall.log" 2>&1; rc=$?
sed 's/^/    /' "$W/uninstall.log" | tail -20
[ $rc = 0 ] && ok "uninstall exit 0" || bad "uninstall exit $rc"
[ ! -e "$metrics_unit" ] && [ ! -L "$metrics_link" ] &&
    ok "uninstall leaves no metrics unit or link" || bad "metrics left after uninstall"
snap > "$W/after.sha"
# limine.conf: its kernel entries are rewritten by limine-mkinitcpio (checked separately below);
# limine.conf.old: limine-entry-tool's own rolling backup, written whenever it updates entries
skip='  boot/limine\.conf(\.old)?$'
if diff <(grep -v -E "$skip" "$W/before.sha") <(grep -v -E "$skip" "$W/after.sha") > "$W/diff.txt"; then
    ok "every file install-root touched (except limine.conf entries, see next) is back byte-for-byte"
else
    bad "files differ after uninstall:"; sed 's/^/    /' "$W/diff.txt" | head -20
fi
# limine.conf: header must be the original; entries are limine-mkinitcpio's (it rewrote the kernel entries)
orig_hdr=$(awk '/^[ \t]*\//{exit} {print}' "$R/varlib/hyprbro/backup/dropin/original/limine.conf")
now_hdr=$(awk '/^[ \t]*\//{exit} {print}' "$R/boot/limine.conf")
[ "$orig_hdr" = "$now_hdr" ] && ok "limine.conf header is the original again" || bad "limine.conf header differs"
grep -q 'hyprbro' "$R/boot/limine.conf" && bad "hyprbro still mentioned in limine.conf" || ok "no trace of hyprbro in limine.conf"
[ -e "$R/boot/hyprbro/dropin-wallpaper.png" ] && bad "wallpaper left on the ESP" || ok "wallpaper removed"
[ -e "$R/boot/hyprbro/dropin-font.bin" ] || [ -e "$R/boot/hyprbro/dropin-font-OFL.txt" ] && bad "font left on the ESP" || ok "font and its license removed"
[ -z "$(find "$R/boot" -name 'look-*')" ] && ok "the drawn menu's pictures removed" || bad "drawn menu left on the ESP"
cmp -s "$here/fixtures/plymouthd.conf" "$R/etc_plymouth/plymouthd.conf" && [ ! -e "$R/etc_plymouth/plymouthd.confe" ] &&
    ok "plymouthd.conf is the fixture again (Theme=spinner), no plymouthd.confe left" || bad "plymouth config not restored"
hist | diff -q - "$W/history.sha" >/dev/null && ok "limine_history untouched through install, re-run and uninstall" || bad "limine_history changed"
echo "--- preserve foreign metrics files on uninstall"
cp -- "$W/foreign.service" "$metrics_unit"
ln -s "$metrics_target" "$metrics_link"
box "$dropin/hooks/install-root" --only plymouth --uninstall > "$W/uninstall-foreign-metrics.log" 2>&1; rc=$?
[ "$rc" = 0 ] && cmp -s "$metrics_unit" "$W/foreign.service" &&
    [ "$(readlink "$metrics_link")" = "$metrics_target" ] &&
    ok "uninstall preserves the foreign unit and the link that points to it" || bad "foreign uninstall protection"
rm -- "$metrics_link" "$metrics_unit"
echo "$fails failure(s); logs in $W"
exit $fails
