#!/usr/bin/bash
# testguard: not-an-entry-point. GUEST ONLY: creates virtual gamepads (uhid), loads HID-BPF, installs root files.
# Guest proof for the controller button layout (DESIGN2.md "Proof"). Run as root inside the test VM, from a copy of the
# repo, with BROS_GUEST_TEST=1:   BROS_GUEST_TEST=1 topshelf/test/controller-guest.sh
# It refuses to run anywhere else: virtual pads on the real host would reach the owner's live desktop.
set -euo pipefail
if [[ ${BROS_GUEST_TEST:-} != 1 ]]; then echo "controller-guest: refusing: BROS_GUEST_TEST=1 is not set" >&2; exit 3; fi
vm=$(systemd-detect-virt --vm 2>/dev/null || true)
if [[ -z $vm || $vm == none ]]; then echo "controller-guest: refusing: this is not a VM guest" >&2; exit 3; fi
[[ $EUID == 0 ]] || { echo "controller-guest: run as root in the guest" >&2; exit 1; }

comp=$(dirname "$(dirname "$(realpath "$0")")")
vpad=$comp/test/vpad.py
helper=/usr/lib/hyprbro/controller-layout
pins=/sys/fs/bpf/hyprbro-hid
work=$(mktemp -d)
pids=()
cleanup() {
    for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
    { exec 3>&- 4>&- 5>&-; } 2>/dev/null || true
    rm -rf -- "$work"   # only the directory this script made
}
trap cleanup EXIT
step() { echo "controller-guest: $*"; }
die() { echo "controller-guest: FAIL: $*" >&2; exit 1; }

# --- pads: a pad is a vpad process fed through a fifo on fd 3/4/5 ---------------------------------------------------
declare -A FD PID
start_pad() {   # start_pad ID MODEL BUS NAME UNIQ [extra vpad args]  (ID is a or b or c: its fd is 3, 4 or 5)
    local id=$1 model=$2 bus=$3 name=$4 uniq=$5; shift 5
    local fd; case $id in a) fd=3;; b) fd=4;; c) fd=5;; esac
    mkfifo "$work/$id.in" "$work/$id.out"
    python3 -IB "$vpad" create --model "$model" --bus "$bus" --name "$name" --uniq "$uniq" "$@" < "$work/$id.in" > "$work/$id.out" &
    PID[$id]=$!; pids+=("$!")
    eval "exec $fd> \"$work/$id.in\""
    FD[$id]=$fd
    read -r -t 15 line < "$work/$id.out" && [[ $line == ready ]] || die "pad $id did not start"
    udevadm settle
}
stop_pad() {    # stop_pad ID: destroy the pad (a reconnect or a pull)
    local id=$1 fd=${FD[$1]}
    echo destroy >&"$fd"
    eval "exec $fd>&-"
    wait "${PID[$id]}" 2>/dev/null || true
    rm -f -- "$work/$id.in" "$work/$id.out"
    udevadm settle
}
taps() {        # taps ID UNIQ: tap lower, right, left, upper; print the evdev codes the game side saw
    local id=$1 uniq=$2 fd=${FD[$1]}
    python3 -IB "$vpad" watch --uniq "$uniq" --presses 4 --timeout 8 > "$work/watch.$id" &
    local w=$!
    for _ in $(seq 50); do grep -q watching "$work/watch.$id" 2>/dev/null && break; sleep 0.1; done
    for pos in lower right left upper; do echo "tap $pos" >&"$fd"; done
    wait "$w" || die "pad $id: fewer than four presses arrived"
    tail -n1 "$work/watch.$id"
    rm -f -- "$work/watch.$id"
}
expect_codes() { # expect_codes ID UNIQ "codes" description
    local got; got=$(taps "$1" "$2")
    [[ $got == "$3" ]] || die "$4: wanted [$3], got [$got]"
    step "ok: $4 ($got)"
}
pin_count() { if [[ -d $pins ]]; then find "$pins" -mindepth 1 -maxdepth 1 -type d | wc -l; else echo 0; fi; }
wait_pins() { for _ in $(seq 50); do [[ $(pin_count) == "$1" ]] && return; sleep 0.1; done; die "expected $1 attached program(s), found $(pin_count)"; }
loader_running() { pgrep -x hid-layout >/dev/null; }

NATIVE="130 131 132 133"; AB="131 130 132 133"; BOTH="131 130 133 132"
MAC_A=aa:bb:cc:00:00:01; MAC_B=aa:bb:cc:00:00:02; MAC_N=aa:bb:cc:00:00:03

