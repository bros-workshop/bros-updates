#!/usr/bin/env bash
# Exercise only the sign-in stages in a private root with the original 12.0–12.2 file.
set -euo pipefail
here=$(dirname "$(readlink -f "$0")")
. "$here/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
w=$(mktemp -d "$TMPDIR/transition.XXXXXXXX")
trap 'rm -rf -- "$w"' EXIT
mkdir -p "$w"/{systemd/sddm.service.d,config,boot,lib,backup,state,tools,home/.config/hyprbro}
conf=zz-hyprbro-dropin.conf
legacy=$w/systemd/sddm.service.d/$conf
finish=$w/systemd/plymouth-quit.service.d/$conf
theme=$w/config/$conf
settings=$w/home/.config/hyprbro/dropin.json
printf '{"boot":{"loader":"fixture","initramfs":"fixture"},"session":{"display_manager":"sddm"}}\n' >"$w/home/.config/hyprbro/rig.json"
ln -s /usr/lib/systemd/system/sddm.service "$w/systemd/display-manager.service"
cat >"$w/tools/systemctl" <<'EOF'
#!/bin/sh
[ "$*" = daemon-reload ] || exit 1
EOF
chmod +x "$w/tools/systemctl"
ln -s /usr/bin/true "$w/tools/plymouth-set-default-theme"
apply() {
    bwrap --unshare-all --uid 0 --gid 0 --die-with-parent --ro-bind / / --dev /dev --proc /proc --tmpfs /run \
        --bind "$w" "$w" --bind "$w/systemd" /etc/systemd/system --bind "$w/config" /etc/sddm.conf.d \
        --bind "$w/boot" /boot --bind "$w/lib" /usr/lib/hyprbro --tmpfs /var/tmp --setenv PATH "$w/tools:/usr/bin" \
        --setenv HYPRBRO_USER_HOME "$w/home" --setenv DROPIN_VARLIB "$w/state" --setenv DROPIN_BACKUP "$w/backup" \
        --unsetenv DROPIN_SETTINGS_FILE --unsetenv DROPIN_USER_CONFIG --unsetenv HYPRBRO_DRY_RUN \
        ${OWN_X:+--bind "$w/x11" /etc/X11} \
        "$here/../hooks/install-root" "$@" >"$w/output" 2>&1
}
cat >"$legacy" <<'EOF'
# HyprBro Drop In: hand the Plymouth splash to the greeter without a black flash (the GDM approach).
# Removed by dropin/hooks/install-root --uninstall. To disable by hand: delete this file, systemctl daemon-reload.
[Unit]
# sddm quits plymouth itself (below); if sddm fails, plymouth-quit still runs
Conflicts=plymouth-quit.service
After=plymouth-quit.service rc-local.service plymouth-start.service systemd-user-sessions.service
OnFailure=plymouth-quit.service

