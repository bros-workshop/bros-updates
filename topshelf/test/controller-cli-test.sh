#!/usr/bin/bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# bin/bro-controller against a fake sysfs tree and a stub pkexec, both inside the test sandbox. Reads files only.
set -euo pipefail
comp=$(dirname "$(dirname "$(realpath "$0")")")
cli=$comp/bin/bro-controller
root=$(mktemp -d -p "$HYPRBRO_TEST_SANDBOX")
trap 'rm -rf -- "$root"' EXIT
export HYPRBRO_SYSFS_ROOT=$root HYPRBRO_PKEXEC_BIN=$root/pkexec-stub
log=$root/pkexec.log; rcfile=$root/pkexec.rc
printf '#!/usr/bin/bash\necho "$*" >> %s\nexit $(cat %s 2>/dev/null || echo 0)\n' "$log" "$rcfile" > "$root/pkexec-stub"; chmod 755 "$root/pkexec-stub"
run() { python3 -IB "$cli" "$@"; }
calls() { sed "s|$root||g" "$log" 2>/dev/null || true; }
reset() { rm -f -- "$log" "$rcfile"; }
fail() { echo "controller-cli-test: FAIL: $*" >&2; exit 1; }
has() { grep -qF -- "$1" <<< "$2" || fail "wanted [$1] in: $2"; }

hid() {   # hid SYSNAME HID_ID NAME UNIQ: a gamepad-class HID device (BTN_SOUTH set)
    local d=$root/sys/bus/hid/devices/$1; mkdir -p "$d/input/input1/capabilities"
    printf 'HID_ID=%s\nHID_NAME=%s\nHID_UNIQ=%s\n' "$2" "$3" "$4" > "$d/uevent"
    echo "1000000000000 0 0 0 0" > "$d/input/input1/capabilities/key"
}
hid 0005:1D6B:0BB0.0001 0005:00001D6B:00000BB0 "BrOS test pad" AA:BB:CC:00:00:01
hid 0005:057E:2009.0002 0005:0000057E:00002009 "Pro Controller" 11:22:33:44:55:66
hid 0003:1D6B:0BB0.0003 0003:00001D6B:00000BB0 "BrOS test pad" "SER 7"
d=$root/sys/bus/hid/devices/0005:057E:2009.0004; mkdir -p "$d/input/input2/capabilities"       # a keyboard-like HID device: not a controller
printf 'HID_ID=0005:00000001:00000002\nHID_NAME=Keys\nHID_UNIQ=\n' > "$d/uevent"; echo "0 0 0 0 0" > "$d/input/input2/capabilities/key"
# an Xbox pad on the xpad driver
mkdir -p "$root/sys/class/input/input9/capabilities" "$root/sys/class/input/input9/id" "$root/sys/bus/usb/drivers/xpad" "$root/sys/devices/usb1/1-1/1-1:1.0"
echo "1000000000000 0 0 0 0" > "$root/sys/class/input/input9/capabilities/key"; echo "Microsoft X-Box 360 pad" > "$root/sys/class/input/input9/name"
echo 045e > "$root/sys/class/input/input9/id/vendor"; echo 028e > "$root/sys/class/input/input9/id/product"; echo XB1 > "$root/sys/devices/usb1/1-1/serial"
ln -s ../../../../bus/usb/drivers/xpad "$root/sys/devices/usb1/1-1/1-1:1.0/driver"
ln -s ../../../devices/usb1/1-1/1-1:1.0 "$root/sys/class/input/input9/device"
# programs and tools exist
mkdir -p "$root/usr/lib/hyprbro/hid-bpf" "$root/var/lib/bros-controller-layouts/current"
: > "$root/usr/lib/hyprbro/hid-bpf/1d6b-0bb0-bt.bpf.o"; : > "$root/usr/lib/hyprbro/hid-bpf/1d6b-0bb0-usb.bpf.o"
mkdir -p "$root/usr/share/polkit-1/actions"
policy=$root/usr/share/polkit-1/actions/org.hyprbro.controller.layout.policy
: > "$policy"
: > "$root/usr/lib/hyprbro/hid-layout"; : > "$root/usr/lib/hyprbro/controller-layout"
chmod 755 "$root/usr/lib/hyprbro/hid-layout" "$root/usr/lib/hyprbro/controller-layout"