# --- install the real files, the way an update does -----------------------------------------------------------------
[[ -d /sys/kernel/btf ]] && [[ -e /sys/kernel/btf/vmlinux ]] || die "this guest kernel has no BTF"
mountpoint -q /sys/fs/bpf || die "bpffs is not mounted at /sys/fs/bpf"
step "kernel $(uname -r) in a $vm guest"
"$comp/hooks/install-root"
test -x /usr/lib/hyprbro/hid-layout && test -x "$helper" && ls /usr/lib/hyprbro/hid-bpf/1d6b-0bb0-bt.bpf.o >/dev/null
[[ $(pin_count) == 0 ]] || die "attached programs before any pad exists"
loader_running && die "a loader process is running with no pad"

# --- 1. each layout, one Bluetooth pad; a change applies to the connected pad without a reconnect --------------------
start_pad a 1d6b-0bb0 bt "BrOS test pad" $MAC_A
expect_codes a $MAC_A "$NATIVE" "native, nothing set"
wait_pins 0
loader_running && die "a loader process stays resident"
"$helper" set bt:$MAC_A swap-ab;   wait_pins 1; expect_codes a $MAC_A "$AB" "swap A and B on a live pad"
"$helper" set bt:$MAC_A swap-both; wait_pins 1; expect_codes a $MAC_A "$BOTH" "swap both pairs"
"$helper" set bt:$MAC_A native;    wait_pins 0; expect_codes a $MAC_A "$NATIVE" "back to native drops the program"

# --- 2. reconnect keeps the setting; after the pad is gone there is no pin and no process ---------------------------
"$helper" set bt:$MAC_A swap-ab; wait_pins 1
stop_pad a
wait_pins 0
loader_running && die "a loader process is running after the pad went away"
step "ok: no pin and no process after the pad is gone"
start_pad a 1d6b-0bb0 bt "BrOS test pad" $MAC_A
wait_pins 1
expect_codes a $MAC_A "$AB" "the setting survived a reconnect"

# --- 3. two pads, different uniq, different settings ----------------------------------------------------------------
start_pad b 1d6b-0bb0 bt "BrOS test pad" $MAC_B
"$helper" set bt:$MAC_B swap-both; wait_pins 2
expect_codes a $MAC_A "$AB" "pad one keeps swap ab"
expect_codes b $MAC_B "$BOTH" "pad two has swap both"

# --- 4. undo ---------------------------------------------------------------------------------------------------------
"$helper" undo bt:$MAC_B; wait_pins 1
expect_codes b $MAC_B "$NATIVE" "undo went back to native"
"$helper" set bt:$MAC_A native; wait_pins 0

# --- 5. all my controllers: a pad that appears later; an explicit entry beats it ------------------------------------
"$helper" all swap-ab; wait_pins 0      # pads a and b both have an explicit native entry
expect_codes a $MAC_A "$NATIVE" "an explicit native setting beats all"
start_pad c 1d6b-0bb0 bt "BrOS test pad" $MAC_N
wait_pins 1
expect_codes c $MAC_N "$AB" "a new pad gets the all setting"
"$helper" all native; wait_pins 0
expect_codes c $MAC_N "$NATIVE" "all native clears it"
stop_pad c; stop_pad b; stop_pad a

# --- 6. link an alias: the same pad over USB uses the Bluetooth pad's setting ----------------------------------------
"$helper" set bt:$MAC_A swap-both
start_pad a 1d6b-0bb0 usb "BrOS test pad" SERIAL01
expect_codes a SERIAL01 "$NATIVE" "a USB pad is a different controller until linked"
"$helper" link bt:$MAC_A usb:1d6b:0bb0:SERIAL01; wait_pins 1
expect_codes a SERIAL01 "$BOTH" "a linked USB identity uses the same setting"
"$helper" unlink bt:$MAC_A usb:1d6b:0bb0:SERIAL01; wait_pins 0
expect_codes a SERIAL01 "$NATIVE" "unlink separates them again"
stop_pad a

# --- 7. a pad with no program is left completely alone ---------------------------------------------------------------
"$helper" all swap-both
start_pad a 1d6b-0bb0 bt "Unknown pad" $MAC_A --vid 1d6b --pid 0bb1
wait_pins 0
expect_codes a $MAC_A "$NATIVE" "a model without a program is untouched even with all set"
stop_pad a
"$helper" all native

step "ok"
echo controller-guest: ok
