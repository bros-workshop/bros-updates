#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# topshelf/test/bluetooth-check.sh QOOPA_BIN OUT_DIR via-nested-run [bar|explore|keys|controls|phones] - the Bluetooth panel and the `noctalia msg bluetooth-*` verbs against the
# mock BlueZ, in a nested test bed, driven by REAL input (virtual pointer click on the bar's Bluetooth widget, virtual
# keyboard for everything in the panel). Shots land in $BT_OUT/shots.
#
#   nested-run --wait 900 --limit 600 -- nice -n 15 ionice -c3 tools/testguard run --write-dir "$out" \
#     bash topshelf/test/sway-bed.sh "$archives" -- bash topshelf/test/bluetooth-check.sh "$bin" "$out" via-nested-run
#
# The wrapper owns the shared lease. "via-nested-run" is a usage reminder, not proof of ownership.
# The test guard and the software compositor each check isolation before any input can be sent.
# "explore" records the focus order after a real click. "keys" checks how actions are reached.
# A failed click always stops the run.
# The bed is always stopped on exit (every process it starts is recorded and killed by group), and the run prints FAIL
# if anything of the bed is left. The bed runs on its own private system bus (testbed.sh makes one every time);
# fake-bluez.py owns org.bluez on it, so nothing here can reach the host's BlueZ. The bed reads nothing from the owner's
# home: base config is core/base/noctalia/config.toml, the plugin is this worktree's.
#
# Build the virtual input tool with make -C bouncer build/test/vinput inside the same guard.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
T="$HERE/testbed.sh"
FIXT="$HERE/fixtures/bluetooth"
USAGE="usage: bluetooth-check.sh /path/to/candidate/noctalia OUT_DIR via-nested-run [bar|explore|keys|controls|phones] (run it through nested-run)"
QOOPA="${1:?$USAGE}"
BT_OUT="${2:?$USAGE}"
[ "${3:-}" = via-nested-run ] || { echo "bluetooth-check: refusing: not invoked through nested-run. $USAGE" >&2; exit 2; }
EXPLORE=0; [ "${4:-}" = explore ] && EXPLORE=1   # open the panel, then shoot after every Tab (to learn the focus order)
[ -x "$QOOPA" ] || { echo "bluetooth-check: $QOOPA is not an executable" >&2; exit 2; }
VINPUT="${VINPUT:-$HERE/../../bouncer/build/test/vinput}"
[ -x "$VINPUT" ] || { echo "bluetooth-check: build vinput first ($VINPUT)" >&2; exit 2; }
for tool in magick python3; do command -v "$tool" >/dev/null || { echo "bluetooth-check: $tool missing" >&2; exit 2; }; done

export TS_OUT="$BT_OUT/bed" SHOTS="$BT_OUT/shots"
mkdir -p "$TS_OUT" "$SHOTS" || exit 2
SANDBOX="${TS_SANDBOX:-$HOME/.cache/hyprbro/tmp/topshelf/home}"
ADDR_FILE="$BT_OUT/sysbus.addr"
FAKE_LOG="$BT_OUT/fake-bluez.jsonl"
FAKE_OUT="$BT_OUT/fake-bluez.out"

# Verify traversal on the active candidate in explore mode before treating these as stable.
K_SCAN=(Tab Tab Return)
K_WH_DISCONNECT=(Tab Tab Tab Tab Return Tab Return)
K_WH_CONNECT=(Tab Tab Tab Tab Tab Tab Tab Tab Tab Return)
K_WH_FORGET_FIRST=(Tab Tab Tab Tab Return Tab Tab Return)
K_FORGET_CONFIRM=(ISO_Left_Tab Return)
K_PAIR_ACCEPT=(Tab Tab Tab Return)
K_PAIR_PIN_SUBMIT=(Return)  # The input requests focus and has its own onSubmit handler.
PANEL_ID='hyprbro/topshelf:bluetooth'

WH=00:1B:DC:0F:00:02        # WH-1000XM4 in three-groups.json
LAMP=00:1B:DC:0F:00:21      # "Smart Lamp Remote", connect unsupported, in prompts.json
REAL_FAIL=0; SYSBUS=""; FAKE_PID=""; START_PID=""

say() { printf '[%(%H:%M:%S)T] bt-check: %s\n' -1 "$*"; }
ok() { say "ok    $*"; }
bad() { say "FAIL  $*"; REAL_FAIL=$((REAL_FAIL + 1)); }

