#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Welcome's offline tests: unit tests (model drift, journal undo end to end against the real LongBoard, resume, first
# login, apps, picks), the hooks (install -> uninstall leaves HOME byte-identical), `bro welcome check`, lingo's check
# and a lint pass. Everything runs from `env -i` in a sandbox HOME.
set -u
here=$(cd "$(dirname "$0")" && pwd)
export TMPDIR="${TMPDIR_WELCOME:-$HOME/.cache/hyprbro/tmp/welcome}"; mkdir -p "$TMPDIR"
OUT="$TMPDIR/run"; rm -rf "$OUT"; mkdir -p "$OUT"
. "$here/world.sh"
fails=0
ok() { printf '  ✓ %s\n' "$*"; }
no() { printf '  ✗ %s\n' "$*"; fails=$((fails + 1)); }

echo "== unit"
world_setup "$OUT/world"
if wenv HYPRBRO_NO_LIVE=1 python3 -I "$TR/welcome/test/test_unit.py" >"$OUT/unit.log" 2>&1; then
    ok "unit tests ($(awk '/^Ran [0-9]+ tests? in / {print $2}' "$OUT/unit.log") run)"
else
    no "unit tests"; tail -40 "$OUT/unit.log"
fi

if command -v qs >/dev/null; then
    if bash "$here/startup.sh"; then ok "Welcome startup"; else no "Welcome startup"; fi
    if bash "$here/previews.sh"; then ok "Welcome preview playback"; else no "Welcome preview playback"; fi
    if bash "$here/aside.sh"; then ok "A window Welcome opens gets the screen and the keys"; else no "A window Welcome opens gets the screen and the keys"; fi
fi

echo "== bro welcome check"
if wenv HYPRBRO_NO_LIVE=1 "$TR/bin/bro" welcome check >"$OUT/check.log" 2>&1; then ok "$(tail -1 "$OUT/check.log")"; else no "check"; cat "$OUT/check.log"; fi

echo "== hooks"
world_setup "$OUT/hooks"
# core's own runtime files (the reload stamp a fragment change requests) are core's, not Welcome's
snap() { (cd "$SB" && find . \( -path ./.cache -o -path ./.local/state/hyprbro/reload \) -prune -o -type f -print0 | sort -z | xargs -0 sha256sum
          find . \( -path ./.cache -o -path ./.local/state/hyprbro/reload \) -prune -o -type d -print | sort) >"$1"; }
