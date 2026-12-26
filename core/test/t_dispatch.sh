#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# The bro dispatcher: help, version, unknown moves, component bin/ dispatch, alias, bail before the library.
T_NAME=dispatch
. "$(dirname "$0")/lib.sh"
t_world dispatch
t_fake_component alpha 20
mkdir -p "$R/alpha/bin"
printf '#!/usr/bin/env bash\n# bro-help: alpha does a thing\necho "alpha-sub $*"\n' >"$R/alpha/bin/bro-alpha"
printf '#!/usr/bin/env bash\necho "lb $*"\n' >"$R/alpha/bin/bro-longboard"
chmod +x "$R/alpha/bin/"*
out=$("$R/bin/bro" help)
check "help lists core moves" grep -q "^  install " <<<"$out"
check "help lists component moves with text" grep -q "alpha  *alpha does a thing" <<<"$out"
check "help lists unbail text" grep -q "unbail .*undo bail" <<<"$out"
check "component dispatch + args" test "$("$R/bin/bro" alpha x y)" = "alpha-sub x y"
check "deck alias -> longboard" test "$("$R/bin/bro" deck ride z)" = "lb ride z"
"$R/bin/bro" nope >/dev/null 2>&1
check "unknown move exits 64" test $? -eq 64
"$R/bin/bro" ../etc/passwd >/dev/null 2>&1
check "path-like move refused" test $? -eq 64
check "--version prints something" test -n "$("$R/bin/bro" --version)"
ln -s "$R/bin/bro" "$W/bro-link"
check "works through a symlink (finds its repo)" test "$("$W/bro-link" alpha q)" = "alpha-sub q"
mv "$R/core/lib/hooks.sh" "$R/core/lib/hooks.sh.gone"
"$R/bin/bro" bail --status >/dev/null 2>&1
rc=$?
check "bail --status runs without the helper library (rc=$rc)" test "$rc" -le 1
"$R/bin/bro" spot >/dev/null 2>&1
check "other moves fail loudly without the library" test $? -ne 0
# --- half-sandboxed environments are refused (CHARTER incident 2026-11-25)
t_world split
t_fake_component alpha 20
mkdir -p "$W/elsewhere"
out=$(XDG_CONFIG_HOME="$W/elsewhere" "$R/bin/bro" spot 2>&1); rc=$?
check "split XDG_CONFIG_HOME: move refused (rc=$rc)" test "$rc" -eq 78
check "split: says which var" grep -q "XDG_CONFIG_HOME=$W/elsewhere" <<<"$out"
check "split: nothing written" test ! -e "$W/elsewhere/hyprbro/rig.json"
out=$(HYPRBRO_STATE="$W/elsewhere/state" "$R/bin/bro" doctor 2>&1); rc=$?
check "HYPRBRO_STATE outside HOME refused (rc=$rc)" test "$rc" -eq 78
XDG_DATA_HOME="$W/elsewhere" HYPRBRO_ROOT="$R" bash -c '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; bro_run_hook install' >/dev/null 2>&1
check "bro_run_hook refuses (125)" test $? -eq 125
check "bro_run_hook ran no hook" bash -c "! grep -q 'hook alpha' '$CALLS'"
out=$(XDG_CACHE_HOME="$W/elsewhere" "$R/bin/bro" bail 2>&1); rc=$?
check "bail in a split env still bails (rc=$rc)" test "$rc" -eq 0 -a -f "$XDG_STATE_HOME/hyprbro/bailed"
check "bail in a split env skips component hooks" bash -c "! grep -q 'hook alpha bail' '$CALLS'"
check "bail says why it skipped them" grep -q "hooks skipped: not under HOME" <<<"$out"
XDG_CACHE_HOME="$W/elsewhere" "$R/bin/bro" unbail >/dev/null 2>&1
check "unbail in a split env refused" test $? -eq 78 -a -f "$XDG_STATE_HOME/hyprbro/bailed"
"$R/bin/bro" unbail >/dev/null 2>&1
check "unbail in a consistent env works" test ! -e "$XDG_STATE_HOME/hyprbro/bailed"
HYPRBRO_ALLOW_SPLIT_HOME=1 XDG_CONFIG_HOME="$W/elsewhere" "$R/bin/bro" spot >/dev/null 2>&1
check "HYPRBRO_ALLOW_SPLIT_HOME=1 lets it run" test -f "$W/elsewhere/hyprbro/rig.json"
# --- round 4: BrOS version line and bro about
t_world dispatch4
t_fake_component alpha 20
mkdir -p "$R/alpha/bin"
printf '#!/usr/bin/env bash\n# bro-help: alpha does a thing\necho "alpha-sub $*"\n' >"$R/alpha/bin/bro-alpha"
chmod +x "$R/alpha/bin/bro-alpha"
cp "$REPO/VERSION" "$R/VERSION"
check "--version: one line, BrOS version + HyprBro commit" bash -c "'$R/bin/bro' --version | grep -Eq '^BrOS [0-9]+\.[0-9]+\.[0-9]+ \"[^\"]+\" · HyprBro '"
check "bro version = bro --version" test "$("$R/bin/bro" version)" = "$("$R/bin/bro" --version)"
"$R/bin/bro" about >"$W/about.out" 2>&1
check "bro about: BrOS is the OS, HyprBro its desktop layer, kernel line" bash -c "grep -q '^BrOS .*the OS. HyprBro is its desktop layer' '$W/about.out' && grep -q '^  kernel ' '$W/about.out'"
"$R/bin/bro" about --json >"$W/about.json" 2>&1
check "bro about --json keeps the machine version and uses it by default" jq -e \
    '.bros.version and .bros.display_version == .bros.version and .kernel and (.components | type == "array")' "$W/about.json"