BED_STOPPED=0
stop_bed() {
    local pid
    "$T" log 300 > "$BT_OUT/shell.log" 2>/dev/null || true
    for pid in "$FAKE_PID" "$START_PID"; do
        [[ -n $pid ]] || continue
        kill "$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
    done
    BED_STOPPED=1
    "$T" stop
}
cleanup() {
    local rc=$?
    trap - EXIT INT TERM
    [ "$BED_STOPPED" = 1 ] || stop_bed || rc=1
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP

# ---------------------------------------------------------------------------------------------------------- mock control
mock() { # METHOD [ARG]: call com.bros.MockBluez1 on the private system bus
    python3 -I - "$SYSBUS" "$@" <<'PY'
import sys
from gi.repository import Gio, GLib
addr, method, *a = sys.argv[1:]
c = Gio.DBusConnection.new_for_address_sync(
    addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
sigs = {"LoadScenario": "s", "AddDevice": "s", "RemoveDevice": "s", "SetRfkill": "s", "SetPowered": "b",
        "SetServiceRunning": "b", "SetAdapterPresent": "b", "GetCallLog": "", "ClearCallLog": "", "GetAgents": ""}
sig, args = sigs[method], None
if sig == "b":
    args = GLib.Variant("(b)", (a[0] == "true",))
elif sig == "s":
    v = open(a[0]).read() if method == "LoadScenario" else a[0]
    args = GLib.Variant("(s)", (v,))
r = c.call_sync("com.bros.MockBluez", "/com/bros/MockBluez", "com.bros.MockBluez1", method, args, None,
                Gio.DBusCallFlags.NONE, 15000, None)
if method.startswith("Get"):
    print(r.unpack()[0])
PY
}

# calls the mock saw from BlueZ clients, normalized (no times or sender names), one JSON line each
calls() { # [METHOD...] (none = Device1/Adapter1 calls)
    mock GetCallLog | python3 -I -c '
import json, sys
want = set(sys.argv[1:])
for e in json.load(sys.stdin):
    if e.get("dir") != "in" or e["iface"] not in ("org.bluez.Device1", "org.bluez.Adapter1"): continue
    if want and e["method"] not in want: continue
    print(json.dumps([e["iface"], e["method"], e["path"], e["args"]]))' "$@"
}
agent_replies() { # METHOD -> its reply lines from the agent (result/error)
    mock GetCallLog | python3 -I -c '
import json, sys
for e in json.load(sys.stdin):
    if e.get("dir") == "reply" and e["method"] == sys.argv[1]: print(json.dumps([e.get("result"), e.get("error")]))' "$1"
}
wait_call() { # METHOD SUBSTR [SECONDS]: wait until the mock logs METHOD on a path containing SUBSTR
    local m=$1 sub=$2 end=$((SECONDS + ${3:-8}))
    while [ $SECONDS -lt $end ]; do calls "$m" | grep -q -- "$sub" && return 0; sleep 0.4; done
    return 1
}

# ---------------------------------------------------------------------------------------------------------- real input
vi() {
    "$T" run env BOUNCER_TEST_ALLOW=1 "$VINPUT" --output "${TS_SWAY_OUTPUT:-TS-1}" "$@" >> "$BT_OUT/input.log" 2>&1 ||
        { bad "virtual input failed, see input.log"; exit 1; }
}
keys() { # KEYSYM... : each key press and release with a pause, like a person
    local a=() k
    for k in "$@"; do a+=("key:$k" "sleep:160"); done
    "$T" focus TS-1 || exit 1
    vi "${a[@]}"
}
typed() { vi "type:$1" "sleep:200"; }
shot() {
    sleep "${2:-0.8}"
    [[ $(active_panel) == "$PANEL_ID" ]] || { bad "$1 did not show the active Bluetooth panel"; exit 1; }
    "$T" shot "$1" >/dev/null && [[ -s $SHOTS/$1.png ]] || { bad "could not capture $1"; exit 1; }
    say "shot $1"
}

# The shell reports the actual open panel. A screenshot delta can come from any other
# widget, and ImageMagick AE can be fractional. Use neither as a proxy for a click.
active_panel() {
    "$T" msg status | python3 -I -c '
import json, sys
s = json.load(sys.stdin)
if not s["barVisible"] or s["locked"] or s["panelOpen"] != bool(s["activePanelId"]):
    raise SystemExit("inconsistent shell status, locked session or hidden bar")
print(s["activePanelId"] or "-")'
}
close_panel() {
    local panel
    panel=$(active_panel) || exit 1
    [[ $panel != - ]] || return 0
    keys Escape
    sleep 0.7
    if [[ $(active_panel) != - ]]; then
        [[ $panel != "$PANEL_ID" ]] || bad "Escape did not close Bluetooth"
        "$T" msg panel-close >/dev/null || exit 1
        sleep 0.7
    fi
    [[ $(active_panel) == - ]] || { bad "panel still open after cleanup"; exit 1; }
}

# HEADLESS-1, 1920x1080 at scale 1.5. With the Mixer capsule in Cockpit,
# Bluetooth sits beside Wi-Fi at x=883. A click must open the panel on its own.
open_by_click() {
    local x=0.484 y=0.024 panel
    [[ $(active_panel) == - ]] || { bad "a panel was already open before click"; exit 1; }
    vi "click:$x,$y"
    sleep 0.65
    panel=$(active_panel) || exit 1
    printf 'closed\t%s\t%s\t%s\n' "$x" "$y" "$panel" >> "$BT_OUT/clicks.tsv"
    [[ $panel == "$PANEL_ID" ]] || { bad "pointer click opened $panel instead of Bluetooth"; exit 1; }
    ok "pointer click at $x,$y opened $panel"
}

ipc() { "$T" msg "$@" 2>&1; }
pairing_id() { ipc bluetooth-devices | python3 -I -c '
import json, sys
try: p = json.loads(sys.stdin.read()).get("pairing")
except ValueError: p = None
print(p["id"] if p else "")'; }
load() { mock LoadScenario "$FIXT/$1.json" || exit 1; say "scenario $1"; }

# Wait for the final device state. A method appearing in the call log only
# proves it was sent. Its result can arrive after the next process starts.
device_reached() {
    local addr=$1 target=$2 end=$((SECONDS + 8))
    while ((SECONDS < end)); do
        if ipc bluetooth-devices | python3 -I -c '
import json, sys
address, target = sys.argv[1:]
data = json.load(sys.stdin)
if not data["adapter"] or data["service"] != "available": sys.exit(1)
dev = next((r for r in data["devices"] if r["address"] == address), None)
if not dev: sys.exit(0 if target == "gone" else 1)
if dev["busy"]: sys.exit(1)
if target == "paired": sys.exit(not (dev["connected"] and (dev["trusted"] or dev["access"]) and dev["paired"]))
if target == "unsupported": sys.exit(not (dev["paired"] and not dev["connected"] and (dev["last_error"] or {}).get("unsupported")))
sys.exit(dev["group"] != target)' "$addr" "$target"; then
            ok "$addr reached $target"; return 0
        fi
        sleep 0.35
    done
    bad "$addr never reached $target"; exit 1
}

# Only this disposable home has this controller command. The CLI sees synthetic
# sysfs, and the real store helper runs inside a second private root with a stub
# loader. No uhid, input devices, pkexec, system bus or kernel loader is involved.
controller_fixture() (
    set -eu
    root=$(mktemp -d "$HYPRBRO_TEST_SANDBOX/pads.XXXXXX")
    echo "$root" > "$BT_OUT/controller-root"
    mkdir -p "$root"/{sys/bus/hid/devices,usr/lib/hyprbro/hid-bpf,usr/share/polkit-1/actions,var/lib/bros-controller-layouts} "$SANDBOX/.local/bin"
    chmod 755 "$root/var/lib/bros-controller-layouts"
    pad() {
        local d=$root/sys/bus/hid/devices/$1
        mkdir -p "$d/input/input1/capabilities"
        echo "1000000000000 0 0 0 0" > "$d/input/input1/capabilities/key"
        printf "HID_ID=%s\nHID_NAME=%s\nHID_UNIQ=%s\n" "$2" "$3" "$4" > "$d/uevent"
    }
    pad 0005:1D6B:0BB0.0001 0005:00001D6B:00000BB0 "BrOS test pad" AA:BB:CC:00:00:01
    pad 0003:1D6B:0BB0.0002 0003:00001D6B:00000BB0 "BrOS test pad" "SER 7"
    pad 0005:045E:02FD.0003 0005:0000045E:000002FD "Xbox Wireless Controller" 00:1B:DC:0F:00:01
    : > "$root/usr/lib/hyprbro/hid-bpf/1d6b-0bb0-bt.bpf.o"
    : > "$root/usr/lib/hyprbro/hid-bpf/1d6b-0bb0-usb.bpf.o"
    : > "$root/usr/share/polkit-1/actions/org.hyprbro.controller.layout.policy"
    cp "$HERE/../controller/controller-layout" "$root/usr/lib/hyprbro/controller-layout"
    printf '#!/usr/bin/bash\n[[ $# == 1 && $1 == apply ]]\n' > "$root/usr/lib/hyprbro/hid-layout"
    cat > "$root/permission-stub" <<'SH'
#!/usr/bin/bash
set -eu
root=$HYPRBRO_SYSFS_ROOT
[[ $1 == --disable-internal-agent && $2 == "$root/usr/lib/hyprbro/controller-layout" ]]
shift 2
printf '%s\n' "$*" >> "$root/requests"
exec bwrap --die-with-parent --unshare-all --uid 0 --gid 0 --ro-bind / / --dev /dev --tmpfs /sys \
    --ro-bind "$root/sys" /sys --tmpfs /run --tmpfs /var --bind "$root/var/lib/bros-controller-layouts" /var/lib/bros-controller-layouts \
    --ro-bind "$root/usr/lib/hyprbro" /usr/lib/hyprbro --chdir / -- /usr/lib/hyprbro/controller-layout "$@"
SH
    mkdir -p "$root/bin"
    cat > "$root/bin/pkexec" <<'SH'
#!/usr/bin/bash
set -eu
root=$HYPRBRO_BT_FAKE_ROOT
[[ $* == "/usr/bin/systemctl enable --now bluetooth.service" ]]
[[ $DBUS_SYSTEM_BUS_ADDRESS == "$BT_EXPECTED_BUS" && -S ${DBUS_SYSTEM_BUS_ADDRESS#unix:path=} ]]
echo enable >> "$root/service-requests"
exec python3 -IB - <<'PY'
import os
from gi.repository import Gio, GLib
addr = os.environ["DBUS_SYSTEM_BUS_ADDRESS"]
c = Gio.DBusConnection.new_for_address_sync(
    addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
c.call_sync("com.bros.MockBluez", "/com/bros/MockBluez", "com.bros.MockBluez1", "SetServiceRunning",
            GLib.Variant("(b)", (True,)), None, Gio.DBusCallFlags.NONE, 5000, None)
PY
SH
    chmod 755 "$root/bin/pkexec"
    {
        printf '#!/usr/bin/bash\nset -eu\n'
        printf 'export HYPRBRO_TEST_SANDBOX=%q HYPRBRO_SYSFS_ROOT=%q HYPRBRO_PKEXEC_BIN=%q\n' \
            "$HYPRBRO_TEST_SANDBOX" "$root" "$root/permission-stub"
        printf 'export HYPRBRO_BT_FAKE_ROOT=%q BT_EXPECTED_BUS=%q\n' "$root" "$SYSBUS"
        printf 'if [[ $# == 3 && $1 == shelf && $2 == get && $3 == --studio-json ]]; then export HYPRBRO_NO_LIVE=1; exec %q "$@"; fi\n' "$HERE/../../bin/bro"
        printf 'if [[ $1 == bluetooth && $2 == open && $# == 2 ]]; then exec %q "$@"; fi\n' "$HERE/../../bin/bro"
        printf 'if [[ $1 == bluetooth && $2 == on ]]; then shift; exec %q "$@"; fi\n' "$HERE/../bin/bro-bluetooth"
        printf '[[ $1 == controller && $2 == @panel ]]\nshift\n'
        printf 'exec %q "$@"\n' "$HERE/../bin/bro-controller"
    } > "$SANDBOX/.local/bin/bro"
    chmod 755 "$root/permission-stub" "$root/usr/lib/hyprbro/hid-layout" "$SANDBOX/.local/bin/bro"
    "$T" run "$SANDBOX/.local/bin/bro" controller @panel > "$BT_OUT/controllers.json"
)

controller_checks() {
    local root
    root=$(cat "$BT_OUT/controller-root") || exit 1
    vi "click:0.393,0.530"
    shot bt-controllers 1.2
    vi "click:0.465,0.170"
    shot bt-controller-native 1.0
    keys Tab Tab Return
    shot bt-controller-preview
    [[ ! -s $root/requests ]] || bad "preview sent a write before Apply"
    keys Tab Tab Tab Return
    shot bt-controller-applied 1.6
    if [[ -f $root/requests ]]; then cp "$root/requests" "$BT_OUT/controller-requests"; fi
    [[ $(cat "$root/requests") == "set bt:aa:bb:cc:00:00:01 swap-ab" ]] || { bad "Apply missed the selected controller"; exit 1; }
    grep -qx "bt:aa:bb:cc:00:00:01 swap-ab" "$root/var/lib/bros-controller-layouts/current/controller-layouts.map" ||
        { bad "the controller helper did not save the Bluetooth pad layout"; exit 1; }
    ok "Apply saved the previewed layout on exactly one controller"
    keys ISO_Left_Tab Return
    shot bt-controller-undo 1.6
    cp "$root/requests" "$BT_OUT/controller-requests"
    [[ $(tail -1 "$root/requests") == "undo bt:aa:bb:cc:00:00:01" ]] &&
        grep -qx "bt:aa:bb:cc:00:00:01 native" "$root/var/lib/bros-controller-layouts/current/controller-layouts.map" ||
        { bad "Undo did not restore the original button layout"; exit 1; }
    ok "Undo restored the same controller"
    close_panel; open_by_click
    vi "click:0.393,0.530" sleep:550 "click:0.465,0.323"
    shot bt-controller-unsupported
    [[ $(wc -l < "$root/requests") == 2 ]] || bad "another controller received a layout write"
    close_panel
    if calls | grep -q .; then bad "controller settings caused an unexpected Bluetooth call"; fi
}

# A phone's two switches stand on its pairing question, one press answers all of it, and its details keep them.
phone_checks() {
    local phone=00:1B:DC:0F:00:31
    access() { ipc bluetooth-devices | python3 -I -c '
import json, sys
d = json.load(sys.stdin)
if d["pairing"]: sys.exit("still asking")
a = next(r for r in d["devices"] if r["address"] == sys.argv[1])["access"]
print("sound", a["sound"], "mic", a["mic"])' "$phone"; }
    asks() { for _ in $(seq 20); do [ -n "$(pairing_id)" ] && return 0; sleep 0.3; done; bad "no pairing question"; exit 1; }
    load phones; sleep 1.5
    ipc bluetooth-scan-start 8 >/dev/null || exit 1; sleep 2
    ipc bluetooth-pair "$phone" >/dev/null || exit 1; asks
    close_panel; open_by_click
    shot bt-phone-question 1.4
    keys Tab Tab Tab Tab Return
    shot bt-phone-question-mic
    vi "click:${PHONE_PAIR:-0.385,0.567}"
    device_reached "$phone" paired
    [[ $(access) == "sound True mic True" ]] && ok "one press on Pair kept both choices" || bad "after Pair: $(access)"
    shot bt-phone-paired 1.2
    ipc bluetooth-pair 00:1B:DC:0F:00:32 >/dev/null || exit 1; asks
    shot bt-phone-no-code 1.2
    ipc bluetooth-pairing-cancel "$(pairing_id)" >/dev/null
    close_panel; open_by_click
    keys Tab Tab Tab Return
    shot bt-phone-details 1.2
    ipc bluetooth-access "$phone" mic off >/dev/null || exit 1
    shot bt-phone-details-off 2.5
    [[ $(access) == "sound True mic False" ]] && ok "the switch holds" || bad "after mic off: $(access)"
    close_panel
}

# ---------------------------------------------------------------------------------------------------------- start
say "starting the bed (private system bus, candidate shell $QOOPA)"
rm -f "$ADDR_FILE"
TS_SYSTEM_BUS="$ADDR_FILE" TS_NOCTALIA_BIN="$QOOPA" "$T" start > "$BT_OUT/bed-start.log" 2>&1 &
START_PID=$!
for _ in $(seq 300); do [ -s "$ADDR_FILE" ] && break; sleep 0.1; done
[ -s "$ADDR_FILE" ] || { say "FAIL the bed never wrote the system bus address"; exit 1; }
SYSBUS=$(cat "$ADDR_FILE") || exit 1
: > "$FAKE_LOG"
RFKILL_ROOT=$(cat "$ADDR_FILE.rfkill") || exit 1
[[ $SYSBUS == unix:path="$XDG_RUNTIME_DIR"/sysbus.??????/bus &&
    $SYSBUS == "unix:path=${RFKILL_ROOT%/rfkill}/bus" && $RFKILL_ROOT == */rfkill &&
    -S ${SYSBUS#unix:path=} && -d $RFKILL_ROOT/class/rfkill/rfkill0 ]] || { bad "invalid private bus or fake radio"; exit 1; }
python3 -IB "$HERE/fake-bluez.py" --address "$SYSBUS" --scenario "$FIXT/three-groups.json" --log "$FAKE_LOG" \
    --agent-timeout 60 --rfkill-root "$RFKILL_ROOT" > "$FAKE_OUT" 2>&1 &
FAKE_PID=$!
for _ in $(seq 100); do grep -q '^ready' "$FAKE_OUT" && break; sleep 0.1; done
grep -q '^ready' "$FAKE_OUT" || { say "FAIL fake-bluez did not come up: $(cat "$FAKE_OUT")"; exit 1; }
wait "$START_PID"; rc=$?; START_PID=""
[ $rc -eq 0 ] || { say "FAIL the bed did not start (see $BT_OUT/bed-start.log)"; exit 1; }
grep -a 'testbed: jail:' "$BT_OUT/bed-start.log" | sed 's/^/  /'
grep -aq 'jail: no host sockets under /run (0 found)' "$BT_OUT/bed-start.log" && ok "jail preflight passed (assertion lines above)" || { bad "jail assertion lines missing from the bed's start log"; exit 1; }
controller_fixture || { bad "could not create the private controller fixture"; exit 1; }
# Read this page with the real, read-only shelf provider in the disposable HOME.
"$T" run python3 -IB "$HERE/../plugin/bin/customize-model.py" facts --file "$HERE/../plugin/assets/customize/topshelf.json" \
    > "$BT_OUT/page-values.json" || exit 1
python3 -IB -c 'import json,sys; data=json.load(open(sys.argv[1])); assert data.get("values") and not data.get("error")' \
    "$BT_OUT/page-values.json" || { bad "Customize could not read Top Shelf values"; exit 1; }
echo bluetooth-live > "$SANDBOX/.topshelf-probe"
sleep 4   # the shell has read GetManagedObjects, registered its agent, and the plugin is loaded
require_agent() {
    mock GetAgents | python3 -I -c '
import json,sys
agents=json.load(sys.stdin)
sys.exit(not any(a["path"] == "/org/noctalia/BluetoothAgent" and a["default"] for a in agents))' ||
        { bad "Qoopa is not the default agent on the private mock bus"; exit 1; }
    ok "Qoopa is the default pairing agent on the private bus"
}
require_agent

# ---------------------------------------------------------------------------------------------------------- three groups
"$T" focus TS-1 || exit 1
"$T" shot bt-closed >/dev/null || exit 1
[[ $(active_panel) == - ]] || { bad "unexpected panel at startup"; exit 1; }
if [[ ${4:-} == bar ]]; then stop_bed; exit $?; fi
open_by_click
shot bt-connected 1.5
if [[ -z ${4:-} || ${4:-} == controls ]]; then
    mock ClearCallLog || exit 1
    controller_checks
fi
if [[ ${4:-} == controls ]]; then
    stop_bed || bad "the bed left processes behind"
    [[ $REAL_FAIL == 0 ]] || exit 1
    exit 0
fi
if [[ ${4:-} == phones ]]; then
    phone_checks
    stop_bed || bad "the bed left processes behind"
    [[ $REAL_FAIL == 0 ]] || exit 1
    exit 0
fi
if [ "$EXPLORE" = 1 ]; then
    for i in $(seq -w 1 16); do keys Tab; shot "bt-tab-$i" 0.5; done
    keys ISO_Left_Tab; shot bt-shift-tab 0.5
    ipc bluetooth-devices > "$BT_OUT/devices.json" || exit 1
    stop_bed || bad "the bed left processes behind"
    [[ $REAL_FAIL == 0 ]] || exit 1
    exit 0
fi

if [[ ${4:-} == keys ]]; then
    mock ClearCallLog || exit 1
    keys "${K_SCAN[@]}"
    shot bt-keys-scan
    calls
    ipc bluetooth-scan-stop >/dev/null
    close_panel
    open_by_click
    keys Tab Tab Tab Tab Return
    shot bt-keys-row
    keys Tab Return
    shot bt-keys-action
    calls
    close_panel
    open_by_click
    keys "${K_WH_CONNECT[@]}"
    shot bt-keys-connect
    calls
    close_panel
    open_by_click
    keys "${K_WH_FORGET_FIRST[@]}"
    shot bt-keys-forget
    calls
    keys "${K_FORGET_CONFIRM[@]}"
    shot bt-keys-confirm
    calls
    stop_bed || bad "the bed left processes behind"
    [[ $REAL_FAIL == 0 ]] || exit 1
    exit 0
fi

# scanning, by keyboard
open_by_click
mock ClearCallLog || exit 1
keys "${K_SCAN[@]}"
if wait_call StartDiscovery hci0 6; then ok "keyboard: Find devices started a scan (StartDiscovery)"
else bad "keyboard sequence K_SCAN did not start a scan"; fi
shot bt-scanning 1.4
shot bt-name-resolved 3.5
ipc bluetooth-devices > "$BT_OUT/devices.json" || exit 1
if python3 -I -c 'import json,sys
d=json.load(sys.stdin)
sys.exit({r["group"] for r in d["devices"]} != {"connected","remembered","nearby"})' < "$BT_OUT/devices.json"; then
    shot bt-three-groups
else
    bad "expected connected, remembered and nearby devices after discovery"
fi
# Focus remains on the scan tile. Reopen to make the first nearby row
# deterministic after the connected and remembered rows (two stops each).
close_panel
open_by_click
mock ClearCallLog || exit 1
keys Tab Tab Tab Tab Tab Tab Tab Tab Tab Tab Tab Return
wait_call Pair dev_00_1B_DC_0F_00_05 || { bad "nearby gamepad was not paired by the panel"; exit 1; }
device_reached 00:1B:DC:0F:00:05 paired
shot bt-pad-connected 2.1
close_panel

# ---------------------------------------------------------------------------------------------------------- prompts
load prompts
sleep 3
ipc bluetooth-scan-start 20 >/dev/null || exit 1
sleep 5
for spec in "confirm 10" "authorize 11" "passkey-entry 12" "pin-entry 13" "display-passkey 14" "display-pin 15"; do
    kind=${spec% *}; n=${spec#* }
    addr="00:1B:DC:0F:00:$n"
    close_panel
    ipc bluetooth-pair "$addr" >/dev/null || exit 1
    for _ in $(seq 20); do [ -n "$(pairing_id)" ] && break; sleep 0.4; done
    pid=$(pairing_id)
    if [[ -n $pid ]] && ipc bluetooth-devices | python3 -I -c '
import json,sys
p=json.load(sys.stdin)["pairing"]
sys.exit(not p or (p["address"],p["kind"],str(p["id"])) != tuple(sys.argv[1:]))' "$addr" "$kind" "$pid"; then
        ok "matching pairing request for $kind (id $pid)"
    else
        bad "missing or mismatched pairing request for $kind"
        exit 1
    fi
    shot "bt-prompt-$kind" 1.2
    mock ClearCallLog || exit 1
    case $kind in
        confirm) method=RequestConfirmation; keys "${K_PAIR_ACCEPT[@]}" ;;
        authorize) method=RequestAuthorization; keys "${K_PAIR_ACCEPT[@]}" ;;
        display-pin) method=DisplayPinCode; keys "${K_PAIR_ACCEPT[@]}" ;;
        display-passkey) method=""; sleep 3 ;;
        passkey-entry) method=RequestPasskey; typed 123456; keys "${K_PAIR_PIN_SUBMIT[@]}" ;;
        pin-entry) method=RequestPinCode; typed 0000; keys "${K_PAIR_PIN_SUBMIT[@]}" ;;
    esac
    sleep 2
    if [[ -n $method ]]; then
        reply=$(agent_replies "$method") || exit 1
        ok_reply=0
        case $method in
            RequestPinCode) [[ $reply == *0000* ]] && ok_reply=1 ;;
            RequestPasskey) [[ $reply == *123456* ]] && ok_reply=1 ;;
            *) [[ $reply == *', null]' ]] && ok_reply=1 ;;
        esac
        if [[ $ok_reply == 1 ]]; then ok "keyboard: $method reached the agent"
        else bad "$method failed to reach the agent"; fi
    fi
    if [[ -n $(pairing_id) ]]; then
        bad "pairing $kind is still pending"
        ipc bluetooth-pairing-cancel "$(pairing_id)" >/dev/null
    fi
    device_reached "$addr" paired
done
# The submit path must remove each prompt's temporary file. Check only for
# leftover names in this test session's own private runtime.
"$T" run sh -ec 'test -z "$(find "$XDG_RUNTIME_DIR" -maxdepth 1 -name "topshelf-bluetooth-*.secret" -print -quit)"' \
    || { bad "a pairing code file was left behind"; exit 1; }
# unsupported device: pair, then the shell connects, and BlueZ says there is nothing to connect to
ipc bluetooth-pair "$LAMP" >/dev/null || exit 1
device_reached "$LAMP" unsupported
shot bt-unsupported 2.5
phone_checks
open_by_click

# ---------------------------------------------------------------------------------------------------------- other states
load empty-scan; sleep 3
ipc bluetooth-scan-start 5 >/dev/null; sleep 7
shot bt-empty-scan 0.5
load long-names; sleep 2; ipc bluetooth-scan-start 10 >/dev/null; sleep 4; shot bt-long-names; ipc bluetooth-scan-stop >/dev/null
load no-adapter; sleep 3; shot bt-no-adapter 0.5
load radio-off; sleep 3; shot bt-radio-off 0.5
load three-groups; sleep 2
mock SetRfkill soft; sleep 3; shot bt-radio-blocked-soft 0.5
ipc bluetooth-devices | grep -q '"blocked": *"soft"' && ok "soft rfkill block reaches bluetooth-devices (blocked soft)" || bad "bluetooth-devices does not report blocked soft"
mock SetRfkill hard; sleep 3; shot bt-radio-blocked-hard 0.5
ipc bluetooth-devices | grep -q '"blocked": *"hard"' && ok "hard rfkill block reaches bluetooth-devices (blocked hard)" || bad "bluetooth-devices does not report blocked hard"
mock SetRfkill soft; sleep 3
vi "click:0.416,0.182"; sleep 3   # the shell must unblock through the fake tree, not the host
grep -q . "$RFKILL_ROOT/dev-rfkill.log" && ok "the shell wrote its unblock request to the fake /dev/rfkill log" || bad "no request in $RFKILL_ROOT/dev-rfkill.log (is NOCTALIA_RFKILL_ROOT honored?)"
ipc bluetooth-devices | grep -q '"blocked": *null' && ok "after bluetooth-enable the block is gone" || bad "block still reported after bluetooth-enable"
shot bt-radio-restored 1
mock SetRfkill none; sleep 2
close_panel
load service-down; sleep 3
ipc bluetooth-devices | grep -q '"service": *"unavailable"' || bad "service-down fixture did not take effect"
open_by_click
shot bt-service-down 2.5
root=$(cat "$BT_OUT/controller-root") || exit 1
[[ ! -e $root/service-requests ]] || bad "opening the panel asked for the service by itself"
# No unavailable radio or discovery shortcuts before the one working action.
keys Tab Return
sleep 3
[[ $(cat "$root/service-requests") == enable ]] || { bad "service button did not make exactly one request"; exit 1; }
require_agent
device_reached 00:1B:DC:0F:00:01 connected
shot bt-service-restored
load three-groups; sleep 3

# ---------------------------------------------------------------------------------------------------------- forget confirmation (keyboard)
close_panel
open_by_click
mock ClearCallLog || exit 1
keys "${K_WH_FORGET_FIRST[@]}"
shot bt-forget-confirm 1.0
if calls RemoveDevice | grep -q .; then bad "RemoveDevice was sent before the confirming press"; else ok "the first Forget press only asks (no RemoveDevice yet)"; fi
close_panel

# ---------------------------------------------------------------------------------------------------------- panel vs msg verbs
norm() { calls Connect Disconnect RemoveDevice; }
say "panel-driven (real keyboard): disconnect, connect, forget WH-1000XM4"
load three-groups; sleep 3
mock ClearCallLog || exit 1
open_by_click
keys "${K_WH_DISCONNECT[@]}"
wait_call Disconnect "$(echo "$WH" | tr : _)" 6 && ok "panel sent Disconnect" || { bad "panel never sent Disconnect (K_WH_DISCONNECT)"; }
device_reached "$WH" remembered
close_panel; open_by_click
keys "${K_WH_CONNECT[@]}"
wait_call Connect "$(echo "$WH" | tr : _)" 6 && ok "panel sent Connect" || { bad "panel never sent Connect (K_WH_CONNECT)"; }
device_reached "$WH" connected
close_panel; open_by_click
keys "${K_WH_FORGET_FIRST[@]}"; sleep 0.5; keys "${K_FORGET_CONFIRM[@]}"
wait_call RemoveDevice hci0 6 && ok "panel sent RemoveDevice" || { bad "panel never sent RemoveDevice (K_WH_FORGET_FIRST / K_FORGET_CONFIRM)"; }
device_reached "$WH" gone
PANEL_CALLS=$(norm)
close_panel

say "command-line: the same three actions, by name"
load three-groups; sleep 3
mock ClearCallLog || exit 1
for action in disconnect connect forget; do
    "$T" run "$HERE/../bin/bro-bluetooth" "$action" WH-1000XM4 >> "$BT_OUT/commands.log" 2>&1 ||
        { bad "bro bluetooth $action failed"; exit 1; }
done
device_reached "$WH" gone
CLI_CALLS=$(norm)
printf '%s\n' "$PANEL_CALLS" > "$BT_OUT/calls-panel.txt"
printf '%s\n' "$CLI_CALLS" > "$BT_OUT/calls-cli.txt"
if [[ -n $PANEL_CALLS && $PANEL_CALLS == "$CLI_CALLS" && $(wc -l < "$BT_OUT/calls-cli.txt") == 3 ]]; then
    ok "panel and CLI produced identical BlueZ calls (Disconnect, Connect, RemoveDevice)"
else
    bad "panel and CLI BlueZ calls differ"
    diff "$BT_OUT/calls-panel.txt" "$BT_OUT/calls-cli.txt" | head -20
fi

# Exercise the action as declared by the shared Studio and Customize page.
# This follows the bar and keyboard proof above and never replaces a failed click.
mock ClearCallLog || exit 1
python3 -I - "$HERE/../plugin/assets/customize/topshelf.json" <<'PY' || exit 1
import sys, json
opts = [o for section in json.load(open(sys.argv[1]))["sections"] for o in section["options"] if o["key"] == "bluetooth_panel"]
assert len(opts) == 1 and opts[0]["type"] == "action" and opts[0]["argv"] == ["bro", "bluetooth", "open"]
PY
"$T" run "$HERE/../../bin/bro" bluetooth open >> "$BT_OUT/commands.log" 2>&1 || { bad "Studio shortcut command failed"; exit 1; }
shot bt-studio-route
if calls | grep -q .; then bad "Studio shortcut changed a device or started a scan"
else ok "the shared Studio shortcut opens the same panel without scanning"; fi
close_panel

# Press the actual Customize action via its test callback. The bar click above never uses this hook.
mock ClearCallLog || exit 1
customize=hyprbro/topshelf:customize
# Customize interprets the Bluetooth probe marker as a request for magenta layout bounds.
rm -f -- "$SANDBOX/.topshelf-probe"
"$T" msg panel-open "$customize" >/dev/null || exit 1
sleep 2
"$T" msg plugin "$customize" all page topshelf >/dev/null || exit 1
sleep 1
"$T" msg plugin "$customize" all section 1 >/dev/null || exit 1
sleep 1
[[ $(active_panel) == "$customize" ]] || { bad "Customize did not open"; exit 1; }
"$T" shot bt-customize-page >/dev/null || exit 1
echo bluetooth-live > "$SANDBOX/.topshelf-probe"
"$T" msg plugin "$customize" all press "Open Bluetooth" >/dev/null || exit 1
for _ in $(seq 30); do [[ $(active_panel) == "$PANEL_ID" ]] && break; sleep .2; done
shot bt-customize-route
if calls | grep -q .; then bad "Customize action changed a device or started a scan"
else ok "Customize's Open Bluetooth control opens the panel without scanning"; fi
close_panel

echo
say "shots: $SHOTS"
stop_bed || bad "the bed left processes behind"
if [ "$REAL_FAIL" -eq 0 ]; then echo "PASS bluetooth-check (real pointer click + keyboard)"; exit 0; fi
echo "FAIL bluetooth-check: $REAL_FAIL step(s) failed"; exit 1