# the fake root is refused outside a sandbox marker
rc=0; env -u HYPRBRO_TEST_SANDBOX python3 -IB "$cli" > /dev/null 2>&1 || rc=$?; [ $rc = 2 ] || fail "fake root honored without a sandbox marker (rc $rc)"

# list and panel JSON
out=$(run); has "BrOS test pad" "$out"; has "Pro Controller" "$out"; has "Xbox mode over USB" "$out"; has "can't swap buttons on this connection" "$out"
panel=$(run @panel)
python3 -I - "$panel" <<'PY'
import json, sys
d = json.loads(sys.argv[1]); assert d["version"] == 1 and d["available"] is True and d["all"] == "native"
rows = {r["key"]: r for r in d["controllers"]}
assert [c["id"] for c in d["choices"]] == ["native", "swap-ab", "swap-both"]
assert d["choices"][1]["receives"] == {"lower":"B", "right":"A", "left":"X", "upper":"Y"}
assert d["choices"][2]["receives"] == {"lower":"B", "right":"A", "left":"Y", "upper":"X"}
assert "Steam" in d["steam_note"]
assert set(rows) == {"bt:aa:bb:cc:00:00:01", "bt:11:22:33:44:55:66", "usb:1d6b:0bb0:SER_7", "usb:045e:028e:XB1"}, sorted(rows)
t = rows["bt:aa:bb:cc:00:00:01"]
assert t["link_targets"] == ["usb:1d6b:0bb0:SER_7"]
assert rows["usb:045e:028e:XB1"]["receives"] is None
assert t["reachable"] is True and t["reason"] is None and t["bus"] == "bt" and t["layout"] == "native" and t["previous"] is None
assert t["receives"] == {"lower": "A", "right": "B", "left": "X", "upper": "Y"} and t["aliases"] == [] and t["driver"] in ("", "hid-generic")
x = rows["usb:045e:028e:XB1"]; assert x["reachable"] is False and x["driver"] == "xpad" and "Xbox mode" in x["reason"] and x["bus"] == "usb"
p = rows["bt:11:22:33:44:55:66"]; assert p["reachable"] is False and "can't swap buttons" in p["reason"]
assert all(set(r) >= {"key", "name", "bus", "driver", "reachable", "reason", "layout", "previous", "aliases", "receives"} for r in rows.values())
PY

# changes: every sentence form becomes one helper call through pkexec
reset; out=$(run layout test pad bluetooth swap ab); has "Done." "$out"; has "lower button gives the game B" "$out"; has "Steam" "$out"
[ "$(calls)" = "--disable-internal-agent /usr/lib/hyprbro/controller-layout set bt:aa:bb:cc:00:00:01 swap-ab" ] || fail "call: $(calls)"
reset; run layout my test pad bluetooth swap both > /dev/null; [ "$(calls)" = "--disable-internal-agent /usr/lib/hyprbro/controller-layout set bt:aa:bb:cc:00:00:01 swap-both" ] || fail "call: $(calls)"
reset; run layout test pad bluetooth leave as it is > /dev/null; has "set bt:aa:bb:cc:00:00:01 native" "$(calls)"
reset; run layout test pad bluetooth swap-ab > /dev/null; has "set bt:aa:bb:cc:00:00:01 swap-ab" "$(calls)"
reset; out=$(run layout test pad swap ab || true); has "Which one?" "$out"; [ ! -e "$log" ] || fail "asked for a change while ambiguous"
reset; run layout wired test pad swap ab > /dev/null; has "set usb:1d6b:0bb0:SER_7 swap-ab" "$(calls)"
reset; out=$(run layout xbox swap ab || true); has "Xbox mode over USB" "$out"; [ ! -e "$log" ] || fail "tried to change an xpad pad"
reset; out=$(run layout pro swap ab || true); has "can't swap buttons" "$out"; [ ! -e "$log" ] || fail "tried to change a pad with no program"
reset; out=$(run layout test pad bluetooth || true); has "Which layout?" "$out"; [ ! -e "$log" ] || fail "changed with no layout"
reset; out=$(run layout nothing like it swap ab || true); has "don't see a controller" "$out"
reset; out=$(run all native); has "keep their original buttons" "$out"
has "all native" "$(calls)"
reset; out=$(run all swap both); has "swap A with B and X with Y" "$out"; [ "$(calls)" = "--disable-internal-agent /usr/lib/hyprbro/controller-layout all swap-both" ] || fail "call: $(calls)"

