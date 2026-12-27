#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Reload batching, measured the way Hyprland 0.57.2 reloads: one reload per inotify event in a watched dir
# (tools/reload_counter.py uses Hyprland's exact mask). A batch of N fragment writes must cost exactly ONE
# reload; an unchanged ride none; nothing but `stamp` may ever be touched inside the watched dir.
T_NAME=reload
. "$(dirname "$0")/lib.sh"
set -u
t_world reload
for c in alpha bravo charlie; do
    t_fake_component "$c" 20
    printf '#!/usr/bin/env bash\n. "$HYPRBRO_ROOT/core/lib/hooks.sh"\necho "-- %s $1" | bro_fragment 50 %s\n' "$c" "$c" >"$R/$c/hooks/deck"
    chmod +x "$R/$c/hooks/deck"
done
"$R/bin/bro" install --only nothing --no-packages --no-root >"$W/inst.out" 2>&1
st="$XDG_STATE_HOME/hyprbro"
check "install created the stamp before anything watches" test -f "$st/reload/stamp"
check "install wrote the fragment index" test -f "$st/fragments.list"
cnt="$W/count"
python3 -I "$REPO/core/test/tools/reload_counter.py" "$st/reload" "$cnt" >"$W/counter.out" 2>&1 &
cpid=$!
for _ in $(seq 1 50); do grep -q ready "$W/counter.out" 2>/dev/null && break; sleep 0.1; done
n() { sleep 0.4; head -n1 "$cnt"; }

"$R/bin/bro" hooks run deck one >/dev/null 2>&1
check "3 fragment writes in one batch = exactly 1 reload (got $(n))" test "$(n)" = 1
check "…the 3 fragments are there" test -f "$HOME/.config/hypr/hyprbro/50-alpha.lua" -a -f "$HOME/.config/hypr/hyprbro/50-charlie.lua"
check "…and listed in the index" grep -qx 50-bravo.lua "$st/fragments.list"
"$R/bin/bro" hooks run deck one >/dev/null 2>&1
check "same ride again (nothing changed) = no reload (count $(n))" test "$(n)" = 1
mkdir -p "$W/luac"
printf '#!/bin/sh\necho checked >>"%s/luac.log"\n' "$W" >"$W/luac/luac5.5"
chmod +x "$W/luac/luac5.5"
: >"$W/luac.log"
PATH="$W/luac:$PATH" "$R/bin/bro" hooks run deck one >/dev/null 2>&1
check "…and unchanged Lua is not checked again" test ! -s "$W/luac.log"
PATH="$W/luac:$PATH" "$R/bin/bro" hooks run deck two >/dev/null 2>&1
check "next ride = exactly one more (count $(n))" test "$(n)" = 2
check "…and changed Lua is checked ($(wc -l <"$W/luac.log") of 3)" test "$(wc -l <"$W/luac.log")" = 3
f="$HOME/.config/hypr/hyprbro/50-alpha.lua" m="$st/manifest/alpha.tsv"
check "…and its record holds the new sum, once" test "$(grep -F "$f" "$m")" = "$(sha256sum <"$f" | cut -d' ' -f1)"$'\t'"fragment"$'\t'"$f"
printf 'old\tfragment\t%s\n' "$f" >"$m"
printf 'other\tfile\t/elsewhere%s\n' "$f" >>"$m"
"$R/bin/bro" hooks run deck two >/dev/null 2>&1
check "a record with an old sum is put right although the file did not change" grep -qx "$(sha256sum <"$f" | cut -d' ' -f1)"$'\t'"fragment"$'\t'"$f" "$m"
check "…without the old one, and with the file whose name only ends the same" test "$(wc -l <"$m") $(grep -c '^other' "$m")" = "2 1"
check "…and still no reload (count $(n))" test "$(n)" = 2
HYPRBRO_ROOT="$R" bash -c '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; echo "-- solo" | HYPRBRO_COMPONENT=alpha bro_fragment 50 alpha'
check "a standalone fragment write = one reload (count $(n))" test "$(n)" = 3
# a component writing its fragment itself inside a batch (send/longboard style): touch reload.pending, the runner commits
printf '#!/usr/bin/env bash\necho "-- py $1" >"$HYPRBRO_HYPR/hyprbro/60-bravo.lua"\n: >"$HYPRBRO_STATE/reload.pending"\n' >"$R/bravo/hooks/deck"
"$R/bin/bro" hooks run deck three >/dev/null 2>&1
check "self-written fragment + pending + 2 bro_fragment writes = one reload (count $(n))" test "$(n)" = 4
"$R/bin/bro" hooks commit >/dev/null 2>&1
check "commit with nothing pending = no reload (count $(n))" test "$(n)" = 4
"$R/bin/bro" hooks reload >/dev/null 2>&1
check "bro hooks reload = one reload (count $(n))" test "$(n)" = 5
check "nothing but stamp was ever touched in the watched dir ($(sed -n 2p "$cnt"))" bash -c "! sed -n 2p '$cnt' | tr ' ' '\n' | grep -v '^stamp:' | grep -q ."
check "the batch marker lives outside the watched dir" test ! -e "$st/reload/pending" -a ! -e "$st/reload.pending"

