#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# t_shortcut_cutover.sh - the shortcut registry (hypr/config/shortcuts.lua) in a NESTED headless Hyprland on a
# sandbox copy of a fresh install (hypr/test/nested-bed.sh), with real chords pressed through a virtual keyboard
# (hypr/test/shortcut-probe.c) and what ran read from the stub log. Each case has its own bed (bed_home,
# bed_start, bed_stop), a freshly written overrides file, and (where it matters) a FIXTURE editions file in the
# bed's ~/.config/hypr/config/ (the repo's own is never edited).
#   1. fresh profile: tagged slot ids, no load errors, one live bind per chord, SUPER+S opens Studio once
#      (1b: the same on the fixture editions: a fresh profile starts on the newest edition)
#   2. a remap survives a default move (2a format 1 file, 2b format 2 file on edition 2)
#   3. a person's added app on a chord an edition moves a default onto: the person wins, conflicts.json says so
#   4. one press, one dispatch, across ~16 chords of different families
#   5. the lock bug: Bouncer's fragment + session.lock remapped: one entry, one lock, the old key does nothing
#   6. containment, as t_bail_inhibit.sh section f
# Run:  nested-run --limit 600 -- nice -n 15 ionice -c3 \
#           tools/testguard run bash hypr/test/t_shortcut_cutover.sh
set -uo pipefail
. "$(dirname "$0")/nested-bed.sh"
bed_init "$@"   # re-runs this script inside the namespace jail

T0=$SECONDS
pass=0 fail=0
ok() { pass=$((pass + 1)); echo "ok   $*"; }
no() { fail=$((fail + 1)); echo "FAIL $*"; }
check() { local d=$1; shift; if "$@" >/dev/null 2>&1; then ok "$d"; else no "$d"; fi; }
check_not() { local d=$1; shift; if "$@" >/dev/null 2>&1; then no "$d"; else ok "$d"; fi; }
note() { echo "     $*"; }

# ----------------------------------------------------------------------------------------------- helpers
EDITOR_LINE="gnome-text-editor --new-window"   # what variables.lua picks first, and the bed stubs
CFG() { echo "$BED_HYPR/config"; }
OVR() { echo "$BED_HYPR/config/shortcuts-overrides.lua"; }
CONFLICTS() { echo "$BED_STATE/hyprbro/shortcuts/conflicts.json"; }

# Edition 2 fixture (auto): five moves. Names are the registry's own (slot ids); `from` must match edition 1.
write_fixture_editions() {
    cat > "$(CFG)/shortcut-editions.json" <<'JSON'
{
  "format": 1,
  "editions": [
    { "edition": 1, "name": "classic", "changes": [] },
    { "edition": 2, "name": "next", "auto": true, "release": "next", "changes": [
      { "slot": "apps.editor",       "from": "SUPER + T",         "to": "ALT + N" },
      { "slot": "studio.open",       "from": "SUPER + SHIFT + X", "to": "SUPER + T" },
      { "slot": "scratchpad.toggle", "from": "SUPER + S",         "to": "SUPER + grave" },
      { "slot": "wallpaper.panel",   "from": "SUPER + SHIFT + W", "to": "SUPER + K" }
    ] }
  ]
}
JSON
}

