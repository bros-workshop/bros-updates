#!/usr/bin/env bash
# Live-apply test in a NESTED Hyprland (+ an isolated Noctalia inside it): every deck is ridden with
# hyprctl eval against the nested instance only; Hyprland options are read back; Noctalia's color scheme
# and wallpaper are read back over its IPC; a screenshot per deck lands in longboard/shots/.
#
# Isolation: nested Hyprland via test/nested-lib.sh (own signature/socket, HYPRLAND_NO_SD_*, no Xwayland,
# cursor:sync_gsettings_theme=false). Noctalia runs with a throwaway HOME, NOCTALIA_*_HOME, a private
# session bus (dbus-run-session) and NO system bus, on the nested Wayland socket; its IPC socket is keyed
# on that socket name, so `noctalia msg` here can only reach it. polkit agent, templates, color-scheme
# sync and greeter sync are off in its config.
#   longboard/test/nested.sh [deck...]     (default: all six)  NO_NOCTALIA=1 to skip the shell
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
lb="$(dirname "$here")"
repo="$(dirname "$lb")"
export TMPDIR="${TMPDIR_LONGBOARD:-$HOME/.cache/hyprbro/tmp/longboard}"
OUT="$TMPDIR/nested-$(date +%H%M%S)"
mkdir -p "$OUT" "$lb/shots"
. "$here/nested-lib.sh"
. "$here/canary.sh"
canary_start "$OUT/canary"
decks=("$@")
[ ${#decks[@]} -eq 0 ] && decks=(golden-era sunset-cruise hellfire brain-freeze root-access business)
pass=0 fail=0 NOCT_PID=""
ok() { pass=$((pass + 1)); printf '  ok   %s\n' "$*"; }
no() { fail=$((fail + 1)); printf '  FAIL %s\n' "$*"; }
cleanup() {
    [ -n "$NOCT_PID" ] && kill "$NOCT_PID" 2>/dev/null
    nested_stop
}
trap cleanup EXIT

SB="$OUT/home"
# runtime hooks only run for registered components (core's registry, docs/COMPONENTS.md)
mkdir -p "$SB/.local/state/hyprbro/installed"
for c in core longboard send; do echo "time=test" >"$SB/.local/state/hyprbro/installed/$c"; done
# nested.lua loads the sandbox's fragments at parse time (like core's loader) once they exist
export HYPRBRO_TEST_FRAGMENTS="$SB/.config/hypr/hyprbro" HYPRBRO_TEST_RELOAD_DIR="$SB/.local/state/hyprbro/reload"
mkdir -p "$HYPRBRO_TEST_RELOAD_DIR"; date +%s.%N >"$HYPRBRO_TEST_RELOAD_DIR/stamp"   # exists before Hyprland arms the watch
nested_start "$OUT" || exit 1
LIVE_WL="${WAYLAND_DISPLAY:-wayland-1}"
[ "$NSOCK" != "$LIVE_WL" ] || { echo "nested socket equals the live one; refusing"; exit 1; }

mkdir -p "$SB/.config/noctalia" "$SB/.local/state/noctalia" "$SB/.local/share/noctalia" "$SB/.cache"
cat >"$SB/.config/noctalia/config.toml" <<'EOF'
[shell]
polkit_agent = false
launch_apps_as_systemd_services = false
setup_wizard_enabled = false
telemetry_enabled = false
    [shell.greeter_sync]
    auto_sync = false
[theme]
mode = "dark"
sync_color_scheme = false
    [theme.templates]
    enable_builtin_templates = false
    builtin_ids = []
[wallpaper]
transition_duration = 300
[bar.default]
thickness = 34
start = [ "launcher", "clock" ]
center = [ "workspaces" ]
end = [ "battery", "session" ]
EOF
# isolated environment for anything Noctalia-related
noct_env=(env -u DISPLAY HYPRBRO_TEST=1 HOME="$SB" NOCTALIA_CONFIG_HOME="$SB/.config" NOCTALIA_STATE_HOME="$SB/.local/state"
          NOCTALIA_DATA_HOME="$SB/.local/share" XDG_CACHE_HOME="$SB/.cache" XDG_CONFIG_HOME="$SB/.config"
          XDG_STATE_HOME="$SB/.local/state" XDG_DATA_HOME="$SB/.local/share"
          WAYLAND_DISPLAY="$NSOCK" HYPRLAND_INSTANCE_SIGNATURE="$NSIG" DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent
          NOCTALIA_DUMMY_BATTERY=1)

if [ "${NO_NOCTALIA:-0}" != 1 ]; then
    "${noct_env[@]}" dbus-run-session -- nice -n 10 noctalia >"$OUT/noctalia.log" 2>&1 &
    NOCT_PID=$!
    for _ in $(seq 1 80); do "${noct_env[@]}" noctalia msg status 2>/dev/null | grep -q barVisible && break; sleep 0.1; done
    if "${noct_env[@]}" noctalia msg status 2>/dev/null | grep -q barVisible; then ok "isolated Noctalia up on $NSOCK"
    else no "isolated Noctalia did not start (see $OUT/noctalia.log)"; fi
fi

nhc dispatch 'hl.dsp.focus({ monitor = "HBRO" })' >/dev/null
nested_term lbtA "kitty — ~/hyprbro"
nested_term lbtB "btop"
nested_term lbtC "notes"
sleep 0.5

# a test root with only core + longboard + send: no other component's hooks can run from this test
TR="$OUT/root"; mkdir -p "$TR"
for c in core longboard send; do ln -s "$repo/$c" "$TR/$c"; done
export HYPRBRO_ROOT="$TR"
BL="$TR/longboard/bin/bro-longboard"
opt() { nested_opt "$1"; }
for d in "${decks[@]}"; do
    echo "== $d"
    HYPRBRO_HYPR_SIG="$NSIG" HYPRBRO_NO_LIVE=0 "${noct_env[@]}" "$BL" --home "$SB" ride "$d" --only longboard send >"$OUT/ride-$d.log" 2>&1
    rc=$?
    [ $rc -eq 0 ] && ok "ride $d (exit 0)" || { no "ride $d (exit $rc)"; cat "$OUT/ride-$d.log"; }
    grep -q -E "applied live|queued|reload requested|unchanged" "$OUT/ride-$d.log" && ok "window look handed to the batch (eval or reload)" || no "window look not applied: $(grep longboard "$OUT/ride-$d.log" | head -2)"
    want=$(HOME="$SB" python3 -I -c "
import sys, json; sys.path.insert(0, '$lb/lib')
from longboard import deck
d = deck.resolve('$d'); w = d['window']
print(w['rounding'], w['border'], w['blur_passes'] if w['blur'] else 'x', w['opacity_active'], w['glow_range'])")
    read -r wr wb wp wo wg <<<"$want"
    [ "$(opt decoration:rounding)" = "$wr" ] && ok "rounding $wr" || no "rounding $(opt decoration:rounding) != $wr"
    [ "$(opt general:border_size)" = "$wb" ] && ok "border $wb" || no "border $(opt general:border_size) != $wb"
    python3 -c "import sys; sys.exit(abs(float('$(opt decoration:active_opacity)') - float('$wo')) > 1e-3)" && ok "active opacity $wo" || no "opacity $(opt decoration:active_opacity) != $wo"
    errs=$(nhc configerrors 2>/dev/null | grep -v -e '^$' | head -3)
    [ -z "$errs" ] && ok "no config errors" || no "config errors: $errs"
    if [ "${NO_NOCTALIA:-0}" != 1 ]; then
        sleep 0.8
        cs=$("${noct_env[@]}" noctalia msg color-scheme-get 2>&1)
        case "$d" in golden-era) [ "$cs" = "wallpaper m3-tonal-spot" ] ;; *) [ "$cs" = "custom hyprbro-$d" ] ;; esac \
            && ok "noctalia color scheme: $cs" || no "noctalia color scheme: $cs"
        wpp=$("${noct_env[@]}" noctalia msg wallpaper-get 2>&1)
        # the store copy of the deck's picture (longboard/lib/longboard/store.py): same bytes, a path no release owns
        case "$wpp" in "$SB/.local/share/hyprbro/wallpapers/files/"*) cmp -s "$wpp" "$lb/decks/$d/wallpaper.jpg" \
            && ok "noctalia wallpaper set (the store copy of $d's picture)" || no "noctalia wallpaper: wrong bytes $wpp" ;;
            *) no "noctalia wallpaper: $wpp" ;; esac
    fi
    nhc dispatch 'hl.dsp.focus({ window = "class:^(lbtA)$" })' >/dev/null
    sleep 1.2
    nested_shot "$OUT/$d.png" && python3 -c "