# --- queued live evals (send/longboard style): no reload pending → each queued fragment evaluated once;
#     a reload pending → the queue is dropped (the reload re-runs every fragment). Never both.
hc="$W/hyprctl"
printf '#!/bin/sh\necho "$*" >>"%s.log"\necho ok\n' "$hc" >"$hc"
chmod +x "$hc"
: >"$hc.log"
printf '#!/usr/bin/env bash\nf="$HYPRBRO_HYPR/hyprbro/80-bravo.lua"\necho "-- e $1" >"$f"\necho "$f" >>"$HYPRBRO_STATE/reload.evals"\necho "$f" >>"$HYPRBRO_STATE/reload.evals"\n' >"$R/bravo/hooks/deck"
env -u HYPRBRO_NO_LIVE HYPRBRO_HYPR_SIG=fakesig HYPRBRO_HYPRCTL="$hc" "$R/bin/bro" hooks run deck three >/dev/null 2>&1
check "evals only (alpha/charlie unchanged) = no reload (count $(n))" test "$(n)" = 5
check "…and the new self-written fragment is in the index" grep -qx 80-bravo.lua "$st/fragments.list"
check "…and ONE eval of the queued fragment (twice queued)" test "$(grep -c 'eval dofile(\[==\[.*/80-bravo.lua\]==\])' "$hc.log")" = 1
check "…aimed at the named instance" grep -q '^-i fakesig eval' "$hc.log"
env -u HYPRBRO_NO_LIVE HYPRBRO_HYPR_SIG=fakesig HYPRBRO_HYPRCTL="$hc" "$R/bin/bro" hooks run deck four >/dev/null 2>&1
check "evals + a changed bro_fragment = one reload (count $(n))" test "$(n)" = 6
check "…and no eval on top of the reload" test "$(wc -l <"$hc.log")" = 1
check "queue cleared after the batch" test ! -e "$st/reload.evals"
echo "$HOME/.config/hypr/hyprbro/80-bravo.lua" >"$st/reload.evals"
env -u HYPRBRO_NO_LIVE -u HYPRBRO_HYPR_SIG HYPRBRO_HYPRCTL="$hc" "$R/bin/bro" hooks commit >/dev/null 2>&1
check "sandbox HOME without HYPRBRO_HYPR_SIG: never talks to a Hyprland" test "$(wc -l <"$hc.log")" = 1
lg=$("$R/bin/bro" hooks log 50)
check "reload.log: the 3-fragment ride logged once, naming who asked" grep -q 'reload <- alpha bravo charlie$' <<<"$lg"
check "reload.log: evals-only batch logged as eval" grep -q 'eval 1: 80-bravo.lua' <<<"$lg"
check "reload.log: dropped evals are said so" grep -q 'reload <- alpha charlie (+1 queued evals dropped' <<<"$lg"
check "reload.log: standalone write logged" grep -q 'reload <- alpha (standalone)' <<<"$lg"
: >"$cnt.stop"
wait "$cpid" 2>/dev/null

