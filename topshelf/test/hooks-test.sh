#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh" || exit 3  # test guard: docs/TEST-GUARD.md
# topshelf/test/hooks-test.sh - run every Top Shelf hook against a throwaway HOME (never the live one).
# Seeds the sandbox with a copy of Noctalia config.toml and synthetic plugin settings, checks file effects, validates
# the merged Noctalia config with `noctalia config validate`, and that uninstall leaves the user's files alone.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$(dirname "$HERE")")"
REAL_HOME="$HOME"
SB="${TS_HOOKTEST:-$REAL_HOME/.cache/hyprbro/tmp/topshelf/hooktest}"
export TMPDIR="$REAL_HOME/.cache/hyprbro/tmp/topshelf"
mkdir -p "$TMPDIR"
rm -rf "$SB"; mkdir -p "$SB/.config/noctalia" "$SB/.local/state/noctalia"
cp "$ROOT/core/base/noctalia/config.toml" "$SB/.config/noctalia/config.toml"   # the BrOS default, never the owner's
printf '[plugins]\nenabled = [ "fixture/other" ]\n' > "$SB/.local/state/noctalia/settings.toml"
cfg_sha=$(sha256sum "$SB/.config/noctalia/config.toml" | cut -c1-64)

pass=0 fail=0
ok() { echo "  ok   $*"; pass=$((pass + 1)); }
bad() { echo "  FAIL $*"; fail=$((fail + 1)); }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
run() { # hook args...   (env -i: nothing from the agent shell - XDG_* in particular - leaks in)
    env -i PATH="/usr/local/bin:/usr/bin:/bin" LANG="${LANG:-C.UTF-8}" HOME="$SB" TMPDIR="$TMPDIR" \
        HYPRBRO_NO_LIVE=1 HYPRBRO_ROOT="$ROOT" "$ROOT/topshelf/hooks/$1" "${@:2}"
}
validate() {
    env HOME="$SB" NOCTALIA_CONFIG_HOME="$SB/.config" NOCTALIA_STATE_HOME="$SB/.local/state" \
        NOCTALIA_DATA_HOME="$SB/.local/share" XDG_CACHE_HOME="$SB/.cache" noctalia config validate >/dev/null 2>&1
}
T="$SB/.config/noctalia/topshelf.toml"
P="$SB/.local/share/noctalia/plugins/topshelf"
S="$SB/.local/state/hyprbro"

echo "install"
run install >/dev/null 2>&1; check "install exits 0" '[ $? -eq 0 ]'
check "Bluetooth panel and controller controls" '[ -f "$P/panel_bluetooth.luau" ] && [ -f "$P/lib/controller.luau" ]'
check "plugin files" '[ -f "$P/plugin.toml" ] && [ -f "$P/lib/core.luau" ] && [ -f "$P/translations/en.json" ]'
check "launcher entry for HyprBro Customize" '[ -f "$SB/.local/share/applications/hyprbro-customize.desktop" ]'
check "skin images + customize page installed" '[ -f "$P/assets/skins/hearts/full.png" ] && [ -f "$P/assets/skins/potion/L8.png" ] && [ -f "$P/assets/customize/topshelf.json" ]'
check "meter layout, poster and motion preview installed" '[ -f "$P/pieces.luau" ] && [ -f "$P/assets/customize/examples/meter-layout-horizon.png" ] && [ -f "$P/assets/customize/examples/meter-layout-horizon.gif" ]'
check "hollow slash mask installed" '[ -f "$P/assets/skins/slash-empty.svg" ]'
check "topshelf.toml written" 'grep -q "hyprbro/topshelf:rack" "$T"'
check "fragment written" '[ -f "$SB/.config/hypr/hyprbro/60-topshelf.lua" ]'
check "fragment takes over SUPER+X (shelf)" 'grep -q "hl.bind(\"SUPER + X\"" "$SB/.config/hypr/hyprbro/60-topshelf.lua" && grep -q "action = \"quick_controls.open\"" "$SB/.config/hypr/hyprbro/60-topshelf.lua" && grep -q "topshelf:shelf" "$SB/.config/hypr/hyprbro/60-topshelf.lua"'
check "plugin enabled in settings.toml" 'grep -q "\"hyprbro/topshelf\"" "$SB/.local/state/noctalia/settings.toml"'
check "backup of config.toml" '[ -f "$S/topshelf/backup/config.toml.pre-topshelf" ]'
check "merged config validates" 'validate'
run install >/dev/null 2>&1; check "re-install idempotent (one enable entry)" '[ "$(grep -o "\"hyprbro/topshelf\"" "$SB/.local/state/noctalia/settings.toml" | wc -l)" = 1 ]'

