#!/usr/bin/env bash
# showoff/film/run.sh WORKDIR CMD...  -  the ONLY way film capture, measurement and render steps run.
# CMD starts from an empty environment: a throwaway HOME with all four XDG dirs and a runtime dir under WORKDIR,
# HYPRBRO_NO_LIVE=1, and no WAYLAND_DISPLAY, HYPRLAND_INSTANCE_SIGNATURE or DBUS address at all, so nothing in it
# can find the live session even by accident (hyprctl, grim and friends have nowhere to connect). The rig's
# compositors are parentless (FILM_HEADLESS_SO, built here from headless.cpp, is preloaded into them by rig.py).
# The shared test-bed lock is held for exactly as long as CMD runs, at low priority: one test bed at a time for the
# whole project, and nobody's render overlaps anybody's measurement.
#   FILM_NO_LOCK=1    skip the lock (pure file work that uses neither a compositor nor much GPU)
set -euo pipefail
work=$(realpath -m "${1:?usage: run.sh WORKDIR CMD...}"); shift
root=$(realpath "$(dirname "$0")/../..")
real_home=$(getent passwd "$(id -u)" | cut -d: -f6)
lock="$real_home/.cache/hyprbro/qemu/vm.lock"
h="$work/home"
mkdir -p "$h/.config" "$h/.cache" "$h/.local/share" "$h/.local/state" "$work/tmp" "$work/rt"
chmod 700 "$work/rt"
so="$work/headless.so"
if [[ ! -s $so || $root/showoff/film/headless.cpp -nt $so ]]; then
    c++ -O1 -shared -fPIC -std=c++23 "$root/showoff/film/headless.cpp" \
        $(pkg-config --cflags --libs aquamarine pixman-1 libdrm) -o "$so.new" && mv "$so.new" "$so"
fi
set -- env -i HOME="$h" USER="$(id -un)" PATH=/usr/bin:/bin LANG=C.UTF-8 TMPDIR="$work/tmp" \
    XDG_CONFIG_HOME="$h/.config" XDG_CACHE_HOME="$h/.cache" XDG_DATA_HOME="$h/.local/share" XDG_STATE_HOME="$h/.local/state" \
    XDG_RUNTIME_DIR="$work/rt" HYPRBRO_ROOT="$root" HYPRBRO_NO_LIVE=1 FILM_HEADLESS_SO="$so" FILM_WORK="$work" \
    DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent \
    HYPRBRO_LIB="${HYPRBRO_LIB:-$real_home/.local/lib/hyprbro}" nice -n 10 "$@"
if [[ ${FILM_NO_LOCK:-} == 1 ]]; then exec "$@"; fi
exec flock -w "${FILM_LOCK_WAIT:-1800}" "$lock" "$@"
