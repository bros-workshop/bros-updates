#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Walk Through offline tests (~20 s): unit tests, bro tutorial check, the text version, lingo's check and the
# tutorial's sentences, Studio's audit, the hooks (install -> uninstall leaves HOME byte-identical), shellcheck.
# Everything runs in a throwaway HOME from env -i, with HYPRBRO_NO_LIVE=1. The real thing on screen:
# test/nested.sh (a hidden nested Hyprland) and, for the house tour, test/house.sh.
set -uo pipefail
# The whole script is one block: bash reads all of it before running any, so an edit while it runs can't
# make bash run half a command (2026-12-04: a mid-run edit ran the tutorial outside its sandbox).
{
here="$(cd "$(dirname "$0")" && pwd)"
comp="$(dirname "$here")"
repo="$(dirname "$comp")"
T=$(mktemp -d "${TMPDIR:-/tmp}/walkthrough-test.XXXXXX")
trap 'rm -rf "$T"' EXIT
H="$T/home"; mkdir -p "$H"
pass=0 fail=0
ok() { pass=$((pass + 1)); printf '  ok   %s\n' "$*"; }
no() { fail=$((fail + 1)); printf '  FAIL %s\n' "$*"; }
SBX=(env -i HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_STATE_HOME="$H/.local/state" XDG_CACHE_HOME="$H/.cache"
     XDG_DATA_HOME="$H/.local/share" XDG_RUNTIME_DIR="$T/run" PATH=/usr/bin LANG=C.UTF-8 HYPRBRO_NO_LIVE=1
     HYPRBRO_ROOT="$repo" HYPRBRO_TEST_SANDBOX="${HYPRBRO_TEST_SANDBOX-}" HYPRBRO_TEST_RUNTIME="${HYPRBRO_TEST_RUNTIME-}"
     TMPDIR="${TMPDIR-}")
mkdir -p "$T/run"

out=$("${SBX[@]}" python3 -I "$here/test_unit.py" 2>&1) && ok "unit tests ($(echo "$out" | grep -o 'Ran [0-9]* tests'))" || { no "unit tests"; echo "$out" | tail -25; }
out=$("${SBX[@]}" "$comp/bin/bro-tutorial" check 2>&1) && ok "bro tutorial check" || { no "bro tutorial check"; echo "$out"; }
out=$("${SBX[@]}" "$comp/bin/bro-tutorial" --text 2>&1)
echo "$out" | grep -q "How we fix things" && echo "$out" | grep -q "reads only" && ok "the text version ($(echo "$out" | wc -l) lines)" || no "text version"
out=$("${SBX[@]}" "$comp/bin/bro-tutorial" --text house 2>&1)
echo "$out" | grep -q "Alt is for apps" && ! echo "$out" | grep -q "Your turn" && ok "the house tour as text" || no "the house tour as text"
out=$("${SBX[@]}" "$comp/bin/bro-tutorial" files 2>&1)
echo "$out" | grep -q "no desktop here, so here's the text version" && ok "no desktop: bro tutorial falls back to text by itself" || { no "no-desktop fallback"; echo "$out" | head -3; }
"${SBX[@]}" HYPRBRO_WALK_ACT_SHOTS=root WAYLAND_DISPLAY=wayland-x HYPRLAND_INSTANCE_SIGNATURE=x HYPRBRO_NO_LIVE=0 \
    "$comp/bin/bro-tutorial" files >/dev/null 2>&1; [ $? = 3 ] && ok "test knobs without a named nested compositor: refuses to play" || no "test knobs guard"
"${SBX[@]}" "$comp/bin/bro-tutorial" set pace relaxed >/dev/null && [ "$("${SBX[@]}" "$comp/bin/bro-tutorial" get pace)" = '"relaxed"' ] \
    && "${SBX[@]}" "$comp/bin/bro-tutorial" set turns '"false"' >/dev/null 2>&1; "${SBX[@]}" "$comp/bin/bro-tutorial" set turns false >/dev/null
[ "$("${SBX[@]}" "$comp/bin/bro-tutorial" get turns)" = false ] && ok "set / get (Studio's store: JSON in, JSON out)" || no "set/get"
"${SBX[@]}" "$comp/bin/bro-tutorial" set voice off >/dev/null; [ "$("${SBX[@]}" "$comp/bin/bro-tutorial" get voice)" = false ] && ok "the house tour's voice is one saved choice" || no "set voice"
"${SBX[@]}" "$comp/bin/bro-tutorial" set voice loud >/dev/null 2>&1 && no "a bad voice choice was accepted" || ok "a bad voice choice is refused"
"${SBX[@]}" "$comp/bin/bro-tutorial" set pace ludicrous >/dev/null 2>&1 && no "a bad pace was accepted" || ok "a bad pace is refused"
"${SBX[@]}" "$comp/bin/bro-tutorial" unset >/dev/null; [ "$("${SBX[@]}" "$comp/bin/bro-tutorial" get pace)" = '"normal"' ] && ok "unset" || no "unset"

# lingo: the catalog is clean and the sentences go where they should
out=$("${SBX[@]}" "$repo/bin/bro" lingo check 2>&1) && ok "bro lingo check" || { no "bro lingo check"; echo "$out" | grep -E '✗|problem' | head; }
while IFS='|' read -r say want; do
    [ -n "$say" ] || continue
    # shellcheck disable=SC2086
    got=$("${SBX[@]}" "$repo/lingo/bin/bro-say" --dry-run $say 2>&1 | head -1)
    [ "$got" = "$want" ] && ok "\"bro $say\" -> $want" || no "\"bro $say\" -> $got (want $want)"
done <<'S'
show me around|bro tutorial house
give me a house tour|bro tutorial house
where is everything|bro tutorial files
explain linux terminal commands|bro tutorial terminal
explain terminal commands|bro tutorial terminal
how do we fix things|bro tutorial fixing
teach me linux|bro tutorial
show me the folders|bro tutorial files
what were those commands|bro tutorial fixing
make the tutorial slower|bro set tutorial relaxed
skip my turns in the tutorial|bro set tutorial turns off
turn the tour voice off|bro set tutorial voice off
turn the tour voice on|bro set tutorial voice on
stop the tutorial|bro tutorial stop
S
out=$("${SBX[@]}" "$repo/bin/bro" where is everything 2>&1 | head -8)
echo "$out" | grep -q "Where is everything" && ok "bro where is everything (through lingo's where) plays the tutorial" || { no "bro where is everything: $out"; }
out=$("${SBX[@]}" "$repo/bin/bro" what is /etc 2>&1)
echo "$out" | grep -q "bro where is everything" && ok "bro what is /etc points at the tutorial" || no "bro what is /etc"
out=$("${SBX[@]}" "$repo/bin/bro" studio check 2>&1)
if echo "$out" | grep -q -E '^  walkthrough\.|^walkthrough \('; then no "bro studio check: Tutorial page gaps"; echo "$out" | grep walkthrough | head
else ok "bro studio check: no gaps on the Tutorial page ($(echo "$out" | tail -1))"; fi

# hooks: install -> uninstall leaves HOME as it was
snap() { (cd "$H" && find . -path ./.cache -prune -o -type d -printf '%p/\n' -o -printf '%p %s\n' | sort); }   # dirs: no size
mkdir -p "$H/.local/state/hyprbro" "$H/.config/hyprbro"; snap >"$T/before"
"${SBX[@]}" HYPRBRO_COMPONENT=walkthrough "$comp/hooks/install" >"$T/install.log" 2>&1 && ok "hooks/install" || { no "hooks/install"; cat "$T/install.log"; }
[ -f "$H/.local/share/hyprbro/customize/walkthrough.json" ] && ! grep -q '{root}' "$H/.local/share/hyprbro/customize/walkthrough.json" \
    && ok "the Customize page is installed with real preview paths" || no "Customize page"
grep -q '^Exec=.*/walkthrough/bin/bro-tutorial$' "$H/.local/share/applications/bros-tutorial.desktop" 2>/dev/null && ok "launcher entry" || no "launcher entry"
"${SBX[@]}" HYPRBRO_COMPONENT=walkthrough "$comp/hooks/install" --uninstall >"$T/uninstall.log" 2>&1 && ok "hooks/install --uninstall" || { no "uninstall"; cat "$T/uninstall.log"; }
snap >"$T/after"
# (core's own fragment bookkeeping stays: the manifest dir, fragments.list, the reload stamp and its log)
core_own='/manifest|/fragments\.list|/reload'
diff -q <(grep -v -E "$core_own" "$T/before") <(grep -v -E "$core_own" "$T/after") >/dev/null && ok "uninstall leaves HOME as it was" || { no "HOME changed"; diff "$T/before" "$T/after" | head; }
out=$("${SBX[@]}" "$comp/hooks/doctor" 2>&1); rc=$?
[ $rc -le 1 ] && ok "doctor: $out" || no "doctor ($rc): $out"

if command -v shellcheck >/dev/null; then
    shellcheck -x -S warning -e SC1091 "$comp"/hooks/* "$here/nested.sh" "$here/house.sh" "$here/run.sh" >"$T/sc" 2>&1 && ok "shellcheck" || { no "shellcheck"; head -20 "$T/sc"; }
fi
for f in "$comp"/lib/walkthrough/*.py; do python3 -m py_compile "$f" 2>/dev/null || no "py_compile $f"; done
echo "walkthrough: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
exit
}
