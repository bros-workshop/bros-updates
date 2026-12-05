#!/usr/bin/env bash
# Pipe Up in a hidden nested Hyprland (Studio's pattern: the parent output disabled, a headless output WLC, a private
# HOME and runtime dir). Opens Bro Signal's three real dialogs on two decks at one scale, drives them with keys sent
# by the nested compositor, checks what came back, and saves a screenshot of each.
#   pipeup/test/nested.sh OUTDIR SCALE [DECK...]     (default decks: hackerman vaporwave; SCALE 1 or 1.5)
# At scale 1 it also runs the keyboard checks: Escape cancels, a refused Enter keeps the card open, holding Space on
# the eye reveals the secret. Takes the shared nested lock (~/.cache/hyprbro/qemu/vm.lock) only for the run itself.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
# shellcheck disable=SC1091
. "$here/../../welcome/test/world.sh"
out=$(realpath -m "${1:?usage: nested.sh OUTDIR SCALE [DECK...]}")
scale=${2:?scale}
shift 2
decks=("$@")
(( ${#decks[@]} )) || decks=(hackerman vaporwave)
parent_runtime=${XDG_RUNTIME_DIR:?No parent XDG runtime}
parent_socket=${WAYLAND_DISPLAY:?No parent Wayland display}
[[ "$parent_socket" = /* ]] || parent_socket="$parent_runtime/$parent_socket"
[[ -S "$parent_socket" ]] || { echo "Parent Wayland socket missing" >&2; exit 1; }
mkdir -p "$out"
work=$(mktemp -d "$out/run.XXXXXX")
shots="$out/shots"
mkdir -p "$shots"

canary "$work/canary.before"
mkdir -m 700 "$work/setup-runtime"
XDG_RUNTIME_DIR="$work/setup-runtime" world_setup "$work/world"
ln -s "$REPO/pipeup" "$TR/pipeup"
ln -s "$REPO/report" "$TR/report"
WENV+=(HYPRBRO_NO_LIVE=1 PATH="$TR/bin:/usr/bin:/bin")
# Resolve each deck and the report text before taking the lock.
for deck in "${decks[@]}"; do
    "${WENV[@]}" XDG_RUNTIME_DIR="$work/setup-runtime" "$TR/bin/bro" deck ride "$deck" --no-hooks >"$work/ride-$deck.log" 2>&1
    cp "$SB/.local/state/hyprbro/deck.json" "$work/deck-$deck.json"
    jq -e --arg d "$deck" '.name == $d' "$work/deck-$deck.json" >/dev/null
done
token="github_pat_$(head -c 60 /dev/urandom | base64 -w0 | tr -dc 'A-Za-z0-9' | head -c 82)"
token_sum=$(printf '%s' "$token" | sha256sum | cut -d' ' -f1)
machine=023bb1e0-033e-4bf6-ab48-b20e85902df6

exec 9>>"$HOME/.cache/hyprbro/qemu/vm.lock"
if ! flock -n 9; then echo "nested lock held; waiting"; flock 9; fi
started=$(date +%s)

runtime=$(mktemp -d "/run/user/$(id -u)/pu.XXXXXX")
WENV+=(XDG_RUNTIME_DIR="$runtime")
compositor='' wallpaper='' driver='' signature=''
cleanup() {
    local result=$?
    for pid in "$driver" "$wallpaper" "$compositor"; do [[ -z "$pid" ]] || kill "$pid" 2>/dev/null || true; done
    wait 2>/dev/null || true
    [[ -z "$signature" ]] || cp "$runtime/hypr/$signature/hyprland.log" "$work/hyprland-runtime.log" 2>/dev/null || true
    rm -rf -- "$runtime"
    canary "$work/canary.after"
    cmp -s "$work/canary.before" "$work/canary.after" || { echo "Live HOME canary changed" >&2; result=1; }
    echo "held the nested lock $(( $(date +%s) - started ))s"
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

sed -e 's|^hl\.monitor({ output = "WAYLAND-1".*|hl.monitor({ output = "WAYLAND-1", disabled = true })|' \
    -e 's/@SIZE@/1920x1080/' -e "s/@SCALE@/$scale/" "$REPO/welcome/test/nested.lua" >"$work/nested.lua"
cat "$REPO/pipeup/hypr/pipeup.lua" >>"$work/nested.lua"
echo 'hl.config({ decoration = { active_opacity = 1.0, inactive_opacity = 1.0 } })' >>"$work/nested.lua"
"${WENV[@]}" WAYLAND_DISPLAY="$parent_socket" HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 \
    nice -n 10 Hyprland -c "$work/nested.lua" >"$work/hyprland.log" 2>&1 &
compositor=$!
socket=''
for (( attempt=0; attempt<100; attempt++ )); do
    for lock in "$runtime"/hypr/*/hyprland.lock; do
        [[ -r "$lock" ]] || continue
        { read -r pid; read -r socket; } < "$lock" || continue
        [[ "$pid" = "$compositor" ]] || continue
        signature=${lock%/hyprland.lock}; signature=${signature##*/}
        break 2
    done
    kill -0 "$compositor" || { tail -20 "$work/hyprland.log" >&2; exit 1; }
    sleep 0.1
done
[[ -n "$signature" && -S "$runtime/$socket" ]] || { echo "Nested socket missing" >&2; exit 1; }
WENV+=(WAYLAND_DISPLAY="$socket" HYPRLAND_INSTANCE_SIGNATURE="$signature")
hc() { wenv hyprctl -i "$signature" "$@"; }
hc output create headless WLC >/dev/null
hc dispatch 'hl.dsp.focus({ monitor = "WLC" })' >/dev/null
hc eval "hl.monitor({ output = \"WLC\", mode = \"1920x1080\", position = \"4000x0\", scale = $scale })" >/dev/null
for (( attempt=0; attempt<50; attempt++ )); do
    hc monitors -j | jq -e --argjson s "$scale" 'any(.[]; .name == "WLC" and .scale == $s)' >/dev/null && break
    sleep 0.1
done

key() { hc dispatch "hl.dsp.send_shortcut({ mods = \"${2:-}\", key = \"$1\" })" >/dev/null; }
hold() { hc dispatch "hl.dsp.send_key_state({ mods = \"\", key = \"$1\", state = \"$2\" })" >/dev/null; }
paste() { printf '%s' "$1" | wenv wl-copy; sleep 0.15; key v CTRL; }
card_up() {
    for (( attempt=0; attempt<100; attempt++ )); do
        hc layers -j | jq -e 'any(.. | objects | select(has("namespace")); .namespace == "bro-pipeup")' >/dev/null && return 0
        kill -0 "$driver" 2>/dev/null || { echo "dialog driver exited before the card showed: $(cat "$work/result.json" 2>/dev/null)" >&2; return 1; }
        sleep 0.05
    done
    echo "no Pipe Up card" >&2; return 1
}
card_gone() {
    for (( attempt=0; attempt<60; attempt++ )); do
        kill -0 "$driver" 2>/dev/null || { wait "$driver" || true; driver=''; return 0; }
        sleep 0.05
    done
    echo "the dialog did not close" >&2; return 1
}
open() { # KIND DECK
    rm -f "$work/result.json"
    "${WENV[@]}" HYPRBRO_DECK="$work/deck-$2.json" python3 -I "$REPO/pipeup/test/drive.py" "$1" "$work/result.json" \
        >"$work/drive-$1.log" 2>&1 &
    driver=$!
    card_up
    sleep 0.9      # the entrance settles
}
shot() { wenv grim -o WLC "$shots/$1.png"; echo "shot $1"; }
expect() { jq -e "$1" "$work/result.json" >/dev/null || { echo "unexpected result: $(cat "$work/result.json")" >&2; exit 1; }; }

tag=${scale/./_}
tag="scale${tag}"
for deck in "${decks[@]}"; do
    [[ -z "$wallpaper" ]] || { kill "$wallpaper"; wait "$wallpaper" 2>/dev/null || true; }
    "${WENV[@]}" WELCOME_TEST_WALLPAPER="$REPO/longboard/decks/$deck/wallpaper.jpg" \
        nice -n 10 qs -p "$REPO/welcome/test/bg/shell.qml" >"$work/wallpaper.log" 2>&1 &
    wallpaper=$!
    sleep 0.6

    open line "$deck"
    paste "$machine"; sleep 0.3
    shot "machine-id-prompt-$deck-$tag"
    key Return; card_gone
    expect ".value == \"$machine\""

    open secret "$deck"
    paste "$token"; sleep 1.0
    shot "token-prompt-$deck-$tag"
    key Return; card_gone
    expect ".sha256 == \"$token_sum\""

    open text "$deck"
    shot "report-viewer-$deck-$tag"
    key Next; sleep 0.3
    shot "report-viewer-scrolled-$deck-$tag"
    key Escape; card_gone
    expect '.status == 0'
done

if [[ $scale = 1 ]]; then
    deck=${decks[0]}
    # Escape cancels and returns nothing; typing reaches the field without a click (focus starts there).
    open blank "$deck"
    key b; key r; key o
    key Escape; card_gone
    expect '.value == null'
    open blank "$deck"
    key b; key r; key o; key Return; card_gone
    expect '.value == "bro"'
    # A refused Enter keeps the card open and says why.
    open line "$deck"
    paste "not-a-machine"; key Return; sleep 0.5
    shot "machine-id-refused-$deck-$tag"
    kill -0 "$driver"
    key Escape; card_gone
    expect '.value == null'
    # Holding Space on the eye shows the token; letting go hides it.
    open secret "$deck"
    paste "$token"; sleep 0.6; key Tab; sleep 0.2
    hold space down; sleep 0.3
    shot "token-revealed-while-held-$deck-$tag"
    hold space up; sleep 0.2
    key Escape; card_gone
    expect '.sha256 == null'
    # The output under the card goes away: the card either moves to the remaining output or ends as a cancel;
    # it never leaves the caller waiting on nothing.
    hc output create headless SPARE >/dev/null
    open blank "$deck"
    hc output remove WLC >/dev/null
    sleep 1.5
    if kill -0 "$driver" 2>/dev/null; then
        hc layers -j | jq -e '.SPARE | .. | objects | select(has("namespace")) | select(.namespace == "bro-pipeup")' >/dev/null \
            || { echo "the card vanished but the dialog is still waiting" >&2; exit 1; }
        echo "output removed: the card moved to the remaining output"
        key Escape; card_gone
    else
        wait "$driver" || true; driver=''
        echo "output removed: the dialog ended with $(cat "$work/result.json")"
    fi
    expect '.value == null or has("unavailable")'
fi
echo "PIPEUP_NESTED_PASS $scale"