# exact panel keys never fall back to a name or to a newly connected pad
reset; run @panel set usb:1d6b:0bb0:SER_7 swap-ab >/dev/null
[ "$(calls)" = "--disable-internal-agent /usr/lib/hyprbro/controller-layout set usb:1d6b:0bb0:SER_7 swap-ab" ]
refuse() {
    reset
    if run "$@" >/dev/null; then fail "accepted $*"; fi
    [ ! -e "$log" ] || fail "sent an invalid request: $*"
}
refuse @panel set SER_7 swap-ab
refuse @panel set usb:1d6b:0bb0:SER_8 swap-ab
refuse @panel set usb:1d6b:0bb0:SER_7 xy
refuse @panel link bt:aa:bb:cc:00:00:01 bt:11:22:33:44:55:66
refuse @panel set usb:045e:028e:XB1 swap-ab
refuse @panel all swap-ab extra
refuse all pro swap both
refuse layout wired test pad swap xy
refuse layout wired test pad swap x and y
reset; run layout wired test pad swap A with B and X with Y >/dev/null; has "set usb:1d6b:0bb0:SER_7 swap-both" "$(calls)"
reset; run layout wired test pad swap A and B and X and Y >/dev/null
has "SER_7 swap-both" "$(calls)"
rm "$policy"
refuse @panel all swap-ab
refuse layout wired test pad swap ab
: > "$policy"
hid 0003:1D6B:0BB0.0013 0003:00001D6B:00000BB0 "Second pad" "SER 7"
refuse @panel set usb:1d6b:0bb0:SER_7 swap-ab
rm "$root/sys/bus/hid/devices/0003:1D6B:0BB0.0013/uevent"

# outcomes of the helper
echo 126 > "$rcfile"; out=$(run layout test pad bluetooth swap ab || true); has "Permission wasn't given" "$out"
echo 3 > "$rcfile"; out=$(run layout test pad bluetooth swap ab); has "next time the controller connects" "$out"
echo 1 > "$rcfile"; out=$(run layout test pad bluetooth swap ab || true); has "couldn't change that" "$out"

