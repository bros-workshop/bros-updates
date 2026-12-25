#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Exercise the real greeter stage with SDDM diagnostic fixtures and a disposable root.
set -eu
dropin=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d "${TMPDIR:-/var/tmp}/dropin-greeter.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$work"/{bin,helpers,etc,home/.local/state/hyprbro,home/.config/hyprbro,themes}
echo 'root:x:0:0:root:/root:/bin/bash' >"$work/etc/passwd"
echo 'root:x:0:' >"$work/etc/group"
printf 'rider:x:1001:1001:Rider:/home/rider:/bin/bash\nother:x:1002:1002:Other:/home/other:/bin/bash\n' >>"$work/etc/passwd"
echo quiet >"$work/cmdline"
# Empty sandbox ESP. The full hook must run to exercise completion stamps.
printf 'from pathlib import Path\nassert not any(Path("/boot").iterdir())\n' >"$work/boot_identity.py"
cat >"$work/home/.config/hyprbro/rig.json" <<'JSON'
{"boot":{"loader":"grub","initramfs":"none"},"session":{"display_manager":"sddm"}}
JSON
cat >"$work/home/.local/state/hyprbro/deck.json" <<'JSON'
{"dropin":{"greeter":true}}
JSON
cat >"$work/bin/fixture-python" <<'SH'
#!/usr/bin/env bash
if [[ $1 == */greeter/gen_greeter.py ]]; then
    mkdir -p "$2"
    echo 'fixture theme' >"$2/Main.qml"
    echo 'fixture; page: fixture'
else
    exec python3 "$@"
fi
SH
cat >"$work/bin/sddm-greeter-qt6" <<'SH'
#!/usr/bin/env bash
test "$1 $2" = '--test-mode --theme' || exit 2
test -r "$3/Main.qml" || exit 3
touch /fixture/probe-ran
sed "s|THEME|$3|g" /fixture/probe.log
exit "${FIXTURE_STATUS}"
SH
chmod +x "$work/bin/"*

apply() {
    local status=${1:-124}
    bwrap --unshare-all --uid 0 --gid 0 --die-with-parent --clearenv \
        --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib /lib64 \
        --bind "$work/helpers" /usr/lib/hyprbro --tmpfs /usr/share --bind "$work/themes" /usr/share/sddm/themes \
        --bind "$work/etc" /etc --dir /boot --tmpfs /var/tmp --proc /proc --dev /dev \
        --ro-bind "$work/cmdline" /proc/cmdline --new-session \
        --ro-bind "$dropin" /src/dropin --bind "$work" /fixture \
        --ro-bind "$work/boot_identity.py" /src/core/lib/boot_identity.py \
        --ro-bind "$dropin/../core/lib/root_guard.py" /src/core/lib/root_guard.py --remount-ro / \
        --setenv PATH /fixture/bin:/usr/bin --setenv HOME /fixture/home --setenv HYPRBRO_USER test \
        --setenv HYPRBRO_USER_HOME /fixture/home --setenv DROPIN_VARLIB /fixture/varlib \
        --setenv DROPIN_BACKUP /fixture/backup --setenv BROS_VERIFIED_SYSTEM_INSTALL 1 \
        --setenv FIXTURE_STATUS "$status" --setenv PYTHON /fixture/bin/fixture-python \
        /src/dropin/hooks/install-root >"$work/apply.log" 2>&1
}

main='Loading file://THEME/Main.qml...'
view='Adding view for "" QRect(0,0 800x800)'
warn='file://THEME/Main.qml:386:13: QML Text: Binding loop detected for property "font.letterSpacing":'
at='file://THEME/Main.qml:394:17'
conf="$work/etc/sddm.conf.d/zz-hyprbro-dropin.conf"
theme="$work/themes/hyprbro/Main.qml"

