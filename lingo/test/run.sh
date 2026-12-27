#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# lingo test suite. Everything runs from `env -i` with HOME and all four XDG_* in a throwaway world; nothing
# reaches the live session (HYPRBRO_NO_LIVE=1, no Hyprland/Wayland/D-Bus in the env).
#   lingo/test/run.sh 1/4             first of four independent parts (one testguard per part)
#   lingo/test/run.sh                 all suites
#   UPDATE_SNAPSHOTS=1 lingo/test/run.sh   rewrite test/snap/* after an intended change (look at the diff!)
# Suites: catalog (consistency + verifier negatives), completion (engine, fish, bash, zsh, generated scripts),
# render (snapshots incl. NO_COLOR, pipes, 60 columns, ASCII), palette (through a pty), hooks (sandbox install,
# deck/send/bail/unbail/doctor, guard, uninstall), fragment (luac + Hyprland --verify-config), shellcheck.
set -u   # no pipefail: checks are `cmd | grep -q`, and grep exiting early must not count as a failure
part=1 parts=1 index=0
if (( $# )); then
    if (( $# != 1 )) || [[ ! $1 =~ ^([1-9][0-9]{0,3})/([1-9][0-9]{0,3})$ ]] ||
            (( BASH_REMATCH[1] > BASH_REMATCH[2] )); then
        echo "usage: lingo/test/run.sh [part/count] (for example 1/4)" >&2
        exit 2
    fi
    part=${BASH_REMATCH[1]} parts=${BASH_REMATCH[2]}
fi
here="$(cd "$(dirname "$0")" && pwd)"
lingo="$(dirname "$here")"
repo="$(dirname "$lingo")"
export TMPDIR="${TMPDIR_LINGO:-$HOME/.cache/hyprbro/tmp/lingo}"
mkdir -p "$TMPDIR"
W=$(mktemp -d "$TMPDIR/test-XXXX")
PASS=0 FAIL=0
ok() { PASS=$((PASS + 1)); }
no() { FAIL=$((FAIL + 1)); printf '  FAIL [%s] %s\n' "$SUITE" "$*"; }
check() { local d="$1"; shift; if "$@" >"$W/said.txt" 2>&1; then ok; else no "$d"; tail -n 12 "$W/said.txt" | cut -c1-400 | sed 's/^/    /'; fi; }
# Keep stateful suites together. The two long lists of independent examples divide by row.
selected() { (( $1 % parts + 1 == part )); }
suite() {
    SUITE=$1
    selected "$((index++))" || return 1
    printf '== %s\n' "$1"
}

# ---- the throwaway world
world() { # NAME -> prints the home of a fresh world with a seeded HyprBro state (golden-era, full-send)
    local h="$W/$1"
    mkdir -p "$h/bin" "$h/.local/state/hyprbro/longboard" "$h/.local/state/hyprbro/lingo" "$h/.config/hyprbro" "$h/.run"
    cp "$repo/longboard/decks/golden-era/deck.json" "$h/.local/state/hyprbro/deck.json.src"
    python3 -I - "$repo" "$h" <<'PY'
import json, sys
repo, h = sys.argv[1], sys.argv[2]
d = json.load(open(f"{h}/.local/state/hyprbro/deck.json.src"))
d["name"] = "golden-era"
json.dump(d, open(f"{h}/.local/state/hyprbro/deck.json", "w"))
json.dump({"level": "full-send", "mode": "auto", "reasons": ["on AC power"], "components": {}}, open(f"{h}/.local/state/hyprbro/send.json", "w"))
PY
    if [[ ${LINGO_TEST_MODE:-} == live-like ]]; then
        # The socket names are private to this fresh home. Simulate an
        # unavailable desktop service for queries that use hyprctl directly.
        printf '#!/bin/sh\nsleep .025\nexit 1\n' >"$h/bin/hyprctl"
        chmod +x "$h/bin/hyprctl"
    fi
    echo golden-era >"$h/.local/state/hyprbro/longboard/current"
    echo full-send >"$h/.local/state/hyprbro/send"
    echo 0 >"$h/.local/state/hyprbro/lingo/tip"
    mkdir -p "$h/.local/state/wireplumber"   # two games that have made sound here, as WirePlumber writes them
    printf '%s\n' '[stream-properties]' 'Output/Audio:application.name:Nova\sDrift={"volume":1.0}' \
        'Output/Audio:application.name:Slay\sthe\sSpire\s2={"volume":1.0}' >"$h/.local/state/wireplumber/stream-properties"
    ln -sf "$repo/bin/bro" "$h/bin/bro"
    echo "$h"
}
J() { # HOME CMD... : run inside a world, env -i
    local h="$1"; shift
    local -a provider_mode=(HYPRBRO_NO_LIVE=1)
    if [[ ${LINGO_TEST_MODE:-} == live-like ]]; then
        provider_mode=(WAYLAND_DISPLAY=wayland-lingo-test HYPRLAND_INSTANCE_SIGNATURE=lingo-test HYPRBRO_HYPR_SIG=lingo-test)
    fi
    env -i HYPRBRO_TEST_SANDBOX=${HYPRBRO_TEST_SANDBOX-} HYPRBRO_TEST_RUNTIME=${HYPRBRO_TEST_RUNTIME-} TMPDIR=${TMPDIR-} HOME="$h" XDG_CONFIG_HOME="$h/.config" XDG_STATE_HOME="$h/.local/state" XDG_CACHE_HOME="$h/.cache" \
        XDG_DATA_HOME="$h/.local/share" XDG_RUNTIME_DIR="$h/.run" PATH="$h/bin:/usr/bin" LANG=C.UTF-8 TERM=xterm-256color \
        "${provider_mode[@]}" HYPRBRO_NO_STATE_WRITE=1 HYPRBRO_ROOT="${ROOT_OVERRIDE:-$repo}" ${XENV:-} "$@"
}
H=$(world main)
LG="$lingo/bin/bro-lingo"
CPU() { J "$H" python3 -B "$here/cputime.py" "$@"; }  # N CMD... : the least processor time of N runs, in ms

# Shared by completion, palette, grammar, naming, highlighting and undo.
C() { J "$H" "$LG" complete --shell "$1" -- "${@:2}"; }
FR="$W/fake-root"; mkdir -p "$FR/bin"
for d in "$repo"/*/; do d="${d%/}"; [ "${d##*/}" = bin ] || ln -s "$d" "$FR/${d##*/}"; done
printf '#!/bin/sh\necho "STUB-BRO $*"\n' >"$FR/bin/bro"; chmod +x "$FR/bin/bro"
P() { # KEYS [args] -> screen text in $W/pal.txt, stdout of the program captured by the screen
    local keys="$1"; shift
    ROOT_OVERRIDE="$FR" XENV="FORCE_COLOR=3 COLORTERM=truecolor" J "$H" python3 "$here/vt.py" drive --cols 110 --rows 24 --keys "$keys" -- \
        "$lingo/bin/bro-palette" "$@" >"$W/pal.txt" 2>"$W/pal.err"
}
GR() { J "$H" python3 -I -S -c "import sys; sys.path.insert(0, '$lingo/lib'); $1"; }
FR2="$W/stub-root"; mkdir -p "$FR2/bin"; for d in "$repo"/*/; do d="${d%/}"; [ "${d##*/}" = bin ] || ln -s "$d" "$FR2/${d##*/}"; done
printf '#!/bin/sh\necho "STUB-BRO $*"\n' >"$FR2/bin/bro"; chmod +x "$FR2/bin/bro"

# =========================================================================================== catalog
if suite catalog; then
J "$H" "$LG" check >"$W/check.txt" 2>&1 && ok || { no "bro lingo check (catalog <-> CLIs)"; sed 's/^/    /' "$W/check.txt" | head -30; }
grep -q "commands" "$W/check.txt" && ok || no "check summary missing"
check "generated command repair files match their sources" J "$H" python3 -B "$lingo/tools/compile-rescue.py" --check
check "spoken boot repairs use the boot owner" jq -e '
    any(.[]; . == ["old tv", ["boot","set","entrance","crt-warmup"]]) and
    any(.[]; . == ["donut", ["boot","set","splash","torus"]])' "$lingo/catalog/rescue-synonyms.json"
check "shipped repairs survive failed and stalled providers" J "$H" python3 -B "$lingo/test/rescue_providers.py"
check "shortcut help respects current keys, local binds and unbound actions" J "$H" python3 -B "$here/shortcut_help.py"
check "kept lookups answer like a full read and mend themselves" J "$H" python3 -B "$here/lookup_check.py"
check "commands read their words like argparse does" J "$H" python3 -B "$repo/core/test/t_quick_args.py"
check "Studio and spoken settings agree on every-deck keys, without touching overrides" J "$H" python3 -B "$here/scope_check.py"
check "generated command preflight is valid Bash" bash -c 'for f; do bash -n "$f" || exit; done' - "$lingo"/catalog/rescue.bash "$lingo"/catalog/rescue/*.bash
# Native settings readers must win over Lingo's "<area> settings" shorthand.
if J "$H" "$repo/bin/bro" zone settings >"$W/zone-settings.json"; then
    check "Zone returns the settings used by Customize" jq -e 'has("zone.power_key") and has("ac.idle")' "$W/zone-settings.json"
else
    no "bro zone settings reaches its native reader"
fi
if J "$H" "$repo/bin/bro" send settings >"$W/send-settings.json"; then
    check "Send reads both its own and Zone settings" jq -e 'has("send") and has("zone.power_key")' "$W/send-settings.json"
else
    no "bro send settings reaches its native reader"
fi
J "$H" "$repo/bin/bro" lock settings | grep -q "^bro set lock " && ok || no "lock settings still explores Lingo options"
check "command-miss report has catalog-driven routes and labels" J "$H" python3 -B "$here/miss_report.py"
check "command preflight preserves valid flags and catches argparse errors" J "$H" bash -c '
    source "$1"
    bro_usage_miss deck set --all &&
    bro_usage_miss deck set --all window.rounding &&
    bro_usage_miss deck list --json=false &&
    bro_usage_miss deck pick --ui invalid &&
    bro_usage_miss sound set typo off &&
    ! bro_usage_miss deck set --deck=hellfire wallpapers.mode continuation &&
    ! bro_usage_miss deck set --deck Gamer Girl window.rounding 20 &&
    ! bro_usage_miss deck ride current --only drip fit &&
    ! bro_usage_miss deck pick --ui=gtk &&
    ! bro_usage_miss fx help &&
    ! bro_usage_miss lock --status &&
    ! bro_usage_miss fx set close glitch
' command-preflight "$lingo/catalog/rescue.bash"
fi
row=0
# every executable bro-<sub> is documented (independent of the verifier: walk the dispatcher's directories)
for f in "$repo"/core/libexec/bro-* "$repo"/*/bin/bro-*; do
    [ -x "$f" ] || continue
    selected "$((row++))" || continue
    sub="${f##*/bro-}"
    J "$H" python3 -I -S -c "import sys; sys.path.insert(0, '$lingo/lib'); from lingo import catalog; c = catalog.load(use_cache=False)
tops = {i.get('exe') or i['path'] for i in c.of_kind('command') if len(i['path'].split()) == 1}
tops |= {a for i in c.of_kind('command') if len(i['path'].split()) == 1 for a in i.get('aliases', [])}
sys.exit(0 if '$sub' in tops else 1)" && ok || no "bro $sub has no catalog entry"
done
if selected "$((index-1))"; then
# negatives: a fixture root with a component whose CLI and catalog disagree
FX="$W/fixture-root"; mkdir -p "$FX/fake/bin" "$FX/catalog"
ln -s "$lingo" "$FX/lingo"
printf '{"name":"fake","title":"Fake","order":50}\n' >"$FX/fake/component.json"
cat >"$FX/fake/bin/bro-fake" <<'EOF'
#!/usr/bin/env bash
case "${1:-}" in
    alpha) echo a ;;
    beta) echo b ;;
    --gamma) echo g ;;
esac
EOF
cat >"$FX/fake/bin/bro-undocumented" <<'EOF'
#!/usr/bin/env bash
echo hi
EOF
chmod +x "$FX/fake/bin/"*
cat >"$FX/catalog/fake.toml" <<'EOF'
format = 1
component = "fake"
summary = "a fixture"
[[command]]
path = "fake"
summary = "the fake move"
body = "x"
validate = { kind = "source", subs = "case" }
flags = [{ name = "--delta", summary = "documented, doesn't exist" }]
[[command]]
path = "fake alpha"
summary = "documented and real"
[[command]]
path = "fake omega"
summary = "documented, not in the CLI"
[[command]]
path = "ghost"
summary = "documented, no executable"
body = "x"
validate = { kind = "source" }
[[concept]]
id = "x"
summary = "x"
see = ["concept:nowhere"]
EOF
# A dry-run overlay changes device/inode identity, even for byte-identical lower files.
ROOT_OVERRIDE="$FX" XENV="LINGO_CATALOG=$FX/catalog" J "$H" python3 -IB - "$lingo/lib" "$FX/catalog/fake.toml" <<'PYTEST' && ok || no "catalog cache content invalidation"
import os, shutil, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from lingo import catalog, env

source = Path(sys.argv[2])
original = source.read_bytes()
cache = env.lingo_cache() / "catalog.marshal"
assert catalog.load().command("fake alpha")["summary"] == "documented and real"
before = cache.stat()
replacement = source.with_suffix(".new")
shutil.copy2(source, replacement)
replacement.replace(source)
catalog._cache_mem = None
assert catalog.load().command("fake alpha")["summary"] == "documented and real"
assert cache.stat().st_ino == before.st_ino and cache.stat().st_mtime_ns == before.st_mtime_ns
# An edit of the same size with the original mtime must still invalidate the cache.
times = source.stat()
source.write_bytes(original.replace(b"documented and real", b"documented and good"))
os.utime(source, ns=(times.st_atime_ns, times.st_mtime_ns))
assert catalog.load().command("fake alpha")["summary"] == "documented and good"
source.write_bytes(original)
PYTEST
neg=$(ROOT_OVERRIDE="$FX" XENV="LINGO_CATALOG=$FX/catalog LINGO_NO_CACHE=1" J "$H" "$LG" check 2>&1)
[ $? -ne 0 ] && ok || no "verifier passed a broken fixture"
for want in "bro undocumented\` exists but has no" "bro fake beta\`, the catalog doesn't document" "documents \`bro fake omega\`" \
            "bro ghost\` is documented but no bro-ghost" "accepts --gamma" "documents --delta" "see 'concept:nowhere'"; do
    grep -qF -- "$want" <<<"$neg" && ok || no "verifier didn't report: $want"
done
# one home: a component with both lingo/catalog/<comp>.toml and <comp>/lingo.toml is a failure
FX2="$W/fixture-twohomes"; mkdir -p "$FX2/dup" "$FX2/catalog"
ln -s "$lingo" "$FX2/lingo"
printf 'format = 1\ncomponent = "dup"\nsummary = "x"\n' >"$FX2/catalog/dup.toml"
printf 'format = 1\ncomponent = "dup"\nsummary = "x"\n' >"$FX2/dup/lingo.toml"
neg2=$(ROOT_OVERRIDE="$FX2" XENV="LINGO_CATALOG=$FX2/catalog LINGO_NO_CACHE=1" J "$H" "$LG" check 2>&1)
[ $? -ne 0 ] && ok || no "verifier passed a component with two catalog homes"
grep -qF -- "component \`dup\` has catalog cards in two places" <<<"$neg2" && ok || no "verifier didn't report the second catalog home"
grep -qF -- "dup/lingo.toml) wins and the other must be deleted" <<<"$neg2" && ok || no "verifier didn't say which copy wins"
# search quality: the thing people type finds the right entry
q() { J "$H" python3 -I -S -c "import sys; sys.path.insert(0, '$lingo/lib'); from lingo import catalog; c = catalog.load()
h = c.search(sys.argv[1], limit=1); print(h[0][1]['id'] if h else '')" "$1"; }
for pair in "deck=concept:deck" "bail=concept:bail" "panic=concept:bail" "send why=bro send why" "dekc=concept:deck" \
            "super+ctrl+alt+b=key:super+ctrl+alt+b" "plasma=concept:plasma" "screensaver=component:zone" \
            "keybind=recipe:add-keybind" "deck ride=bro deck ride" "longboard=component:longboard"; do
    got=$(q "${pair%%=*}")
    [ "$got" = "${pair#*=}" ] && ok || no "search '${pair%%=*}' -> '$got' (want ${pair#*=})"
done

# =========================================================================================== completion
fi
if suite completion; then
C plain "" | grep -qx deck && ok || no "top level offers deck"
C plain "" | grep -qx what && ok || no "top level offers what"
C plain "" | grep -qx zone && ok || no "top level offers zone (shipped today)"
C fish deck ride -- "" | grep -q $'^golden-era\t' && ok || no "fish: deck ride -> decks with descriptions"
C fish deck ride -- "he" | grep -q '^hellfire' && ok || no "fish: deck ride he -> hellfire"
[ "$(C plain deck ride -- he)" = hellfire ] && ok || no "plain: prefix filter"
C zsh send -- "" | grep -q '^chill:' && ok || no "zsh: send -> chill:description"
C plain deck set -- window.r | grep -qx window.rounding && ok || no "deck set -> deck keys from the schema"
C plain lift --level -- "" | grep -qx chill && ok || no "flag values (lift --level)"
C plain lift -- --le | grep -qx -- --level && ok || no "flags (lift --le)"
C plain longboard -- r | grep -qx ride && ok || no "alias longboard = deck"
C plain dropin shuffle -- orbit,w | grep -qx orbit,warp && ok || no "comma lists (dropin shuffle)"
C plain deck import -- "" | grep -qx __files__ && ok || no "FILE args ask the shell for files"
C plain send apply -- "" >/dev/null; C plain send -- "" | grep -qx apply && no "hidden subcommands are offered" || ok
C plain what -- pal | grep -qx palette && ok || no "what -> things"
ms=$(CPU 3 "$LG" complete --shell fish -- deck ride -- "")
[ "${ms:-999}" -lt 250 ] && ok || no "completion engine took ${ms} ms of processor time"
echo "  completion engine: ${ms} ms of processor time"
for sh in fish zsh bash; do J "$H" "$LG" gen "$sh" >"$W/gen.$sh" 2>/dev/null && ok || no "gen $sh"; done
fish -n "$W/gen.fish" && ok || no "generated fish completions don't parse"
zsh -n "$W/gen.zsh" && ok || no "generated zsh completions don't parse"
bash -n "$W/gen.bash" && ok || no "generated bash completions don't parse"
# fish, for real: complete -C
mkdir -p "$H/.local/share/fish/vendor_completions.d"; cp "$W/gen.fish" "$H/.local/share/fish/vendor_completions.d/bro.fish"
J "$H" fish -c "complete -C 'bro '" >"$W/fish1" 2>&1; grep -q $'^deck\t' "$W/fish1" && grep -q $'^what\t' "$W/fish1" && ok || no "fish: bro <TAB>"
J "$H" fish -c "complete -C 'bro send '" >"$W/fish2" 2>&1; grep -q $'^why\t' "$W/fish2" && ok || no "fish: bro send <TAB> (dynamic)"
J "$H" fish -c "complete -C 'bro deck ride h'" >"$W/fish3" 2>&1; grep -q '^hackerman' "$W/fish3" && grep -q '^hellfire' "$W/fish3" && grep -q '^hyperborea' "$W/fish3" && ok || no "fish: bro deck ride h<TAB>"
# bash, for real: the _bro function with COMP_WORDS
cat >"$W/bt.sh" <<EOF
source "$W/gen.bash"
t() { COMP_WORDS=("\$@"); COMP_CWORD=\$((\${#COMP_WORDS[@]}-1)); COMPREPLY=(); _bro; printf '%s\n' "\${COMPREPLY[@]}"; }
echo "== s"; t bro s
echo "== deck"; t bro deck ""
echo "== ride"; t bro deck ride h
EOF
J "$H" bash "$W/bt.sh" >"$W/bash.out" 2>&1
sed -n '/== s/,/== deck/p' "$W/bash.out" | grep -qx send && ok || no "bash: bro s<TAB>"
sed -n '/== deck/,/== ride/p' "$W/bash.out" | grep -qx ride && ok || no "bash: bro deck <TAB>"
sed -n '/== ride/,$p' "$W/bash.out" | grep -qx hellfire && ok || no "bash: bro deck ride h<TAB>"
# zsh: _bro with a recording _describe
cat >"$W/zt.zsh" <<EOF
_describe() { local arr=\${@[-1]}; print -rl -- "\${(@P)arr}"; }
_files() { print __files__; }
compdef() { :; }
source "$W/gen.zsh"
t() { words=("\$@"); CURRENT=\${#words}; print "== \$*"; _bro; }
t bro ''
t bro deck ''
t bro deck ride ''
EOF
J "$H" zsh -f "$W/zt.zsh" >"$W/zsh.out" 2>&1
grep -q '^deck:' "$W/zsh.out" && ok || no "zsh: bro <TAB> (moves with descriptions)"
sed -n '/== bro deck $/,/== bro deck ride/p' "$W/zsh.out" | grep -q '^ride:' && ok || no "zsh: bro deck <TAB>"
sed -n '/== bro deck ride/,$p' "$W/zsh.out" | grep -q '^hellfire:' && ok || no "zsh: bro deck ride <TAB>"

# =========================================================================================== render
fi
if suite render; then
SNAP="$here/snap"; mkdir -p "$SNAP"
snap() { # NAME ENVSPEC ARGS... : render and compare to test/snap/NAME.txt
    local name="$1" envs="$2"; shift 2
    XENV="$envs" J "$H" "$@" >"$W/r-$name.txt" 2>&1
    if [ "${UPDATE_SNAPSHOTS:-0}" = 1 ]; then cp "$W/r-$name.txt" "$SNAP/$name.txt"; ok; return; fi
    if [ ! -f "$SNAP/$name.txt" ]; then no "no snapshot $name (UPDATE_SNAPSHOTS=1 to create)"; return; fi
    cmp -s "$W/r-$name.txt" "$SNAP/$name.txt" && ok || { no "snapshot $name differs"; diff <(sed 's/\x1b\[[0-9;]*m//g' "$SNAP/$name.txt") <(sed 's/\x1b\[[0-9;]*m//g' "$W/r-$name.txt") | head -8 | sed 's/^/    /'; }
}
TC="FORCE_COLOR=3 COLORTERM=truecolor LINGO_WIDTH=100"
snap what-map "$TC" "$lingo/bin/bro-what"
snap what-deck "$TC" "$lingo/bin/bro-what" deck
snap what-bail-key "$TC" "$lingo/bin/bro-what" super+ctrl+alt+b
snap what-send-why "$TC" "$lingo/bin/bro-what" send why
snap how-recover "$TC" "$lingo/bin/bro-how" recover
snap where-local "$TC" "$lingo/bin/bro-where" local
snap keys "$TC" "$lingo/bin/bro-keys"
snap why "$TC" "$lingo/bin/bro-why"
snap sup "$TC" "$lingo/bin/bro-sup"
snap what-map-nocolor "NO_COLOR=1 FORCE_COLOR=3 LINGO_WIDTH=100" "$lingo/bin/bro-what"
snap what-deck-60 "$TC LINGO_WIDTH=60" "$lingo/bin/bro-what" deck
snap what-map-60-nocolor "NO_COLOR=1 LINGO_WIDTH=60" "$lingo/bin/bro-what"
snap how-recover-60 "NO_COLOR=1 LINGO_WIDTH=60" "$lingo/bin/bro-how" recover
snap what-ascii "NO_COLOR=1 LINGO_ASCII=1 LINGO_WIDTH=80" "$lingo/bin/bro-what" bail
snap what-256 "FORCE_COLOR=3 LINGO_COLOR=256 LINGO_WIDTH=80" "$lingo/bin/bro-what" glass
# invariants, independent of the snapshots
for f in what-map-nocolor what-map-60-nocolor how-recover-60 what-ascii; do
    grep -q $'\x1b' "$W/r-$f.txt" && no "$f: escape codes despite NO_COLOR" || ok
done
J "$H" "$lingo/bin/bro-what" deck >"$W/pipe.txt" 2>&1; grep -q $'\x1b' "$W/pipe.txt" && no "a pipe got escape codes" || ok
for f in what-deck-60 what-map-60-nocolor how-recover-60; do
    wide=$(sed 's/\x1b\[[0-9;]*m//g' "$W/r-$f.txt" | python3 -c '
import sys, unicodedata
w = lambda s: sum(2 if unicodedata.east_asian_width(c) in "WF" else 0 if unicodedata.combining(c) else 1 for c in s)
print(max((w(l.rstrip("\n")) for l in sys.stdin), default=0))')
    [ "$wide" -le 60 ] && ok || no "$f: a line is $wide cells wide (max 60)"
done
python3 -c "import sys; sys.exit(0 if open('$W/r-what-ascii.txt', encoding='utf-8').read().isascii() else 1)" && ok || no "ASCII mode printed non-ASCII"
XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-what" dekc >"$W/typo.txt" 2>&1; grep -q "A deck is a whole look" "$W/typo.txt" && ok || no "typo 'dekc' didn't find deck"
XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-what" qwertyuiop >"$W/none.txt" 2>&1; [ $? -eq 1 ] && grep -q "Never heard of" "$W/none.txt" && ok || no "unknown thing: exit 1 + friendly message"
XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-where" --path send-config | grep -qx "$H/.config/hyprbro/send.toml" && ok || no "where --path"
for m in what why how where keys sup oops rig palette term lingo; do
    XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-$m" --help >"$W/h-$m.txt" 2>&1 && grep -q "bro $m" "$W/h-$m.txt" && ok || no "bro $m --help"
done
XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-oops" >/dev/null 2>&1 && ok || no "bro oops runs"
XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-rig" >/dev/null 2>&1; [ $? -le 1 ] && ok || no "bro rig runs without a rig"
XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-what" does bail "do" >"$W/does.txt" 2>&1 && grep -qF "bro bail" "$W/does.txt" && ok || no "bro what does bail do"
for t in "take a screenshot|Print" "lock the screen|bro lock" "restart my computer|bro peace" "save battery|bro send chill"; do
    XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-how" "do i ${t%%|*}" >"$W/how.txt" 2>&1 && grep -qF "${t#*|}" "$W/how.txt" && ok || no "bro how do i ${t%%|*}"
done
RH=$(world rig)
cp "$repo/core/test/fixtures/rigs/oz-hybrid.json" "$RH/.config/hyprbro/rig.json" 2>/dev/null && {
    XENV="NO_COLOR=1" J "$RH" "$lingo/bin/bro-rig" >"$W/rig.txt" 2>&1 && grep -q "Your rig" "$W/rig.txt" && ok || no "bro rig with a fixture rig"; }
XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-why" --json | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d["deck"]["name"]=="golden-era" else 1)' && ok || no "why --json"

# =========================================================================================== palette
fi
if suite palette; then
check "palette packed and split input on a tty" J "$H" python3 -B "$here/palette_input.py"
P "de"
grep -q "▌▸ deck" "$W/pal.txt" && ok || no "typing 'de' selects deck"
grep -q "Pick a deck, ride it" "$W/pal.txt" && ok || no "side preview shows the move's headline"
fp=$(for _ in 1 2 3; do sed -n 's/# first paint: \([0-9]*\) ms/\1/p' "$W/pal.err"; P "de"; done | sort -n | head -1); echo "  palette first paint: ${fp:-?} ms of processor time"
[ -n "$fp" ] && [ "$fp" -lt 200 ] && ok || no "palette first paint ${fp:-?} ms of processor time (want < 200)"
P "se|TAB|wh|ENTER" --print
grep -q "^bro send why" "$W/pal.txt" && ok || no "--print: se TAB wh ENTER -> 'bro send why'"
P "se|TAB|wh|ENTER"
grep -q "STUB-BRO send why" "$W/pal.txt" && ok || no "standalone: Enter runs the move"
P "de|TAB|ri|TAB|DOWN"
grep -q "hyperborea\|business" "$W/pal.txt" && ok || no "deck ride TAB -> decks"
P "inst|ENTER"
grep -q "again to run" "$W/pal.txt" && ok || no "careful move asks before running"
grep -q "STUB-BRO" "$W/pal.txt" && no "careful move ran without confirmation" || ok
P "inst|ENTER|ENTER"
grep -q "STUB-BRO install" "$W/pal.txt" && ok || no "careful move runs after the second Enter"
P "de|ESC" --print
grep -q "STUB-BRO\|^bro " "$W/pal.txt" && no "Esc still produced a command" || ok
P "zzzz"
grep -q "nothing starts with" "$W/pal.txt" && ok || no "no match explains itself"
P "de|TAB|BTAB|se"
grep -q "▌▸ send" "$W/pal.txt" && ok || no "Shift-Tab goes back up"
P "TEXT:deck ride hellfire |ENTER" --print
grep -q "^bro deck ride hellfire" "$W/pal.txt" && ok || no "typed in full, Enter runs"

# =========================================================================================== hooks
fi
if suite hooks; then
HH=$(world hooks)
mkdir -p "$HH/.local/state/hyprbro/installed" && echo "time=test" >"$HH/.local/state/hyprbro/installed/lingo"
mkdir -p "$HH/.cache/oh-my-zsh/completions"   # what system-wide oh-my-zsh (CachyOS's zsh) makes at its first start
XENV="HYPRBRO_COMPONENT=lingo" J "$HH" "$lingo/hooks/install" >"$W/install.log" 2>&1 && ok || { no "install"; cat "$W/install.log"; }
for f in .local/share/fish/vendor_completions.d/bro.fish .local/share/fish/vendor_conf.d/hyprbro-lingo.fish \
         .local/share/bash-completion/completions/bro .local/share/zsh/site-functions/_bro .config/hyprbro/lingo/bro.zsh \
         .config/hyprbro/lingo/bro.bash .config/hyprbro/lingo/kitty.conf .config/hyprbro/lingo/kitty-local.conf \
         .local/share/applications/hyprbro-term.desktop .config/hypr/hyprbro/70-lingo.lua \
         .local/share/hyprbro/customize/lingo.json; do
    [ -e "$HH/$f" ] && ok || no "install didn't put ~/$f"
done
cmp -s "$HH/.cache/oh-my-zsh/completions/_bro" "$HH/.local/share/zsh/site-functions/_bro" && ok || no "zsh completions in oh-my-zsh's cache dir (no rc line needed)"
[ -e "$HH/.oh-my-zsh" ] && no "install created an oh-my-zsh dir" || ok
grep -q -- "--class hyprbro-term" "$HH/.config/hypr/hyprbro/70-lingo.lua" && ok || no "fragment starts kitty directly"
grep -q 'hl.bind("SUPER + Return".*' "$HH/.config/hypr/hyprbro/70-lingo.lua" && grep -q 'action = "apps.terminal"' "$HH/.config/hypr/hyprbro/70-lingo.lua" &&
    ! grep 'hl.unbind' "$HH/.config/hypr/hyprbro/70-lingo.lua" | grep -v '^--' | grep -qv replaces_slots && ok || no "fragment takes over SUPER + Return (binds apps.terminal again)"
grep -q 'SUPER + ALT + Return.*Plain terminal' "$HH/.config/hypr/hyprbro/70-lingo.lua" && ok || no "SUPER + ALT + Return = plain terminal"
luac5.5 -p "$HH/.config/hypr/hyprbro/70-lingo.lua" && ok || no "installed fragment compiles"
# shellcheck disable=SC2016  # the literal ${WAYLAND_DISPLAY} the fragment carries
grep -qF -- '--single-instance --instance-group "hyprbro-term-${WAYLAND_DISPLAY:-x}"' "$HH/.config/hypr/hyprbro/70-lingo.lua" && ok || no "single-instance terminal, one per session"
grep -q "deck 'golden-era' at level full-send" "$HH/.config/hyprbro/lingo/kitty.conf" && ok || no "kitty profile from the deck"
grep -qE "^transparent_background_colors #[0-9a-f]{6}@[0-9.]+$" "$HH/.config/hyprbro/lingo/kitty.conf" && ok || no "smoked-glass panel color, and only that one: the background there draws a frame around the text"
XENV="HYPRBRO_COMPONENT=lingo" J "$HH" "$lingo/hooks/install" >/dev/null 2>&1 && ok || no "install is idempotent"
J "$HH" "$lingo/hooks/doctor" >"$W/doctor.txt" 2>&1 && ok || { no "doctor after install: $(cat "$W/doctor.txt")"; }
# catalog drift is a note, never "degraded"
NOTEROOT="$W/note-root"; mkdir -p "$NOTEROOT"; for d in "$repo"/*/; do ln -s "${d%/}" "$NOTEROOT/$(basename "$d")"; done
mkdir -p "$NOTEROOT/zzdrift/bin"; printf '{"name":"zzdrift","order":99}\n' >"$NOTEROOT/zzdrift/component.json"
printf '#!/bin/sh\n' >"$NOTEROOT/zzdrift/bin/bro-undocumentedmove"; chmod +x "$NOTEROOT/zzdrift/bin/bro-undocumentedmove"
ROOT_OVERRIDE="$NOTEROOT" XENV="LINGO_NO_CACHE=1" J "$HH" "$lingo/hooks/doctor" >"$W/doctor2.txt" 2>&1; rc=$?
[ $rc -eq 0 ] && grep -q "note: [0-9]* catalog gap" "$W/doctor2.txt" && ok || no "doctor with drift: exit $rc, $(cat "$W/doctor2.txt")"
# runtime hooks guard themselves when lingo isn't installed (docs/COMPONENTS.md)
UH=$(world unreg)
J "$UH" "$lingo/hooks/bail" && [ ! -e "$UH/.config/hyprbro/lingo/kitty.conf" ] && ok || no "bail hook ran for a not-installed lingo"
# deck: rewrite + history
python3 -I -c "
import json; d=json.load(open('$repo/longboard/decks/hellfire/deck.json')); d['name']='hellfire'
d.setdefault('palette', {})['rainbow'] = d.get('palette', {}).get('rainbow') or ['#ff2a00', '#ff7a00']
json.dump(d, open('$HH/hellfire.json', 'w'))"
XENV="HYPRBRO_COMPONENT=lingo" J "$HH" "$lingo/hooks/deck" "$HH/hellfire.json" && ok || no "deck hook"
grep -q "deck 'hellfire'" "$HH/.config/hyprbro/lingo/kitty.conf" && ok || no "deck hook rewrote the profile"
tail -n1 "$HH/.local/state/hyprbro/lingo/deck-history" | grep -q hellfire && ok || no "deck history for bro oops"
# send levels: glass and flourishes
XENV="HYPRBRO_COMPONENT=lingo" J "$HH" "$lingo/hooks/send" chill && ok || no "send hook"
# the level file is Send's to write; the hook takes the level it was given
grep -q '^cursor_trail 0' "$HH/.config/hyprbro/lingo/kitty.conf" && ok || no "chill: no cursor trail"
grep -q '^background_opacity 0.52' "$HH/.config/hyprbro/lingo/kitty.conf" && ok || no "chill: chill glass"
XENV="HYPRBRO_COMPONENT=lingo" J "$HH" "$lingo/hooks/send" locked-in && grep -q '^background_opacity 0.88' "$HH/.config/hyprbro/lingo/kitty.conf" && ok || no "locked-in: near-opaque"
XENV="HYPRBRO_COMPONENT=lingo" J "$HH" "$lingo/hooks/send" full-send && grep -q '^cursor_trail 3' "$HH/.config/hyprbro/lingo/kitty.conf" && ok || no "full-send: trail back"
J "$HH" "$lingo/hooks/send" bogus >/dev/null 2>&1 && no "send accepted a bogus level" || ok
XENV="HYPRBRO_COMPONENT=lingo" J "$HH" "$lingo/hooks/bail" && grep -q '^background_opacity 1$' "$HH/.config/hyprbro/lingo/kitty.conf" && grep -q '^cursor_trail 0' "$HH/.config/hyprbro/lingo/kitty.conf" && ok || no "bail: opaque, no trail"
XENV="HYPRBRO_COMPONENT=lingo" J "$HH" "$lingo/hooks/unbail" && grep -q '^background_opacity 0.41' "$HH/.config/hyprbro/lingo/kitty.conf" && ok || no "unbail: glass back"
# business (color-neutral): opaque
python3 -I -c "
import json; d=json.load(open('$repo/longboard/decks/business/deck.json')); d['name']='business'
json.dump(d, open('$HH/business.json', 'w'))"
XENV="HYPRBRO_COMPONENT=lingo" J "$HH" "$lingo/hooks/deck" "$HH/business.json" && grep -q '^background_opacity 1$' "$HH/.config/hyprbro/lingo/kitty.conf" && ok || no "color-neutral deck: opaque terminal"
# guard: half-sandboxed env is refused and writes nothing
GH=$(world guard)
env -i HYPRBRO_TEST_SANDBOX=${HYPRBRO_TEST_SANDBOX-} HYPRBRO_TEST_RUNTIME=${HYPRBRO_TEST_RUNTIME-} HOME="$GH" XDG_CONFIG_HOME="$W/elsewhere/.config" XDG_STATE_HOME="$GH/.local/state" XDG_CACHE_HOME="$GH/.cache" \
    XDG_DATA_HOME="$GH/.local/share" PATH=/usr/bin HYPRBRO_ROOT="$repo" HYPRBRO_NO_LIVE=1 "$lingo/hooks/install" >/dev/null 2>&1
[ $? -eq 3 ] && ok || no "install with XDG_CONFIG_HOME outside HOME wasn't refused (exit 3)"
[ -e "$W/elsewhere" ] && no "the refused install wrote to the outside dir" || ok
# uninstall: everything lingo put is gone
XENV="HYPRBRO_COMPONENT=lingo" J "$HH" "$lingo/hooks/install" --uninstall >/dev/null 2>&1 && ok || no "uninstall"
left=$(cd "$HH" && find .config .local/share -type f 2>/dev/null | grep -v '^.config/hyprbro/rig' | sort)
[ -z "$left" ] && ok || no "uninstall left: $left"
[ -e "$HH/.cache/oh-my-zsh/completions/_bro" ] && no "uninstall left oh-my-zsh's _bro" || ok

# =========================================================================================== fragment + term
fi
if suite fragment; then
sed "s#@TERMCMD@#kitty --class hyprbro-term fish#" "$lingo/hypr/70-lingo.lua" >"$W/70-lingo.lua"
luac5.5 -p "$W/70-lingo.lua" && ok || no "fragment compiles (Lua 5.5)"
mkdir -p "$W/frag"; cp "$W/70-lingo.lua" "$W/frag/"
env -i HYPRBRO_TEST_SANDBOX=${HYPRBRO_TEST_SANDBOX-} HYPRBRO_TEST_RUNTIME=${HYPRBRO_TEST_RUNTIME-} PATH=/usr/bin HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_STATE_HOME="$H/.local/state" XDG_CACHE_HOME="$H/.cache" \
    XDG_DATA_HOME="$H/.local/share" XDG_RUNTIME_DIR="$H/.run" HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 HYPRBRO_TEST_FRAGMENTS="$W/frag" \
    Hyprland --verify-config -c "$here/nested.lua" >"$W/verify.txt" 2>&1
grep -q "^config ok" "$W/verify.txt" && ok || { no "Hyprland --verify-config with the fragment"; tail -5 "$W/verify.txt"; }
dry=$(J "$H" "$lingo/bin/bro-term" --dry-run)
grep -q -- "--class hyprbro-term" <<<"$dry" && ok || no "bro term --dry-run: class"
grep -q "fish -C 'set -g __bro_term_shell 1; source $lingo/shell/fish/hyprbro-lingo.fish'\|zsh -i\|bash --rcfile" <<<"$dry" && ok || no "bro term --dry-run: shell setup ($dry)"
[ -e "$H/.config/hyprbro/lingo/kitty.conf" ] && no "--dry-run wrote the profile" || ok
J "$H" "$lingo/bin/bro-term" --print-config | grep -q '^env HYPRBRO_TERM=1' && ok || no "--print-config"
pdry=$(J "$H" "$lingo/bin/bro-term" --palette --dry-run)
grep -q -- "--class hyprbro-palette" <<<"$pdry" && grep -q "bro-palette" <<<"$pdry" && grep -q "HYPRBRO_PALETTE_WINDOW=1" <<<"$pdry" && ok || no "bro term --palette: floating palette window ($pdry)"
fish -n "$lingo/shell/fish/hyprbro-lingo.fish" && ok || no "fish snippet parses"
zsh -n "$lingo/shell/zsh/bro.zsh" && ok || no "zsh snippet parses"
bash -n "$lingo/shell/bash/bro.bash" && ok || no "bash snippet parses"
# the fish snippet is inert in a normal fish (no HYPRBRO_TERM, no opt-in)
J "$H" fish -c "source $lingo/shell/fish/hyprbro-lingo.fish; functions -q __bro_palette_key; and echo LOADED" 2>/dev/null | grep -q LOADED \
    && no "fish snippet active outside bro term" || ok
# a tool/agent fish that inherits HYPRBRO_TERM (no tty, not the terminal's own shell) stays inert too;
# the terminal's own shell, in a pty, is checked in the shells suite
XENV="HYPRBRO_TERM=1" J "$H" fish -i -c "source $lingo/shell/fish/hyprbro-lingo.fish; functions -q __bro_palette_key; and echo LOADED" 2>/dev/null | grep -q LOADED \
    && no "fish snippet active in a tool shell that only inherits HYPRBRO_TERM" || ok
XENV="FORCE_COLOR=3 LINGO_NO_ANIM=1" J "$H" "$LG" motd >"$W/motd.txt" 2>&1 && sed 's/\x1b\[[0-9;]*m//g' "$W/motd.txt" | grep -q "golden-era" && ok || no "motd"

# =========================================================================================== grammar
fi
if suite grammar; then
check "product names resolve to stable commands" J "$H" python3 -IB "$here/product_names.py"
# every pattern of every phrase, filled with sample values, resolves to its own phrase's move (nothing shadowed),
# with its optional words and without them
GR "
from lingo import catalog, grammar, values
values.local_values.__kwdefaults__['timeout'] = 1  # a busy computer is not what this looks at
c = catalog.load(use_cache=False)
bad = 0
for ph in grammar.phrases(c):
    for pat, short in [(pat, short) for pat in ph.patterns for short in {False, any(o for _, _, o in pat.toks)}]:
        ws = [v[0] if k == 'lit' else grammar.SAMPLES[v] for k, v, o in pat.toks if not (short and o)]
        text = ' '.join(ws)
        ms, st = grammar.resolve(text, c)
        own = pat.match(grammar.normalize(text), True)
        want = ph.command(own[1]) if own else None
        if st != 'ok' or not ms or ms[0].argv != want:
            bad += 1
            print('SHADOWED', repr(text), '->', ms[0].canonical if ms else st, 'want', ph.run)
print('patterns-ok' if not bad else f'{bad} bad')
" >"$W/shadow.txt" 2>&1
grep -q "^patterns-ok$" "$W/shadow.txt" && ok || { no "pattern self-resolution"; head -12 "$W/shadow.txt" | sed 's/^/    /'; }
npat=$(GR "from lingo import catalog, grammar; c = catalog.load(); print(sum(len(p.patterns) for p in grammar.phrases(c)), len(grammar.phrases(c)))")
echo "  phrasebook: $npat (patterns, phrases)"
fi
row=0
# the user's own sentences (2026-11-25 brief) and friends -> the exact move
while IFS='|' read -r text want; do
    selected "$((row++))" || continue
    [ -n "$text" ] || continue
    # shellcheck disable=SC2086  # the sentence is meant to split into words
    got=$(XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-say" --dry-run $text 2>/dev/null)
    [ "$got" = "$want" ] && ok || no "say '$text' -> '$got' (want '$want')"
done <"$here/sentences.txt"
if selected "$((index-1))"; then
# one key runs a suggestion, so it is never the opposite of what was said
for text in "cancel the restart" "restart the bar" "never restart" "stop the update"; do
    # shellcheck disable=SC2086
    got=$(J "$H" "$H/bin/bro" $text 2>&1 </dev/null)
    grep -Eq '[0-9]\. bro (peace|lock|update)' <<<"$got" && no "'$text' offers: $got" || ok
done
# a size or a weight is never saved as a font's name
for text in "make the font bold" "make the font a lot bigger" "terminal font bigger"; do
    # shellcheck disable=SC2086
    got=$(XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-say" --dry-run $text 2>/dev/null)
    grep -q font <<<"$got" && no "'$text' names a font: $got" || ok
done
got=$(J "$H" "$H/bin/bro" undo that 2>&1 </dev/null)
grep -q "Lost me" <<<"$got" && no "undo that: $got" || ok
got=$(J "$H" "$H/bin/bro" kill the no-such-app 2>&1 </dev/null)
grep -q "called no-such-app " <<<"$got" && ok || no "kill the no-such-app: $got"
# a move with a name of two words has its own card
for text in "help big bro" "big bro --help"; do
    # shellcheck disable=SC2086
    got=$(XENV="NO_COLOR=1" J "$H" "$H/bin/bro" $text 2>&1 </dev/null)
    grep -q "bro bigbro" <<<"$got" && ! grep -q "Moves:\|sideways" <<<"$got" && ok || no "$text: $got"
done
got=$(J "$H" "$H/bin/bro" help)
grep -E '^  (\S+\.py|sendd|[a-z-]+ *$)' <<<"$got" && no "bro help lists something nobody types, or a move without its line" || ok
for move in bar fx cursor icons kickflip; do
    J "$H" "$H/bin/bro" "$move" --help 2>&1 | grep -q "bro $move" && ok || no "bro $move --help shows no card"
done
# British input is understood, American is printed (HOUSE-STYLE 13). Spelled by parts so the repo's spelling
# fixer can't turn the input American and hollow the test out.
brit="col""ours"
for text in "i need true $brit" "make the $brit true"; do
    # shellcheck disable=SC2086
    got=$(XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-say" --dry-run $text 2>/dev/null)
    [ "$got" = "bro deck ride business" ] && ok || no "British input '$text' -> '$got'"
done
XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-what" "gr""ey" >"$W/gy.txt" 2>&1; grep -qi "gr""ey" "$W/gy.txt" && no "bro what printed a British spelling" || ok
# where/what with sentence leftovers still find the thing
XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-where" config for the bar >"$W/w.txt" 2>&1 && grep -qi "bar" "$W/w.txt" && ok || no "where config for the bar finds the bar's file"
XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-what" super+g >"$W/k.txt" 2>&1 && grep -q "Quick search" "$W/k.txt" && ok || no "what super+g explains the key"
# lingo's own moves take sentences directly (bro what is going on -> why)
XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-what" is going on >"$W/wg.txt" 2>&1 && grep -q "THE LOOK" "$W/wg.txt" && grep -q "= bro why" "$W/wg.txt" && ok || no "bro what is going on"
XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-what" deck >"$W/wd.txt" 2>&1 && grep -q "A deck is a whole look" "$W/wd.txt" && ok || no "bro what deck still explains"
# safety: risky, guessed and ambiguous sentences never run without a yes; read-only ones just run
S() { ROOT_OVERRIDE="$FR2" XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-say" "$@" </dev/null 2>&1; }
S restart | grep -q "STUB-BRO" && no "careful sentence ran without a yes" || ok
S restart --yes | grep -q "STUB-BRO peace reboot" && ok || no "careful sentence runs with --yes"
S ride the helfire deck | grep -q "STUB-BRO" && no "a guessed deck name ran without a yes" || ok
S ride the hellfire deck | grep -q "STUB-BRO deck ride hellfire" && ok || no "exact deck ride runs (changes, no guess)"
S ride the hellfire deck | grep -q "= bro deck ride hellfire" && ok || no "the canonical move is shown after running"
S uninstall hyprbro | grep -q STUB-BRO && no "uninstall sentence ran without a yes" || ok
S kill firefox | grep -q STUB-BRO && no "kill ran without a yes" || ok
S zorp blorp >/dev/null; [ "$(S zorp blorp >/dev/null; echo $?)" = 64 ] && ok || no "unknown sentence: exit 64"
S zorp blorp | grep -q "Lost me at" && ok || no "unknown sentence explains itself"
# ambiguity: two phrases that tie on different moves -> nothing runs
AC="$W/amb-cat"; mkdir -p "$AC"
printf '%s\n' 'format = 1' 'component = "x"' 'summary = "x"' '[[phrase]]' 'say = ["flip the thing"]' 'run = "send chill"' \
    '[[phrase]]' 'say = ["flip the thing"]' 'run = "send full-send"' >"$AC/x.toml"
ROOT_OVERRIDE="$FR2" XENV="NO_COLOR=1 LINGO_CATALOG=$AC LINGO_NO_CACHE=1" J "$H" "$lingo/bin/bro-say" flip the thing </dev/null >"$W/amb.txt" 2>&1; rc=$?
[ $rc -eq 64 ] && grep -q "more than one thing" "$W/amb.txt" && ! grep -q STUB-BRO "$W/amb.txt" && ok || no "ambiguous sentence: rc $rc $(head -3 "$W/amb.txt")"
# speed: resolving a sentence stays cheap. The best of five fresh starts: a busy computer slows single ones
ms=$(for _ in 1 2 3 4 5; do GR "
import time
from lingo import catalog, grammar
c = catalog.load(); grammar.resolve('warm up', c)
t = time.process_time()
for s in ('ride the hellfire deck', 'why is my fan loud', 'turn off the fire for kitty', 'what deck'):
    grammar.resolve(s, c)
print(int((time.process_time() - t) * 1000 / 4))"; done | sort -n | head -1)
echo "  sentence resolve: ${ms} ms each"
[ "${ms:-99}" -lt 20 ] && ok || no "sentence resolve ${ms} ms"
# phrasebook renders, grouped by theme
XENV="NO_COLOR=1 LINGO_WIDTH=100" J "$H" "$lingo/bin/bro-say" >"$W/pb.txt" 2>&1 && grep -q "THE LOOK" "$W/pb.txt" && grep -q "bro ride the <deck> deck" "$W/pb.txt" && ok || no "phrasebook"
# completion and palette offer sentences
C plain why -- "" | grep -qx is && ok || no "completion: bro why <TAB> offers the why-questions"
C plain turn off -- "" | grep -qx fire && ok || no "completion: bro turn off <TAB> -> fire"
C plain ride the -- he | grep -qx hellfire && ok || no "completion: bro ride the he<TAB> -> hellfire"
C plain "" -- ri | grep -qx ride && ok || no "completion: bro ri<TAB> offers the sentence starter ride"
P "rid|TAB|he|TAB|ENTER" --print
grep -q "^bro say ride the hellfire\|^bro ride the hellfire" "$W/pal.txt" && ok || no "palette: rid Tab he Tab Enter -> the sentence"
P "why is"
grep -q "why is my fan loud\|why is it slow" "$W/pal.txt" && ok || no "palette: typing 'why is' lists the why-questions"

# =========================================================================================== naming
fi
if suite naming; then
for f in border plasma fx boot bar crew style icons cursor; do
    [ -x "$lingo/bin/bro-$f" ] && ok || no "friendly move bro $f missing"
done
top=$(C plain "" | tr '\n' ' ')
for a in pacer fluid drip dropin shelf hooks fit longboard lingo session sendd; do
    grep -qw -- "$a" <<<"$top" && no "component name '$a' offered at bro <TAB>" || ok
done
for f in border plasma fx boot bar crew style deck; do grep -qw -- "$f" <<<"$top" && ok || no "friendly '$f' not offered"; done
C plain "" -- pac | grep -qx pacer && ok || no "a typed component name still completes (pac -> pacer)"
C plain pacer -- "" | grep -qx status && ok || no "bro pacer <TAB> still completes its moves"
XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-what" pacer >"$W/wp.txt" 2>&1 && grep -qi "border" "$W/wp.txt" && ok || no "bro what pacer explains the border"
grep -q '| `bro pacer` | \*\*`bro border`\*\*' "$lingo/NAMING.md" && ok || no "NAMING.md table"

# ---- HOUSE-STYLE 14: every move, setting and value has a sentence; `bro lingo check` warns for gaps
J "$H" "$LG" check >"$W/cov.txt" 2>&1; echo "  $(grep '^sentences:' "$W/cov.txt")"
grep -q '^sentences: [0-9]* phrases' "$W/cov.txt" && ok || no "lingo check prints sentence coverage"
J "$H" "$LG" check --sentences >"$W/cov2.txt" 2>&1
grep -q 'exempt ([0-9]*), each with its reason' "$W/cov2.txt" && grep -q '    - title: ' "$W/cov2.txt" && ok || no "--sentences lists exemptions with reasons"
J "$H" python3 -I -S - "$lingo/lib" <<'PYC' >"$W/cov3.txt" 2>&1 && ok || no "coverage names a dropped setting and its values: $(tail -3 "$W/cov3.txt")"
import sys; sys.path.insert(0, sys.argv[1])
from lingo import catalog, coverage, grammar
cat = catalog.load(use_cache=False)
cat.items.append({"kind": "setting", "key": "fixture.pending", "waiting": "Fixture has no setter"})
cat.items = [i for i in cat.items if not (i["kind"] == "phrase" and (i["run"].startswith("wallpaper mode") or i["run"].startswith("fx status")))]
grammar._phrases = None
rep = coverage.report(cat)
details = "\n".join(coverage.lines(rep, full=True))
assert "waiting for a command" in details and "fixture.pending: Fixture has no setter" in details
miss = {s["key"] for s in rep["missing_settings"]}
assert "wallpapers.mode" in miss, miss
assert any(m["path"] == "fx status" for m in rep["missing_moves"])
text = "\n".join(coverage.lines(rep))
assert "no sentence for the setting wallpapers.mode" in text and "no sentence for the move `bro fx status`" in text, text
PYC
for s in "make wallpapers infinite" "give me hearts for the battery" "glitch the clock" "let the cube loop"; do
    J "$H" "$lingo/bin/bro-say" $s --dry-run 2>/dev/null | grep -q '^bro ' && ok || no "round-3 sentence: $s"
done

# ---- the welcome: sized to the window, the prompt on the last line, nothing wider than the window
J "$H" python3 -I -S - "$lingo/lib" <<'PYC' >"$W/welcome.txt" 2>&1 && ok || no "welcome composition: $(tail -3 "$W/welcome.txt")"
import os, re, sys
sys.path.insert(0, sys.argv[1])
os.environ["FORCE_COLOR"] = "3"
from lingo import welcome, term
for piece in welcome.PIECES:
    for cols, rows, reserve in ((212, 56, 1), (105, 56, 2), (60, 16, 1), (52, 8, 1), (38, 10, 1), (80, 4, 1)):
        text, used = welcome.compose(piece, cols, rows, reserve, seed=3, aspect=0.85)
        m = welcome.HEAD_RE.match(text)
        assert m, (piece, cols, rows)
        body = text[m.end():]
        assert body.endswith("\n")
        lines = body[:-1].split("\n")
        assert len(lines) == rows - reserve, (piece, cols, rows, reserve, len(lines))
        for l in lines:
            assert term.swidth(term.strip_ansi(l)) <= cols, (piece, cols, rows, term.swidth(term.strip_ansi(l)))
        if cols < 40 or rows - reserve < 6:
            assert used == "tiny", (cols, rows, used)
        else:
            assert used in welcome.PIECES
print("ok")
PYC
J "$H" "$lingo/bin/bro-term" art cube >/dev/null && [ "$(cat "$H/.config/hyprbro/lingo/welcome")" = cube ] && ok || no "bro term art cube saves the choice"
J "$H" "$lingo/bin/bro-term" art sideways >/dev/null 2>&1; [ $? -eq 64 ] && ok || no "bro term art: unknown piece = 64"
J "$H" "$lingo/bin/bro-lingo" welcome --prerender --cols 120 --rows 40 --reserve 1 && [ -s "$H/.cache/hyprbro/lingo/welcome/next-120x40-1.ans" ] && grep -qx cube "$H/.cache/hyprbro/lingo/welcome/next-120x40-1.piece" && ok || no "prerender draws the chosen piece for that size"
J "$H" "$lingo/bin/bro-term" art off >/dev/null; [ -z "$(J "$H" "$lingo/bin/bro-lingo" welcome --show --cols 120 --rows 40 --reserve 1)" ] && ok || no "art off: no welcome"
J "$H" "$lingo/bin/bro-term" art bros >/dev/null
J "$H" "$lingo/bin/bro-say" make the cube the welcome --dry-run 2>/dev/null | grep -qx 'bro set terminal cube' && ok || no "a sentence picks the welcome"
fish -n "$lingo/shell/fish/hyprbro-lingo.fish" && grep -q 'abbr --add bro --position command --function __bro_shimmer_abbr' "$lingo/shell/fish/hyprbro-lingo.fish" && ok || no "fish: welcome + shimmer hook"

# ---- round 6: the welcome is drawn once (the "drawn twice, slightly over itself" bug), BrOS by default
J "$H" python3 -I -S - "$lingo/lib" "$W/r6" <<'PYC' >"$W/r6.txt" 2>&1 && ok || no "welcome round 6: $(tail -3 "$W/r6.txt")"
import io, os, re, sys; sys.path.insert(0, sys.argv[1])
os.environ["FORCE_COLOR"] = "3"
from lingo import welcome, term, prefs
assert prefs.SPEC["welcome"]["default"] == "neon" and welcome.DEFAULT == "neon", "the HyprBro wordmark is the default welcome (round 8)"
assert welcome.pref() == "bros", "an explicit `bro term art bros` still wins"
os.environ["TERM"] = "xterm-kitty"
t, used = welcome.compose("bros", 129, 28, 2, seed=1, aspect=0.86)
puts = re.findall(r"\033_Ga=T[^;]*;", t)
assert len(puts) == 1 and f"i={welcome.IMG_ID}," in puts[0] and ",p=1," in puts[0], puts
assert t.startswith(welcome.GFX_DELETE), "every drawing takes lingo's picture away first"
# no kitty graphics, or no room for the picture: BrOS as word art, never the HyprBro wordmark or nothing
for env_, size in (({"LINGO_NO_IMAGES": "1"}, (129, 28)), ({"TERM": "xterm-256color"}, (129, 28)), ({}, (44, 9))):
    os.environ.update(env_)
    t, used = welcome.compose("bros", *size, 2, seed=1, aspect=0.86)
    plain = term.strip_ansi(t)
    assert used == "bros" and "\033_Ga=T" not in t, (env_, size, used)
    assert any(0x1CD00 <= ord(ch) <= 0x1CDE5 for ch in t) and "HyprBro" in plain, (env_, size)
    assert "on BrOS" not in plain, "the BrOS mark, not the HyprBro wordmark"
    os.environ.pop("LINGO_NO_IMAGES", None); os.environ["TERM"] = "xterm-kitty"
t, used = welcome.compose("bros", 30, 8, 1, seed=1, aspect=0.86)
assert used == "tiny" and "B r O S" in term.strip_ansi(t), term.strip_ansi(t)
# the sweep: never a graphics command, only over the size it was drawn for, only over the drawing the shell made
f = os.path.join(sys.argv[2], "a.ans"); os.makedirs(sys.argv[2], exist_ok=True)
t, _ = welcome.compose("bros", 129, 28, 2, seed=1, aspect=0.86)
open(f, "w").write(t)
buf = io.StringIO(); real = sys.stdout; sys.stdout = buf
try:
    welcome.sweep(f, ms=1)
    swept = buf.getvalue()
    buf.truncate(0); buf.seek(0)
    assert welcome.sweep(f, ms=1, size=(1, 1)) == 1 and not buf.getvalue(), "resized: no sweep"
    assert welcome.sweep(f, ms=1, mtime=1) == 1 and not buf.getvalue(), "another drawing: no sweep"
finally:
    sys.stdout = real
assert swept and "\033_G" not in swept, "the sweep re-sends no graphics"
assert welcome.degenerate(10, 1) and welcome.degenerate(2, 1) and not welcome.degenerate(40, 10)
print("ok")
PYC
J "$H" "$lingo/bin/bro-lingo" welcome --show --cols 10 --rows 5 --reserve 6 >/dev/null; J "$H" "$lingo/bin/bro-lingo" welcome --prerender --cols 27 --rows 4 --reserve 2
compgen -G "$H/.cache/hyprbro/lingo/welcome/next-10x5-*" >/dev/null || compgen -G "$H/.cache/hyprbro/lingo/welcome/next-27x4-*" >/dev/null \
    && no "a degenerate window size was cached" || ok
J "$H" "$lingo/bin/bro-term" art | grep -q 'opens on: .*bros' && ok || no "bro term art: BrOS is the choice"
# ---- round 8: the wordmark by default, decks bring their own art, your pick wins until deck-default
J "$H" "$lingo/bin/bro-term" art | grep -q 'opens on: .*bros.*(your pick)' && ok || no "bro term art says it's your pick"
J "$H" "$lingo/bin/bro-term" art deck-default >/dev/null && [ ! -e "$H/.config/hyprbro/lingo/welcome" ] && ok || no "art deck-default drops the plain-word choice"
J "$H" "$lingo/bin/bro-term" art | grep -q 'opens on: .*neon.*(the default)' && ok || no "no pick, a deck without lingo.welcome: the wordmark (default)"
cp "$H/.local/state/hyprbro/deck.json" "$W/r8-deck.json"
python3 -I - "$H/.local/state/hyprbro/deck.json" <<'PYC'
import json, sys
d = json.load(open(sys.argv[1])); d["lingo"] = {"welcome": "sunset"}; json.dump(d, open(sys.argv[1], "w"))
PYC
J "$H" "$lingo/bin/bro-term" art | grep -q 'opens on: .*sunset.*(this deck' && ok || no "a deck's lingo.welcome picks the art"
J "$H" python3 -I -S -c "import sys; sys.path.insert(0, '$lingo/lib'); from lingo import welcome; assert welcome.pick() == 'sunset'" && ok || no "pick() follows the deck"
J "$H" "$lingo/bin/bro-term" art cube >/dev/null; J "$H" "$lingo/bin/bro-term" art | grep -q 'opens on: .*cube.*(your pick)' && ok || no "your pick wins over the deck's"
J "$H" "$lingo/bin/bro-say" let the deck pick the art --dry-run 2>/dev/null | grep -qx 'bro term art deck-default' && ok || no "a sentence hands the art back to the deck"
J "$H" "$lingo/bin/bro-term" art deck-default >/dev/null; J "$H" "$lingo/bin/bro-term" art | grep -q 'opens on: .*sunset' && ok || no "deck-default: the deck's art again"
cp "$W/r8-deck.json" "$H/.local/state/hyprbro/deck.json"
J "$H" "$lingo/bin/bro-term" art bros >/dev/null
# fish: measuring the prompt leaves the shell as it was (Pure keeps "fresh session" in a global)
mkdir -p "$H/.config/fish"
printf '%s\n' 'function fish_prompt; set -g __t_calls (math $__t_calls + 1); set -g __t_new 1; set -g _pure_fresh_session false; echo line1; echo -n "❯ "; end' \
    'set -g __t_calls 0; set -g _pure_fresh_session true' >"$H/.config/fish/config.fish"
J "$H" python3 -I -S - "$lingo" "$W/r6-fish.state" <<'PYC' >"$W/r6-fish.txt" 2>&1 && ok || no "fish: prompt measurement has side effects: $(tail -3 "$W/r6-fish.txt")"
import os, pty, select, struct, fcntl, termios, sys, time
lingo, state = sys.argv[1], sys.argv[2]
hook = f"function __t --on-event fish_prompt; echo $__t_calls (set -q __t_new; and echo new; or echo none) $_pure_fresh_session > {state}; functions -e __t; end"
env = dict(os.environ, TERM="xterm-kitty", HYPRBRO_ROOT=os.path.dirname(lingo), LINGO_NO_ANIM="1")
pid, fd = pty.fork()
if pid == 0:
    os.execvpe("fish", ["fish", "-C", f"set -g __bro_term_shell 1; source {lingo}/shell/fish/hyprbro-lingo.fish", "-C", hook], env)
fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 900, 600))
out, t0 = b"", time.time()
while time.time() - t0 < 15 and not os.path.exists(state):
    if select.select([fd], [], [], 0.05)[0]:
        try:
            d = os.read(fd, 65536)
        except OSError:
            break
        out += d
        if b"\033[0c" in d or b"\033[c" in d:
            os.write(fd, b"\033[?62;c")
time.sleep(0.2)
os.write(fd, b"exit\r"); time.sleep(0.2)
try:
    os.kill(pid, 9)
except OSError:
    pass
got = open(state).read().split()
assert got == ["0", "none", "true"], f"globals after the welcome measured the prompt: {got}"
assert b"\033[H\033[2J" in out, "the welcome was drawn"
print("ok")
PYC
rm -f "$H/.config/fish/config.fish"

# ---- round 4: rainbow text with a little more pink by default; sharp welcome; the BrOS mark
J "$H" python3 -I -S - "$lingo/lib" <<'PYC' >"$W/r4.txt" 2>&1 && ok || no "text gradient: $(tail -3 "$W/r4.txt")"
import sys; sys.path.insert(0, sys.argv[1])
from lingo import prefs, term
pal = term.load_palette()
g = prefs.text_gradient(pal, "rainbow", 0.25)
assert g[0] == "#ff3f9e", g[:2]                       # pink first
assert len({c[:3] for c in g}) >= 6, g                # still a whole rainbow
pinkish = sum(1 for c in g[:8] if int(c[1:3], 16) > 230 and int(c[5:7], 16) > 60)
assert pinkish >= 3, g[:8]                            # pink gets more span than one stop
assert prefs.text_gradient(pal, "deck") == pal["rainbow"]
assert prefs.text_gradient(pal, "synthwave")[0] == "#ff3f9e"
light = dict(pal, bg="#f4f1ea")
assert all(prefs.contrast(c, "#f4f1ea") >= 3.0 for c in prefs.text_gradient(light, "rainbow")), "light deck"
assert all(prefs.contrast(c, pal["bg"]) >= 3.0 for c in g), "dark glass"
hot = dict(pal, rainbow=["#c3001a", "#ff1f1f", "#ff7e1b"])   # hellfire: not a rainbow -> the house rainbow
assert len({c[:3] for c in prefs.text_gradient(hot, "rainbow")}) >= 6
print("ok")
PYC
J "$H" "$lingo/bin/bro-term" text deck >/dev/null && grep -q '"text": "deck"' "$H/.config/hyprbro/lingo/settings.json" && ok || no "bro term text deck saves the choice"
J "$H" "$lingo/bin/bro-term" pink more >/dev/null && J "$H" "$lingo/bin/bro-term" pink | grep -q 'pink_bias = 0.4 (yours)' && ok || no "bro term pink more: 0.25 -> 0.4"
J "$H" "$lingo/bin/bro-term" unset text >/dev/null && J "$H" "$lingo/bin/bro-term" unset pink_bias >/dev/null && J "$H" "$lingo/bin/bro-term" set text sideways >/dev/null 2>&1; [ $? -eq 64 ] && ok || no "bro term set: bad value = 64"
grep -q '^mark1_foreground #ff5d9e' "$H/.config/hyprbro/lingo/kitty.conf" && ok || no "the three fallback bands start pink"
J "$H" python3 -I -S - "$lingo/lib" <<'PYC' >"$W/r4b.txt" 2>&1 && ok || no "welcome round 4: $(tail -3 "$W/r4b.txt")"
import os, re, sys; sys.path.insert(0, sys.argv[1])
os.environ["FORCE_COLOR"] = "3"
from lingo import welcome
t, used = welcome.compose("neon", 160, 46, 1, seed=1, aspect=0.86)
assert any(0x1CD00 <= ord(ch) <= 0x1CDE5 for ch in t), "neon draws octants"
from lingo import term
assert "on BrOS" in term.strip_ansi(t)
os.environ["TERM"] = "xterm-kitty"
t, used = welcome.compose("bros", 160, 46, 1, seed=1, aspect=0.86)
assert "\033_Ga=T,t=f,f=100" in t and "q=2" in t, "a kitty image placement, quiet"
f = welcome.kit_file("wordmark", 128)
assert f and os.path.exists(f), f
assert "HyprBro" in term.strip_ansi(t)
t, used = welcome.compose("neon", 160, 46, 1, seed=1, aspect=0.86)
m = re.search(r"\033_Ga=T,t=f[^;]*;([A-Za-z0-9+/=]+)\033", t)
try:
    import sysconfig; sys.path.append(sysconfig.get_paths()["purelib"]); sys.path.append(sysconfig.get_paths()["platlib"])
    import PIL  # noqa: F401
    have_pil = True
except ImportError:
    have_pil = False
if have_pil:
    import base64
    assert m, "neon in kitty: an image placement"
    assert os.path.exists(base64.b64decode(m.group(1)).decode()), "the neon PNG exists"
os.environ["TERM"] = "xterm-256color"
t, used = welcome.compose("bros", 160, 46, 1, seed=1, aspect=0.86)
assert "\033_G" not in t, "no kitty graphics outside kitty"
print("ok")
PYC
python3 -c "import json,sys; d=json.load(open('$lingo/customize/lingo.json')); assert d['contract']==1 and d['store']['set'][:3]==['bro','term','set'] and {o['key'] for s in d['sections'] for o in s['options']}=={'welcome','text','pink_bias','motion'}" && ok || no "Customize page (contract 1)"
grep -rIn 'b''rOS' "$lingo" --exclude-dir=shots --exclude-dir=snap >/dev/null && no "the OS is BrOS (a lower-case b in lingo/)" || ok

# =========================================================================================== shells (round 5)
fi
if suite shells; then
check "managed release roots in shell setup, completions and Lingo output" python3 -I "$here/stable_root.py"
SH=$(world shells)
mkdir -p "$SH/.local/state/hyprbro"; echo full-send >"$SH/.local/state/hyprbro/send"
{ [ -r /usr/share/cachyos-zsh-config/cachyos-config.zsh ] && echo 'source /usr/share/cachyos-zsh-config/cachyos-config.zsh'
  echo "bindkey '^[[24~' reset-prompt"; } >"$SH/.zshrc"   # the CachyOS zsh (oh-my-zsh, syntax highlighting, p10k) when present
J "$SH" python3 -I -S -c "import sys; sys.path.insert(0, '$lingo/lib'); from lingo import brot; brot.write_rainbow()"
XENV="POWERLEVEL9K_DISABLE_CONFIGURATION_WIZARD=true" J "$SH" timeout 240 python3 "$here/shell_scope.py" "$lingo" >"$W/scope.txt" 2>&1
while IFS= read -r l; do case "$l" in "ok "*) ok ;; "FAIL "*) no "${l#FAIL }" ;; esac; done <"$W/scope.txt"
grep -q '^ok ' "$W/scope.txt" || no "shell scope checks didn't run: $(tail -3 "$W/scope.txt")"
if [ -x /usr/bin/zsh ]; then
    XENV="POWERLEVEL9K_DISABLE_CONFIGURATION_WIZARD=true COLORTERM=truecolor" J "$SH" timeout 120 python3 "$here/zsh_stress.py" "$lingo" 12 5 >"$W/stress.txt" 2>&1 \
        && ok || no "zsh stress (typing, paste, resize, reset-prompt storms while the shimmer runs): $(tail -2 "$W/stress.txt")"
    XENV="POWERLEVEL9K_DISABLE_CONFIGURATION_WIZARD=true" J "$SH" timeout 120 python3 "$here/zsh_stress.py" "$lingo" startup 15 >"$W/stress2.txt" 2>&1 \
        && ok || no "zsh startup under SIGWINCH storms: $(tail -2 "$W/stress2.txt")"
fi
# the terminal's shell is your login shell, not the $SHELL of whatever ran the install (an agent's zsh, say)
XENV="SHELL=/usr/bin/zsh" J "$SH" python3 -I -S -c "import pwd, os, sys; sys.path.insert(0, '$lingo/lib'); from lingo import brot; sh = pwd.getpwuid(os.getuid()).pw_shell; sys.exit(0 if brot.user_shell() == sh else 1)" \
    && ok || no "user_shell() must be the passwd login shell, not \$SHELL"

# USR1 ends a kitty that is still starting: a reload leaves that one alone and reaches one that is ready a moment later
J "$SH" python3 -I -S -c "
import os, signal, subprocess, sys, time; sys.path.insert(0, '$lingo/lib')
from lingo import brot
os.environ.pop('HYPRBRO_NO_LIVE', None)
late = 'import signal,sys,time; time.sleep(.3); signal.signal(signal.SIGUSR1, lambda *a: sys.exit(7)); time.sleep(20)'
young, ready = subprocess.Popen(['sleep', '20']), subprocess.Popen([sys.executable, '-I', '-S', '-c', late])
brot.term_pids = lambda: [ready.pid, young.pid]
n = brot.reload_terms(); time.sleep(.2); alive = young.poll() is None; young.kill()
sys.exit(0 if (n, alive, ready.wait(5)) == (1, True, 7) else 1)" && ok || no "a color reload ends a terminal that is still starting"

# =========================================================================================== dispatcher patch
fi
if suite dispatcher; then
PR="$W/patched-root"; mkdir -p "$PR/bin"; for d in "$repo"/*/; do d="${d%/}"; [ "${d##*/}" = bin ] || ln -s "$d" "$PR/${d##*/}"; done
cp "$repo/bin/bro" "$PR/bin/bro"
if grep -q "is_sentence" "$PR/bin/bro" && grep -q "bro-say" "$PR/bin/bro"; then  # core carries it (applied, since edited by core)
    ok  # core already carries it (applied by the integrator, round 2)
else
    (cd "$PR" && patch -s -p1 --dry-run <"$lingo/patches/core-bin-bro.patch" >/dev/null 2>&1 && patch -s -p1 <"$lingo/patches/core-bin-bro.patch") && ok || no "core-bin-bro.patch doesn't apply to today's bin/bro"
fi
if grep -q "is_sentence" "$repo/bin/bro"; then ok  # core carries (and has since edited) it: nothing to compare
else cmp -s "$PR/bin/bro" "$lingo/patches/bro.new" && ok || no "patched bin/bro != patches/bro.new"; fi
mkdir -p "$PR/zzfast/bin"; printf '{"name":"zzfast","order":99}\n' >"$PR/zzfast/component.json"
printf '#!/bin/sh\nexit 0\n' >"$PR/zzfast/bin/bro-noop"; chmod +x "$PR/zzfast/bin/bro-noop"
cp "$lingo/patches/bro.orig" "$PR/bin/bro.old"; chmod +x "$PR/bin/bro.old"
old=$(ROOT_OVERRIDE="$PR" CPU 5 "$PR/bin/bro.old" noop)
new=$(ROOT_OVERRIDE="$PR" CPU 9 "$PR/bin/bro" noop)
echo "  dispatcher overhead (no-op move): before ${old} ms, patched ${new} ms of processor time"
[ "${new:-99}" -lt 30 ] && ok || no "patched dispatcher overhead ${new} ms of processor time (budget 30)"
ROOT_OVERRIDE="$PR" XENV="NO_COLOR=1" J "$H" "$PR/bin/bro" ride the hellfire deck --dry-run >"$W/d1.txt" 2>&1; grep -qx "bro deck ride hellfire" "$W/d1.txt" && ok || no "patched: unknown first word -> sentence ($(head -2 "$W/d1.txt"))"
ROOT_OVERRIDE="$PR" XENV="NO_COLOR=1" J "$H" "$PR/bin/bro" lock it --dry-run >"$W/d2.txt" 2>&1; grep -qx "bro lock" "$W/d2.txt" && ok || no "patched: 'lock it' routes to the sentence"
ROOT_OVERRIDE="$PR" XENV="NO_COLOR=1" J "$H" "$PR/bin/bro" deck current >"$W/d3.txt" 2>&1; grep -q "golden-era" "$W/d3.txt" && ok || no "patched: moves still run ($(head -2 "$W/d3.txt"))"
ROOT_OVERRIDE="$PR" J "$H" "$PR/bin/bro" </dev/null | grep -q "Moves:" && ok || no "patched: bare bro without a terminal prints help"
ROOT_OVERRIDE="$PR" XENV="FORCE_COLOR=3" J "$H" python3 "$here/vt.py" drive --cols 100 --rows 20 --keys "de" -- "$PR/bin/bro" >"$W/d4.txt" 2>/dev/null
grep -q "▌▸ deck" "$W/d4.txt" && ok || no "patched: bare bro on a terminal opens the palette"
J "$H" "$LG" gen routes >"$W/routes" && cmp -s "$W/routes" "$lingo/catalog/routes" && ok || no "lingo/catalog/routes is stale (bro lingo gen routes > lingo/catalog/routes)"
grep -q "^pair send it$" "$lingo/catalog/routes" && grep -q "^pair lock it$" "$lingo/catalog/routes" && ok || no "routes: lock it / send it"
grep -q "^pair deck ride" "$lingo/catalog/routes" && no "routes shadow a real subcommand (deck ride)" || ok

# =========================================================================================== highlight
fi
if suite highlight; then
check "truecolor command recognition and fallback colors" J "$H" python3 -B "$here/highlight_check.py"
check "Studio's terminal shows a setting without saving it" J "$H" python3 -B "$here/preview_check.py"
GR "
import sys
sys.path.insert(0, '$lingo/term')
import kitty_marker as k
cases = {'❯ bro': [(2, 2, 1), (3, 3, 2), (4, 4, 3)], '❯ bro rid': [],
         '  bro deck list   every deck': []}
bad = [t for t, want in cases.items() if list(k.marker(t)) != want]
line = '❯ bro ride the hellfire deck'
full = list(k.marker(line))
if not (len(full) == 3 and full[0][0] == 2 and full[-1][1] == len(line) - 1): bad.append('full')
print('marker-ok' if not bad else bad)" >"$W/mk.txt" 2>&1
grep -q marker-ok "$W/mk.txt" && ok || no "kitty marker: $(cat "$W/mk.txt")"
J "$H" "$LG" gen zsh-hl >"$W/hl.zsh" 2>&1 && zsh -n "$W/hl.zsh" && ok || no "zsh-hl generates and parses"
{
    echo "source '$W/hl.zsh'"
    sed -n '/^__bro_valid() {/,/^}/p' "$lingo/shell/zsh/bro.zsh"
    echo 'for s in "ride the hellfire deck" "make it chill" "why is my fan loud" "deck ride hellfire" "i'"'"'m good now" "turn off hey bro"; do __bro_valid "$s" && print "yes $s" || print "no $s"; done'
    echo 'for s in "ride the" "zorp blorp" "turn off the" "turn off"; do __bro_valid "$s" && print "yes $s" || print "no $s"; done'
} >"$W/zv.zsh"
J "$H" zsh -f "$W/zv.zsh" >"$W/zv.out" 2>&1
[ "$(grep -c '^yes' "$W/zv.out")" = 6 ] && [ "$(grep -c '^no' "$W/zv.out")" = 4 ] && ok || no "zsh validity: $(tr '\n' ';' <"$W/zv.out")"
J "$H" "$lingo/bin/bro-term" --print-config >"$W/kc.txt"
grep -q "^watcher .*kitty_watcher.py" "$W/kc.txt" && ok || no "kitty profile loads the marker watcher"
grep -q "^mark1_foreground #" "$W/kc.txt" && ok || no "mark colors from the deck"

# =========================================================================================== reports
fi
if suite reports; then
SY="$W/sysfs"; mkdir -p "$SY/class/power_supply/BAT0" "$SY/class/power_supply/AC" "$SY/class/hwmon/hwmon0"
printf 'Battery\n' >"$SY/class/power_supply/BAT0/type"
printf 'POWER_SUPPLY_STATUS=Discharging\nPOWER_SUPPLY_CAPACITY=50\nPOWER_SUPPLY_ENERGY_NOW=20000000\nPOWER_SUPPLY_ENERGY_FULL=40000000\nPOWER_SUPPLY_ENERGY_FULL_DESIGN=50000000\nPOWER_SUPPLY_POWER_NOW=10000000\nPOWER_SUPPLY_CYCLE_COUNT=12\n' >"$SY/class/power_supply/BAT0/uevent"
printf 'Mains\n' >"$SY/class/power_supply/AC/type"; printf '0\n' >"$SY/class/power_supply/AC/online"
printf 'coretemp\n' >"$SY/class/hwmon/hwmon0/name"; printf '71000\n' >"$SY/class/hwmon/hwmon0/temp1_input"
XENV="NO_COLOR=1 LINGO_SYSFS=$SY" J "$H" "$lingo/bin/bro-battery" >"$W/bat.txt" 2>&1 && grep -q "50% left — about 2 h 00 min" "$W/bat.txt" && grep -q "health 80% of new" "$W/bat.txt" && ok || no "battery: $(head -3 "$W/bat.txt")"
XENV="NO_COLOR=1 LINGO_SYSFS=$W/empty" J "$H" "$lingo/bin/bro-battery" >"$W/bat2.txt" 2>&1 && grep -q "No battery here" "$W/bat2.txt" && ok || no "battery without one"
XENV="NO_COLOR=1 LINGO_SYSFS=$SY" J "$H" "$lingo/bin/bro-heat" >"$W/heat.txt" 2>&1 && grep -q "71 °C" "$W/heat.txt" && grep -q "WHO'S MAKING HEAT" "$W/heat.txt" && ok || no "heat"
XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-load" >"$W/load.txt" 2>&1 && grep -q "PRESSURE" "$W/load.txt" && ok || no "load"
XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-hogs" >"$W/hogs.txt" 2>&1 && grep -q "CPU" "$W/hogs.txt" && ok || no "hogs"
printf '[%s] [ALPM] upgraded hyprland (0.57.1-1 -> 0.57.2-1)\n' "$(date +%Y-%m-%dT%H:%M:%S%z)" >"$W/pacman.log"
printf '%s\thellfire\n' "$(date -Is)" >>"$H/.local/state/hyprbro/lingo/deck-history"
printf '%s bail start (from_key=0 sig=43528b8a)\n' "$(date '+%F %T')" >"$H/.local/state/hyprbro/bail.log"
XENV="NO_COLOR=1 LINGO_PACMAN_LOG=$W/pacman.log" J "$H" "$lingo/bin/bro-changes" >"$W/ch.txt" 2>&1 && grep -q "hyprland" "$W/ch.txt" && grep -q "rode the hellfire deck" "$W/ch.txt" && grep -q "you bailed" "$W/ch.txt" && ! grep -q from_key "$W/ch.txt" && ok || no "changes: $(head -5 "$W/ch.txt")"
# changes: one row per pacman run, the desktop's own packages first and bold, plurals, newest 14 + a count
python3 - "$W/pacman2.log" <<'PYC'
import sys, time
with open(sys.argv[1], "w") as f:
    for i in range(20):
        t = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(time.time() - (20 - i) * 600))
        f.write(f"[{t}] [ALPM] installed pkg{i}a (1.0-1)\n")
        if i % 2:
            f.write(f"[{t}] [ALPM] installed pkg{i}b (1.0-1)\n")
    f.write(f"[{t}] [ALPM] upgraded hyprland (0.57.1-1 -> 0.57.2-1)\n")
PYC
XENV="NO_COLOR=1 COLUMNS=100 LINGO_PACMAN_LOG=$W/pacman2.log" J "$H" "$lingo/bin/bro-changes" --hours 6 >"$W/ch2.txt" 2>&1
grep -qE "… [0-9]+ earlier — bro changes --all" "$W/ch2.txt" && [ "$(grep -cE '^   (Mon|Tue|Wed|Thu|Fri|Sat|Sun) ' "$W/ch2.txt")" = 14 ] && ok || no "changes caps at the newest 14: $(sed -n 3,4p "$W/ch2.txt")"
grep -q "installed 1 package: pkg18a$" "$W/ch2.txt" && grep -q "installed 2 packages: pkg17a, pkg17b" "$W/ch2.txt" && ok || no "changes plurals"
grep -q "updated 3 packages: hyprland 0.57.1-1 -> 0.57.2-1, pkg19a, pkg19b" "$W/ch2.txt" && ok || no "changes: the desktop's packages first: $(grep pkg19 "$W/ch2.txt")"
XENV="NO_COLOR=1 COLUMNS=100 LINGO_PACMAN_LOG=$W/pacman2.log" J "$H" "$lingo/bin/bro-changes" --hours 6 --all | grep -c "package" | grep -qx 20 && ok || no "changes --all lists every row"
XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-changes" --hours soon >/dev/null 2>&1; [ $? -eq 2 ] && ok || no "changes: --hours wants a number (exit 2)"
# kill: protected, unknown, never without a yes
XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-kill" Hyprland </dev/null >"$W/k1.txt" 2>&1; grep -q "Not killing" "$W/k1.txt" && ok || no "kill refuses the compositor"
XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-kill" no-such-app-xyz </dev/null >/dev/null 2>&1; [ $? -eq 1 ] && ok || no "kill: unknown app exit 1"
cp "$(command -v sleep)" "$W/lingotestnap"; "$W/lingotestnap" 30 & NAP=$!
sleep 0.2
XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-kill" lingotestnap </dev/null >/dev/null 2>&1
kill -0 "$NAP" 2>/dev/null && ok || no "kill ran without a yes"
XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-kill" lingotestnap --yes </dev/null >/dev/null 2>&1; sleep 0.3
if kill -0 "$NAP" 2>/dev/null; then no "kill --yes didn't close it"; kill "$NAP"; else ok; fi
wait "$NAP" 2>/dev/null
# kill: the name on the launcher finds the program behind it
mkdir -p "$H/.local/share/applications"
printf '[Desktop Entry]\nType=Application\nName=Lingo Test Nap\nExec=%s 30\n' "$W/lingotestnap" >"$H/.local/share/applications/nap-app.desktop"
"$W/lingotestnap" 30 & NAP=$!
sleep 0.2
XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-kill" lingo test nap --yes </dev/null >/dev/null 2>&1; sleep 0.3
if kill -0 "$NAP" 2>/dev/null; then no "kill by the launcher's name didn't close it"; kill "$NAP"; else ok; fi
wait "$NAP" 2>/dev/null
rm -f "$H/.local/share/applications/nap-app.desktop"
# undo: newest undoable change, asks first
printf '%s\tgolden-era\n%s\thellfire\n' "$(date -Is -d '-2 min')" "$(date -Is)" >"$H/.local/state/hyprbro/lingo/deck-history"
echo hellfire >"$H/.local/state/hyprbro/longboard/current"
ROOT_OVERRIDE="$FR2" XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-undo" </dev/null >"$W/u1.txt" 2>&1; grep -q STUB-BRO "$W/u1.txt" && no "undo ran without a yes" || ok
ROOT_OVERRIDE="$FR2" XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-undo" --yes </dev/null >"$W/u2.txt" 2>&1; grep -q "STUB-BRO deck ride golden-era" "$W/u2.txt" && ok || no "undo --yes rides the deck before ($(cat "$W/u2.txt"))"
# The question itself, in a real terminal.
J "$H" python3 -I -S -c "
import os, pty, sys; sys.path.insert(0, '$lingo/lib')
pid, fd = pty.fork()
if not pid:
    from lingo import stats
    os.environ.pop('BRO_YES', None); os._exit(0 if stats.ask(None, 'Undo it?') else 3)
os.write(fd, b'y\n'); seen = b''
try:
    while more := os.read(fd, 1024): seen += more
except OSError: pass
sys.exit(b'Undo it? [y/N]' not in seen or os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))" && ok || no "a yes in a terminal is not taken"
# A newer wallpaper is what "undo that" takes back, and a newer setting never offers the ride or the wallpaper.
printf '%s\tgolden-era\n%s\thellfire\n' "$(date -Is -d '-9 min')" "$(date -Is -d '-8 min')" >"$H/.local/state/hyprbro/lingo/deck-history"
echo '{"last": "x", "records": {}}' >"$H/.local/state/hyprbro/longboard/wallpaper-undo.json"
echo '{}' >"$H/.config/hyprbro/deck-overrides.json"; touch -d '-5 min' "$H/.config/hyprbro/deck-overrides.json" "$H/.local/state/hyprbro/longboard/wallpaper-undo.json"
ROOT_OVERRIDE="$FR2" XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-undo" --yes </dev/null >"$W/u5.txt" 2>&1; grep -q "STUB-BRO wallpaper undo" "$W/u5.txt" && ok || no "undo after a wallpaper ($(cat "$W/u5.txt"))"
touch "$H/.config/hyprbro/deck-overrides.json"
ROOT_OVERRIDE="$FR2" XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-undo" --yes </dev/null >"$W/u6.txt" 2>&1; grep -q "Your last change was a setting" "$W/u6.txt" && ! grep -q STUB-BRO "$W/u6.txt" && ok || no "undo after a setting ($(cat "$W/u6.txt"))"
rm -f "$H/.config/hyprbro/deck-overrides.json" "$H/.local/state/hyprbro/longboard/wallpaper-undo.json"
# A deleted Deck comes back, and a Deck that is gone is never offered for a ride.
printf '%s\tgolden-era\n%s\thawk\n%s\thellfire\n' "$(date -Is -d '-9 min')" "$(date -Is -d '-8 min')" "$(date -Is -d '-7 min')" >"$H/.local/state/hyprbro/lingo/deck-history"
ROOT_OVERRIDE="$FR2" XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-undo" --yes </dev/null >"$W/u7.txt" 2>&1; grep -q "STUB-BRO deck ride golden-era" "$W/u7.txt" && ok || no "undo offers a Deck that is gone ($(cat "$W/u7.txt"))"
mkdir -p "$H/.local/state/hyprbro/longboard/deleted/hawk"; echo '{"title": "Hawk"}' >"$H/.local/state/hyprbro/longboard/deleted/hawk/about.json"
ROOT_OVERRIDE="$FR2" XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-undo" --yes </dev/null >"$W/u8.txt" 2>&1; grep -q "STUB-BRO deck restore hawk" "$W/u8.txt" && ok || no "undo after deleting a Deck ($(cat "$W/u8.txt"))"
rm -r "$H/.local/state/hyprbro/longboard/deleted"
# An explicitly named operation must never undo the latest Deck ride.
ROOT_OVERRIDE="$FR2" XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-undo" the new shortcuts </dev/null >"$W/u3.txt" 2>&1
grep -q "STUB-BRO shortcuts old" "$W/u3.txt" && ok || no "undo shortcuts chose the wrong action ($(cat "$W/u3.txt"))"
ROOT_OVERRIDE="$FR2" XENV="NO_COLOR=1" J "$H" "$lingo/bin/bro-undo" unrelated change --yes </dev/null >"$W/u4.txt" 2>&1
if [[ $? == 64 ]] && ! grep -q STUB-BRO "$W/u4.txt"; then ok; else no "undo guessed a target ($(cat "$W/u4.txt"))"; fi
echo golden-era >"$H/.local/state/hyprbro/longboard/current"; : >"$H/.local/state/hyprbro/lingo/deck-history"

# =========================================================================================== shellcheck
fi
if suite shellcheck; then
if command -v shellcheck >/dev/null; then
    for f in "$lingo"/hooks/* "$lingo"/bin/* "$lingo"/shell/bash/*.bash* "$lingo"/test/run.sh "$lingo"/test/nested.sh "$lingo"/test/nested_welcome.sh "$lingo"/patches/bro.new; do
        shellcheck -S warning -s bash "$f" >/dev/null 2>&1 && ok || no "shellcheck $(basename "$f")"
    done
else echo "  (shellcheck not installed: skipped)"; fi

fi

echo "lingo: $PASS passed, $FAIL failed  (work dir: $W)"
[ "$FAIL" -eq 0 ]
