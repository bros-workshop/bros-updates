#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Verify the live Windows renderer with a hidden compositor and a disposable HOME.
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
parent=${WAYLAND_DISPLAY:?A parent Wayland socket is required}
[[ "$parent" = /* ]] || parent="${XDG_RUNTIME_DIR:?}/$parent"
[[ -S "$parent" ]]
work=$(mktemp -d /tmp/hb-window-test.XXXXXX)
mkdir -p "$work/home" "$work/runtime"
chmod 700 "$work/runtime"
sandbox() {
    env -i HOME="$work/home" XDG_RUNTIME_DIR="$work/runtime" WAYLAND_DISPLAY="$parent" \
        PATH="$root/bin:/usr/bin:/bin" HYPRBRO_NO_LIVE=1 nice -n 10 "$@"
}
preview() { sandbox "$root/longboard/bin/bro-window" preview "$@"; }
cleanup() {
    preview test --close >/dev/null 2>&1 || true
    rm -rf -- "$work"
}
trap cleanup EXIT
sandbox "$root/bin/bro" deck ride golden-era --no-hooks >/dev/null
state="$work/home/.local/state/hyprbro/deck.json"
cp "$state" "$work/deck-before.json"

frame() {
    local result path
    result=$(preview test "$@")
    path=$(jq -er 'select(.ok == true) | .image' <<<"$result")
    [[ -s "$path" ]]
    printf '%s\n' "$path"
}

before=$(frame window.opacity_active 0.25)
after=$(frame window.opacity_active 1)
if cmp -s "$before" "$after"; then
    echo "Changing opacity produced identical frames" >&2
    exit 1
fi

dim_light=$(frame window.dim_strength 0.1)
dim_dark=$(frame window.dim_strength 0.85)
if cmp -s "$dim_light" "$dim_dark"; then
    echo "Changing dim strength produced identical frames" >&2
    exit 1
fi

frame window.gaps_in 20 >/dev/null
frame window.opacity_fullscreen 0.65 >/dev/null
frame window.blur_special true >/dev/null
frame window.blur_popups true >/dev/null
frame window.groupbar.locked_active '"#5da6f0"' >/dev/null
frame window.glow_colors '"#55aaff, #ff5577"' >/dev/null
frame _resolved.looks.glass '"frosted"' >/dev/null
preview test window.opacity_inactive 3 | jq -e '.ok == false' >/dev/null
preview test animations.preset '"silk"' --replay | jq -e '.ok and (.frames | length == 6)' >/dev/null

identity=$(preview test window.opacity_active 0.5 | jq -er '.image')
preview window.opacity_active 0.55 --output "$work/candidate.png" --session test
read -r header < <(od -An -tx1 -N8 "$work/candidate.png")
[[ "$header" = "89 50 4e 47 0d 0a 1a 0a" && -s "$identity" ]]
cmp -s "$state" "$work/deck-before.json"
[[ ! -e "$work/home/.config/hyprbro/deck-overrides.json" ]]

preview test --close | jq -e '.ok' >/dev/null
for _ in $(seq 25); do
    [[ ! -S "$work/runtime/hb-win/test/ipc" ]] && break
    sleep .04
done
[[ ! -S "$work/runtime/hb-win/test/ipc" ]]
preview test window.opacity_active 0.4 | jq -e '.ok == false' >/dev/null
echo "Live window preview passed"