# a saved store: shown, undo, link, unlink
cat > "$root/var/lib/bros-controller-layouts/current/controller-layouts.json" <<'JSON'
{"version":1,"all":"swap-ab","controllers":{"bt:aa:bb:cc:00:00:01":{"layout":"swap-both","name":"BrOS test pad","aliases":["usb:1d6b:0bb0:SER_7"],"previous":"swap-ab"},"bt:77:77:77:77:77:77":{"layout":"swap-ab","name":"Away pad","aliases":[],"previous":"native"}}}
JSON
panel=$(run @panel)
python3 -I - "$panel" <<'PY'
import json, sys
d = json.loads(sys.argv[1]); rows = {r["key"]: r for r in d["controllers"]}
assert d["all"] == "swap-ab"
t = rows["bt:aa:bb:cc:00:00:01"]
assert t["layout"] == "swap-both" and t["previous"] == "swap-ab" and t["aliases"] == ["usb:1d6b:0bb0:SER_7"] and t["buses"] == ["bt", "usb"]
assert t["receives"] == {"lower": "B", "right": "A", "left": "Y", "upper": "X"}
assert "usb:1d6b:0bb0:SER_7" not in rows                      # linked: one row
a = rows["bt:77:77:77:77:77:77"]; assert a["present"] is False and a["reachable"] is False and "applies when it connects" in a["reason"]
n = rows["bt:11:22:33:44:55:66"]; assert n["layout"] == "swap-ab" and n["saved"] is False and n["reachable"] is False
PY
reset; run undo test pad > /dev/null; [ "$(calls)" = "--disable-internal-agent /usr/lib/hyprbro/controller-layout undo bt:aa:bb:cc:00:00:01" ] || fail "call: $(calls)"
reset; run unlink test pad > /dev/null; [ "$(calls)" = "--disable-internal-agent /usr/lib/hyprbro/controller-layout unlink bt:aa:bb:cc:00:00:01 usb:1d6b:0bb0:SER_7" ] || fail "call: $(calls)"
reset; run layout away swap both > /dev/null; has "set bt:77:77:77:77:77:77 swap-both" "$(calls)"        # a saved pad that is not connected can still be set
reset; run @panel unlink bt:aa:bb:cc:00:00:01 usb:1d6b:0bb0:SER_7 >/dev/null; has "unlink bt:aa:bb:cc:00:00:01 usb:1d6b:0bb0:SER_7" "$(calls)"
refuse @panel unlink bt:aa:bb:cc:00:00:01 usb:1d6b:0bb0:SER_8
reset; run @panel undo bt:aa:bb:cc:00:00:01 >/dev/null; has "undo bt:aa:bb:cc:00:00:01" "$(calls)"
# the same pad with its layout kept under the cable: Bluetooth's Button layout opens that one row, not "isn't connected"
echo '{"version":1,"all":null,"controllers":{"usb:1d6b:0bb0:SER_7":{"layout":"swap-ab","name":"BrOS test pad","aliases":["bt:aa:bb:cc:00:00:01"],"previous":"native"}}}' > "$root/var/lib/bros-controller-layouts/current/controller-layouts.json"
panel=$(run @panel)
python3 -I - "$panel" "$comp/plugin/lib/controller.luau" <<'PY' | lua -
import json, re, sys
rows = json.loads(sys.argv[1])["controllers"]
source = open(sys.argv[2], encoding="utf-8").read()
print(re.search(r"local function owner\(.*?\nend\n", source, re.S)[0])
print("local rows = {%s}" % ",".join("{key=%s,aliases={%s}}" % (json.dumps(r["key"]), ",".join(map(json.dumps, r["aliases"]))) for r in rows))
print('assert(owner(rows, "bt:aa:bb:cc:00:00:01").key == "usb:1d6b:0bb0:SER_7", "the linked pad was not found")')
print('assert(owner(rows, "usb:1d6b:0bb0:SER_7").key == "usb:1d6b:0bb0:SER_7")')
print('assert(owner(rows, "bt:00:00:00:00:00:09") == nil and owner(nil, "x") == nil)')
assert "local row = owner(data.controllers, selected)\n          if row then selected = row.key" in source
PY
# link: a connected pad with no setting joins a saved one
echo '{"version":1,"all":null,"controllers":{"bt:aa:bb:cc:00:00:01":{"layout":"swap-ab","name":"BrOS test pad","aliases":[],"previous":"native"}}}' > "$root/var/lib/bros-controller-layouts/current/controller-layouts.json"
reset; run link wired test pad to bluetooth test pad > /dev/null; [ "$(calls)" = "--disable-internal-agent /usr/lib/hyprbro/controller-layout link bt:aa:bb:cc:00:00:01 usb:1d6b:0bb0:SER_7" ] || fail "call: $(calls)"
out=$(run link test pad to test pad || true); has "Which one?" "$out"
reset; run @panel link usb:1d6b:0bb0:SER_7 bt:aa:bb:cc:00:00:01 >/dev/null
has "link bt:aa:bb:cc:00:00:01 usb:1d6b:0bb0:SER_7" "$(calls)"
# The display reader must not follow a redirected record or hang on a FIFO.
record="$root/var/lib/bros-controller-layouts/current/controller-layouts.json"
mv "$record" "$root/old-layouts"
ln -s "$root/old-layouts" "$record"
python3 -I -c 'import json,sys; assert not any(d["saved"] for d in json.load(sys.stdin)["controllers"])' <<< "$(run @panel)"
rm "$record"; mkfifo "$record"
timeout 3 python3 -IB "$cli" @panel > /dev/null
rm "$record"; mv "$root/old-layouts" "$record"
# the tools are missing: say so, never pretend
rm "$root/usr/lib/hyprbro/hid-layout"; panel=$(run @panel)
python3 -I - "$panel" <<'PY'
import json, sys
d = json.loads(sys.argv[1]); assert d["available"] is False
assert all(r["reachable"] is False for r in d["controllers"] if r["present"])
PY
python3 -IB "$comp/test/controller-storage.py"
echo controller-cli-test: ok
