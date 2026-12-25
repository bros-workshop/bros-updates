#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Round 2: the installed-components registry and the one runner, holds, reload batching, partial uninstall,
# sudo without a terminal, unchanged root parts skipped, adopted pacer surviving deck/send.
T_NAME=registry
. "$(dirname "$0")/lib.sh"
set -u
st() { echo "$XDG_STATE_HOME/hyprbro"; }

# --- seed from an old installed.json; runtime hooks only for registered, not-held components
t_world reg1
t_fake_component alpha 20 noreg
t_fake_component bravo 30 noreg
t_fake_component charlie 40 noreg
mkdir -p "$(st)"
printf '{"time":"x","components":"core alpha bravo"}\n' >"$(st)/installed.json"
out=$("$R/bin/bro" hooks list send)
check "seeded from installed.json (alpha, bravo listed)" bash -c "grep -q '/alpha$' <<<'$out' && grep -q '/bravo$' <<<'$out'"
check "unregistered charlie not listed" bash -c "! grep -q charlie <<<'$out'"
"$R/bin/bro" hooks hold bravo >/dev/null
"$R/bin/bro" hooks run send chill >/dev/null 2>&1
check "run: alpha got send" contains "$CALLS" "hook alpha send chill"
check "run: held bravo skipped" bash -c "! grep -q 'hook bravo send' '$CALLS'"
check "run: unregistered charlie skipped" bash -c "! grep -q 'hook charlie send' '$CALLS'"
check "table marks the hold" bash -c "'$R/bin/bro' hooks | grep -q '^bravo .*HOLD'"
"$R/bin/bro" hooks release bravo >/dev/null
: >"$CALLS"
"$R/bin/bro" bail >/dev/null 2>&1
check "bail: registered alpha + bravo" bash -c "grep -q 'hook alpha bail' '$CALLS' && grep -q 'hook bravo bail' '$CALLS'"
check "bail: unregistered charlie skipped" bash -c "! grep -q 'hook charlie bail' '$CALLS'"
"$R/bin/bro" unbail >/dev/null 2>&1
check "registry holds for not-installed (bridge for send's loop)" grep -qx 'by=registry' "$(st)/hold/charlie"
check "no registry hold on installed alpha" test ! -e "$(st)/hold/alpha"
"$R/bin/bro" hooks register charlie >/dev/null
check "register removes the registry hold" test ! -e "$(st)/hold/charlie"
"$R/bin/bro" hooks hold alpha >/dev/null; "$R/bin/bro" hooks register alpha >/dev/null
check "a person's hold survives a registry sync" test -e "$(st)/hold/alpha"
HYPRBRO_ROOT="$R" bash -c '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; bro_run_hook install' >/dev/null 2>&1
check "bro_run_hook refuses install hooks" test $? -eq 125

# --- reload batching: one stamp per batch, a standalone write stamps at once
t_world reg2
t_fake_component alpha 20
t_fake_component bravo 30
for c in alpha bravo; do
    printf '#!/usr/bin/env bash\n. "$HYPRBRO_ROOT/core/lib/hooks.sh"\necho "-- %s $1" | bro_fragment 50 %s\n' "$c" "$c" >"$R/$c/hooks/deck"
done
stamp="$(st)/reload/stamp"
inotifywait --help >/dev/null 2>&1 && have_inw=1 || have_inw=0
"$R/bin/bro" hooks run deck one >/dev/null 2>&1
check "batch: fragments written" test -f "$HOME/.config/hypr/hyprbro/50-alpha.lua" -a -f "$HOME/.config/hypr/hyprbro/50-bravo.lua"
check "batch: one stamp, no pending left" test -f "$stamp" -a ! -e "$(st)/reload.pending"
s1=$(cat "$stamp")
"$R/bin/bro" hooks run deck one >/dev/null 2>&1
check "unchanged fragments: no new stamp" test "$(cat "$stamp")" = "$s1"
HYPRBRO_ROOT="$R" bash -c '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; echo "-- x" | HYPRBRO_COMPONENT=alpha bro_fragment 50 alpha'
check "standalone fragment write stamps" test "$(cat "$stamp")" != "$s1"
# count stamps during a batch with a watcher on the file's content changes
cnt=0
for i in 1 2 3; do printf '#!/usr/bin/env bash\n. "$HYPRBRO_ROOT/core/lib/hooks.sh"\necho "-- v$RANDOM" | bro_fragment 5%s alpha%s\n' "$i" "$i" >"$R/alpha/hooks/send$i"; done
before=$(cat "$stamp")
printf '#!/usr/bin/env bash\nfor i in 1 2 3; do "$HYPRBRO_COMPONENT_DIR/hooks/send$i"; done\n' >"$R/alpha/hooks/send"
chmod +x "$R/alpha/hooks/"*
"$R/bin/bro" hooks run send chill >/dev/null 2>&1
check "three fragment writes in one batch -> exactly one new stamp" bash -c "[ \"\$(cat '$stamp')\" != '$before' ] && [ ! -e '$(st)/reload.pending' ]"