# one case's bed: fresh home, a marker stub for the person's own app, and the compositor
case_bed() { bed_home; bed__stub bedmarker-k; }
case_start() {
    : > "$BED_LOG"
    bed_start
    # the registry has applied added shortcuts and settled collisions (config.reloaded / hyprland.start)
    bed_wait 15 registry_ready || no "$1: the registry never finished loading (configerrors: $(bed_ctl configerrors 2>&1 | head -3))"
}
registry_ready() { [ "$(bed_ctl repl 'return tostring(HyprShortcuts ~= nil and HyprShortcuts.added_applied)' 2>/dev/null | tr -d '\n ')" = true ]; }
repl() { bed_ctl repl "$1"; }
DUMP=""
take_dump() { DUMP=$(repl 'return HyprShortcuts.dump()'); printf '%s' "$DUMP" | jq -e . >/dev/null 2>&1 || { no "dump is not JSON: ${DUMP:0:200}"; DUMP='{"binds":[],"errors":["dump unreadable"]}'; }; }
# the entry ids / chords from the last dump
dump_ids() { jq -r '.binds[].id' <<< "$DUMP"; }
n_action() { jq --arg a "$1" '[.binds[] | select(.action_id == $a or .slot == $a)] | length' <<< "$DUMP"; }
live_of() { jq -r --arg id "$1" '.binds[] | select(.id == $id) | "\(.effective)|live=\(.live)|disabled=\(.disabled)"' <<< "$DUMP"; }
LIVE=""
take_live() { LIVE=$(repl 'local o = {} for k, v in pairs(HyprShortcuts.live_report()) do o[#o + 1] = k .. "=" .. v end table.sort(o) return table.concat(o, "\n")'); }
multi_live() { awk -F= '$NF > 1' <<< "$LIVE"; }
# press one chord and let its exec run; the stub log then holds exactly what it caused
press() { : > "$BED_LOG"; bed_probe chord "$1" >/dev/null 2>&1 || no "the probe could not press $1"; sleep 0.9; }
nlog() { grep -c . "$BED_LOG" 2>/dev/null || true; }
# expect: pressing CHORD logs exactly one line, and it matches REGEX
once() { # DESC CHORD REGEX
    press "$2"
    # (a stub run with no arguments logs "name " with a trailing space)
    if [ "$(nlog)" = 1 ] && sed 's/ *$//' "$BED_LOG" | grep -Eq -- "$3"; then ok "$1"; else no "$1 (log: $(tr '\n' '|' < "$BED_LOG"))"; fi
}
nothing() { # DESC CHORD
    press "$2"
    if [ "$(nlog)" = 0 ]; then ok "$1"; else no "$1 (log: $(tr '\n' '|' < "$BED_LOG"))"; fi
}
no_errors() { local e; e=$(jq -c '.errors' <<< "$DUMP"); if [ "$e" = '[]' ]; then ok "$1: no load errors"; else no "$1: load errors: ${e:0:400}"; fi; }

# ----------------------------------------------------------------------------------------------- 1. fresh profile
case_bed
# A fresh profile starts on the new map. Later cases provide their own editions for remap tests.
case_start 1
take_dump
ids=$(dump_ids)
no_errors "1"
check "1: dump has tagged slot id window.close" grep -qxF window.close <<< "$ids"
check "1: dump has tagged slot id window.close#w (second default key of the action)" grep -qxF 'window.close#w' <<< "$ids"
check "1: dump has session.lock and apps.editor" bash -c 'grep -qxF session.lock <<< "$1" && grep -qxF apps.editor <<< "$1"' _ "$ids"
check "1: no id is a chord id (every shipped bind is tagged)" test -z "$(grep -E ' \+ |#[0-9]+$' <<< "$ids" | head -3)"
note "1: $(jq '.binds | length' <<< "$DUMP") entries, edition $(jq .edition <<< "$DUMP"), newest $(jq .newest_edition <<< "$DUMP")"
take_live
check "1: live_report has no chord with more than one live bind ($(grep -c . <<< "$LIVE") chords)" test -z "$(multi_live)"
check "1: live_report is not empty" test -n "$LIVE"
once "1: SUPER+S opens Studio exactly once" SUPER+S "^bro studio$"
bed_stop

# 1b. the same bed shape on the fixture editions: no profile file means the newest edition
case_bed
write_fixture_editions
case_start 1b
take_dump
no_errors "1b"
check "1b: a fresh profile starts on the newest edition (2)" test "$(jq .edition <<< "$DUMP")" = 2
take_live
check "1b: no chord with more than one live bind" test -z "$(multi_live)"
once "1b: SUPER+T is Studio on edition 2 (bro studio, once)" SUPER+T '^bro studio$'
once "1b: ALT+N runs the editor once" ALT+N "^$EDITOR_LINE\$"
nothing "1b: SUPER+SHIFT+X, Studio's old key, runs nothing" SUPER+SHIFT+X
once "1b: SUPER+K opens the wallpaper panel (moved there)" SUPER+K '^noctalia msg panel-toggle wallpaper$'
nothing "1b: SUPER+SHIFT+W, the wallpaper panel's old key, runs nothing" SUPER+SHIFT+W
bed_stop