[Service]
# let the splash glide into the shared keyframe, then release the display but keep the frame on screen
ExecStartPre=-/usr/bin/plymouth display-message --text=hyprbro:handover
ExecStartPre=-/usr/bin/sleep 0.4
ExecStartPre=-/usr/bin/plymouth deactivate
# quit plymouth (keeping its last frame) once the greeter is up; a transient unit, so an sddm restart can't lose it
ExecStartPost=-/usr/bin/systemd-run --no-block --quiet --on-active=6 --unit=hyprbro-dropin-plymouth-quit /usr/bin/plymouth quit --retain-splash
EOF
cp "$legacy" "$w/old"
cat >"$theme" <<'EOF'
# HyprBro Drop In: SDDM theme (dropin/hooks/install-root writes this file, --uninstall removes it)
[Theme]
Current=hyprbro
[X11]
ServerArguments=-nolisten tcp -background none
EOF
cp "$theme" "$w/old-theme"
echo '{"handover":"retain","plymouth":"verbose"}' >"$settings"
run() { apply "$@" || { cat "$w/output"; exit 1; }; }
run --dry-run --only handover
cmp "$legacy" "$w/old"
cmp "$theme" "$w/old-theme"
run --skip limine,plymouth,greeter,handover
[[ ! -e $legacy && ! -e $finish ]]
cmp "$w/old" "$w"/backup/*/sddm-retired.conf
cmp "$w/old-theme" "$w"/backup/*/sddm-theme-retired.conf
head -3 "$w/old-theme" | cmp - "$theme"
run --only handover
[[ ! -e $legacy ]]
# Standard still clears the old picture Intel's driver keeps.
standard() { grep -q '^ExecStartPre=-/usr/bin/timeout .*i915drmfb.*sign-in/recovery.py.$' "$finish" && ! grep -Eq '^ExecStart=|handover|sleep|^Conflicts=' "$finish"; }
standard
check=bros-sign-in.service
cmp "$w/systemd/$check" "$here/../lib/$check"
[[ $(readlink "$w/systemd/graphical.target.wants/$check") == "../$check" ]]
cmp "$w/lib/sign-in/signin_check.py" "$here/../lib/signin_check.py"
cmp "$w/lib/sign-in/recovery.py" "$here/../lib/recovery.py"
cmp "$w/lib/sign-in/boot_target.py" "$here/../lib/boot_target.py"
# A USB dock's displays arrive while the sign-in screen is up. Its own Xorg leaves them alone.
cmp "$w/lib/sign-in/sign-in-displays.conf" "$here/../lib/sign-in-displays.conf"
displays=$w/config/05-bros-displays.conf
grep -Fxq 'ServerArguments=-nolisten tcp -config /usr/lib/hyprbro/sign-in/sign-in-displays.conf' "$displays"
# Someone's own xorg.conf still decides how sign-in looks, and their edits to our setting's name stay.
mkdir -p "$w/x11"
touch "$w/x11/xorg.conf"
OWN_X=1 run --only handover
[[ ! -e $displays ]]
echo '[X11]' >"$displays"
run --only handover
[[ $(<"$displays") == '[X11]' ]]
unlink "$displays"
run --only handover
[[ -s $displays ]]
echo '{"handover":"finish","plymouth":"verbose"}' >"$settings"
run --only handover
[[ ! -e $legacy && -s $finish ]]
grep -q '^ExecStartPre=-/usr/bin/timeout .*hyprbro:handover' "$finish"
! grep -Eq '^ExecStart=|retain-splash|deactivate|^Conflicts=' "$finish"
grep -q 'i915drmfb.*sign-in/recovery.py & /usr/bin/sleep 0.4; wait; }' "$finish"
cp "$finish" "$w/valid"
run --only handover
cmp "$w/valid" "$finish"
# The one from before it cleared the old picture: replaced by an update, and still ours to remove.
sed 's#{ /usr/bin/grep.*recovery.py & \(.*0.4\); wait; }#\1#' "$w/valid" >"$w/before"
grep -Fxq "ExecStartPre=-/usr/bin/timeout -k 0.2s 1s /usr/bin/sh -c '/usr/bin/plymouth display-message --text=hyprbro:handover && /usr/bin/sleep 0.4'" "$w/before"
cp "$w/before" "$finish"
run --only handover
cmp "$w/valid" "$finish"
cp "$w/before" "$finish"
run --uninstall --only handover
[[ ! -e $finish ]]
run --only handover
cmp "$w/valid" "$finish"
echo '# personal' >>"$finish"
if apply --uninstall --only handover; then echo "removed edited file"; exit 1; fi
grep -q personal "$finish"
cp "$w/valid" "$finish"
echo '{"handover":"finish","plymouth":"off"}' >"$settings"
run --only handover
[[ ! -e $finish ]]
echo '{"handover":"finish","greeter":false}' >"$settings"
run --only handover
standard
echo '{"handover":"finish"}' >"$settings"
run --only handover
run --uninstall --only handover
[[ ! -e $finish && ! -e $legacy && ! -e $w/systemd/$check && ! -e $w/lib/sign-in && ! -e $displays ]]
[[ ! -L $w/systemd/graphical.target.wants/$check ]]
ln -s "$w/old" "$legacy"
if apply --only handover; then echo "accepted symlink"; exit 1; fi
[[ -L $legacy && -s $w/old ]]
unlink "$legacy"
echo '# local' >"$legacy"
if apply --only handover; then echo "accepted unrecognized override"; exit 1; fi
grep -q local "$legacy"
echo "Sign-in transition upgrade, partial apply, timing, uninstall and local changes passed."
