#!/usr/bin/env bash
# Private PipeWire graph: one null sink, WirePlumber policy only, private D-Bus.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
sandbox=$(mktemp -d /tmp/bbx.XXXXXX)
trap 'rm -rf -- "$sandbox"' EXIT
mkdir -m 700 "$sandbox/run"
mkdir -p "$sandbox/config/pipewire/pipewire.conf.d"
cat > "$sandbox/config/pipewire/pipewire.conf.d/50-boombox-test.conf" <<'CONF'
context.properties = {
  default.clock.rate = 48000
  default.clock.min-quantum = 512
}
context.objects = [
  { factory = adapter
    args = {
      factory.name = support.null-audio-sink
      node.name = boombox-null
      media.class = Audio/Sink
      audio.position = [ FL FR ]
      monitor.passthrough = true
    }
  }
]
CONF
env -i HOME="$sandbox" PATH=/usr/bin:/bin XDG_RUNTIME_DIR="$sandbox/run" PIPEWIRE_RUNTIME_DIR="$sandbox/run" \
    XDG_CONFIG_HOME="$sandbox/config" XDG_DATA_HOME="$sandbox/data" XDG_CACHE_HOME="$sandbox/cache" \
    XDG_STATE_HOME="$sandbox/state" HYPRLAND_INSTANCE_SIGNATURE=fixture nice -n 10 \
    dbus-run-session -- python3 -IB boombox/test/null.py "$@"