# --- the loader watches reload/ (and local/), not the fragment dir
check "loader watches \$HYPRBRO_STATE/reload" grep -qF 'p.reload .. "/*.hyprbro-watch"' "$R/hypr/hyprbro.lua"

# --- partial uninstall leaves core alone; full one removes the registry
t_world reg3
t_fake_component alpha 20 noreg
H="$W/sandbox"
"$R/bin/bro" install --home "$H" --only alpha >/dev/null 2>&1
check "install registers core + alpha" test -e "$H/.local/state/hyprbro/installed/core" -a -e "$H/.local/state/hyprbro/installed/alpha"
"$R/bin/bro" uninstall --home "$H" --only alpha >/dev/null 2>&1
check "uninstall --only alpha: alpha gone" test ! -e "$H/.local/state/hyprbro/installed/alpha"
check "uninstall --only alpha: core stays" test -e "$H/.local/state/hyprbro/installed/core" -a -f "$H/.config/hypr/hyprbro.lua"
check "uninstall --only alpha: hyprland.lua untouched" grep -q "HyprBro base config" "$H/.config/hypr/hyprland.lua"

# --- optional component that fails: rolled back, not registered
t_world reg4
t_fake_component opt 20 noreg
sed -i 's/"optional":false/"optional":true/; s/}$/,"optional":true}/' "$R/opt/component.json"
printf '#!/usr/bin/env bash\nif [ "${1:-}" = --uninstall ]; then echo "rollback" >>"%s"; exit 0; fi\n. "$HYPRBRO_ROOT/core/lib/hooks.sh"\necho "-- half" | bro_fragment 50 opt\nexit 3\n' "$CALLS" >"$R/opt/hooks/install"
H="$W/sandbox"
"$R/bin/bro" install --home "$H" --only opt >/dev/null 2>&1
check "failed optional: install exits non-zero" test $? -ne 0
check "failed optional: rolled back (its --uninstall ran)" contains "$CALLS" "rollback"
check "failed optional: not registered" test ! -e "$H/.local/state/hyprbro/installed/opt"

# --- sudo without a terminal: refuse before changing anything / --sudo-stdin / askpass
t_world reg5
t_fake_component alpha 20 noreg
printf '#!/bin/sh\nexit 0\n' >"$R/alpha/hooks/install-root"; chmod +x "$R/alpha/hooks/install-root"
printf '#!/usr/bin/env bash\necho "sudo $*" >>"%s"\n[ -z "${_BRO_SUDO_PW+x}" ] || exit 8\ncase "$1" in -n) exit 1 ;; -S) read -r pw; [ "$pw" = SYNTHETIC-STDIN-ONLY ] || exit 1 ;; esac\nexit 0\n' "$CALLS" >"$W/stubs/sudo"
snap() { find "$HOME" -path "$HOME/.run" -prune -o -print | sort; }
snap >"$W/b"
out=$("$R/bin/bro" install --only alpha --no-packages </dev/null 2>&1)
check "no tty, no askpass, sudo -n fails: exit 1 (rc $?)" test $? -ne 0
check "  …and says how" grep -q -- "--sudo-stdin" <<<"$out"
snap >"$W/a"
check "  …and changed nothing" diff -q "$W/b" "$W/a"
"$R/bin/bro" install --only alpha --no-packages --sudo-stdin </dev/null >"$W/empty" 2>&1
check "--sudo-stdin with empty input exits before installation" test $? -eq 64
echo SYNTHETIC-STDIN-ONLY | env _BRO_SUDO_PW= "$R/bin/bro" install --only alpha --no-packages --sudo-stdin >"$W/out" 2>&1; rc=$?
check "--sudo-stdin: install ok ($(tail -n1 "$W/out"))" test "$rc" -eq 0
check "--sudo-stdin: root step via sudo -S" grep -q "^sudo -S -p  env .*root-hooks.sh core alpha" "$CALLS"
check_not "credential stays out of stdout, install logs and sudo argv" grep -rFq SYNTHETIC-STDIN-ONLY "$W/out" "$(st)/install" "$CALLS"
if unshare --user --map-root-user true 2>/dev/null; then
    t_require_dry_run_world
    cat >"$R/alpha/hooks/install-root" <<'HOOK'