cat >"$work/probe.log" <<LOG
$main
$warn
$at
file://THEME/Main.qml:2:32: QML Connections: Implicitly defined onFoo properties in Connections are deprecated.
file://THEME/Main.qml:3:1: QML Image: Cannot open: file:///usr/share/sddm/faces/test.face.icon
$view
LOG
apply || { cat "$work/apply.log"; exit 1; }
grep -q '^Current=hyprbro$' "$conf"
grep -q '^fixture theme$' "$theme"
jq -e '.boot_hash | type == "string"' "$work/varlib/installed.json" >/dev/null
echo 'PASS warning-only theme installed (binding loop and location, deprecation, missing face)'
# The real installed helper runs against only the fixture account database and /etc.
signin() {
    bwrap --unshare-all --uid 0 --gid 0 --die-with-parent --clearenv \
        --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib /lib64 \
        --tmpfs /usr/lib/sddm/sddm.conf.d --bind "$work/etc" /etc --proc /proc --dev /dev \
        --ro-bind "$work/helpers" /usr/lib/hyprbro --setenv "$1" "$2" \
        /usr/lib/hyprbro/bros-signin set "$3"
}
auto="$work/etc/sddm.conf.d/90-bros-autologin.conf"
printf '[Autologin]\nUser=rider\nSession=hyprland-uwsm.desktop\nRelogin=false\n' >"$work/expected"
cmp "$work/helpers/bros-signin" "$dropin/lib/bros_signin.py"
test ! -e "$auto"
if signin USER rider off; then exit 1; fi
signin PKEXEC_UID 1001 off
cmp "$auto" "$work/expected"
test "$(stat -c %a "$auto")" = 644
if signin SUDO_UID 1002 off || signin PKEXEC_UID 1002 on; then exit 1; fi
cmp "$auto" "$work/expected"
echo 'previous theme' >"$theme"

reject() {
    local label=$1 status=$2
    shift 2
    printf '%s\n' "$@" >"$work/probe.log"
    apply "$status" || { cat "$work/apply.log"; exit 1; }
    grep -Fq 'deferred (keeping existing sign-in)' "$work/apply.log" || { cat "$work/apply.log"; exit 1; }
    grep -q '^previous theme$' "$theme"
    grep -q '^Current=hyprbro$' "$conf"
    jq -e '.boot_hash == null' "$work/varlib/installed.json" >/dev/null
    echo "PASS rejected $label and preserved installed theme without failing the hook"
}
reject 'syntax error mixed with a warning' 124 "$main" "$warn" "$at" 'file://THEME/Glass.qml:42:11: Expected token' "$view"
reject 'unavailable type' 124 "$main" 'file://THEME/Main.qml:2:1: MissingType is not a type' "$view"
reject 'runtime type error' 124 "$main" "$warn" 'file://THEME/Main.qml:2: TypeError: Property is not a function at file://THEME/Glass.qml:20' "$view"
reject 'missing component' 124 "$main" 'file://THEME/Absent.qml: No such file or directory' "$view"
reject 'missing theme image' 124 "$main" 'file://THEME/Main.qml:2:1: QML Image: Cannot open: file://THEME/assets/absent.png' "$view"
reject 'fallback with a displayed view' 124 "$main" 'Fallback to embedded theme' "$view"
reject 'loader never reached Main.qml' 124 "$view"
reject 'loader never created a view' 124 "$main"
reject 'process failed after loading' 139 "$main" "$view"
reject 'process left the event loop early' 0 "$main" "$view"

# A staged hook picks up the installed user's override even if the selected deck enables the theme.
override="$work/home/.config/hyprbro/dropin.json"
printf '%s\n' '{"greeter":false}' >"$override"
rm -f "$work/probe-ran"
for _ in 1 2; do
    apply || { cat "$work/apply.log"; exit 1; }
    test ! -e "$work/probe-ran"
    test ! -e "$conf"
    test ! -e "$theme"
    test "$(cat "$override")" = '{"greeter":false}'
    jq -e '.stages.greeter == null' "$work/varlib/installed.json" >/dev/null
done
echo 'PASS greeter:false survived both staged hook runs and skipped the probe'
cmp "$auto" "$work/expected"
echo '{"name":"hellfire","dropin":{"greeter":true}}' >"$work/home/.local/state/hyprbro/deck.json"
apply
cmp "$auto" "$work/expected"
conflict="$work/etc/sddm.conf.d/05-local.conf"
printf '[Autologin]\nUser=other\n' >"$conflict"
if signin SUDO_UID 1001 on; then exit 1; fi
cmp "$auto" "$work/expected"
rm "$conflict"
echo '# Local policy' >>"$auto"
if signin PKEXEC_UID 1001 on; then exit 1; fi
grep -qx '# Local policy' "$auto"
cp "$work/expected" "$auto"
signin SUDO_UID 1001 on
test ! -e "$auto"
apply
test ! -e "$auto"
printf '[Autologin]\nUser=other\n' >"$work/etc/sddm.conf"
if signin PKEXEC_UID 1001 off; then exit 1; fi
test ! -e "$auto"
echo 'PASS automatic sign-in survived deck and staged updates, reversed, and respected other accounts.'
