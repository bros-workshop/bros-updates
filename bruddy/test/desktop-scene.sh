#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Under nested-run + testguard. Usage: desktop-scene.sh SWAY_ARCHIVES OUTPUT [DRIVER.py]
set -euo pipefail
cd "$(dirname "$0")/../.."
export SCENE_BUILD="$HOME/scene" HYPRBRO_LIB="$HOME/.local/lib/hyprbro"
mkdir -p "$SCENE_BUILD" "$HYPRBRO_LIB/bruddy"
make -s -C bruddy BUILD="$SCENE_BUILD" "$SCENE_BUILD/surface" "$SCENE_BUILD/workspace-client" "$SCENE_BUILD/figure.so"
cp "$SCENE_BUILD/figure.so" "$HYPRBRO_LIB/bruddy/"
# Sway lacks Hyprland's lock notification. Compile a disposable, always-awake
# fixture client. Never change the lock or power checks in the shipped binary.
sed -e 's/ || !a.power || !a.lock//' \
    -e '/struct zwlr_output_power_v1 \*output =/,/add_listener(lock,/c\    a.awake = true;' \
    -e 's/a.width > 320/a.width > 1920/;s/a.height > 320/a.height > 1080/' \
    -e 's/\.plane = ZWLR_LAYER_SHELL_V1_LAYER_BOTTOM/.plane = ZWLR_LAYER_SHELL_V1_LAYER_BACKGROUND/' \
    bruddy/src/surface.c >"$SCENE_BUILD/fixture.c"
cc -O2 -I"$SCENE_BUILD" "$SCENE_BUILD/fixture.c" "$SCENE_BUILD"/{layer,viewport,idle,lock,power,fraction,xdg}.o \
    $(pkg-config --cflags --libs wayland-client cairo) -o "$SCENE_BUILD/fixture"
export HYPRBRO_BRUDDY_SURFACE="$SCENE_BUILD/fixture"
exec bash topshelf/test/sway-bed.sh "$1" -- python3 -IB "${3:-bruddy/test/desktop_scene.py}" "$2"
