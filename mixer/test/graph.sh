#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Private audio graph for the mixer tests: its own PipeWire, WirePlumber (policy profile ONLY, so no host
# device is ever enumerated), pipewire-pulse and D-Bus, all inside the testguard sandbox.
#   tools/testguard run bash mixer/test/graph.sh python3 -IB mixer/test/t_mixer.py
# The command runs inside the private session; mixer/test/graph.py starts and stops the daemons.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
[ $# -gt 0 ] || { echo "usage: graph.sh COMMAND..." >&2; exit 2; }
me=$(realpath -- "${BASH_SOURCE[0]}")

# ---- namespace jail: even a misconfigured WirePlumber cannot reach real sound hardware or the owner's session.
# User+mount namespace; tmpfs over the host system bus dir and /run/user/<uid> (no live PipeWire, session bus or Wayland
# socket), empty read-only tmpfs over the device directories, /dev/null over device nodes. A second user namespace maps
# us back to our own uid/gid, so files are owned normally inside.
if [ -z "${MIXER_JAIL:-}" ]; then
  command -v unshare >/dev/null || { echo "graph.sh: unshare is missing" >&2; exit 64; }
  # user + mount + NET namespace. Hide all of sysfs (the graph uses virtual nodes only), then a fresh tmpfs over ALL of /run: besides the
  # system bus and the runtime dir it holds host sockets that work across a network namespace (systemd-resolved does real DNS,
  # NetworkManager, wpa_supplicant, avahi, cups, udev, sshd). Only /run/dbus and /run/user/UID are recreated, empty.
  exec unshare --user --map-root-user --mount --net sh -c '
    U=$1; G=$2; SCRIPT=$3; shift 3
    mount -t tmpfs -o ro none /sys || exit 3
    mount -t tmpfs -o mode=755 none /run || exit 3
    mkdir -p /run/dbus "/run/user/$U" || exit 3
    [ -d /tmp/.X11-unix ] && { mount -t tmpfs -o ro none /tmp/.X11-unix || exit 3; }
    for d in /dev/snd /dev/input /dev/bus/usb /sys/class/rfkill; do [ -d "$d" ] && { mount -t tmpfs -o ro none "$d" || exit 3; }; done
    for f in /dev/rfkill /dev/uinput /dev/hidraw* /dev/video* /dev/dri/card*; do [ -e "$f" ] && { mount --bind /dev/null "$f" || exit 3; }; done
    exec unshare --user --map-user="$U" --map-group="$G" env MIXER_JAIL="$U" bash "$SCRIPT" "$@"' \
    _ "$(id -u)" "$(id -g)" "$me" "$@"
fi
# Preflight inside the jail; every failure is fatal and nothing has started yet.
jfail() { echo "graph.sh: FATAL: $*" >&2; exit 3; }
[ "$(id -u)" = "$MIXER_JAIL" ] || jfail "uid mapping inside the jail is wrong"
[ ! -e /run/dbus/system_bus_socket ] || jfail "the host system bus is visible in the jail"
for f in pipewire-0 bus; do [ ! -e "/run/user/$MIXER_JAIL/$f" ] || jfail "/run/user/$MIXER_JAIL/$f is visible in the jail"; done
for f in /run/user/"$MIXER_JAIL"/wayland-*; do [ ! -e "$f" ] || jfail "$f is visible in the jail"; done
[ -z "$(ls -A "/run/user/$MIXER_JAIL" 2>/dev/null)" ] || jfail "/run/user/$MIXER_JAIL is not empty in the jail"
# network: nothing but lo; no socket of any kind under /run; no host resolver
for i in $(awk -F: 'NR>2 {gsub(/ /,"",$1); print $1}' /proc/net/dev) $(ls /sys/class/net 2>/dev/null); do
  [ "$i" = lo ] || jfail "network interface '$i' exists inside the jail (only lo allowed)"
done
[ -z "$(find /run -type s 2>/dev/null | head -3)" ] || jfail "host sockets are visible under /run in the jail: $(find /run -type s | head -3)"
[ ! -e /run/systemd/resolve/io.systemd.Resolve ] || jfail "the host resolver socket is visible in the jail"
for d in /dev/snd /dev/input /dev/bus/usb /sys/class/rfkill; do
  [ ! -d "$d" ] || [ -z "$(ls -A "$d" 2>/dev/null)" ] || jfail "host $d is visible in the jail"
done
case $(realpath -m -- "${HYPRBRO_TEST_RUNTIME:-/nonexistent}") in /run|/run/*) jfail "the sandbox runtime dir is under /run" ;; esac
sandbox=$(mktemp -d "$HYPRBRO_TEST_SANDBOX/mxr.XXXXXX")
rt=$(mktemp -d "$HYPRBRO_TEST_RUNTIME/m.XXXXXX")
chmod 700 "$rt"
repo=$PWD
# Whatever the command leaves behind: graph.py lists the daemons it started in $sandbox/pids (pid TAB command name);
# a pid is only signaled while /proc/<pid>/comm still matches what was recorded.
cleanup() {
  local pid name
  if [ -f "$sandbox/pids" ]; then
    while IFS=$'\t' read -r pid name; do
      [ -n "$pid" ] && [ "$(cat "/proc/$pid/comm" 2>/dev/null)" = "$name" ] && kill "$pid" 2>/dev/null || true
    done < "$sandbox/pids"
  fi
  rm -rf -- "$sandbox"
  rmdir -- "$rt" 2>/dev/null || rm -rf -- "$rt"
}
trap cleanup EXIT
mkdir -p "$sandbox/config/pipewire/pipewire.conf.d" "$sandbox/state/hyprbro" "$sandbox/bin" \
  "$sandbox/config/wireplumber/wireplumber.conf.d" "$sandbox/data/wireplumber/scripts/bros"
cp mixer/wireplumber/bros-*.conf "$sandbox/config/wireplumber/wireplumber.conf.d/"
cp mixer/wireplumber/*.lua "$sandbox/data/wireplumber/scripts/bros/"
cat > "$sandbox/config/pipewire/pipewire.conf.d/50-mixer-test.conf" <<'CONF'
context.properties = {
  default.clock.rate = 48000
  default.clock.min-quantum = 512
}
context.objects = [
  { factory = adapter
    args = {
      factory.name = support.null-audio-sink
      node.name = mixer-speakers
      node.description = "Laptop Speakers"
      media.class = Audio/Sink
      device.form-factor = internal
      device.icon-name = audio-speakers
      device.bus = pci
      audio.position = [ FL FR ]
      monitor.passthrough = true
      priority.session = 2000
    } }
  { factory = adapter
    args = {
      factory.name = support.null-audio-sink
      node.name = mixer-headset
      node.description = "Arctis Headset"
      media.class = Audio/Sink
      device.form-factor = headset
      device.icon-name = audio-headset
      device.bus = usb
      audio.position = [ FL FR ]
      monitor.passthrough = true
      priority.session = 1000
    } }
  { factory = adapter
    args = {
      factory.name = support.null-audio-sink
      node.name = mixer-mystery
      node.description = "Mystery Box"
      media.class = Audio/Sink
      audio.position = [ FL FR ]
      monitor.passthrough = true
      priority.session = 500
    } }
  { factory = adapter
    args = {
      factory.name = support.null-audio-sink
      node.name = mixer-usbmic
      node.description = "USB Mic"
      media.class = Audio/Source
      device.form-factor = microphone
      device.icon-name = audio-input-microphone
      device.bus = usb
      audio.position = [ FL FR ]
      priority.session = 1500
    } }
]
CONF
# Stubs: systemd-run and systemctl record their argv; nothing ever reaches a real user manager.
for tool in systemd-run systemctl; do
  cat > "$sandbox/bin/stub-$tool" <<'STUB'
#!/bin/sh
printf '%s\n' "$*" >> "${MIXER_STUB_LOG:?}"
exit 0
STUB
  chmod 755 "$sandbox/bin/stub-$tool"
done
# NO_LIVE=0: the daemons must run here; the sandbox fence still guards every write.
env -i HOME="$sandbox" PATH=/usr/bin:/bin XDG_RUNTIME_DIR="$rt" PIPEWIRE_RUNTIME_DIR="$rt" PULSE_RUNTIME_PATH="$rt/pulse" \
    XDG_CONFIG_HOME="$sandbox/config" XDG_DATA_HOME="$sandbox/data" XDG_CACHE_HOME="$sandbox/cache" \
    XDG_STATE_HOME="$sandbox/state" HYPRBRO_STATE="$sandbox/state/hyprbro" HYPRBRO_ROOT="$repo" \
    HYPRBRO_TEST_SANDBOX="$HYPRBRO_TEST_SANDBOX" HYPRBRO_TEST_RUNTIME="$HYPRBRO_TEST_RUNTIME" HYPRBRO_NO_LIVE=0 \
    TMPDIR="${TMPDIR:-/tmp}" MIXER_JAIL="$MIXER_JAIL" MIXER_SYSTEMD_RUN="$sandbox/bin/stub-systemd-run" MIXER_SYSTEMCTL="$sandbox/bin/stub-systemctl" \
    MIXER_STUB_LOG="$sandbox/stub.log" nice -n 10 \
    dbus-run-session -- "$@"
