#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Inside nested-run and tools/testguard run: sway-bed.sh ARCHIVE_DIR -- COMMAND [ARG...]
# COMMAND gets one private HEADLESS-1 output, a software renderer and no device or network grant.
# Starts no shell, session bus or audio server. Each caller owns its clients and their cleanup.
set -euo pipefail
umask 077
export PATH=/usr/bin:/bin
die() { echo "sway-bed: $*" >&2; exit 1; }
[[ $# -ge 3 && $2 == -- ]] || die "usage: sway-bed.sh ARCHIVE_DIR -- COMMAND [ARG...]"

marker=/run/.hyprbro-test-jail
[[ -f $marker && ! -L $marker && -z $(head -1 "$marker") &&
    $(sed -n '2p' "$marker") == "$HYPRBRO_TEST_SANDBOX" &&
    $(sed -n '3p' "$marker") == "$HYPRBRO_TEST_RUNTIME" ]] || die "requires the default guard without opt-outs"
[[ -z ${WAYLAND_DISPLAY:-} && -z ${DISPLAY:-} && -z ${SWAYSOCK:-} && -z ${HYPRLAND_INSTANCE_SIGNATURE:-} ]] ||
    die "refusing an inherited display"
[[ $(stat -f -c %T /run) == tmpfs ]] || die "missing private /run"
sockets=$(find /run -type s -print -quit) || die "cannot inspect /run"
[[ -z $sockets && ! -e /run/systemd/resolve/io.systemd.Resolve ]] || die "unexpected host socket"
[[ $(awk -F: 'NR>2 {gsub(/ /,"",$1); print $1}' /proc/net/dev) == lo ]] || die "expected only loopback"
for node in /dev/dri /dev/rfkill /dev/uinput /dev/input /dev/snd /dev/bus/usb /dev/hidraw* /dev/video*; do
    [[ ! -e $node ]] || die "unexpected device $node"
done

# The guard masks devices. Hide all read-only sysfs telemetry too (battery, RAPL, radios).
# Rebind only the current guard view, retaining its read-only mounts and exact output grants.
if [[ $(stat -f -c %T /sys) != tmpfs ]]; then
    exec bwrap --die-with-parent --unshare-user --bind / / --dev /dev --tmpfs /sys --remount-ro /sys -- bash "$0" "$@"
fi
[[ -z $(ls -A /sys) ]] || die "expected empty /sys"
echo "sway-bed: default guard, only lo, no /run sockets or resolver, no GPU, audio, radio or input devices, empty /sys" >&2
archives=$(realpath -e -- "$1")
shift 2

# Hash a disposable copy before extracting. These are the approved offline Qoopa packaging inputs.
# Shared libraries are private to the compositor and swaymsg, never on COMMAND's library path.
root=$(mktemp -d "$HYPRBRO_TEST_SANDBOX/sway.XXXXXX")
unpack() {
    local name=$1 digest=$2
    shift 2
    cp -- "$archives/$name" "$root/$name"
    (cd "$root" && printf '%s  %s\n' "$digest" "$name" | sha256sum --check --strict >&2)
    bsdtar -xf "$root/$name" -C "$root" --no-same-owner "$@"
}
unpack sway-1:1.12-4-x86_64.pkg.tar.zst 5704cfc9eba9804116c665cb4450352bf5a240c1a8300b36aca3218116648443 usr/bin/sway usr/bin/swaymsg
unpack wlroots0.20-0.20.2-1-x86_64.pkg.tar.zst 8b1da3fbf29cc45908d8de771bd22a5813b298a9049462df5b8952f23c3ffb8f 'usr/lib/libwlroots*.so*'
unpack libliftoff-0.5.0-1-x86_64.pkg.tar.zst 59cf08c21500673a14287b83b89b6db5389134cc24c97d9222c7cddefa639ccf 'usr/lib/libliftoff.so*'

XDG_RUNTIME_DIR=$(mktemp -d "$HYPRBRO_TEST_RUNTIME/sw.XXXX")
export XDG_RUNTIME_DIR
export XDG_CURRENT_DESKTOP=sway XDG_SESSION_TYPE=wayland LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2
case ${TS_SCREEN:-1920x1080@1.5} in
    1920x1080@1.5|1920x1080@1|1366x768@1) export TS_SCREEN=${TS_SCREEN:-1920x1080@1.5} ;;
    *) die "unsupported test screen" ;;
esac
cat > "$root/sway.conf" <<CONF
xwayland disable
output HEADLESS-1 mode ${TS_SCREEN%@*} scale ${TS_SCREEN#*@}
seat seat0 fallback true
CONF
pid=
cleanup() {
    local rc=$?
    trap - EXIT INT TERM HUP
    if [[ -n $pid ]]; then
        kill -TERM -- "-$pid" 2>/dev/null || true
        for _ in {1..40}; do kill -0 -- "-$pid" 2>/dev/null || break; sleep 0.1; done
        if kill -0 -- "-$pid" 2>/dev/null; then
            kill -KILL -- "-$pid" 2>/dev/null || true
            echo "sway-bed: compositor did not shut down cleanly" >&2
            rc=1
        fi
        wait "$pid" 2>/dev/null || true
        if kill -0 -- "-$pid" 2>/dev/null; then echo "sway-bed: leftover process group $pid" >&2; rc=1; fi
    fi
    if (( rc != 0 )); then tail -30 "$root/sway.log" >&2 || true; fi
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP
setsid env LD_LIBRARY_PATH="$root/usr/lib" WLR_BACKENDS=headless WLR_RENDERER=pixman \
    WLR_LIBINPUT_NO_DEVICES=1 WLR_HEADLESS_OUTPUTS=1 "$root/usr/bin/sway" -c "$root/sway.conf" \
    > "$root/sway.log" 2>&1 < /dev/null &
pid=$!
export SWAYSOCK="$XDG_RUNTIME_DIR/sway-ipc.$UID.$pid.sock"
for _ in {1..100}; do
    kill -0 "$pid" 2>/dev/null || die "compositor exited during startup"
    for socket in "$XDG_RUNTIME_DIR"/wayland-*; do
        [[ -S $socket && -S $SWAYSOCK ]] || continue
        export WAYLAND_DISPLAY="$socket"
        break 2
    done
    sleep 0.1
done
[[ -S ${WAYLAND_DISPLAY:-} ]] || die "private display did not become ready"
LD_LIBRARY_PATH="$root/usr/lib" timeout 5 "$root/usr/bin/swaymsg" -s "$SWAYSOCK" -r -t get_outputs |
    python3 -I -c '
import json, os, sys
outputs = json.load(sys.stdin)
if len(outputs) != 1 or outputs[0]["name"] != "HEADLESS-1" or not outputs[0]["active"]:
    raise SystemExit("sway-bed: expected one active HEADLESS-1")
out = outputs[0]
mode = out["current_mode"]
size, scale = os.environ["TS_SCREEN"].split("@")
if (mode["width"], mode["height"], out["scale"]) != (*map(int, size.split("x")), float(scale)):
    raise SystemExit("sway-bed: unexpected mode or scale")
print("sway-bed: HEADLESS-1", size, "at scale", scale, file=sys.stderr)'
export TS_SWAY_OUTPUT=HEADLESS-1
"$@"
kill -0 "$pid" 2>/dev/null || die "compositor died before its client finished"