# --- a full Deck ride (bro_run_ride): paint first, leftovers later, newest ride wins
rm -f "$st"/installed/{alpha,bravo,charlie}
for c in longboard kickflip dropin zone; do
    t_fake_component "$c" 20
    : >"$st/installed/$c"
done
printf '#!/usr/bin/env bash\nsleep "${T_PAINT:-.3}"\ncat "$1" >"$HYPRBRO_STATE/walls"\n' >"$R/longboard/hooks/deck"
printf '#!/usr/bin/env bash\ncat "$HYPRBRO_STATE/walls" >"$HYPRBRO_STATE/cube"\n' >"$R/kickflip/hooks/deck"
printf '#!/usr/bin/env bash\n[ "$2" = --fragment ] && exit 0\nsleep 1\ncat "$1" >>"$HYPRBRO_STATE/art"\nchrt -p $$ >"$HYPRBRO_STATE/art.class"\n' >"$R/dropin/hooks/deck"
printf '#!/usr/bin/env bash\ncat "$1" >>"$HYPRBRO_STATE/helper"\n' >"$R/zone/hooks/deck"
chmod +x "$R"/{longboard,kickflip,dropin,zone}/hooks/deck
ride() { echo "$1" >"$W/deck"; HYPRBRO_ROOT="$R" bash -c '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; bro_run_ride "$1"' bro "$W/deck"; }
ride one
check "without a session a ride finishes before it returns" test "$(cat "$st/cube" "$st/art" "$st/helper" | tr '\n' ' ')" = "one one one " -a ! -e "$st/ride.unfinished"
export HYPRBRO_HYPR_SIG=fakesig HYPRBRO_HYPRCTL="$hc"
unset HYPRBRO_NO_LIVE
ride two
check "a ride returns once painted, with the cube on the new wallpapers" test "$(cat "$st/cube")" = two -a "$(wc -l <"$st/helper")" = 1 -a -s "$st/ride.unfinished"
ride three
for _ in $(seq 1 1200); do [ -e "$st/ride.unfinished" ] || break; sleep .1; done   # idle work has to wait on a busy PC
check "riding again hands the leftovers to the newest ride" test "$(tail -n1 "$st/art")" = three -a "$(tail -n1 "$st/helper")" = three -a "$(wc -l <"$st/helper")" = 2 -a ! -e "$st/ride.unfinished"
check "…while the processor is idle" grep -q SCHED_IDLE "$st/art.class"
echo four >"$W/deck"
setsid env HYPRBRO_ROOT="$R" T_PAINT=5 bash -c '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; bro_run_ride "$1"' bro "$W/deck" 2>/dev/null &
for _ in $(seq 1 500); do grep -qs '^paint' "$st/ride.unfinished" && break; sleep .02; done
kill -KILL -- "-$!"
wait "$!" 2>/dev/null
cut=$(cat "$st/walls")
HYPRBRO_ROOT="$R" HYPRBRO_DECK="$W/deck" bash "$R/core/libexec/bro-session" start >"$W/session.out" 2>&1
check "a ride cut while it painted is painted at the next sign-in" test "$cut $(cat "$st/walls") $(tail -n1 "$st/art")" = "three four four" -a ! -e "$st/ride.unfinished"