echo "deck"
deck="$SB/deck.json"
cat >"$deck" <<'EOF'
{"name":"spirit","title":"Spirit Fire","palette":{"rainbow":["#3a7bff","#38d9de","#b669ff"],"accent":"#3a7bff","accent2":"#b669ff","good":"#45da72","warn":"#ffdf44","bad":"#ff4545"},
 "topshelf":{"profile":"hud","segments":10,"meter_colors":"heat"}}
EOF
run deck "$deck" >/dev/null 2>&1; check "deck exits 0" '[ $? -eq 0 ]'
check "deck colors applied" 'grep -q "#3a7bff" "$T" && grep -q "segments = 10" "$T" && grep -q "profile=hud" "$T"'
check "deck config validates" 'validate'

echo "send"
run send chill >/dev/null 2>&1; check "send chill exits 0" '[ $? -eq 0 ]'
run send bogus >/dev/null 2>&1; check "send rejects unknown level" '[ $? -eq 2 ]'

echo "bro shelf (local options)"
shelf() { env -i PATH="/usr/local/bin:/usr/bin:/bin" HOME="$SB" TMPDIR="$TMPDIR" HYPRBRO_NO_LIVE=1 HYPRBRO_ROOT="$ROOT" \
    "$ROOT/topshelf/bin/bro-shelf" "$@"; }
