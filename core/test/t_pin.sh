#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# bro pin: allowlist, hold/release against a scratch pacman.conf (checked with pacman's own parser), the
# untested-Hyprland path of the pacman hook, and frame_cap auto on a fresh install. The real Pacer and Fluid
# cold rebuilds and rollbacks are in the release-only t_pinbuilds.sh (not in the default preflight list).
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
check "hold: drop-in written" grep -q "^IgnorePkg = hyprland bros-halfpipe aquamarine" "$W/hyprbro-hold.conf"
check "hold: Include line under [options]" bash -c "sed -n '/^\[options\]/,/^\[/p' '$W/pacman.conf' | grep -qx 'Include = $W/hyprbro-hold.conf'"
got=$(pacman-conf --config "$W/pacman.conf" IgnorePkg 2>&1 | xargs)
check "hold: pacman-conf sees IgnorePkg ($got)" grep -q "hyprland bros-halfpipe aquamarine hyprutils hyprlang hyprgraphics hyprcursor" <<<"$got"
check "hold: pacman.conf backed up" test -f "$W/backup/pacman.conf.before-hold"
"$R/bin/bro" pin hold >/dev/null 2>&1
check "hold twice: still one Include line" test "$(grep -c "^Include = $W/hyprbro-hold.conf" "$W/pacman.conf")" -eq 1
"$R/bin/bro" pin release >"$W/rel.out" 2>&1
check "release: exit 0" test $? -eq 0
check "release: drop-in gone" test ! -e "$W/hyprbro-hold.conf"
check "release: pacman.conf byte-identical to before" test "$(sha256sum <"$W/pacman.conf")" = "$before"
check "release: pacman-conf parses" pacman-conf --config "$W/pacman.conf" Architecture
unset HYPRBRO_PACMAN_CONF HYPRBRO_HOLD_CONF HYPRBRO_BACKUP_DIR

# --- house compositor: the version query, hold expansion and hook follow the role (core/lib/roles.py)
fakepkg() { # ROOT NAME VERSION [PROVIDES...]: one entry of a fake pacman local DB
    local d="$1/var/lib/pacman/local/$2-$3"; mkdir -p "$d"
    { printf '%%NAME%%\n%s\n\n%%VERSION%%\n%s\n' "$2" "$3"; [ $# -le 3 ] || { printf '\n%%PROVIDES%%\n'; printf '%s\n' "${@:4}"; }; } >"$d/desc"
}
hypr_row() { HYPRBRO_ROLES_ROOT="$1" "$R/bin/bro" pin status 2>&1 | awk '$1 == "hyprland" { print $2 }'; }
mkdir -p "$W/db-stock" "$W/db-house" "$W/db-none" "$W/db-both"
fakepkg "$W/db-stock" hyprland 0.57.2-2
fakepkg "$W/db-house" bros-halfpipe 0.57.2-2 hyprland=0.57.2-2
fakepkg "$W/db-both" hyprland 0.56.0-1
fakepkg "$W/db-both" bros-halfpipe 0.57.2-2 hyprland=0.57.2-2
fakepkg "$W/db-none" kitty 0.51.1-1
fakepkg "$W/db-both" hyprutils 2:0.14.4-1
fakepkg "$W/db-both" bros-quickshell 2.0-1 quickshell=0.3.2-2
check "one inventory handles ordinary packages, missing packages and house versions" test \
    "$(python3 -I "$REPO/core/lib/roles.py" --root "$W/db-both" versions hyprutils quickshell noctalia)" = \
    $'hyprutils 0.14.4\nquickshell 0.3.2\nnoctalia —'
check "query: stock only" test "$(hypr_row "$W/db-stock")" = 0.57.2
check "query: house only (bros-halfpipe providing hyprland)" test "$(hypr_row "$W/db-house")" = 0.57.2
check "query: house wins over stock mid-swap" test "$(hypr_row "$W/db-both")" = 0.57.2
check "query: none installed shows no version" test "$(hypr_row "$W/db-none")" = "—"
check "hook: stock and house compositor are both targets" bash -c "grep -qx 'Target = hyprland' '$REPO/core/pin/90-hyprbro-rebuild.hook.in' && grep -qx 'Target = bros-halfpipe' '$REPO/core/pin/90-hyprbro-rebuild.hook.in'"
check "walkthrough: no beat queries the stock compositor package" bash -c "! grep -q 'pacman -Q[a-z]* .*hyprland' '$REPO/walkthrough/data/fixing.toml'"

# The house hook must neither invoke a compiler nor relabel the stock module.
revision=$(printf 'a%.0s' {1..40})
modules="$W/db-house/usr/lib/bros-halfpipe/$revision"
mkdir -p "$modules"
printf '{"version":"0.57.2","branch":"halfpipe","commit":"%s","abiHash":"%s_aq_0.16"}\n' "$revision" "$revision" >"$W/halfpipe.json"
(
    cd "$modules" || exit 1
    printf '%s_aq_0.16\n%s\n' "$revision" "$revision" >manifest
    for f in hypr-{bruddy,drip,kickflip,notices,outline,pacer,showoff-mixer}.so; do
        echo "$f" >"$f"
        sha256sum "$f" >>manifest
    done
)
house_pin() { HYPRBRO_ROLES_ROOT="$W/db-house" HYPRBRO_HYPRLAND_JSON="$W/halfpipe.json" "$R/bin/bro" pin "$@"; }
check "house hook verifies the package" house_pin rebuild --from-hook
check "house hook recorded the installed commit" grep -q "Halfpipe ${revision:0:12} verified" "$st/pin/state"
echo wrong >"$modules/hypr-bruddy.so"
house_pin verify >"$W/bad" 2>&1
check "pin refuses a changed house module" grep -q "Halfpipe module verification failed" "$W/bad"

# --- the pacman hook on an untested Hyprland: nothing built, plain-words note for the next login
printf '{"version":"0.58.0","commit":"%s","abiHash":"x"}\n' "$(printf 'b%.0s' $(seq 40))" >"$W/v058.json"
HYPRBRO_HYPRLAND_JSON="$W/v058.json" "$R/bin/bro" pin rebuild --from-hook >"$W/rb.out" 2>&1
check "untested: exits 0 (never fails pacman)" test $? -eq 0
check "untested: notice says what happened" grep -q "Hyprland updated to 0.58.0" "$st/pin/notice"
check "untested: state" grep -q "^untested 0.58.0" "$st/pin/state"
check "untested: nothing built" test ! -e "$HOME/.local/lib/hyprbro/pacer/current"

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

t_done