printf '2027.1.0 Full Send\n' >"$R/VERSION"
printf '{"v2027.1.0": "1.69"}\n' >"$R/core/update/display-names.json"
"$R/bin/bro" about >"$W/about.out" 2>&1
check "bro about shows the named version and canonical tag" grep -Fq 'BrOS 1.69 (v2027.1.0)' "$W/about.out"
"$R/bin/bro" about --json >"$W/about.json" 2>&1
check "bro about exposes the named version without changing its machine version" jq -e \
    '.bros.version == "2027.1.0" and .bros.display_version == "1.69" and .bros.codename == "Full Send"' "$W/about.json"
check "help header says BrOS" bash -c "'$R/bin/bro' help | head -n1 | grep -q '^bro — BrOS'"

workspaces="$XDG_CONFIG_HOME/hyprbro/workspaces.count"
reload_log="$XDG_STATE_HOME/hyprbro/reload.log"
check "workspace count defaults to three without a preference file" test "$("$R/bin/bro" workspaces get count)" = 3
check "workspace count accepts ten" "$R/bin/bro" workspaces set count 10
check "workspace count is persisted and readable as JSON" test "$("$R/bin/bro" workspaces status --json)" = '{"count":10}'
check "same workspace count succeeds" "$R/bin/bro" workspaces set count 10
check_not "workspace count rejects numbers over ten" "$R/bin/bro" workspaces set count 11
check_not "workspace count rejects fractional numbers" "$R/bin/bro" workspaces set count 2.5
check "only a changed workspace count requests reload" test "$(wc -l <"$reload_log")" = 1
check "invalid workspace counts leave the last value intact" test "$(cat "$workspaces")" = 10
check "reset workspace count succeeds" "$R/bin/bro" workspaces unset count
check "reset removes the override" test ! -e "$workspaces"
check "reset returns workspace count to three" test "$("$R/bin/bro" workspaces)" = 3

# --- lingo's dispatcher additions (integrator-applied patch 1efd37d): sentences, say fallback, palette, duplicates
mkdir -p "$R/lingo/bin" "$R/lingo/catalog" "$R/zeta/bin"
printf '#!/usr/bin/env bash\necho "say $*"\n' >"$R/lingo/bin/bro-say"
printf '#!/usr/bin/env bash\necho palette\n' >"$R/lingo/bin/bro-palette"
printf '# generated\npair alpha it\n' >"$R/lingo/catalog/routes"
chmod +x "$R/lingo/bin/"*
check "a phrasebook pair goes to bro-say" test "$("$R/bin/bro" alpha it now)" = "say alpha it now"
check "  …second word case-insensitive" test "$("$R/bin/bro" alpha IT)" = "say alpha IT"
check "  …real arguments aren't shadowed" test "$("$R/bin/bro" alpha x y)" = "alpha-sub x y"
check "not a move: the sentence goes to bro-say" test "$("$R/bin/bro" ride the hellfire deck)" = "say ride the hellfire deck"
XDG_CONFIG_HOME="$W/elsewhere" "$R/bin/bro" ride the deck >/dev/null 2>&1; rc=$?
check "  …refused in a split env like any move (rc=$rc)" test "$rc" -eq 78
check "bare bro, not a terminal: help, not the palette" bash -c "'$R/bin/bro' </dev/null | head -n1 | grep -q '^bro — BrOS'"
if command -v script >/dev/null; then
    check "bare bro on a terminal: the palette" bash -c "script -qec '$R/bin/bro' /dev/null </dev/null | grep -q palette"
fi
t_fake_component bravo 30
mkdir -p "$R/bravo/bin"
printf '#!/usr/bin/env bash\necho alpha-dup\n' >"$R/alpha/bin/bro-dup"
printf '#!/usr/bin/env bash\necho bravo-dup\n' >"$R/bravo/bin/bro-dup"
printf '#!/usr/bin/env bash\necho solo\n' >"$R/zeta/bin/bro-solo"
chmod +x "$R/alpha/bin/bro-dup" "$R/bravo/bin/bro-dup" "$R/zeta/bin/bro-solo"
check "same move in two components: component order wins (alpha 20)" test "$("$R/bin/bro" dup)" = alpha-dup
sed -i 's/"order":30/"order":10/' "$R/bravo/component.json"
check "  …and follows the order (bravo 10)" test "$("$R/bin/bro" dup)" = bravo-dup
check "a work-in-progress dir without component.json still dispatches" test "$("$R/bin/bro" solo)" = solo
# A component that exits before printing must still have a useful entry in doctor --json.
printf '#!/bin/sh\nexit 2\n' >"$R/bravo/hooks/doctor"
chmod +x "$R/bravo/hooks/doctor"
"$R/bin/bro" doctor --json >"$W/doctor.json"
check "silent doctor failure includes the component, status and reason" jq -e \
    '.checks[] | select(.name == "bravo" and .status == "broken" and (.text | contains("exit 2")))' "$W/doctor.json"
# A check that ran out of time on a busy PC and is fine when asked again isn't a complaint.
printf '#!/bin/sh\n[ -e "%s" ] && echo "bravo: fine" && exit 0\ntouch "%s"; echo "bravo: incomplete"; exit 1\n' "$W/asked" "$W/asked" >"$R/bravo/hooks/doctor"
"$R/bin/bro" doctor --json >"$W/doctor.json"
check "doctor asks again before it complains" jq -e '.checks[] | select(.name == "bravo" and .status == "ok" and .text == "fine")' "$W/doctor.json"
t_done