# --- on Halfpipe a ride's new values are handed over in one frame (core/lib/deck-switch.lua), with no reload;
#     when the compositor declines, and on any other compositor, the ride reloads as before
hp="$W/halfpipe"
mkdir -p "$hp/fakesig"
: >"$hp/fakesig/manifest"
printf '#!/usr/bin/env bash\n. "$HYPRBRO_ROOT/core/lib/hooks.sh"\necho "-- $(cat "$1")" | bro_fragment 20 longboard\n' >"$R/longboard/hooks/deck"
t_fake_component fit 20
: >"$st/installed/fit"
# shellcheck disable=SC2016 # for the hook
printf '#!/usr/bin/env bash\n[ -z "${HYPRBRO_RIDE_CUE:-}" ] || printf "pointer Neon 48\\nready\\n" >&"$HYPRBRO_RIDE_CUE"\n' >"$R/fit/hooks/deck"
chmod +x "$R/fit/hooks/deck"
printf '#!/bin/sh\necho "error: deck: not this time"\n' >"$hc.no"
chmod +x "$hc.no"
stamp() { cat "$st/reload/stamp"; }
rested() { for _ in $(seq 1 1200); do [ -e "$st/ride.unfinished" ] || break; sleep .1; done; }
: >"$hc.log"
s0=$(stamp)
HYPRBRO_HALFPIPE_DIR="$hp" ride four
rested
check "Halfpipe took the ride: no reload, nothing left pending" test "$(stamp)" = "$s0" -a ! -e "$st/reload.pending"
check "…it was sent the switch, once" test "$(grep -c 'rewritten = true' "$hc.log")" = 1
check "…with the pointer Fit named, and nothing else for it" bash -c "grep -q 'cursor = { theme = \"Neon\", size = 48 }' '$hc.log' && ! grep -q setcursor '$hc.log'"
check "…and reload.log says so" grep -q 'switch <- longboard$' "$st/reload.log"
s0=$(stamp)
HYPRBRO_HALFPIPE_DIR="$hp" HYPRBRO_HYPRCTL="$hc.no" ride five
rested
check "Halfpipe declined: the ride reloads as before" test "$(stamp)" != "$s0" -a ! -e "$st/reload.pending"
s0=$(stamp)
ride six
rested
check "another compositor: the ride reloads, and is never sent the switch" test "$(stamp)" != "$s0" -a "$(grep -c 'rewritten = true' "$hc.log")" = 1
check "…and gets the pointer by itself, once" test "$(grep -c 'setcursor Neon 48' "$hc.log")" = 1
# Two Decks can ask for the same look, or for different colors under exactly the same name.
(
    . "$R/core/lib/hooks.sh"
    export HYPRBRO_HALFPIPE_DIR=$hp
    mkdir -p "$st/fit" "$hp/second"
    : >"$hp/second/manifest"
    : >"$hc.log"
    switch() {
        echo longboard >"$st/reload.pending"
        bro_ride_commit "HyprBro-Twotone 48" "" "$1"
    }
    switch 1111111111111111
    switch 1111111111111111
    switch 2222222222222222
    switch 1111111111111111
    HYPRBRO_HYPR_SIG=second switch 1111111111111111
    grep -c 'cursor = { theme = "HyprBro-Twotone"' "$hc.log" >"$W/loads"
)
check "same pointer skipped, recolor, return and new session loaded" test "$(cat "$W/loads")" = 4
export HYPRBRO_NO_LIVE=1
unset HYPRBRO_HYPR_SIG HYPRBRO_HYPRCTL

# --- the fragment index (the loader reads it instead of spawning ls) stays true to the dir
idx() { HYPRBRO_ROOT="$R" bash -c '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; '"$1"; }
fd="$HOME/.config/hypr/hyprbro"
echo "-- not a fragment" >"$fd/notes.lua"
idx '_bro_fragment_index'
check "index skips names that aren't NN-name.lua" bash -c "! grep -q notes.lua '$st/fragments.list'"
idx 'HYPRBRO_COMPONENT=charlie bro_remove_fragment charlie'
check "removing a fragment drops it from the index" bash -c "! grep -q charlie '$st/fragments.list' && grep -qx 50-alpha.lua '$st/fragments.list'"
rm -f "$fd"/[0-9]*-*.lua
idx '_bro_fragment_index'
check "no fragments left → empty index (not a stale one)" test ! -s "$st/fragments.list"
t_done