out=$(shelf set profile cockpitx 2>&1); rc=$?
check "shelf rejects an invalid profile without creating settings" '[ "$rc" -ne 0 ] && [[ "$out" == *cockpit*island*hud* ]] && [ ! -e "$SB/.config/hyprbro/topshelf.json" ]'
shelf set profile cockpit >/dev/null
saved=$(sha256sum "$SB/.config/hyprbro/topshelf.json" "$T")
shelf profile arcade >/dev/null
check "Arcade uses the charge and processor readings" 'grep -q "hp = true" "$T" && grep -q "headline = true" "$T"'
shelf set profile cockpit >/dev/null
check "switching back restores the same settings and bar" '[ "$saved" = "$(sha256sum "$SB/.config/hyprbro/topshelf.json" "$T")" ]'
shelf set pill_finish crystal >/dev/null
run deck "$deck" >/dev/null
check "a local tray finish survives a Deck change" 'grep -Fxq "tray_finish = \"crystal\"" "$T"'
shelf unset pill_finish >/dev/null
check "resetting Pill finish restores Clear" 'grep -Fxq "tray_finish = \"clear\"" "$T"'
out=$(export -f shelf; export SB ROOT; script -qec "bash -c 'shelf unset pill_finish'" /dev/null </dev/null)
check "a person reads what was set, not the settings file" '[[ "$out" == "pill finish: back to the Deck"* ]]'
out=$(shelf timer banana 2>&1); rc=$?
check "a timer needs a length" '[ "$rc" -ne 0 ] && [[ "$out" == *"timer 25m"* ]]'
out=$(shelf set made_up true 2>&1); rc=$?
check "shelf rejects an unknown key and lists valid keys" '[ "$rc" -ne 0 ] && [[ "$out" == *made_up*Choose:*profile* ]]'
out=$(shelf set battery_skin wrong 2>&1); rc=$?
check "shelf rejects an invalid enum without changing generated or saved settings" '[ "$rc" -ne 0 ] && [[ "$out" == *hearts*segments*potion* ]] && [ "$saved" = "$(sha256sum "$SB/.config/hyprbro/topshelf.json" "$T")" ]'
out=$(shelf set meters '["cpu","wrong"]' 2>&1); rc=$?
check "shelf rejects an invalid meter list before writing" '[ "$rc" -ne 0 ] && [[ "$out" == *cpu*gpu* ]] && [ "$saved" = "$(sha256sum "$SB/.config/hyprbro/topshelf.json" "$T")" ]'
out=$(shelf colors heat absent 2>&1); rc=$?
check "shelf rejects an invalid meter in a color override before writing" '[ "$rc" -ne 0 ] && [[ "$out" == *cpu*gpu* ]] && [ "$saved" = "$(sha256sum "$SB/.config/hyprbro/topshelf.json" "$T")" ]'
shelf unset profile >/dev/null
shelf skin hearts >/dev/null; check "shelf skin hearts -> cell skin" 'grep -q "skin = \"hearts\"" "$T"'
shelf hearts three >/dev/null
shelf set battery_pixel true >/dev/null
shelf skin potion >/dev/null
shelf skin hearts >/dev/null
check "restoring hearts keeps count and pixel art" 'grep -Fxq "hearts = \"three\"" "$T" && grep -Fxq "pixel = true" "$T" && validate'
shelf unset battery_hearts >/dev/null
shelf unset battery_pixel >/dev/null
check "Claude and Codex usage stays off the bar until someone turns it on" '! grep -q "ts_usage" "$T" && validate'
shelf set show_usage true >/dev/null
check "showing Claude and Codex usage puts it before the power button" 'grep -q "\"ts_usage\", \"ts_power\"" "$T" && validate'
shelf unset show_usage >/dev/null
shelf set show_battery false >/dev/null
check "hiding the battery removes only the cell" '! grep -q "ts_cell" "$T" && grep -q "hyprbro/topshelf:rack" "$T" && validate'
shelf unset show_battery >/dev/null
check "restoring battery visibility preserves the skin" 'grep -q "ts_cell" "$T" && grep -q "skin = \"hearts\"" "$T"'
expected=$(python3 -IB -c 'import hashlib,json,sys; print(json.dumps(["show_battery",[],hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest()]))' "$deck")
reviewed() {
    env -i PATH="/usr/bin:/bin" HOME="$SB" TMPDIR="$TMPDIR" HYPRBRO_NO_LIVE=1 HYPRBRO_ROOT="$ROOT" \
        HYPRBRO_DECK="$deck" HYPRBRO_SHELF_EXPECTED="$expected" "$ROOT/topshelf/bin/bro-shelf" "$@"
}
reviewed set show_battery false >/dev/null
check "a matching reviewed change reaches the owner" '[ $? -eq 0 ] && ! grep -q "ts_cell" "$T"'
reviewed set show_battery true >/dev/null 2>&1
check "a stale reviewed choice cannot overwrite the saved value" '[ $? -ne 0 ] && ! grep -q "ts_cell" "$T"'
shelf unset show_battery >/dev/null
printf '\n' >>"$deck"
reviewed set show_battery false >/dev/null 2>&1
check "a changed Deck also invalidates a reviewed choice" '[ $? -ne 0 ] && grep -q "ts_cell" "$T"'
shelf colors heat temp >/dev/null; check "shelf colors heat temp -> per-meter map" 'grep -q "meter_colors = { \"temp\" = \"heat\" }" "$T"'
shelf viz on >/dev/null; check "shelf viz on -> spectrum placed (full-send)" 'grep -q "hyprbro/topshelf:viz" "$T"'
check "options validate" 'validate'
shelf unset viz >/dev/null; shelf unset battery_skin >/dev/null; shelf unset meter_color_overrides >/dev/null
check "shelf unset restores" '! grep -q "hyprbro/topshelf:viz" "$T" && grep -q "skin = \"boost\"" "$T"'

