#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# The shipped Hyprland side: every Lua file compiles (Lua 5.5), and the real Hyprland accepts the base
# config with `--verify-config` (no compositor starts) — with good, broken and timer-creating fragments,
# a local overlay, and while bailed. Runs in a throwaway HOME and runtime dir.
T_NAME=hypr
. "$(dirname "$0")/lib.sh"
LUAC=$(command -v luac5.5 || command -v luac)
for f in "$REPO"/hypr/*.lua "$REPO"/hypr/config/*.lua; do
    check "compiles: ${f#"$REPO"/}" "$LUAC" -p "$f"
done
# The pocket-size rule is for calculators. LibreOffice Calc is a spreadsheet.
CALC=$(sed -n 's/.*class = "\(\^[^"]*alc[^"]*\)".*/\1/p' "$REPO/hypr/config/windowrules.lua")
for app in org.gnome.Calculator org.kde.kcalc qalculate-gtk galculator; do
    check "pocket size: $app" grep -qE -- "$CALC" <<<"$app"
done
check_not "full size: LibreOffice Calc" grep -qE -- "$CALC" <<<libreoffice-calc
if ! command -v Hyprland >/dev/null; then echo "hypr: Hyprland not installed, skipping --verify-config"; t_done; exit; fi
t_world hypr
H="$HOME/.config/hypr"
mkdir -p "$H/hyprbro" "$H/local"
cp -a "$R/hypr/." "$H/"
rm -rf "$H/local-template"
verify() { # verify NAME [ONLY-ALLOWED-ERROR]: "config ok", or (with a 2nd arg) errors that all match it; never a crash
    local out rc
    out=$(env -i HOME="$HOME" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" PATH=/usr/bin:/bin timeout 30 Hyprland --verify-config -c "$H/hyprland.lua" 2>&1)
    rc=$?
    if [ "$rc" -eq 0 ] && grep -q "config ok" <<<"$out"; then ok; return; fi
    if [ -n "${2:-}" ] && [ "$rc" -le 1 ] && grep -q -- "$2" <<<"$out" &&
        ! sed -n '/Config parsing result/,$p' <<<"$out" | grep -v -- "$2" | grep -qi 'error\|require('; then ok; return; fi
    no "verify-config ($1): rc=$rc $(tail -n4 <<<"$out" | tr '\n' ' ')"
}
verify "base only"
"$R/bin/bro" workspaces set count 10
verify "ten persistent workspaces"
"$R/bin/bro" workspaces unset count
echo 'hl.config({ general = { gaps_in = 4 } })' >"$H/hyprbro/50-good.lua"
echo 'error("this fragment is broken on purpose")' >"$H/hyprbro/60-runtime-error.lua"
echo 'this is ( not lua' >"$H/hyprbro/61-syntax-error.lua"
echo 'hl.timer(function() end, { timeout = 1000, type = "oneshot" })' >"$H/hyprbro/62-timer.lua"
echo 'if hl.get_config("plugin.nope.enabled") ~= nil then hl.config({ plugin = { nope = { enabled = true } } }) end' >"$H/hyprbro/63-missing-plugin.lua"
printf 'hl.monitor({ output = "eDP-1", mode = "preferred", position = "auto", scale = 1.25 })\n' >"$H/local/monitors.lua"
echo 'error("my own mistake")' >"$H/local/zz-broken.lua"
# your own broken local/ file is reported by Hyprland itself (local/ loads through its require), fragments never are
verify "broken + timer fragments + local overlay" "local/zz-broken.lua"
mkdir -p "$XDG_STATE_HOME/hyprbro" && echo by=user >"$XDG_STATE_HOME/hyprbro/bailed"
verify "bailed" "local/zz-broken.lua"
rm -f "$H/hyprbro.lua"
verify "loader file missing (base still loads)"
t_done
