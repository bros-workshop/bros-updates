#!/usr/bin/bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
set -euo pipefail
comp=$(dirname "$(dirname "$(realpath "$0")")")
lower=$(mktemp -d)
trap 'rm -rf -- "$lower"' EXIT
mkdir -p "$lower/lib/hyprbro" "$lower/share/polkit-1" "$lower/bin"
# stub systemctl: records its argv, does nothing else (the real one is never reached)
# Scenario files under /run/sc: enable-rc (exit of enable), unit-rc (exit of cat: nonzero means no unit).
cat > "$lower/bin/systemctl" <<'EOS'
#!/usr/bin/bash
echo "$*" >> /run/systemctl.log
rd() { cat "/run/sc/$1" 2>/dev/null || echo "$2"; }
case "$1" in
    cat) exit "$(rd unit-rc 0)" ;;
    enable)
        rc=$(rd enable-rc 0)
        if [ "$rc" = 0 ]; then touch /etc/systemd/system/bluetooth.enabled; fi
        exit "$rc" ;;
    disable) rm -f /etc/systemd/system/bluetooth.enabled ;;
esac
EOS
# Only namespace root is mapped here. Stand in for dropping to the desktop account.
cat > "$lower/bin/setpriv" <<'EOS'
#!/usr/bin/bash
set -eu
[[ ${*:1:8} == "--reuid $(id -u nobody) --regid $(id -g nobody) --clear-groups --no-new-privs --reset-env --" ]]
shift 8
HOME=/run/desktop exec "$@"
EOS
chmod 755 "$lower/bin/systemctl" "$lower/bin/setpriv"
bwrap --unshare-all --uid 0 --gid 0 --ro-bind / / --overlay-src /usr --overlay-src "$lower" \
    --tmp-overlay /usr --tmpfs /usr/lib/hyprbro --tmpfs /usr/share/polkit-1 \
    --dir /usr/share/polkit-1/actions --dir /usr/share/polkit-1/rules.d --tmpfs /usr/lib/udev --dir /usr/lib/udev/rules.d \
    --tmpfs /etc/udev --tmpfs /etc/systemd/system \
    --tmpfs /var --tmpfs /sys --dev /dev --tmpfs /run --chdir "$comp" -- /usr/bin/bash -eu -c '
    r=root; log=/run/systemctl.log
    [ "$(head -n 1 /usr/bin/systemctl)" = "#!/usr/bin/bash" ]
    grep -q systemctl.log /usr/bin/systemctl
    path=/usr/share/polkit-1/actions/org.hyprbro.bluetooth.service.policy
    echo original > "$path"
    hooks/install-root --dry-run | grep -q "^Would install"
    hooks/install-root --bogus && exit 1
    mkdir -p /run/sc; m=/var/lib/hyprbro/bluetooth-enabled-once
    receipt=/var/lib/bros-bluetooth-enabled-once
    hooks/install-root --dry-run | grep -q "enables and starts bluetooth.service"
    test ! -e $log
    hooks/install-root --dry-run >/dev/null; test ! -e $m; test ! -e $receipt
    # first install: enable --now, marker; the second install makes no call at all
    hooks/install-root
    grep -qx "enable --now bluetooth.service" $log
    [ "$(stat -c "%a %u %g" $m)" = "644 0 0" ]; [ "$(wc -l < $m)" = 1 ]
    grep -Eq "^[0-9]{4}-[0-9]{2}-[0-9]{2} enabled by BrOS once; turning Bluetooth.s service off later is respected$" $m
    rm $log
    hooks/install-root
    test ! -e $log
    # marker present, the person turned the service off: no enable call, ever
    echo 1 > /run/sc/unit-rc
    hooks/install-root; test ! -e $log
    # Standalone installs have no pending desktop. Restore the original marker without another enable.
    cp $m /run/original
    rm $m; hooks/install-root; cmp /run/original $m; test ! -e $log
    rm "$receipt"
    hooks/install-root; test ! -e $log  # marker from before this change
    # no unit (bluez absent): quiet skip, no marker
    rm $m; hooks/install-root >/run/out; test ! -s /run/out; test ! -e $m
    test ! -e $receipt; [ "$(cat $log)" = "cat bluetooth.service" ]
    # enable fails: no marker, hook exits 0, plain line logged
    rm $log; echo 0 > /run/sc/unit-rc; echo 1 > /run/sc/enable-rc
    hooks/install-root >/run/out; test ! -e $m; grep -q "could not enable" /run/out
    grep -qx "enable --now bluetooth.service" $log
    test ! -e $receipt
    # a later run with a working service tries again and records
    echo 0 > /run/sc/enable-rc; hooks/install-root; test -f $m
    # uninstall leaves the service and the marker alone
    rm $log; hooks/install-root --uninstall; test -f $m; test ! -e $log
    test -f $receipt
    rm -f "$m" "$receipt" "$log" /run/sc/unit-rc /run/sc/enable-rc
    # The signed apply arms promotion.json before the root hooks. Frozen 12.0 records the
    # successful snapshot only after desktop installation. Undo retains that number.
    enabled=/etc/systemd/system/bluetooth.enabled
    state=/var/lib/bros-fixed-release
    record=/run/desktop/.local/state/hyprbro/updates/releases.json
    mkdir -p "$state" "${record%/*}"
    promote() {
        printf "{\"undo\":false,\"uid\":%s,\"snapshot\":\"%s\"}\n" "$(id -u nobody)" "$1" > "$state/promotion.json"
        BROS_VERIFIED_SYSTEM_INSTALL=1 hooks/install-root
    }
    restore() {
        # Restore the originally disabled system and the pre-feature /var/lib/hyprbro tree.
        hooks/install-root --uninstall
        rm -f "$m" "$enabled" "$log" "$state/promotion.json"
        test ! -e "$m"; test ! -e "$enabled"
    }
    restore
    promote 41
    test -f "$enabled"; test -f "$m"
    [ "$(stat -c "%a %u %g" "$receipt")" = "600 0 0" ]
    [ "$(grep -cx "enable --now bluetooth.service" "$log")" = 1 ]
    # A missing desktop record cannot authorize a second enable.
    restore
    promote 42 > /run/out
    grep -q "Leaving the service unchanged" /run/out; test ! -e "$log"; test ! -e "$m"
    # Interrupted desktop: even a restore and a previous successful update do not count.
    echo "{\"snapshots\":{\"successful\":\"35\",\"fixed_release\":\"41\"}}" > "$record"
    promote 42
    test -f "$enabled"; test -f "$m"
    [ "$(grep -cx "enable --now bluetooth.service" "$log")" = 1 ]
    cp "$m" /run/saved-marker
    systemctl disable --now bluetooth.service
    rm "$log"
    hooks/install-root; test ! -e "$enabled"; test ! -e "$log"
    restore
    echo "{\"snapshots\":{\"successful\":\"42\",\"fixed_release\":\"42\"},\"pending\":{}}" > "$record"
    promote 43
    cmp "$m" /run/saved-marker; test ! -e "$enabled"; test ! -e "$log"
    # An interrupted redo cannot lose the choice when recovery replaces the update records.
    restore
    rm "$record"
    promote 44
    cmp "$m" /run/saved-marker; test ! -e "$enabled"; test ! -e "$log"
    hooks/install-root --uninstall
    rm "$m" "$receipt" "$state/promotion.json"
    ln -s /run/original "$receipt"
    hooks/install-root > /run/out
    grep -q "Leaving the service unchanged" /run/out; test ! -e "$log"; test ! -e "$m"
    test -L "$receipt"; rm "$receipt"
    hooks/install-root
    hooks/install-root
    cmp "$path" $r/org.hyprbro.bluetooth.service.policy
    cmp /usr/share/polkit-1/rules.d/49-hyprbro-bluetooth.rules $r/49-hyprbro-bluetooth.rules
    cmp /usr/lib/hyprbro/bluetooth-service $r/bluetooth-service
    test -x /usr/lib/hyprbro/bluetooth-service
    rc=0; /usr/lib/hyprbro/bluetooth-service anything || rc=$?
    [ $rc = 2 ]
    rc=0; /usr/lib/hyprbro/bluetooth-service "" || rc=$?
    [ $rc = 2 ]
    rm -f $log
    FOO=bar /usr/lib/hyprbro/bluetooth-service
    [ "$(cat $log)" = "enable --now bluetooth.service" ]
    hooks/install-root --uninstall
    grep -qx original "$path"
    test ! -e /usr/lib/hyprbro/bluetooth-service
    test ! -e /usr/share/polkit-1/rules.d/49-hyprbro-bluetooth.rules
    test ! -e /var/lib/hyprbro/backup/topshelf-bluetooth
    test -f $m
    hooks/install-root --uninstall
    echo bluetooth-root-sandbox: ok
'