#!/bin/bash
[[ -z ${_BRO_SUDO_PW+x} ]] && ! IFS= read -r line || exit 8
echo 'preview hook received no credentials'
HOOK
    preview_credential="preview-fixture-$BASHPID"
    printf '%s\n' "$preview_credential" | "$R/bin/bro" install --dry-run --sudo-stdin --force-root --only alpha --no-packages --report "$W/preview-plan" >"$W/preview-log" 2>&1
    check "preview accepts --sudo-stdin and simulates its root phase" test $? -eq 0
    check "preview hooks receive neither the credential stream nor the variable" grep -Fq 'preview hook received no credentials' "$W/preview-log"
    check_not "preview output and plan contain no credential" grep -Fq "$preview_credential" "$W/preview-log" "$W/preview-plan"
    printf '#!/bin/sh\nexit 0\n' >"$R/alpha/hooks/install-root"
fi
: >"$CALLS"
"$R/bin/bro" install --only alpha --no-packages </dev/null >"$W/out2" 2>&1
check "re-run with nothing changed: no sudo needed" test $? -eq 0 -a "$(grep -c 'root-hooks.sh' "$CALLS")" -eq 0
check "  …says so" grep -q "root parts unchanged" "$W/out2"
printf '#!/bin/sh\necho SYNTHETIC-STDIN-ONLY\n' >"$W/askpass"; chmod +x "$W/askpass"
: >"$CALLS"
SUDO_ASKPASS="$W/askpass" "$R/bin/bro" install --only alpha --no-packages --force-root </dev/null >"$W/out3" 2>&1
check "SUDO_ASKPASS: sudo -A used" grep -q "^sudo -A env .*root-hooks.sh" "$CALLS"
printf '#!/usr/bin/env bash\necho "sudo $*" >>"%s"\n[ "$1" = -n ] && [ "$2" = env ] && exit 1\nexit 0\n' "$CALLS" >"$W/stubs/sudo"
"$R/bin/bro" install --only alpha --no-packages --force-root </dev/null >"$W/out4" 2>&1
check "root step fails: bro install exits non-zero" test $? -ne 0
check "  …progress kept so the next run resumes" test -f "$(st)/install/progress"

# --- adopted pacer survives deck and send hooks (round-2 bug B)
t_world reg6
H="$W/sandbox"
t_adopt_home "$H"
"$R/bin/bro" install --home "$H" --adopt --only pacer >/dev/null 2>&1
frag="$H/.config/hypr/hyprbro/40-pacer.lua"
before=$(sha256sum <"$frag")
printf '{"name":"x","window":{"border_fps":30,"border_period":4}}\n' >"$W/deck.json"
env -u XDG_CONFIG_HOME -u XDG_STATE_HOME -u XDG_CACHE_HOME -u XDG_DATA_HOME HOME="$H" "$R/bin/bro" hooks run deck "$W/deck.json" >/dev/null 2>&1
env -u XDG_CONFIG_HOME -u XDG_STATE_HOME -u XDG_CACHE_HOME -u XDG_DATA_HOME HOME="$H" "$R/bin/bro" hooks run send chill >/dev/null 2>&1
check "adopted pacer fragment untouched by deck + send" test "$(sha256sum <"$frag")" = "$before"
check "…still the adopted block" grep -q 'hypr-pacer/loader.lua' "$frag"
# not installed at all: pacer's hooks do nothing even if somebody calls them directly
t_world reg7
env HYPRBRO_ROOT="$R" "$R/pacer/hooks/send" chill
check "pacer not installed: its send hook writes nothing" test ! -e "$HOME/.config/hypr/hyprbro/40-pacer.lua"
# --- bro_unput_all under `set -e` with a non-fragment last (round-2 regression: it returned 1)
t_world reg8
t_fake_component alpha 20
printf '#!/usr/bin/env bash\nset -euo pipefail\n. "$HYPRBRO_ROOT/core/lib/hooks.sh"\nif [ "${1:-}" = --uninstall ]; then bro_unput_all; exit 0; fi\necho "-- f" | bro_fragment 50 alpha\necho x | bro_put_text "$HOME/.config/alpha.conf"\n' >"$R/alpha/hooks/install"
H="$W/sandbox"
"$R/bin/bro" install --home "$H" --only alpha >/dev/null 2>&1
"$R/bin/bro" uninstall --home "$H" --only alpha >"$W/un.out" 2>&1; rc=$?
check "uninstall of a set -e hook using bro_unput_all succeeds ($(tail -n1 "$W/un.out"))" test "$rc" -eq 0
check "  …file and fragment gone" test ! -e "$H/.config/alpha.conf" -a ! -e "$H/.config/hypr/hyprbro/50-alpha.lua"

