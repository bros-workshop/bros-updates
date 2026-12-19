#!/usr/bin/bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Root side of the controller layout, inside a bwrap jail with a throwaway /usr overlay, /var, /sys, /tmp and /run:
# install-root (build, programs, udev rule, helper, polkit), the helper's argument validation and store writes,
# and the loader's selection logic via a dry build that never calls libbpf. Nothing is loaded into the kernel.
set -euo pipefail
comp=$(dirname "$(dirname "$(realpath "$0")")")
lower=$(mktemp -d)
trap 'rm -rf -- "$lower"' EXIT
mkdir -p "$lower/lib/hyprbro" "$lower/share/polkit-1" "$lower/bin"
# stub systemctl (the hook's one-time Bluetooth enable calls it): answers "no such unit", so the real one is never run
printf '#!/usr/bin/bash\nexit 1\n' > "$lower/bin/systemctl"
chmod 755 "$lower/bin/systemctl"
bwrap --unshare-all --uid 0 --gid 0 --ro-bind / / --overlay-src /usr --overlay-src "$lower" \
    --tmp-overlay /usr --tmpfs /usr/lib/hyprbro --tmpfs /usr/share/polkit-1 \
    --dir /usr/share/polkit-1/actions --dir /usr/share/polkit-1/rules.d --tmpfs /usr/lib/udev --dir /usr/lib/udev/rules.d \
    --tmpfs /etc/udev \
    --tmpfs /var --tmpfs /sys --tmpfs /tmp --dev /dev --tmpfs /run --chdir "$comp" -- /usr/bin/bash -eu -c '
    lib=/usr/lib/hyprbro; h=$lib/controller-layout; store=/var/lib/bros-controller-layouts/current/controller-layouts.json; map=/var/lib/bros-controller-layouts/current/controller-layouts.map
    q=$(printf "\\047"); K=bt:aa:bb:cc:dd:ee:01; U=usb:1d6b:0bb0:S1
    refuse() { local rc=0; "$@" 2>/dev/null || rc=$?; [ $rc = 2 ] || { echo "wanted exit 2 from: $*, got $rc" >&2; exit 1; }; }
    field() { python3 -I -c "import json,sys; d=json.load(open(\"$store\")); print(eval(sys.argv[1]))" "$1"; }

    # ---- install-root puts every piece in place, twice over, and --uninstall puts it back ----
    hooks/install-root --dry-run | grep -q "^Would install"
    hooks/install-root --bogus && exit 1
    hooks/install-root; hooks/install-root
    for f in controller-layout hid-layout bluetooth-service; do test -x $lib/$f; done
    cmp $h controller/controller-layout; cmp $lib/hid-layout controller/prebuilt/hid-layout
    test ! -e /usr/lib/udev/rules.d/70-hyprbro-hid-layout.rules
    cmp /etc/udev/rules.d/70-hyprbro-hid-layout.rules controller/70-hyprbro-hid-layout.rules
    cmp /usr/share/polkit-1/rules.d/49-hyprbro-controller.rules controller/49-hyprbro-controller.rules
    cmp /usr/share/polkit-1/actions/org.hyprbro.controller.layout.policy controller/org.hyprbro.controller.layout.policy
    for o in controller/bpf/prebuilt/*.bpf.o; do cmp $o $lib/hid-bpf/$(basename $o); done
    backup=/var/lib/hyprbro/backup/topshelf-bluetooth
    echo stale > $lib/hid-bpf/9999-9999-usb.bpf.o
    echo 9999-9999-usb.bpf.o >> "$backup/hid-programs"
    touch "$backup/9999-9999-usb.bpf.o.absent"
    echo mine > $lib/hid-bpf/eeee-ffff-usb.bpf.o
    hooks/install-root
    test ! -e $lib/hid-bpf/9999-9999-usb.bpf.o
    grep -qx mine $lib/hid-bpf/eeee-ffff-usb.bpf.o
    [ "$(stat -c %a $lib/hid-layout $lib/hid-bpf/1d6b-0bb0-bt.bpf.o)" = "$(printf "755\n644")" ]
    python3 -I -c "import xml.etree.ElementTree as E; E.parse(\"/usr/share/polkit-1/actions/org.hyprbro.controller.layout.policy\")"
    grep -q "org.hyprbro.controller.layout" /usr/share/polkit-1/rules.d/49-hyprbro-controller.rules
    ! grep -q "bluetooth" /usr/share/polkit-1/rules.d/49-hyprbro-controller.rules
    grep -q "exec.path\">/usr/lib/hyprbro/controller-layout<" /usr/share/polkit-1/actions/org.hyprbro.controller.layout.policy

    # ---- the real loader: arguments are strict, and nothing reaches the kernel without a device ----
    L=$lib/hid-layout
    refuse $L; refuse $L add; refuse $L remove; refuse $L apply extra; refuse $L frob
    refuse $L add ../../etc; refuse $L add 0005:1D6B:0BB0.000G; refuse $L add "0005:1D6B:0BB0.0001 "; refuse $L add 0005:1D6B:0BB0.0001 x
    refuse $L remove 0005:1D6B:0BB0.0001/..; refuse $L add ""
    $L remove 0005:1D6B:0BB0.0001                    # nothing pinned: fine
    $L add 0005:057E:2009.0001                       # no program for this model: exits quietly
    rc=0; $L add 0005:1D6B:0BB0.0001 2>/run/err || rc=$?; [ $rc = 1 ]; grep -q "cannot read the device" /run/err   # stops before any BPF
    rc=0; $L apply 2>/dev/null || rc=$?; [ $rc = 1 ]

    # ---- the loader'"'"'s choice of layout, from a dry build (prints instead of loading) ----
    fake=/tmp/fake; mkdir -p $fake/usr/lib/hyprbro/hid-bpf $fake/var/lib/bros-controller-layouts/current
    for m in 1d6b-0bb0-bt 1d6b-0bb0-usb; do : > $fake/usr/lib/hyprbro/hid-bpf/$m.bpf.o; done
    dev() { mkdir -p $fake/sys/bus/hid/devices/$1; printf "HID_ID=%s\nHID_NAME=x\nHID_UNIQ=%s\n" "$2" "$3" > $fake/sys/bus/hid/devices/$1/uevent; }
    dev 0005:1D6B:0BB0.0007 0005:00001D6B:00000BB0 AA:BB:CC:DD:EE:01
    dev 0003:1D6B:0BB0.0008 0003:00001D6B:00000BB0 "S 1"
    dev 0005:057E:2009.0009 0005:0000057E:00002009 AA:BB:CC:DD:EE:09
    make -s -C controller dry ROOT=$fake DRYOUT=/tmp/hl-dry
    D=/tmp/hl-dry; out() { sed "s|$fake||"; }
    [ -z "$($D add 0005:1D6B:0BB0.0007)" ]           # no store: native, nothing loaded
    printf "bt:aa:bb:cc:dd:ee:01 swap-ab\n" > $fake/var/lib/bros-controller-layouts/current/controller-layouts.map
    [ "$($D add 0005:1D6B:0BB0.0007 | out)" = "load /usr/lib/hyprbro/hid-bpf/1d6b-0bb0-bt.bpf.o layout 1 for 0005:1D6B:0BB0.0007" ]
    [ -z "$($D add 0003:1D6B:0BB0.0008)" ]           # a different controller
    printf "all swap-both\nbt:aa:bb:cc:dd:ee:01 native\n" > $fake/var/lib/bros-controller-layouts/current/controller-layouts.map
    [ -z "$($D add 0005:1D6B:0BB0.0007)" ]           # explicit native beats all
    [ "$($D add 0003:1D6B:0BB0.0008 | out)" = "load /usr/lib/hyprbro/hid-bpf/1d6b-0bb0-usb.bpf.o layout 2 for 0003:1D6B:0BB0.0008" ]
    printf "all swap-both\nusb:1d6b:0bb0:S_1 swap-ab\n" > $fake/var/lib/bros-controller-layouts/current/controller-layouts.map   # alias line, serial cleaned
    [ "$($D add 0003:1D6B:0BB0.0008 | out)" = "load /usr/lib/hyprbro/hid-bpf/1d6b-0bb0-usb.bpf.o layout 1 for 0003:1D6B:0BB0.0008" ]
    [ -z "$($D add 0005:057E:2009.0009)" ]           # no program: nothing, even with all set
    [ "$($D apply | out | sort)" = "$(printf "load /usr/lib/hyprbro/hid-bpf/1d6b-0bb0-bt.bpf.o layout 2 for 0005:1D6B:0BB0.0007\nload /usr/lib/hyprbro/hid-bpf/1d6b-0bb0-usb.bpf.o layout 1 for 0003:1D6B:0BB0.0008")" ]
    $D remove 0005:1D6B:0BB0.0007
    drymap=$fake/var/lib/bros-controller-layouts/current/controller-layouts.map
    chmod 666 "$drymap"; [ -z "$($D apply)" ]
    chmod 644 "$drymap"; mv "$drymap" "$fake/original"
    ln -s "$fake/original" "$drymap"; [ -z "$($D apply)" ]
    rm "$drymap"; mkfifo "$drymap"; [ -z "$(timeout 3 "$D" apply)" ]

    # ---- the root helper: strict arguments first (nothing may be written for a refused call) ----
    printf "#!/usr/bin/bash\necho \"\$*\" >> /run/apply.log\n[ ! -e /run/apply-fail ]\n" > $L; chmod 755 $L   # stub loader
    for bad in "" bogus "set" "set $K" "set $K swap" "set $K swap-ab x" "set BT:AA:BB:CC:DD:EE:01 swap-ab" "set bt:aa:bb:cc:dd:ee swap-ab" \
        "set usb:1D6B:0bb0:S1 swap-ab" "set usb:1d6b:0bb0:a/b swap-ab" "set usb:1d6b:0bb0:$(printf "a%.0s" $(seq 65)) swap-ab" "set -h swap-ab" \
        "set $K native;id" "undo" "undo $K x" "all" "all swap-c" "all $K swap-ab" "link $K" "link $K x" "link x $U" "unlink $K" "unlink $K $K x"; do
        refuse $h $bad
    done
    refuse $h "set" "$K
" swap-ab; refuse $h set "$K " swap-ab
    test ! -e /var/lib/bros-controller-layouts/current/controller-layouts.json; test ! -e $map; test ! -e /run/apply.log
    rc=0; $h undo $K 2>/dev/null || rc=$?; [ $rc = 1 ]; rc=0; $h unlink $K $U 2>/dev/null || rc=$?; [ $rc = 1 ]

    # ---- store contents, undo, all, link, unlink ----
    $h set $K swap-ab
    [ "$(field "d[\"controllers\"][\"$K\"][\"layout\"]")" = swap-ab ]; [ "$(field "d[\"controllers\"][\"$K\"][\"previous\"]")" = native ]
    [ "$(field "d[\"version\"], d[\"all\"]")" = "(1, None)" ]
    [ "$(stat -c %a $store $map)" = "$(printf "644\n644")" ]
    [ "$(cat $map)" = "$K swap-ab" ]; [ "$(cat /run/apply.log)" = apply ]
    $h set $K swap-both; [ "$(field "d[\"controllers\"][\"$K\"][\"previous\"]")" = swap-ab ]
    $h undo $K;  [ "$(field "d[\"controllers\"][\"$K\"][\"layout\"]")" = swap-ab ]
    $h undo $K;  [ "$(field "d[\"controllers\"][\"$K\"][\"layout\"]")" = swap-both ]
    $h all swap-ab; [ "$(field "d[\"all\"]")" = swap-ab ]; grep -qx "all swap-ab" $map
    $h all native;  [ "$(field "d[\"all\"]")" = None ]; ! grep -q "^all" $map
    $h link $K $U; [ "$(field "d[\"controllers\"][\"$K\"][\"aliases\"]")" = "[$q$U$q]" ]; grep -qx "$U swap-both" $map
    rc=0; $h link $K $U 2>/dev/null || rc=$?; [ $rc = 1 ]                   # already linked
    rc=0; $h link $U $K 2>/dev/null || rc=$?; [ $rc = 1 ]                   # the primary cannot become an alias
    $h set $U native; [ "$(field "d[\"controllers\"][\"$K\"][\"layout\"]")" = native ]   # setting by alias sets the primary
    ! field "d[\"controllers\"][\"$U\"]" 2>/dev/null
    $h unlink $K $U; [ "$(field "d[\"controllers\"][\"$K\"][\"aliases\"]")" = "[]" ]; ! grep -q "usb:" $map
    rc=0; $h unlink $K $U 2>/dev/null || rc=$?; [ $rc = 1 ]
    $h set usb:1d6b:0bb0: swap-ab; grep -qx "usb:1d6b:0bb0: swap-ab" $map     # an empty serial is a valid key
    [ "$(wc -l < /run/apply.log)" -ge 10 ]; grep -qvx apply /run/apply.log && exit 1

    # ---- failures: apply failing still saves (exit 3); a corrupt store stays untouched; no temp files ----
    : > /run/apply-fail
    rc=0; $h set $K swap-ab || rc=$?; [ $rc = 3 ]; [ "$(field "d[\"controllers\"][\"$K\"][\"layout\"]")" = swap-ab ]
    rm /run/apply-fail
    cp -p "$store" /run/saved-record; cp -p "$map" /run/saved-map
    printf "{ not json" > "$store"
    rc=0; $h set bt:aa:bb:cc:dd:ee:02 swap-both 2>/dev/null || rc=$?
    [ $rc = 1 ]; [ "$(cat "$store")" = "{ not json" ]; cmp "$map" /run/saved-map
    cp /run/saved-record "$store"
    # a map that cannot be replaced leaves the record unchanged and exits 1
    before=$(cat $store); rm $map; mkdir $map
    rc=0; $h set $K swap-ab 2>/dev/null || rc=$?; [ $rc = 1 ]; [ "$(cat $store)" = "$before" ]
    rmdir "$map"; install -m 644 /run/saved-map "$map"
    test ! -e /var/lib/bros-controller-layouts/pending
    # the helper runs the loader with a clean environment and no arguments but apply
    printf "#!/usr/bin/bash\necho \"\$*|\$PATH|\$FOO\" > /run/env.log\n" > $L; FOO=bar $h set $K native; [ "$(cat /run/env.log)" = "apply|/usr/bin|" ]

    install -m 755 controller/prebuilt/hid-layout "$L"   # restore the real loader for teardown
    # The guest kernel reserves dots in bpffs, while sysfs device names require one.
    pinned=/sys/fs/bpf/hyprbro-hid/0005:1D6B:0BB0-000A
    mkdir -p "$pinned"
    : > "$pinned/link"
    $L remove 0005:1D6B:0BB0.000A
    test ! -e "$pinned"
    mkdir -p "$pinned"
    : > "$pinned/link"
    hooks/install-root --uninstall
    test ! -e "$pinned"
    for p in $lib/controller-layout $lib/hid-layout $lib/bluetooth-service /etc/udev/rules.d/70-hyprbro-hid-layout.rules \
        /usr/share/polkit-1/rules.d/49-hyprbro-controller.rules /usr/share/polkit-1/actions/org.hyprbro.controller.layout.policy $lib/hid-bpf/1d6b-0bb0-{usb,bt}.bpf.o; do test ! -e $p; done
    grep -qx mine $lib/hid-bpf/eeee-ffff-usb.bpf.o
    test -f $store                                    # the owner'"'"'s saved layouts stay
    test ! -e /var/lib/hyprbro/backup/topshelf-bluetooth
    hooks/install-root --uninstall
    # Uninstall restores a preexisting local rule exactly, even across two updates.
    rule=/etc/udev/rules.d/70-hyprbro-hid-layout.rules
    echo local-rule > "$rule"
    chmod 640 "$rule"
    hooks/install-root; hooks/install-root
    cmp "$rule" controller/70-hyprbro-hid-layout.rules
    hooks/install-root --uninstall
    grep -qx local-rule "$rule"
    test "$(stat -c %a "$rule")" = 640
    # Simulate an existing installation interrupted after publishing only the legacy map.
    mv /var/lib/bros-controller-layouts /var/lib/test-saved-layouts
    old=/var/lib/hyprbro/controller-layouts
    ln -s /run/saved-record "$old.json"
    if hooks/install-root 2>/run/refusal; then exit 1; fi
    test -L "$old.json"; test ! -e "$store"; rm "$old.json"
    cp /run/saved-record "$old.json"; printf "all native\n" > "$old.map"
    hooks/install-root
    cmp "$map" /run/saved-map
    cmp "$store" /run/saved-record
    printf "#!/usr/bin/bash\nexit 0\n" > "$lib/hid-layout"
    "$h" set "$K" swap-both
    grep -qx "$K swap-both" "$map"
    hooks/install-root --uninstall
    hooks/install-root
    grep -qx "$K swap-both" "$map"
    cmp "$old.json" /run/saved-record
    grep -qx "all native" "$old.map"
    hooks/install-root --uninstall
    echo controller-root-sandbox: ok
'
