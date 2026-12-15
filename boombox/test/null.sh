#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Private PipeWire graph: one null sink, WirePlumber policy only, private D-Bus.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
sandbox=$(mktemp -d "$HYPRBRO_TEST_SANDBOX/bbx.XXXXXX")
trap 'rm -rf -- "$sandbox"' EXIT
rt=$(mktemp -d "$HYPRBRO_TEST_RUNTIME/n.XXXXXX")
chmod 700 "$rt"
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
# NO_LIVE=0: the daemon must run here; the sandbox fence (HYPRBRO_TEST_SANDBOX) still guards writes.
env -i HOME="$sandbox" PATH=/usr/bin:/bin XDG_RUNTIME_DIR="$rt" PIPEWIRE_RUNTIME_DIR="$rt" \
    XDG_CONFIG_HOME="$sandbox/config" XDG_DATA_HOME="$sandbox/data" XDG_CACHE_HOME="$sandbox/cache" \
    XDG_STATE_HOME="$sandbox/state" HYPRLAND_INSTANCE_SIGNATURE=fixture HYPRBRO_TEST_SANDBOX="$HYPRBRO_TEST_SANDBOX" \
    HYPRBRO_TEST_RUNTIME="$HYPRBRO_TEST_RUNTIME" HYPRBRO_NO_LIVE=0 TMPDIR="$TMPDIR" nice -n 10 \
    dbus-run-session -- python3 -IB boombox/test/null.py "$@"