echo "bail / unbail"
mkdir -p "$S"; : >"$S/bailed"
run bail >/dev/null 2>&1; check "bail exits 0" '[ $? -eq 0 ]'
check "bail parks topshelf.toml (stock bar)" '[ ! -e "$T" ] && [ -f "$S/topshelf/topshelf.toml.bailed" ]'
check "bailed config validates (user layer only)" 'validate'
out=$(run doctor 2>&1); check "doctor says bailed" '[[ "$out" == *bailed* ]]'
rm -f "$S/bailed"
run unbail >/dev/null 2>&1; check "unbail restores the layer" '[ -f "$T" ] && [ ! -e "$S/topshelf/topshelf.toml.bailed" ]'
out=$(run doctor 2>&1); rc=$?; check "doctor ok after unbail ($out)" '[ $rc -eq 0 ]'

echo "bail without python"
: >"$S/bailed"
env -i PATH=/usr/bin/nopython:/bin HOME="$SB" HYPRBRO_NO_LIVE=1 HYPRBRO_ROOT="$ROOT" /usr/bin/bash "$ROOT/topshelf/hooks/bail" >/dev/null 2>&1
check "bail works with a minimal PATH" '[ ! -e "$T" ]'
rm -f "$S/bailed"; run unbail >/dev/null 2>&1

echo "uninstall"
run install --uninstall >/dev/null 2>&1; check "uninstall exits 0" '[ $? -eq 0 ]'
check "plugin + layer + fragment gone" '[ ! -e "$P/plugin.toml" ] && [ ! -e "$T" ] && [ ! -e "$SB/.config/hypr/hyprbro/60-topshelf.lua" ]'
check "user config.toml untouched" '[ "$(sha256sum "$SB/.config/noctalia/config.toml" | cut -c1-64)" = "$cfg_sha" ]'
check "config validates after uninstall" 'validate'
check "plugin disabled offline (our id gone from settings.toml, the others kept)" \
    '! grep -q "\"hyprbro/topshelf\"" "$SB/.local/state/noctalia/settings.toml" && [ "$(grep -c "\"fixture/other\"" "$SB/.local/state/noctalia/settings.toml")" -ge 1 ]'

echo "fresh HOME: install + uninstall leaves nothing of ours behind (core system-test patch; core's own fragments.list/reload stay)"
FR="$SB-fresh"; rm -rf "$FR"; mkdir -p "$FR"
for a in "" --uninstall; do
    env -i PATH="/usr/local/bin:/usr/bin:/bin" LANG="${LANG:-C.UTF-8}" HOME="$FR" TMPDIR="$TMPDIR" \
        HYPRBRO_NO_LIVE=1 HYPRBRO_ROOT="$ROOT" "$ROOT/topshelf/hooks/install" $a >/dev/null 2>&1
done
left="$(cd "$FR" && find . -mindepth 1 \( -type f -o -type l \) -not -path './.local/state/hyprbro/fragments.list' -not -path './.local/state/hyprbro/reload*' | sort | tr '\n' ' ')"
check "no topshelf files or dirs left in a fresh HOME${left:+ (left: $left)}" '[ -z "$left" ] && [ ! -e "$FR/.local/state/hyprbro/topshelf" ]'
rm -rf "$FR"

echo "profiles validate (cockpit / hud / island, with and without a user bar)"
for prof in cockpit hud island; do
    for base in user fresh; do
        d="$SB/gen-$prof-$base"; mkdir -p "$d/cfg/noctalia" "$d/state/noctalia" "$d/data/noctalia/plugins"
        ln -sfn "$ROOT/topshelf/plugin" "$d/data/noctalia/plugins/topshelf"
        [ "$base" = user ] && cp "$SB/.config/noctalia/config.toml" "$d/cfg/noctalia/"
        printf '[plugins]\nenabled = ["hyprbro/topshelf"]\nsource = []\n' >"$d/state/noctalia/settings.toml"
        python3 -I "$ROOT/topshelf/tools/gen-noctalia.py" --profile "$prof" --base "$d/cfg/noctalia" >"$d/cfg/noctalia/topshelf.toml"
        if env NOCTALIA_CONFIG_HOME="$d/cfg" NOCTALIA_STATE_HOME="$d/state" NOCTALIA_DATA_HOME="$d/data" XDG_CACHE_HOME="$d/cache" \
            noctalia config validate >/dev/null 2>&1; then ok "$prof/$base validates"; else bad "$prof/$base validates"; fi
    done
