#!/usr/bin/env bash
# bro pin: allowlist, hold/release against a scratch pacman.conf (checked with pacman's own parser), the
# untested-Hyprland path of the pacman hook, and a real rebuild that switches an adopted pacer fragment.
T_NAME=pin
. "$(dirname "$0")/lib.sh"
set -u
t_world pin
st="$XDG_STATE_HOME/hyprbro"

# --- allow
"$R/bin/bro" pin allow >/dev/null
check "allow file from versions.lock" grep -qx "0.57" "$st/pin/allow"

# --- hold / release (sudo stub runs the command for real here, on scratch files)
printf '#!/usr/bin/env bash\necho "sudo $*" >>"%s"\nexec "$@"\n' "$CALLS" >"$W/stubs/sudo"
cp /etc/pacman.conf "$W/pacman.conf"
before=$(sha256sum <"$W/pacman.conf")
export HYPRBRO_PACMAN_CONF="$W/pacman.conf" HYPRBRO_HOLD_CONF="$W/hyprbro-hold.conf" HYPRBRO_BACKUP_DIR="$W/backup"
"$R/bin/bro" pin hold >"$W/hold.out" 2>&1; rc=$?
check "hold: exit 0 ($(tail -n1 "$W/hold.out"))" test "$rc" -eq 0
check "hold: drop-in written" grep -q "^IgnorePkg = hyprland aquamarine" "$W/hyprbro-hold.conf"
check "hold: Include line under [options]" bash -c "sed -n '/^\[options\]/,/^\[/p' '$W/pacman.conf' | grep -qx 'Include = $W/hyprbro-hold.conf'"
got=$(pacman-conf --config "$W/pacman.conf" IgnorePkg 2>&1 | xargs)
check "hold: pacman-conf sees IgnorePkg ($got)" grep -q "hyprland aquamarine hyprutils hyprlang hyprgraphics hyprcursor" <<<"$got"
check "hold: pacman.conf backed up" test -f "$W/backup/pacman.conf.before-hold"
"$R/bin/bro" pin hold >/dev/null 2>&1
check "hold twice: still one Include line" test "$(grep -c "^Include = $W/hyprbro-hold.conf" "$W/pacman.conf")" -eq 1
"$R/bin/bro" pin release >"$W/rel.out" 2>&1
check "release: exit 0" test $? -eq 0
check "release: drop-in gone" test ! -e "$W/hyprbro-hold.conf"
check "release: pacman.conf byte-identical to before" test "$(sha256sum <"$W/pacman.conf")" = "$before"
check "release: pacman-conf parses" pacman-conf --config "$W/pacman.conf" Architecture
unset HYPRBRO_PACMAN_CONF HYPRBRO_HOLD_CONF HYPRBRO_BACKUP_DIR

# --- the pacman hook on an untested Hyprland: nothing built, plain-words note for the next login
printf '{"version":"0.58.0","commit":"%s","abiHash":"x"}\n' "$(printf 'b%.0s' $(seq 40))" >"$W/v058.json"
HYPRBRO_HYPRLAND_JSON="$W/v058.json" "$R/bin/bro" pin rebuild --from-hook >"$W/rb.out" 2>&1
check "untested: exits 0 (never fails pacman)" test $? -eq 0
check "untested: notice says what happened" grep -q "Hyprland updated to 0.58.0" "$st/pin/notice"
check "untested: state" grep -q "^untested 0.58.0" "$st/pin/state"
check "untested: nothing built" test ! -e "$HOME/.local/lib/hyprbro/pacer/current"

# --- real rebuild of pacer for the installed Hyprland, in an adopted sandbox: fragment switches over
if command -v Hyprland >/dev/null && [ -d "$R/pacer/src" ]; then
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
    echo "pin: no Hyprland/pacer here, skipping the real rebuild"
fi

# --- round 3: frame_cap auto follows the rig on a fresh (not adopted) install
t_world pincap
t_fake_component pacer 40 noreg
rm -rf "$R/pacer" && cp -a "$REPO/pacer" "$R/pacer"
mkdir -p "$XDG_STATE_HOME/hyprbro/installed" "$HOME/.local/lib/hyprbro/pacer" "$HOME/.config/hyprbro"
echo time=test >"$XDG_STATE_HOME/hyprbro/installed/pacer"
echo hypr-pacer-000000000000.so >"$HOME/.local/lib/hyprbro/pacer/current"
printf '{"tier":"solid","caps":{"pacer_needed":true}}\n' >"$HOME/.config/hyprbro/rig.json"
pfrag() { HYPRBRO_ROOT="$R" HYPRBRO_COMPONENT=pacer "$R/pacer/hooks/install" --fragment >/dev/null 2>&1; grep -o "frame_cap = [a-z]*" "$HOME/.config/hypr/hyprbro/40-pacer.lua"; }
check "fresh install, DisplayLink rig: frame_cap on" test "$(pfrag)" = "frame_cap = true"
printf '{"tier":"solid","caps":{"pacer_needed":false}}\n' >"$HOME/.config/hyprbro/rig.json"
check "fresh install, no DisplayLink: frame_cap off" test "$(pfrag)" = "frame_cap = false"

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
