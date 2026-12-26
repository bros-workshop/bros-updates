#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
T_NAME=health
# shellcheck source=core/test/lib.sh
. "$(dirname "$0")/lib.sh"
set -u
t_world health
. "$R/core/lib/hooks.sh"
. "$R/core/lib/doctor-health.sh"
add() { printf '%s %s %s\n' "$@"; }

# Reproduce the mismatch between the repaired terminal/user manager and the
# still-running compositor with isolated real process environments.
mkdir -p "$HOME/.local/bin" "$R/studio/bin" "$W/minimal"
ln -s "$R/bin/bro" "$HOME/.local/bin/bro"
for app in studio toggles hardware; do
    ln -s /usr/bin/true "$R/studio/bin/bro-$app"
done
for tool in cp date mkdir sleep; do ln -s "/usr/bin/$tool" "$W/minimal/$tool"; done
ln -s /usr/bin/true "$W/minimal/uwsm"
cat >"$W/stubs/qs" <<'STUB'
#!/bin/sh
test "$*" = '--version -vv --no-color' || exit 2
echo 'Qt: 6.12.1 (built against 6.12.0)'
STUB
chmod +x "$W/stubs/qs"
correct_path="$HOME/.local/bin:$W/stubs:/usr/bin:/bin"
PATH="$W/minimal" UWSM_WAIT_VARNAMES=WAYLAND_DISPLAY t_fake_hyprland
env PATH="$correct_path" /usr/bin/sleep 60 &
daemon=$!
trap 'kill "$daemon" 2>/dev/null || true; t_kill_hyprland || true' EXIT
cat >"$W/stubs/systemctl" <<EOF
#!/bin/sh
case "\$*" in
    '--user show-environment') printf '%s\\n' 'PATH=$correct_path' ;;
    '--user show -p MainPID --value wayland-wm-app-daemon.service') echo '$daemon' ;;
esac
EOF
export PATH="$correct_path" HYPRBRO_NO_LIVE=0 HYPRBRO_HYPR_SIG="$HSIG"
mkdir -p "$HYPRBRO_STATE/installed"
touch "$HYPRBRO_STATE/installed/studio"

doctor_session >"$W/session"
check "exec: the managed launcher exists" contains "$W/session" '^0 executable'
check "session: the shell can resolve bro" contains "$W/session" '^0 session-path The calling shell can find'
check "session: catches compositor PATH even after repair elsewhere" contains "$W/session" '^1 session-path Hyprland at startup cannot find'
check "session: compares the manager" contains "$W/session" '^0 session-path The systemd user manager can find'
check "session: compares the actual daemon process" contains "$W/session" '^0 session-path The UWSM app daemon can find'
check "session: reports all settings launchers" contains "$W/session" '^0 shortcuts .*Studio, Toggles and Hardware'
check "Qt: reports both mismatched versions" contains "$W/session" '^1 qt .*Qt 6.12.0 and is loading Qt 6.12.1'
sed -i 's/built against 6.12.0/built against 6.12.1/' "$W/stubs/qs"
doctor_qt "$W/stubs/qs" >"$W/qt"
check "Qt: matching patch versions are healthy" contains "$W/qt" '^0 qt .*6.12.1'
doctor_qt /usr/bin/false >"$W/qt"
check "Qt: a broken loader is reported" contains "$W/qt" '^2 qt '
(bro_timeout() { return 124; }; doctor_qt "$W/stubs/qs") >"$W/qt"
check "Qt: a busy PC is not called broken" contains "$W/qt" '^1 qt .*Ask me again'
HYPRBRO_HYPR_SIG=stale doctor_session >"$W/tty" 2>"$W/stderr"
check "session: no running compositor is informational" contains "$W/tty" '^0 session-path No running Hyprland'
check_not "session: stale lock should not produce a shell error" test -s "$W/stderr"
rm "$HOME/.local/bin/bro"
ln -s "$W/missing-bro" "$HOME/.local/bin/bro"
HYPRBRO_NO_LIVE=1 doctor_session >"$W/broken"
check "exec: broken launcher link is detected" contains "$W/broken" '^2 executable'

F="$W/platform"
mkdir -p "$F"/{sys/firmware/efi/efivars,sys/kernel/security,sys/module/module/parameters,etc/default,proc}
efivar="$F/sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c"
printf '\007\000\000\000\001' >"$efivar"
printf 'none [integrity] confidentiality\n' >"$F/sys/kernel/security/lockdown"
printf 'Y\n' >"$F/sys/module/module/parameters/sig_enforce"
doctor_secure_boot "$F" >"$W/secure"
check "Secure Boot: verifies firmware, lockdown and module signature controls" contains "$W/secure" '^0 secure-boot .*lockdown: integrity. Module signatures: enforced'
printf 'N\n' >"$F/sys/module/module/parameters/sig_enforce"
doctor_secure_boot "$F" >"$W/secure"
check "Secure Boot: missing module enforcement is visible" contains "$W/secure" '^1 secure-boot .*Module signatures: off'
printf '\007\000\000\000\000' >"$efivar"
doctor_secure_boot "$F" >"$W/secure"
check "Secure Boot: intentional firmware off is informational" contains "$W/secure" '^0 secure-boot Secure Boot is off'
echo ENABLE_VERIFICATION=yes >"$F/etc/default/limine"
doctor_secure_boot "$F" >"$W/secure"
check "Secure Boot: unexpected firmware off is degraded" contains "$W/secure" '^1 secure-boot .*configured for signed boot'

findmnt() { printf '%s\n' /dev/mapper/fixture; }
lsblk() { printf '%s\n' 'crypt btrfs' 'part crypto_LUKS 2' 'disk'; }
doctor_encryption "$F" >"$W/encryption"
check "encryption: reports LUKS2 for the active root chain" contains "$W/encryption" '^0 encryption .*LUKS2'
lsblk() { printf '%s\n' 'part btrfs' 'disk'; }
doctor_encryption "$F" >"$W/encryption"
check "encryption: unencrypted root is an informational result" contains "$W/encryption" '^0 encryption No LUKS'
echo 'rd.luks.name=12345678=bros-root quiet' >"$F/proc/cmdline"
doctor_encryption "$F" >"$W/encryption"
check "encryption: warns when an expected root mapping cannot be verified" contains "$W/encryption" '^1 encryption Boot requests'
t_done
