#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# A staged release tree is read-only source: an install must never write into it, and must never trust a
# generated file left in it by an interrupted earlier attempt (a power cut leaves a short .h newer than its .xml,
# and make calls it up to date). Two parts, both on copies of HEAD standing in for release/<id>:
#   A. torn header: plant a truncated, newer wayland-scanner header in the tree, run the real bouncer install hook;
#      it must exit 0 and the binary it installs must run.
#   B. rule: run EVERY component's install hook (found by hooks/install in the repo, not a list here) against a
#      staged tree; the tree must be byte-identical afterwards.
T_NAME=staged_build_torn
# shellcheck source=core/test/lib.sh
. "$(dirname "$0")/lib.sh"
set -u
cd "$REPO" || exit 1
W=$(mktemp -d "$TMPDIR/staged-torn.XXXXXX") || exit 1
trap 'chmod -R u+rwX "$W" 2>/dev/null; rm -rf --one-file-system -- "$W"' EXIT
REF=${HYPRBRO_TEST_REF:-HEAD}   # a commit-ish: `git stash create` output checks uncommitted work
ID=$(git rev-parse --verify "$REF^{commit}") || { no "No committed release to stage"; t_done; exit; }

# stubs: nothing a hook calls may reach the live desktop or the system
mkdir -p "$W/stubs"
for s in systemctl hyprctl sudo pacman notify-send loginctl busctl; do printf '#!/bin/sh\nexit 0\n' >"$W/stubs/$s"; done
chmod +x "$W"/stubs/*
export PATH="$W/stubs:$PATH" HYPRBRO_NO_LIVE=1 HYPRBRO_NO_SYSTEMCTL=1
unset HYPRLAND_INSTANCE_SIGNATURE WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS

stage() { # DEST [PATHSPEC...]: the release tree, as bro-release makes it
    mkdir -p "$1/release/$ID"
    if [ $# = 1 ]; then # everything a PC gets, so each hook also proves it needs nothing that is left out
        python3 -IB "$REPO/core/lib/release_store.py" stage "$REPO" "$REF" "$1/release/$ID" || return 1
    else
        git archive "$REF" "${@:2}" | tar -x -C "$1/release/$ID" || return 1
    fi
    printf 'commit=%s\ntime=now\nfrom=%s\n' "$ID" "$REPO" >"$1/release/$ID/.hyprbro-release"
}
# __pycache__ is skipped (and directory mtimes ignored, since it makes them move): python -I hook helpers write it, it is never trusted, and it is not build output
listing() { (cd "$1" && find . -name __pycache__ -prune -o \( -type d -printf 'd %p\n' \) -o -printf '%y %p %s %T@ %l\n' | sort -k2); }
run_hook() { # TREE COMP -> rc; output in $W/out.COMP
    ( cd "$1" && HYPRBRO_ROOT="$1" timeout 1500 nice -n 15 "$1/$2/hooks/install" ) >"$W/out.$2" 2>&1
}

# ---- A. torn header
stage "$W/a" bouncer core tools showoff/tools/film_frame.h || { no "A: could not stage the tree"; t_done; exit; }
ta="$W/a/release/$ID"
mkdir -p "$ta/bouncer/build/proto"
h=build/proto/xdg-shell-client-protocol.h
make -s -C "$ta/bouncer" "$h" >/dev/null 2>&1
check "A: scanner header generated" test -s "$ta/bouncer/$h"
head -c 200 "$ta/bouncer/$h" >"$ta/bouncer/$h.cut" && mv -f "$ta/bouncer/$h.cut" "$ta/bouncer/$h"
touch -d '+1 min' "$ta/bouncer/$h"
run_hook "$ta" bouncer
rc=$?
check "A: bouncer install exits 0 after a torn header (rc $rc)" test "$rc" -eq 0
[ "$rc" -eq 0 ] || tail -n 6 "$W/out.bouncer" >&2
check "A: the installed bouncer runs" "$HOME/.local/lib/hyprbro/bouncer/bouncer" --version

# ---- B. no hook writes into its staged tree
stage "$W/b" || { no "B: could not stage the tree"; t_done; exit; }
tb="$W/b/release/$ID"
listing "$tb" >"$W/b.base"
while IFS= read -r hook; do
    comp=${hook%%/*}
    run_hook "$tb" "$comp"
    rc=$?
    listing "$tb" >"$W/b.now"
    if cmp -s "$W/b.base" "$W/b.now"; then ok; else
        no "B: $comp's install hook changed the staged tree (rc $rc): $(diff "$W/b.base" "$W/b.now" | grep -c '^[<>]') entries, e.g. $(diff "$W/b.base" "$W/b.now" | sed -n 's/^> [a-z] //p' | head -n 2 | cut -d' ' -f1 | tr '\n' ' ')"
        # put it back so one offender does not hide the next
        chmod -R u+rwX "$tb"; rm -rf --one-file-system -- "$tb"; stage "$W/b" || exit 1
        listing "$tb" >"$W/b.base"
    fi
    [ "$rc" -eq 0 ] || echo "note [$T_NAME]: $comp install hook exited $rc ($(tail -n 1 "$W/out.$comp" | cut -c1-120)); tree still compared" >&2
done < <(git ls-files '*/hooks/install')

t_done
