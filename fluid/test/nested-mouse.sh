#!/usr/bin/env bash
# fluid/test/nested-mouse.sh — the Mouse effects page and the real daemon path in a NESTED Hyprland.
#
# Studio's nested-layout recipe (studio/test/nested-layout.sh): Welcome's sandbox world (no real HOME), a private
# runtime dir and D-Bus, a nested Hyprland whose window on the parent is disabled before it draws, and one headless
# output (WLC, 1920x1080 at scale 1.5 = 1280x720 logical). Nothing reaches the live session.
#   1. Studio's Mouse effects page, captured at 1280x720 (window 1240x680) and 900x600: the effect tiles and the
#      Hackerman slider section; STUDIO_LAYOUT diagnostics must show it fits and scrolls.
#   2. cursor-fluid from the checkout, riding the Hackerman deck (so the deck's pairing = Hackerman, written by
#      `bro mouse deck-sync`), driven by its own synthetic pointer (`--bench 6 WLC sweep`): a grim of the output
#      mid-sweep, the CF_DEBUG log (effect frames, unchanged frames) and the bench summary.
# Evidence: $TMPDIR/nested-mouse.XXXX (logs, PNGs); stills go to fluid/shots/nested-*.webp.
# Holds ~/.cache/hyprbro/qemu/vm.lock for the whole run (charter rule 4).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
fluid=$(dirname "$here")
# shellcheck disable=SC1091
. "$fluid/../welcome/test/world.sh"
lock="$HOME/.cache/hyprbro/qemu/vm.lock"
mkdir -p "$(dirname "$lock")"
exec 9>"$lock"
flock 9
parent_runtime=${XDG_RUNTIME_DIR:?No parent XDG runtime}
parent_socket=${WAYLAND_DISPLAY:?No parent Wayland display}
[[ "$parent_socket" = /* ]] || parent_socket="$parent_runtime/$parent_socket"
export TMPDIR=${TMPDIR_FLUID:-$HOME/.cache/hyprbro/tmp/fluid}
mkdir -p "$TMPDIR"
out=$(mktemp -d "$TMPDIR/nested-mouse.XXXXXX")
shots="$fluid/shots"
echo "evidence in $out"
canary "$out/canary.before"
mkdir -m 700 "$out/setup-runtime"
XDG_RUNTIME_DIR="$out/setup-runtime" world_setup "$out/world"
for component in "$REPO"/*/component.json; do
    dir=${component%/component.json}
    [[ -e "$TR/${dir##*/}" ]] || ln -s "$dir" "$TR/${dir##*/}"
done
pages="$SB/.local/share/hyprbro/customize"
printf 'name=fluid\n' >"$SB/.local/state/hyprbro/installed/fluid"
mkdir -p "$SB/.config/cursor-fluid"
cp "$fluid/config.default" "$SB/.config/cursor-fluid/config"
runtime=$(mktemp -d "/run/user/$(id -u)/fm.XXXXXX")
WENV+=(XDG_RUNTIME_DIR="$runtime" PATH="$TR/bin:/usr/bin:/bin" WELCOME_BRO= HYPRBRO_NO_LIVE=1)  # the real bro, not Welcome's stub
XDG_RUNTIME_DIR="$out/setup-runtime" wenv "$TR/bin/bro" deck ride hackerman --no-hooks >"$out/ride.log" 2>&1 || true
wenv python3 -I "$TR/fluid/lib/mouse.py" deck-sync >"$out/deck-sync.log" 2>&1
grep -q '^effect = hackerman' "$SB/.config/cursor-fluid/config.effect" || { echo "the Hackerman deck did not pair Hackerman" >&2; exit 1; }
mapfile -t bus < <(wenv dbus-daemon --session --fork --print-address=1 --print-pid=1)
WENV+=(DBUS_SESSION_BUS_ADDRESS="${bus[0]}")
compositor='' studio='' wallpaper='' daemon=''
cleanup() {
    local result=$?
    for pid in "$daemon" "$studio" "$wallpaper" "$compositor" "${bus[1]}"; do
        [[ -z "$pid" ]] || kill "$pid" 2>/dev/null || true
    done
    wait 2>/dev/null || true
    rm -rf -- "$runtime"
    canary "$out/canary.after"
    cmp -s "$out/canary.before" "$out/canary.after" || { echo "Live HOME canary changed" >&2; result=1; }
    exit "$result"
}
trap cleanup EXIT
sed -e 's|^hl\.monitor({ output = "WAYLAND-1".*|hl.monitor({ output = "WAYLAND-1", disabled = true })|' \
    -e 's/@SIZE@/1920x1080/' -e 's/@SCALE@/1.5/' "$REPO/welcome/test/nested.lua" >"$out/nested.lua"
cat >>"$out/nested.lua" <<'LUA'
hl.config({ decoration = { active_opacity = 1.0, inactive_opacity = 1.0 } })
hl.window_rule({ match = { title = "^BrOS Studio$" }, float = true, center = true })
LUA
"${WENV[@]}" WAYLAND_DISPLAY="$parent_socket" HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 \
    nice -n 10 Hyprland -c "$out/nested.lua" >"$out/hyprland.log" 2>&1 &
compositor=$!
signature='' socket=''
for (( attempt=0; attempt<100; attempt++ )); do
    for lk in "$runtime"/hypr/*/hyprland.lock; do
        [[ -r "$lk" ]] || continue
        { read -r pid; read -r socket; } <"$lk" || continue
        [[ "$pid" = "$compositor" ]] || continue
        signature=${lk%/hyprland.lock}
        signature=${signature##*/}
        break 2
    done
    kill -0 "$compositor" || { tail -20 "$out/hyprland.log" >&2; exit 1; }
    sleep 0.1
done
[[ -n "$signature" && -S "$runtime/$socket" ]] || { echo "Nested socket missing" >&2; exit 1; }
WENV+=(WAYLAND_DISPLAY="$socket" HYPRLAND_INSTANCE_SIGNATURE="$signature" HYPRBRO_HYPR_SIG="$signature")
hc() { wenv hyprctl -i "$signature" "$@"; }
hc output create headless WLC >/dev/null
hc eval 'hl.monitor({ output = "WLC", mode = "1920x1080", position = "4000x0", scale = 1.5 })' >/dev/null
hc dispatch 'hl.dsp.focus({ monitor = "WLC" })' >/dev/null
"${WENV[@]}" WELCOME_TEST_WALLPAPER="$REPO/longboard/decks/hackerman/wallpaper.jpg" \
    nice -n 10 qs -p "$REPO/welcome/test/bg/shell.qml" >"$out/wallpaper.log" 2>&1 &
wallpaper=$!
sleep 1.5

window() { hc clients -j | jq -ce '[.[] | select(.title == "BrOS Studio")] | first // empty'; }

capture() { # TAG W H KEY
    local tag=$1 width=$2 height=$3 key=$4 log="$out/studio-$1-$4.log" geometry='' diagnostic=''
    "${WENV[@]}" STUDIO_TEST_WIDTH="$width" STUDIO_TEST_HEIGHT="$height" STUDIO_TEST_LAYOUT=1 STUDIO_TEST_KEY="$key" \
        nice -n 10 "$TR/bin/bro" studio mouse >"$log" 2>&1 &
    studio=$!
    for (( attempt=0; attempt<100; attempt++ )); do
        geometry=$(window) && [[ -n "$geometry" ]] && break
        kill -0 "$studio" || { cat "$log" >&2; return 1; }
        sleep 0.1
    done
    local addr
    addr=$(jq -r '.address' <<<"$geometry")
    hc dispatch "hl.dsp.window.resize({ x = $width, y = $height, window = \"address:$addr\" })" >/dev/null
    hc dispatch "hl.dsp.window.center({ window = \"address:$addr\" })" >/dev/null
    for (( attempt=0; attempt<300; attempt++ )); do
        diagnostic=$(sed -n 's/^.*STUDIO_LAYOUT //p' "$log" | tail -n1)
        if [[ -n "$diagnostic" ]] && jq -e --arg key "$key" --argjson w "$width" --argjson h "$height" \
            '.width == $w and .height == $h and .stageFits and .page == "mouse" and .key == $key and .error == ""
             and (.optionCount * 34 <= .viewport or .scrollExtent > .viewport)' <<<"$diagnostic" >/dev/null; then break; fi
        sleep 0.1
    done
    (( attempt < 300 )) || { tail -20 "$log" >&2; echo "layout never settled ($tag $key): $diagnostic" >&2; return 1; }
    printf '%s\n' "$diagnostic" >"$out/studio-$tag-$key.layout.json"
    sleep 1.2   # tile previews / the slider's rendered candidate
    geometry=$(window)
    local area
    area=$(jq -er '"\(.at[0]),\(.at[1]) \(.size[0])x\(.size[1])"' <<<"$geometry")
    wenv grim -g "$area" "$out/studio-$tag-$key.png"
    nice -n 10 magick "$out/studio-$tag-$key.png" -quality 86 "$shots/nested-studio-$tag-${key//./-}.webp"
    if grep -nE 'ReferenceError|TypeError|Cannot read|Unable to assign|Cannot open: file:' "$log"; then
        echo "QML diagnostics ($tag $key)" >&2; return 1
    fi
    echo "studio $tag $key: $(jq -c '{viewport, scrollExtent, optionCount, stageFits}' <<<"$diagnostic")"
    kill "$studio"; wait "$studio" 2>/dev/null || true; studio=
    for (( attempt=0; attempt<50; attempt++ )); do [[ -z "$(window)" ]] && return 0; sleep 0.1; done
}

wenv python3 -IB "$TR/studio/model.py" facts mouse >"$out/facts.json" 2>&1 || true
head -c 300 "$out/facts.json"; echo
grep -q '"current":"hackerman"' "$out/facts.json" || { echo "Studio does not see the Hackerman deck's Hackerman" >&2; exit 1; }
capture 1280x720 1240 680 effect
capture 1280x720 1240 680 hackerman.density
capture 900x600 900 600 effect
capture 900x600 900 600 hackerman.palette

# 2. the daemon: the checkout's cursor-fluid + Hackerman's atlas, the Hackerman deck's pairing, a synthetic sweep
make -s -C "$fluid" build >/dev/null
"${WENV[@]}" CF_DEBUG=1 CF_FX_DATA="$fluid" nice -n 10 "$fluid/cursor-fluid" --bench 6 WLC sweep >"$out/bench.txt" 2>"$out/daemon.log" &
daemon=$!
sleep 1.6
wenv grim -o WLC "$out/daemon-sweep.png"
sleep 0.9
wenv grim -o WLC "$out/daemon-sweep-2.png"
wait "$daemon" || true
daemon=
nice -n 10 magick "$out/daemon-sweep.png" -resize 50% -quality 86 "$shots/nested-daemon-hackerman.webp"
cat "$out/bench.txt"
grep -q "effect hackerman" "$out/daemon.log" || { echo "the daemon never drew Hackerman" >&2; tail -20 "$out/daemon.log" >&2; exit 1; }
grep -c "effect hackerman" "$out/daemon.log" | sed 's/^/daemon effect log lines: /'
grep -c "(unchanged)" "$out/daemon.log" | sed 's/^/daemon unchanged-frame log lines: /' || true
echo "nested-mouse: ok"