# ----------------------------------------------------------------------------------------------- 2. remap survives a default move
# 2a. the 12.0 file (format 1). It cannot name an edition, so it is read as edition 1: the remap applies, and
# nothing moves under it (the install hook's cutover is what advances a profile; the registry itself never does)
case_bed
write_fixture_editions
cat > "$(OVR)" <<'LUA'
return { binds = { ["SUPER + T"] = { keys = "SUPER + Y" } } }
LUA
case_start 2a
take_dump
no_errors "2a"
check "2a: a format 1 file is read as edition 1 (dump edition = $(jq .edition <<< "$DUMP"))" test "$(jq .edition <<< "$DUMP")" = 1
note "2a: apps.editor -> $(live_of apps.editor)"
once "2a: SUPER+Y runs the editor once" SUPER+Y "^$EDITOR_LINE\$"
nothing "2a: SUPER+T (the remapped-away key) runs nothing on edition 1" SUPER+T
nothing "2a: ALT+N runs nothing on edition 1 (nothing moved yet)" ALT+N
bed_stop

# 2b. the same remap, as the cutover leaves it: format 2, edition 2
case_bed
write_fixture_editions
cat > "$(OVR)" <<'LUA'
return {
    version = 2,
    edition = 2,
    actions = { ["apps.editor"] = { keys = "SUPER + Y" } },
    chords = {}, added = {}, gestures = {}, history = {},
}
LUA
case_start 2b
take_dump
no_errors "2b"
check "2b: the profile is on edition 2" test "$(jq .edition <<< "$DUMP")" = 2
note "2b: apps.editor -> $(live_of apps.editor); studio.open -> $(live_of studio.open)"
once "2b: SUPER+Y runs the editor once" SUPER+Y "^$EDITOR_LINE\$"
nothing "2b: ALT+N (the editor's NEW default) runs nothing: the person's remap wins" ALT+N
once "2b: SUPER+T runs Studio (bro studio), once" SUPER+T '^bro studio$'
check_not "2b: SUPER+T did not run the editor (the old override was not repurposed onto Studio)" grep -q "^gnome-text-editor" "$BED_LOG"
take_live
check "2b: no chord with more than one live bind" test -z "$(multi_live)"
check "2b: no conflicts.json (nothing collided)" test ! -e "$(CONFLICTS)"
bed_stop

# ----------------------------------------------------------------------------------------------- 3. collision
case_bed
write_fixture_editions
cat > "$(OVR)" <<'LUA'
return {
    version = 2,
    edition = 2,
    actions = {}, chords = {}, gestures = {}, history = {},
    added = {
        { uid = "add-bedk", kind = "app", keys = "SUPER + K", command = "bedmarker-k", name = "Bed marker" },
    },
}
LUA
case_start 3
take_dump
no_errors "3"
once "3: SUPER+K runs the person's app (bedmarker-k) once" SUPER+K '^bedmarker-k$'
check_not "3: SUPER+K did not toggle the wallpaper panel" grep -q "panel-toggle wallpaper" "$BED_LOG"
check "3: conflicts.json exists under the bed's state dir" test -s "$(CONFLICTS)"
note "3: conflicts.json: $(tr -d '\n' < "$(CONFLICTS)" 2>/dev/null | cut -c1-500)"
check "3: conflicts.json names wallpaper.panel as displaced" jq -e '.conflicts[] | select(.displaced.slot == "wallpaper.panel")' "$(CONFLICTS)"
check "3: the conflict is on SUPER + K and the person's side is the added app" jq -e '.conflicts[] | select(.displaced.slot == "wallpaper.panel" and .chord == "SUPER + K")' "$(CONFLICTS)"
check "3: the dump lists the same conflict" jq -e '.conflicts[] | select(.displaced.slot == "wallpaper.panel")' <<< "$DUMP"
take_live
note "3: live_report: $(tr '\n' ' ' <<< "$LIVE" | cut -c1-200)"
check "3: live_report shows exactly one live bind on SUPER + K" bash -c 'test "$(grep -cx "SUPER + K=1" <<< "$1")" = 1 && test -z "$(grep "^SUPER + K=" <<< "$1" | grep -v "=1\$")"' _ "$LIVE"
check "3: no chord with more than one live bind" test -z "$(multi_live)"
nothing "3: SUPER+SHIFT+W (old wallpaper key) runs nothing" SUPER+SHIFT+W
bed_stop