from PIL import Image
Image.open('$OUT/$d.png').convert('RGB').resize((1280, 720), Image.LANCZOS).save('$lb/shots/nested-$d.webp', quality=86)"
done

# reload path: the fragment must also work as config-time code (what core's loader runs on every parse)
echo "== config reload with the fragments loaded at parse time"
nhc reload >/dev/null 2>&1
sleep 0.8
errs=$(nhc configerrors 2>/dev/null | grep -v -e '^$' | head -3)
[ -z "$errs" ] && ok "reload: no config errors" || no "reload errors: $errs"
last="${decks[-1]}"
lr=$(HOME="$SB" python3 -I -c "import sys; sys.path.insert(0, '$lb/lib'); from longboard import deck; print(deck.resolve('$last')['window']['rounding'])")
[ "$(nested_opt decoration:rounding)" = "$lr" ] && ok "after reload the fragment (parse time) still gives rounding $lr" || no "after reload rounding $(nested_opt decoration:rounding) != $lr"

kill -0 "$NPID" 2>/dev/null && ok "nested Hyprland survived every ride" || no "nested Hyprland died"
canary_check "$OUT/canary" && ok "canary: real home untouched" || no "canary: real home changed"
cp "${XDG_RUNTIME_DIR}/hypr/$NSIG/hyprland.log" "$OUT/hyprland.log" 2>/dev/null
echo "nested longboard: $pass passed, $fail failed  (artifacts: $OUT, shots: $lb/shots/nested-*.webp)"
[ "$fail" -eq 0 ]