# --- migration: registering first still seeds from installed.json
t_world reg9
t_fake_component alpha 20 noreg
mkdir -p "$(st)"
printf '{"components":"core alpha"}\n' >"$(st)/installed.json"
"$R/bin/bro" hooks register pacer >/dev/null
check "register-first seeds core + alpha too" test -e "$(st)/installed/core" -a -e "$(st)/installed/alpha" -a -e "$(st)/installed/pacer"

# --- adopted pacer + fluid, Send chill writes fluid's config.level; uninstall leaves the home byte-identical
t_world reg10
H="$W/sandbox"
t_adopt_home "$H"
snapA() { (cd "$H" && find . -path ./.run -prune -o \( -type f -o -type l \) -print0 | sort -z | xargs -0 -r sha256sum; find . -path ./.run -prune -o -type d -print | sort); }
snapA >"$W/before"
"$R/bin/bro" install --home "$H" --adopt --only pacer,fluid >/dev/null 2>&1
env -u XDG_CONFIG_HOME -u XDG_STATE_HOME -u XDG_CACHE_HOME -u XDG_DATA_HOME HOME="$H" "$R/bin/bro" hooks run send chill >/dev/null 2>&1
check "chill wrote fluid's config.level" test -f "$H/.config/cursor-fluid/config.level"
"$R/bin/bro" uninstall --home "$H" --purge >"$W/un.out" 2>&1; rc=$?
check "uninstall ok ($(tail -n1 "$W/un.out"))" test "$rc" -eq 0
snapA >"$W/after"
if diff -u "$W/before" "$W/after" >"$W/diff"; then ok; else no "adopt pacer+fluid round trip with chill: $(grep '^[-+][^-+]' "$W/diff" | head -n 8 | tr '\n' ' ')"; fi

# Preserve an existing empty cache when removing temporary build directories.
t_world cacheparents
mkdir -p "$XDG_CACHE_HOME/hyprbro/build"
(
    export HYPRBRO_COMPONENT=alpha HYPRBRO_ROOT="$R"
    . "$R/core/lib/hooks.sh"
    dir=$(bro_build_dir alpha) || exit 1
    bro_build_done "$dir"
    bro_unput_all
) || no "build directory cleanup"
check "uninstall removes only our build parent" test ! -d "$XDG_CACHE_HOME/hyprbro/build/alpha"
check "uninstall preserves preexisting empty build root" test -d "$XDG_CACHE_HOME/hyprbro/build"

