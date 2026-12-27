#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# t_boot_hash.sh [WORKDIR]: `bro doctor` compares boot_hash (deck subset + generator sources) with what
# install-root recorded. Word-only edits (comments, docstrings, a spelling sweep) must not make the installed
# boot screens look stale; code and deck changes must. Runs on a copy of the sources, from env -i.
set -uo pipefail
here=$(dirname "$(readlink -f "$0")")
dropin=$(dirname "$here")
W=${1:-${TMPDIR:-/var/tmp}/dropin-t-boot-hash}
mkdir -p "$W"; W=$(readlink -f "$W")
rm -rf "${W:?}/src" "$W/home"; mkdir -p "$W/src" "$W/home"/{.config,.cache,.local/share,.local/state}
(cd "$dropin" && cp --parents lib/ringart.py lib/dropin_common.py lib/brandart.py plymouth/gen_plymouth.py \
    plymouth/hyprbro.script.in plymouth/console.py plymouth/units.tsv plymouth/boot-metrics plymouth/hyprbro-boot-metrics.service \
    limine/gen_limine.py limine/limlayout.py limine/limfont.py limine/limscene.py limine/limlook.py greeter/gen_greeter.py \
    greeter/theme/Main.qml greeter/theme/Glass.qml greeter/theme/HexButton.qml greeter/theme/metadata.desktop \
    "$W/src/") || exit 1
printf '{"name":"t","palette":{"bg":"#0b0d12"}}\n' > "$W/deck.json"
printf '{"monitors":[{"name":"eDP-1","width":1920,"height":1080}]}\n' > "$W/rig.json"
H=$W/home
hash() {
    env -i PATH=/usr/bin HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_CACHE_HOME="$H/.cache" \
        XDG_DATA_HOME="$H/.local/share" XDG_STATE_HOME="$H/.local/state" HYPRBRO_CONFIG="$H/.config/hyprbro" \
        python3 -I "$W/src/lib/dropin_common.py" boot-hash "${1:-$W/deck.json}" "$W/rig.json"
}
fails=0
ok() { echo "ok   $*"; }
bad() { echo "FAIL $*"; fails=$((fails + 1)); }
expect() { # same|diff LABEL
    local now; now=$(hash)
    if { [ "$1" = same ] && [ "$now" = "$base" ]; } || { [ "$1" = diff ] && [ "$now" != "$base" ]; }; then
        ok "$2 ($now)"
    else
        bad "$2: $base -> $now"
    fi
    base=$now
}
base=$(hash)
[ -n "$base" ] && ok "hash $base" || bad "no hash"
printf '%s\n' '{"monitors":[{"connector":"DP-1","preferred_mode":"3840x2160","width":3840,"height":2160},{"connector":"eDP-1","internal":true,"name":"Panel","preferred_mode":"1920x1080"}]}' > "$W/rig.json"
expect same "a second display does not move the boot screens off the internal panel"
sed -i 's/1920x1080/2560x1600/' "$W/rig.json"
expect diff "an actual boot panel change still matters"
sedit() { # FILE EXPR: edit a copy, insist that it changed something
    local f="$W/src/$1"; cp "$f" "$f.before"; sed -i "$2" "$f"
    cmp -s "$f" "$f.before" && bad "test edit did nothing: $1 $2"; rm -f "$f.before"
}
sedit limine/gen_limine.py '1a # a new comment line';                                  expect same "python comment added"
sedit lib/dropin_common.py 's/Shared helpers for the dropin generators/Shared helpers (reworded)/'
expect same "python docstring reworded"
sedit plymouth/hyprbro.script.in 's/^\(\s*\)# \(.*\)$/\1# \2 (respelled)/';              expect same "script comments edited"
sedit greeter/gen_greeter.py '0,/^import/s//\n\nimport/';                             expect same "blank lines added"
sedit greeter/theme/Main.qml '$a // trailing note';                                    expect same "QML comment appended"
sedit greeter/theme/Glass.qml 's/edgeWidth: 1.5/edgeWidth: 1.7/';                    expect diff "greeter panel edge width"
sedit greeter/theme/HexButton.qml 's/height: r \* 1.732/height: r * 1.8/';             expect diff "greeter power button height"
sedit greeter/theme/metadata.desktop 's/MainScript=Main.qml/MainScript=Other.qml/';     expect diff "greeter startup script"
sedit lib/ringart.py 's/^KEY_BLOOM = 0.35/KEY_BLOOM = 0.36/';                         expect diff "code change (KEY_BLOOM)"
sedit plymouth/gen_plymouth.py 's/"peace out, BrOS."/"peace out."/';                   expect diff "string literal change"
sedit limine/limlook.py 's/^RING, /RING , /;s/^CUT = 16/CUT = 18/';                    expect diff "drawn menu's corner cut"
printf '{"name":"t","palette":{"bg":"#101010"}}\n' > "$W/deck2.json"
now=$(hash "$W/deck2.json"); [ "$now" != "$base" ] && ok "deck palette change ($now)" || bad "deck change not seen"
echo "$fails failure(s)"
exit $fails
