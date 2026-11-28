#!/usr/bin/env bash
# greeter-x11-test.sh THEME_DIR OUT [QT_SCALE] — the greeter on Qt's xcb platform (SDDM 0.21 runs its greeter
# on Xorg here: DisplayServer=x11) under a nested Hyprland's Xwayland with two outputs, GA 1920x1080 and
# GB 2560x1440. Started through the nested compositor so it gets that instance's DISPLAY. Grabs both outputs
# and the greeter's log. The theme copy keeps form_on_every_screen=false: the real primaryScreen logic runs.
set -uo pipefail
here=$(dirname "$(readlink -f "$0")")
src=$(readlink -f "$1") out=$2 scale=${3:-1}
mkdir -p "$out"; out=$(readlink -f "$out")
touch "$out/.canary"
work="$out/theme"; mkdir -p "$work"; cp -a "$src"/. "$work"/
before=$(hyprctl instances -j | jq -r '.[].instance' | tr '\n' ' ')
env -u DISPLAY -u HYPRLAND_INSTANCE_SIGNATURE HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 \
    nice -n 10 Hyprland -c "$here/${NESTED_CFG:-nested-x11.lua}" >"$out/hyprland.stdout" 2>&1 &
npid=$!
sig="" sock=""
for _ in $(seq 100); do
    read -r sig sock < <(hyprctl instances -j 2>/dev/null | jq -r --argjson p $npid --arg b "$before" \
        '.[] | .instance as $i | select(.pid == $p and (($b | split(" ")) | index($i) | not)) | "\($i) \(.wl_socket)"') || true
    [ -n "$sig" ] && break; sleep 0.1
done
[ -n "$sig" ] || { echo "nested instance not found"; kill $npid; exit 1; }
hc() { hyprctl -i "$sig" "$@"; }
trap 'hc dispatch "hl.dsp.exit()" >/dev/null 2>&1; sleep 1; kill $npid 2>/dev/null; kill -9 $npid 2>/dev/null' EXIT
for _ in $(seq 50); do hc monitors 2>/dev/null | grep -q '^Monitor' && break; sleep 0.1; done
hc output create headless GA >/dev/null; [ "${NESTED_CFG:-}" = nested-x11-single.lua ] || hc output create headless GB >/dev/null
sleep 1.5   # Xwayland comes up lazily
hc dispatch "hl.dsp.exec_cmd([[env QT_QPA_PLATFORM=xcb QT_SCALE_FACTOR=$scale sddm-greeter-qt6 --test-mode --theme $work > $out/client.log 2>&1]])" >/dev/null
sleep 6
for o in GA $([ "${NESTED_CFG:-}" = nested-x11-single.lua ] || echo GB); do WAYLAND_DISPLAY="$sock" grim -o "$o" "$out/$o.png" 2>>"$out/grim.err"; done
hc clients -j > "$out/clients.json" 2>/dev/null
c=$(find "${XDG_CONFIG_HOME:-$HOME/.config}" -newer "$out/.canary" -type f -not -path "*/t3code*" 2>/dev/null | head -3)
[ -z "$c" ] || { echo "WARNING: ~/.config changed during the test:"; echo "$c"; }
echo "clients: $(jq -r '.[] | "\(.class) \(.xwayland) \(.at) \(.size) mon=\(.monitor)"' "$out/clients.json" | tr '\n' ';')"