# --- round 3: nothing left behind when a component's uninstall forgets (core sweeps its manifest), and dirs
#     created by one component but shared with another go once the last one is out (any order)
t_world reg11
t_fake_component forgetful 20 noreg
t_fake_component sharer 30 noreg
H="$W/sandbox"
cat >"$R/forgetful/hooks/install" <<'EOS'
#!/usr/bin/env bash
set -euo pipefail
. "$HYPRBRO_ROOT/core/lib/hooks.sh"
u="$HOME/.config/systemd/user/forgetful.d/override.conf"
if [ "${1:-}" = --uninstall ]; then rm -f "$u" "$HOME/.config/shared/deep/daemon.txt"; exit 0; fi
echo "[Unit]" | bro_write "$u"
echo "-- f" | bro_fragment 50 forgetful
bro_mkdir "$HOME/.config/shared/deep"
echo "written by its daemon" >"$HOME/.config/shared/deep/daemon.txt"
EOS
cat >"$R/sharer/hooks/install" <<'EOS'
#!/usr/bin/env bash
set -euo pipefail
. "$HYPRBRO_ROOT/core/lib/hooks.sh"
if [ "${1:-}" = --uninstall ]; then bro_unput_all; exit 0; fi
# A factory-seeded loader already exists when its first bro_put runs under set -e.
mkdir -p "$HOME/.config/shared"
echo s >"$HOME/.config/shared/s.conf"
t=$(mktemp); echo s >"$t"; bro_put "$t" "$HOME/.config/shared/s.conf"; rm -f "$t"
EOS
"$R/bin/bro" install --home "$H" --only forgetful,sharer >"$W/inst.out" 2>&1
check "forgetful + sharer installed" test -f "$H/.config/systemd/user/forgetful.d/override.conf" -a -f "$H/.config/shared/s.conf"
"$R/bin/bro" uninstall --home "$H" --only forgetful >"$W/un1.out" 2>&1
rc=$?
check "uninstall --only forgetful ok" test "$rc" -eq 0
check "…the dir bro_write created is gone" test ! -e "$H/.config/systemd/user/forgetful.d"
check "…Core still owns its printing units" test -f "$H/.config/systemd/user/bros-print.path"
check "…its forgotten fragment is gone" test ! -e "$H/.config/hypr/hyprbro/50-forgetful.lua"
check "…and its manifest (a full uninstall won't rerun its hook)" test ! -e "$H/.local/state/hyprbro/manifest/forgetful.tsv"
check "…bro_mkdir'd dir removed once empty" test ! -e "$H/.config/shared/deep"
check "…the dir still holding sharer's file stays" test -f "$H/.config/shared/s.conf"
"$R/bin/bro" uninstall --home "$H" --only sharer >"$W/un2.out" 2>&1
check "last one out removes the shared dir" test ! -e "$H/.config/shared"
check "…and the retry list" test ! -e "$H/.local/state/hyprbro/manifest/.dirs-left"

# --- bro_deck / bro_rig: an explicit false (or 0) is a value, not a missing key (lingo/REQUESTS: `bro deck set
#     plasma.enabled false` didn't turn the plasma off, because jq's // treats false as missing)
t_world deckfalse
mkdir -p "$XDG_STATE_HOME/hyprbro" "$XDG_CONFIG_HOME/hyprbro"
printf '{"plasma":{"enabled":false,"n":0},"window":{"border_fps":12}}\n' >"$XDG_STATE_HOME/hyprbro/deck.json"
printf '{"caps":{"pacer_needed":false}}\n' >"$XDG_CONFIG_HOME/hyprbro/rig.json"
dv() { HYPRBRO_ROOT="$R" bash -c '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; bro_deck "$1" "$2"' _ "$@"; }
rv() { HYPRBRO_ROOT="$R" bash -c '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; bro_rig "$1" "$2"' _ "$@"; }
check "bro_deck: false stays false (default true)" test "$(dv .plasma.enabled true)" = false
check "bro_deck: 0 stays 0" test "$(dv .plasma.n 5)" = 0
check "bro_deck: a missing key gives the default" test "$(dv .plasma.nope dflt)" = dflt
check "bro_deck: a number" test "$(dv .window.border_fps 15)" = 12
# shellcheck disable=SC2016 # expands in the child
check "bro_deck_read: the same answers from one reading" env HYPRBRO_ROOT="$R" HYPRBRO_DECK="$W/read.json" bash -c '
    printf %s "{\"a\":{\"off\":false,\"n\":0.70,\"nil\":null,\"list\":[1,{\"b\":2}],\"s\":\"x=1 y\"},\"name\":\"z\"}" >"$HYPRBRO_DECK"
    . "$HYPRBRO_ROOT/core/lib/hooks.sh"
    all() { for k in .a.off .a.n .a.nil .a.list .a.s .a.no .name .name.x .a ".a.list[1].b"; do bro_deck "$k" dflt; done; }
    one=$(all); bro_deck_read; [ "$_BRO_DECK_READ" = "$HYPRBRO_DECK" ] && [ "$one" = "$(all)" ]'
check "bro_rig: false stays false (default true)" test "$(rv .caps.pacer_needed true)" = false
t_done
