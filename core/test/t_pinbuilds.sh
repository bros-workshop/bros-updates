#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# RELEASE-ONLY: the Pacer and Fluid cold rebuild and rollback check. It really builds both components against the
# installed Hyprland, so it is slow and needs the pinned compositor headers. Run it with
# `bash core/test/run.sh pinbuilds` when the pinned compositor libraries or the Pacer/Fluid build path change.
# It is NOT in the default preflight list (run.sh names), so a plain run.sh never builds.
T_NAME=pinbuilds
. "$(dirname "$0")/lib.sh"
set -u
t_world pinbuilds
st="$XDG_STATE_HOME/hyprbro"
"$R/bin/bro" pin allow >/dev/null

# --- real rebuild of pacer for the installed Hyprland, in an adopted sandbox: fragment switches over
# A PC on Halfpipe has the modules built in and no Hyprland headers, so there is nothing to build there.
if command -v Hyprland >/dev/null && [ -d "$R/pacer/src" ] && pkg-config --exists hyprland; then
    t_adopt_home "$HOME"
    "$R/bin/bro" install --adopt --only pacer --no-packages --no-root >"$W/inst.out" 2>&1
    check "adopt for the rebuild test ($(tail -n1 "$W/inst.out"))" grep -q "hypr-pacer/loader.lua" "$HOME/.config/hypr/hyprbro/40-pacer.lua"
    rm -f "$st/pin/notice"
    HYPRBRO_JOBS=3 timeout 900 "$R/bin/bro" pin rebuild --from-hook >"$W/rb2.out" 2>&1
    check "rebuild: built + installed" test -f "$HOME/.local/lib/hyprbro/pacer/current"
    commit=$(Hyprland --version-json | jq -r .commit)
    check "rebuild: build recorded for the installed Hyprland" grep -q "$commit" "$HOME/.local/lib/hyprbro/pacer/builds"
    check "rebuild: fragment now loads the HyprBro build" grep -q 'HyprBro.plugin_path(HyprBro.paths_used, "pacer")' "$HOME/.config/hypr/hyprbro/40-pacer.lua"
    check "rebuild: adopted options kept" grep -q "partial_preblur = true, partial_preblur_max_pct = 90" "$HOME/.config/hypr/hyprbro/40-pacer.lua"
    check "rebuild: fragment compiles" luac5.5 -p "$HOME/.config/hypr/hyprbro/40-pacer.lua"
    check "covered_cull off by default" grep -q "covered_cull = false" "$HOME/.config/hypr/hyprbro/40-pacer.lua"
    "$R/bin/bro" pacer set covered_cull true >/dev/null 2>&1
    check "bro pacer set covered_cull true → fragment" grep -q "covered_cull = true" "$HOME/.config/hypr/hyprbro/40-pacer.lua"
    check "  …and still compiles" luac5.5 -p "$HOME/.config/hypr/hyprbro/40-pacer.lua"
    "$R/bin/bro" pacer set covered_cull false >/dev/null 2>&1
    check "adopted machine: frame_cap stays off on the move (its block never had it)" grep -q "frame_cap = false" "$HOME/.config/hypr/hyprbro/40-pacer.lua"
    "$R/bin/bro" pacer set frame_cap true >/dev/null 2>&1
    check "bro pacer set frame_cap true → on" grep -q "frame_cap = true" "$HOME/.config/hypr/hyprbro/40-pacer.lua"
    "$R/bin/bro" pacer set frame_cap auto >/dev/null 2>&1
    check "frame_cap auto on the adopted machine → off again" grep -q "frame_cap = false" "$HOME/.config/hypr/hyprbro/40-pacer.lua"
    check "rebuild: login note says all good" grep -q "rebuilt its plugins (1) for it, all good" "$st/pin/notice"
    "$R/bin/bro" pin verify >"$W/verify.out" 2>&1; rc=$?
    check "verify passes ($(tail -n1 "$W/verify.out"))" test "$rc" -eq 0
    # round 3: the one-line pacer rollback on an adopted machine, and back
    "$R/bin/bro" pacer use legacy >"$W/use.out" 2>&1
    check "pacer use legacy refuses when the legacy build is gone" bash -c "grep -q 'legacy build is gone' '$W/use.out' && test -f '$HOME/.local/lib/hyprbro/pacer/current'"
    leg="$HOME/.local/lib/hypr-pacer"   # the hand-built one an adopted machine still has
    mkdir -p "$leg" && cp "$HOME/.local/lib/hyprbro/pacer/loader.lua" "$leg/" && echo hypr-pacer-0123456789ab.so >"$leg/current"
    : >"$leg/hypr-pacer-0123456789ab.so"
    "$R/bin/bro" pacer use legacy >"$W/use.out" 2>&1
    check "pacer use legacy: the adopted block again" grep -q "hypr-pacer/loader.lua" "$HOME/.config/hypr/hyprbro/40-pacer.lua"
    check "  …HyprBro build parked" test -f "$HOME/.local/lib/hyprbro/pacer/current.off" -a ! -e "$HOME/.local/lib/hyprbro/pacer/current"
    "$R/bin/bro" pacer status >"$W/pstatus.out" 2>&1
    check "  …status says so" grep -q "^parked" "$W/pstatus.out"
    "$R/bin/bro" pacer use hyprbro >>"$W/use.out" 2>&1
    check "pacer use hyprbro: back on the HyprBro build" grep -q 'HyprBro.plugin_path(HyprBro.paths_used, "pacer")' "$HOME/.config/hypr/hyprbro/40-pacer.lua"
else
    echo "SKIPPED: the real Pacer rebuild needs stock Hyprland and its headers; this PC has none"
fi

# --- round 3: bro fluid rebuild keeps what ran before; bro fluid rollback puts it back (real build)
if [ -d "$R/fluid/src" ] || [ -f "$R/fluid/Makefile" ]; then
    t_world pinfluid
    t_fake_component fluid 45 noreg
    rm -rf "$R/fluid" && cp -a "$REPO/fluid" "$R/fluid" && rm -f "$R/fluid/cursor-fluid"
    mkdir -p "$XDG_STATE_HOME/hyprbro/installed" "$HOME/.local/lib/hyprbro/fluid"
    echo time=test >"$XDG_STATE_HOME/hyprbro/installed/fluid"
    fb="$HOME/.local/lib/hyprbro/fluid/cursor-fluid"
    printf '#!/bin/sh\necho old\n' >"$fb" && chmod 755 "$fb"
    old=$(sha256sum "$fb" | cut -c1-64)
    HYPRBRO_NO_SYSTEMCTL=1 timeout 600 nice -n 10 "$R/bin/bro" fluid rebuild >"$W/frb.out" 2>&1
    check "fluid rebuild: the repo build installed ($(tail -n1 "$W/frb.out"))" grep -aq follow_send "$fb"
    check "  …the previous binary kept as .prev" test "$(sha256sum "$fb.prev" | cut -c1-64)" = "$old"
    check "  …and recorded (uninstall removes it)" grep -q "cursor-fluid.prev" "$XDG_STATE_HOME/hyprbro/manifest/fluid.tsv"
    "$R/bin/bro" fluid rollback >"$W/frl.out" 2>&1
    check "fluid rollback: the previous binary is back" test "$(sha256sum "$fb" | cut -c1-64)" = "$old"
    HYPRBRO_ROOT="$R" HYPRBRO_COMPONENT=fluid bash -c '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; bro_unput_all' >/dev/null 2>&1
    check "unput removes binary + .prev" test ! -e "$fb" -a ! -e "$fb.prev"
fi
t_done