done

echo "meter counters (synthetic RAPL sequences: startup race, wrap, suspend gap, reset, clock step, tick drift)"
if out="$(lua "$ROOT/topshelf/test/counters-test.lua" 2>&1)"; then ok "counters: $(echo "$out" | tail -1 | sed 's/^counters-test: //')"
else bad "counters: $(echo "$out" | grep FAIL | head -3 | tr '\n' ' ')"; fi

echo "the bar's side of reminders"
if out="$(cd "$ROOT" && lua topshelf/test/reminders.lua 2>&1)"; then ok "$out"; else bad "reminders: $(echo "$out" | head -1)"; fi

echo "names are there before they are called"
if out="$(python3 -I - "$ROOT/topshelf/plugin" <<'EOF'
# A local declared further down is nil to the code above it, and only that one moment finds out.
import re, sys
from pathlib import Path
late = []
for path in sorted(Path(sys.argv[1]).rglob("*.luau")):
    lines, first = path.read_text().split("\n"), {}
    for n, line in enumerate(lines):
        if m := re.match(r"local (?:function (\w+)|([\w, ]+?)(?:\s*[:=]|$))", line):
            for name in (m[1] or m[2]).split(","):
                first.setdefault(name.strip(), n)
    for name, n in first.items():
        for k in range(n):
            code = re.sub(r'"(?:\\.|[^"\\])*"|--.*$', '""', lines[k])
            if re.search(rf"(?<![\w.:]){name}\s*\(", code) and not re.search(rf"\blocal (?:function )?{name}\b|function[^)]*\b{name}\b", code):
                late.append(f"{path.name}:{k + 1} calls {name}, declared at {n + 1}")
sys.exit("; ".join(late) or 0)
EOF
)" 2>&1; then ok "every plugin file"; else bad "a call before its local"; fi

echo "what the meter graphs remember"
if out="$(cd "$ROOT" && lua topshelf/test/history.lua 2>&1)"; then ok "$out"; else bad "graphs: $(echo "$out" | head -1)"; fi

echo "the red dot (screenshots, a share, a screenshot during a share)"
if out="$(cd "$ROOT" && lua topshelf/test/sharing.lua 2>&1)"; then ok "$out"; else bad "red dot: $(echo "$out" | head -1)"; fi

echo "plugin lint"
if noctalia plugins lint "$ROOT/topshelf/plugin" 2>&1 | grep -q '0 errors'; then ok "lint: 0 errors"; else bad "lint"; fi

echo "split HOME guard (another sandbox stands in for the real home - nothing real is touched)"
OUTSIDE="$SB-outside"; rm -rf "$OUTSIDE"; mkdir -p "$OUTSIDE/.config/noctalia"
for h in install deck send unbail bail; do
    arg=""; [ "$h" = send ] && arg=chill
    env -i PATH=/usr/bin:/bin HOME="$SB" XDG_CONFIG_HOME="$OUTSIDE/.config" HYPRBRO_NO_LIVE=1 HYPRBRO_ROOT="$ROOT" \
        "$ROOT/topshelf/hooks/$h" $arg >/dev/null 2>&1
    rc=$?
    if [ $rc -eq 3 ] && [ -z "$(ls -A "$OUTSIDE/.config/noctalia")" ]; then ok "$h refuses a split HOME (exit 3, nothing written)"
    else bad "$h with split HOME: exit $rc, wrote: $(ls -A "$OUTSIDE/.config/noctalia")"; fi
done
rm -rf "$OUTSIDE"

echo "notify_style + Prism wiring (test/notify-style-test.sh)"
if out="$(TS_NOTIFYTEST="$SB-notify" bash "$ROOT/topshelf/test/notify-style-test.sh" 2>&1)"; then ok "notify-style: $(echo "$out" | tail -1 | sed 's/^== //')"
else bad "notify-style: $(echo "$out" | grep FAIL | head -3 | tr '\n' ' ')"; fi

echo "== $pass passed, $fail failed"
[ "$fail" -eq 0 ]