snap "$OUT/home.before"
H=(HYPRBRO_NO_LIVE=1 HYPRBRO_YES=1 HYPRBRO_COMPONENT=welcome HYPRBRO_COMPONENT_DIR="$TR/welcome")
if wenv "${H[@]}" "$TR/welcome/hooks/install" >"$OUT/install.log" 2>&1; then ok "install: $(tail -1 "$OUT/install.log")"; else no "install"; cat "$OUT/install.log"; fi
frag="$SB/.config/hypr/hyprbro/95-welcome.lua"
[ -f "$frag" ] && grep -qF "[[$SB/.local/bin/bro]]" "$frag" && grep -q 'welcome --first-login' "$frag" && ok "fragment written with the release's bro" || no "fragment"
luac -p "$frag" 2>/dev/null && ok "fragment compiles (Lua 5.5)" || no "fragment does not compile"
grep -q "opens at the next login" "$OUT/install.log" && ok "install: opens at the next login (no marker file needed)" || no "install message: $(tail -1 "$OUT/install.log")"
[ ! -e "$SB/.local/state/hyprbro/welcome/first-login" ] && ok "no install marker (the rule lives in the user's state)" || no "a first-login marker was written"
[ -f "$SB/.local/share/applications/bro-welcome.desktop" ] && ok "launcher entry" || no "launcher entry"
printf 'name=welcome\n' >"$SB/.local/state/hyprbro/installed/welcome"
d=$(wenv "${H[@]}" "$TR/welcome/hooks/doctor"); rc=$?
[ $rc -le 1 ] && ok "doctor ($rc): $d" || no "doctor $rc: $d"
# bail during the panic lesson: records the pass, closes the UI (a stand-in process), unbail clears the marker
sleep 300 & other=$!
mkdir -p "$SB/.local/state/hyprbro/welcome"; echo $other >"$SB/.local/state/hyprbro/welcome/ui.pid"
wenv "${H[@]}" "$TR/welcome/hooks/bail"; sleep 0.3
kill -0 $other 2>/dev/null && { ok "bail leaves a program that took over Welcome's old number alone"; kill $other; } || no "bail closed another program"
(exec -a "$TR/welcome/ui/shell.qml" sleep 300) & dummy=$!
echo $dummy >"$SB/.local/state/hyprbro/welcome/ui.pid"; echo panic >"$SB/.local/state/hyprbro/welcome/lesson"
wenv "${H[@]}" "$TR/welcome/hooks/bail"; sleep 0.3
kill -0 $dummy 2>/dev/null && { no "bail left the UI running"; kill $dummy; } || ok "bail closed Welcome"
[ -f "$SB/.local/state/hyprbro/welcome/lesson-panic-done" ] && ok "bail during the panic lesson counts as a pass" || no "panic lesson not recorded"
wenv "${H[@]}" "$TR/welcome/hooks/unbail"
[ ! -e "$SB/.local/state/hyprbro/welcome/resume-after-unbail" ] && ok "unbail consumed the resume marker (NO_LIVE: no relaunch)" || no "unbail"
rm -rf "$SB/.local/state/hyprbro/welcome/"{ui.pid,lesson,lesson-panic-done} "$SB/.local/state/hyprbro/installed/welcome"
wenv "${H[@]}" "$TR/welcome/hooks/install" --uninstall >"$OUT/uninstall.log" 2>&1 && ok "uninstall: $(tail -1 "$OUT/uninstall.log")" || no "uninstall"
rm -f "$SB/.local/state/hyprbro/reload.pending" "$SB/.local/state/hyprbro/reload.log" "$SB/.local/state/hyprbro/fragments.list"
rmdir "$SB/.local/state/hyprbro/welcome" "$SB/.local/state/hyprbro/manifest" "$SB/.local/state/hyprbro/reload" 2>/dev/null
snap "$OUT/home.after"
if cmp -s "$OUT/home.before" "$OUT/home.after"; then ok "install -> uninstall: HOME byte-identical"; else no "HOME differs after uninstall"; diff "$OUT/home.before" "$OUT/home.after" | head; fi
# an adopted machine opens once too; a reinstall after it was dismissed doesn't bring it back
wenv "${H[@]}" HYPRBRO_ADOPT=1 "$TR/welcome/hooks/install" >"$OUT/adopt.log" 2>&1
grep -q "opens at the next login" "$OUT/adopt.log" && ok "adopted machine: opens at the next login too" || no "adopted: $(tail -1 "$OUT/adopt.log")"
mkdir -p "$SB/.local/state/hyprbro/welcome"
printf '{"version": 1, "auto_opened": "2026-11-25T12:00:00", "show_again": false}\n' >"$SB/.local/state/hyprbro/welcome/state.json"
wenv "${H[@]}" "$TR/welcome/hooks/install" >"$OUT/reinstall.log" 2>&1
grep -q "already shown here once" "$OUT/reinstall.log" && ok "reinstall after a dismissal: stays dismissed" || no "reinstall: $(tail -1 "$OUT/reinstall.log")"
# the deck hook nudges only a running Welcome, and only when the deck really changed
printf 'name=welcome\n' >"$SB/.local/state/hyprbro/installed/welcome"
echo '{"name": "golden-era"}' >"$OUT/deck.json"
wenv "${H[@]}" "$TR/welcome/hooks/deck" "$OUT/deck.json"
[ ! -e "$SB/.local/state/hyprbro/welcome/nudge" ] && ok "deck hook: Welcome closed -> writes nothing" || no "deck hook wrote while closed"
(exec -a "$TR/welcome/ui/shell.qml" sleep 300) & dummy=$!; sleep 0.2; echo $dummy >"$SB/.local/state/hyprbro/welcome/ui.pid"
wenv "${H[@]}" "$TR/welcome/hooks/deck" "$OUT/deck.json"; m1=$(stat -c %Y.%N "$SB/.local/state/hyprbro/welcome/nudge" 2>/dev/null; stat -c %i "$SB/.local/state/hyprbro/welcome/nudge" 2>/dev/null)
sleep 1.1; wenv "${H[@]}" "$TR/welcome/hooks/deck" "$OUT/deck.json"; m2=$(stat -c %Y.%N "$SB/.local/state/hyprbro/welcome/nudge" 2>/dev/null; stat -c %i "$SB/.local/state/hyprbro/welcome/nudge" 2>/dev/null)
[ -n "$m1" ] && [ "$m1" = "$m2" ] && ok "deck hook: same deck twice -> one write" || no "deck hook rewrote the same deck ($m1 / $m2)"
kill $dummy 2>/dev/null
rm -rf "$SB/.local/state/hyprbro/welcome" "$SB/.local/state/hyprbro/installed/welcome"
wenv "${H[@]}" "$TR/welcome/hooks/install" --uninstall >/dev/null 2>&1

echo "== lingo"
world_setup "$OUT/lingo"
if wenv HYPRBRO_NO_LIVE=1 "$TR/bin/bro" lingo check >"$OUT/lingo.log" 2>&1; then ok "$(grep 'lingo check' "$OUT/lingo.log" | head -1)"
elif grep '✗' "$OUT/lingo.log" | grep -q 'root/welcome/'; then no "lingo check: Welcome's catalog"; grep '✗' "$OUT/lingo.log" | grep 'root/welcome/'
else ok "lingo check: Welcome's catalog clean (other components have $(grep -c '✗' "$OUT/lingo.log") problem(s) of their own: $(grep '✗' "$OUT/lingo.log" | sed 's|.*/hyprbro/||; s| .*||' | sort -u | tr '\n' ' '))"; fi
for s in "use the bros picks" "teach me the moves" "welcome me again"; do
    r=$(wenv HYPRBRO_NO_LIVE=1 "$TR/bin/bro" say --dry-run $s 2>&1 | head -1)
    case "$r" in "bro welcome"*) ok "\"$s\" -> $r" ;; *) no "\"$s\" -> $r" ;; esac
done

echo "== shellcheck"
if command -v shellcheck >/dev/null; then
    shellcheck -x -S warning "$here/../hooks/"* "$here/../bin/bro-welcome" "$here/"*.sh >"$OUT/shellcheck.log" 2>&1 && ok "shellcheck clean" || { no "shellcheck"; head -30 "$OUT/shellcheck.log"; }
fi

echo
[ $fails = 0 ] && echo "welcome tests: all passed" || echo "welcome tests: $fails failed"
exit $((fails > 0))
