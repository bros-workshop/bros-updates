# shellcheck shell=bash
# Canary for tests: content hashes of the files in the real (passwd) home that only a longboard/send RIDE,
# INSTALL or CONFIG EDIT would change. Directory mtimes and files the LIVE HyprBro legitimately rewrites while a test runs (loader.json,
# other components' manifests, the live bro-sendd's send/send.json/80-send.lua on an AC event) are not checked.
REAL_HOME="$(getent passwd "$(id -u)" | cut -d: -f6)"
canary_manifest() {
    local h="$REAL_HOME" f
    for f in "$h/.config/hypr/hyprbro/20-longboard.lua" "$h/.config/noctalia/hyprbro.toml" \
             "$h/.config/hyprbro/deck-overrides.json" "$h/.config/hyprbro/send.toml" \
             "$h/.config/systemd/user/hyprbro-sendd.service" "$h/.local/state/hyprbro/deck.json" \
             "$h/.local/state/hyprbro/wallpapers.json" "$h/.local/state/hyprbro/send.pin"; do
        if [ -e "$f" ]; then printf '%s %s\n' "$(sha256sum <"$f" | cut -c1-16)" "$f"; else echo "absent $f"; fi
    done
    find "$h/.config/noctalia/palettes" "$h/.config/hyprbro/decks" "$h/.local/state/hyprbro/longboard" \
        -type f \( -name 'hyprbro-*' -o -path '*/decks/*' -o -path '*/longboard/*' \) 2>/dev/null | sort |
        while IFS= read -r f; do printf '%s %s\n' "$(sha256sum <"$f" | cut -c1-16)" "$f"; done
}
_canary_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Check the live Noctalia wallpaper and theme state alongside the file hashes.
canary_start() { canary_manifest >"$1"; python3 -I "$_canary_dir/noctalia_canary.py" snapshot "$1.noctalia"; }
canary_check() { # MANIFEST -> 0 if unchanged
    local now; now="$(mktemp)"
    canary_manifest >"$now"
    python3 -I "$_canary_dir/noctalia_canary.py" check "$1.noctalia" || { rm -f "$now"; return 1; }
    if cmp -s "$1" "$now"; then rm -f "$now"; return 0; fi
    echo "  CANARY: the real home changed under files only longboard/send rides/installs write:"; diff "$1" "$now" | sed 's/^/    /' | head -20
    rm -f "$now"; return 1
}