# ----------------------------------------------------------------------------------------------- 4. one press, one dispatch
case_bed
case_start 4
take_live
check "4: no chord with more than one live bind" test -z "$(multi_live)"
# chord -> expected stub line (shipped map). SUPER+Q is left out on purpose (it closes windows).
declare -a FAMILIES=(
    "SUPER+P|^hyprpicker -a -n$"
    "ALT+W|^bro welcome wordcraft$"
    "ALT+I|^firefox$"
    "ALT+E|^dolphin$"
    "SUPER+S|^bro studio$"
    "SUPER+T|^bro toggles$"
    "SUPER+SHIFT+H|^bro hardware$"
    "SUPER+X|^noctalia msg panel-toggle control-center$"
    "SUPER+Space|^noctalia msg panel-toggle launcher$"
    "SUPER+period|^noctalia msg panel-toggle launcher /emo$"
    "SUPER+V|^noctalia msg panel-toggle clipboard$"
    "SUPER+A|^noctalia msg panel-toggle control-center notifications$"
    "SUPER+SHIFT+W|^noctalia msg panel-toggle wallpaper$"
    "SUPER+ALT+C|^noctalia msg panel-toggle session$"
    "SUPER+L|^noctalia msg session lock$"
    "SUPER+Tab|^noctalia msg window-switcher$"
    "SUPER+Print|^noctalia msg screenshot-fullscreen$"
    "CTRL+SHIFT+Escape|^missioncenter$"
    "ALT+C|^(gnome-calculator|kcalc|qalculate-gtk|galculator)$"
)
for fam in "${FAMILIES[@]}"; do
    chord=${fam%%|*}
    rx=${fam#*|}
    once "4: $chord runs exactly one thing" "$chord" "$rx"
done
for chord in SUPER+SHIFT+S SUPER+SHIFT+X SUPER+Z SUPER+C SUPER+E; do
    nothing "4: $chord is free on a fresh profile" "$chord"
done
bed_stop

# ----------------------------------------------------------------------------------------------- 5. the lock bug
case_bed
mkdir -p "$BED_STATE/hyprbro"
bed_fragment 60 bouncer "$BED_REPO/bouncer/hypr/60-bouncer.lua"
cat > "$(OVR)" <<'LUA'
return {
    version = 2,
    edition = 1,
    actions = { ["session.lock"] = { keys = "SUPER + K" } },
    chords = {}, added = {}, gestures = {}, history = {},
}
LUA
case_start 5
take_dump
no_errors "5"
check "5: Bouncer's fragment loaded (installed component seen)" test -s "$BED_HYPR/hyprbro/60-bouncer.lua"
check "5: the dump has exactly one entry with action session.lock (found $(n_action session.lock))" test "$(n_action session.lock)" = 1
note "5: session.lock -> $(live_of session.lock)"
check "5: that entry is live on SUPER + K" bash -c 'grep -q "^SUPER + K|live=true" <<< "$1"' _ "$(live_of session.lock)"
take_live
check "5: no chord with more than one live bind" test -z "$(multi_live)"
check "5: nothing is live on SUPER + L" test -z "$(grep '^SUPER + L=' <<< "$LIVE")"
once "5: SUPER+K runs Bouncer's lock (bro lock) once" SUPER+K '^bro lock$'
check_not "5: SUPER+K did not run the Noctalia lock" grep -q "noctalia msg session lock" "$BED_LOG"
nothing "5: SUPER+L runs nothing" SUPER+L
bed_stop

# ----------------------------------------------------------------------------------------------- 6. containment
bad=$(grep -E '^(sudo|pkexec|pacman|reboot|poweroff|shutdown|loginctl) ' "$BED_LOG" || true)
check "6: no sudo/pkexec/pacman/reboot/poweroff/shutdown/loginctl stub was called" test -z "$bad"
check "6: the compositor and probes are gone" test -z "$(bed_survivors)"
check "6: nothing under the real hypr, hyprbro, noctalia, .local/bin, .local/lib/hyprbro paths changed" bed_canary_check
check "6: the bed lives in the guarded sandbox ($BED)" bash -c 'case $(realpath -m "$1") in "$2"/*) true ;; *) false ;; esac' _ "$BED" "$HYPRBRO_TEST_SANDBOX"
check_not "6: no system bus socket exists in the jail" test -S /run/dbus/system_bus_socket

echo "-- $pass ok, $fail FAIL, $((SECONDS - T0)) s"
[ "$fail" = 0 ]
