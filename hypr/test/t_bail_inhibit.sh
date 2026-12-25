#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# t_bail_inhibit.sh - the panic keys (Bail = SUPER+CONTROL+ALT+B, Unbail = ...+SHIFT+B) must keep working while
# a Wayland client holds the keyboard-shortcuts inhibitor (a VM viewer, a remote desktop, some games).
# hypr/hyprbro.lua binds them with dont_inhibit = true; without it the compositor switches every bind off
# (compositor keybinds/Manager.cpp canInvokeNow).
#
# What this does, in a nested headless Hyprland on a sandbox copy of what a fresh install leaves
# (hypr/test/nested-bed.sh), with a virtual keyboard and an inhibiting window (hypr/test/shortcut-probe.c):
#   a. the Bail and Unbail binds carry dont_inhibit
#   b. control: no inhibitor, the Bail chord bails (so a virtual keyboard does reach binds)
#   c. fix under test: inhibitor active, the Bail chord still bails
#   d. negative control: same build with dont_inhibit stripped: the inhibited Bail chord does NOT bail, and an
#      ordinary bind (SUPER+P) is blocked while inhibited and fires once the inhibitor is gone
#   e. Unbail still works under the inhibitor
#   f. nothing escaped the sandbox, nothing survives
# Run:  nested-run --limit 600 -- nice -n 15 ionice -c3 \
#           tools/testguard run bash hypr/test/t_bail_inhibit.sh
set -uo pipefail
. "$(dirname "$0")/nested-bed.sh"
bed_init "$@"   # re-runs this script inside the namespace jail
bed_home

T0=$SECONDS
pass=0 fail=0
ok() { pass=$((pass + 1)); echo "ok   $*"; }
no() { fail=$((fail + 1)); echo "FAIL $*"; }
check() { local d=$1; shift; if "$@" >/dev/null 2>&1; then ok "$d"; else no "$d"; fi; }
check_not() { local d=$1; shift; if "$@" >/dev/null 2>&1; then no "$d"; else ok "$d"; fi; }

# ----------------------------------------------------------------------------------------------- helpers
BAIL=SUPER+CONTROL+ALT+B
UNBAIL=SUPER+CONTROL+ALT+SHIFT+B
marker_by_key() { grep -qx 'by=key' "$BED_MARKER" 2>/dev/null; }
marker_absent() { [ ! -e "$BED_MARKER" ]; }
stub_logged() { grep -qxF -- "$1" "$BED_LOG"; }            # whole-line match in the stub log
reset_marks() { rm -f -- "$BED_MARKER"; : > "$BED_LOG"; }   # the stubs append, so truncating is safe
# the nested instance has finished loading the HyprBro loader once its panic binds are registered
binds_ready() { bed_ctl binds 2>/dev/null | grep -q 'description: Bail:'; }
# the flags line of the bind whose description starts with $1 (hyprctl binds, plain text: the -j output
# has no dont_inhibit field, see ipc/s1/Commands.cpp bindsRequest)
bind_flags() { bed_ctl binds | awk -v want="description: $1" 'BEGIN { RS = ""; FS = "\n" } index($0, want) { for (i = 1; i <= NF; i++) if ($i ~ /flags:/) { sub(/.*flags: */, "", $i); print $i } }'; }
has_flag() { bind_flags "$1" | grep -qw dont_inhibit; }
bind_exists() { bed_ctl binds | grep -qF "description: $1"; }
plain_bind_ok() { bind_exists "$1" && ! has_flag "$1"; }   # there, and without dont_inhibit
inhibit_active() { grep -qx 'inhibit active' "$BED/logs/$1.log"; }
# Hyprland sends `active` as soon as an inhibitor exists (protocols/ShortcutsInhibit.cpp:16) and inhibits binds
# only while the inhibiting surface has focus (isInhibited, :70-87). So "active" alone proves nothing: the probe's
# window must also be the focused one, and each inhibited case below shows an ordinary bind suppressed in the
# same run as the panic key's result.
probe_focused() { [ "$(bed_ctl activewindow -j 2>/dev/null | jq -r '.class // empty')" = shortcut-probe ]; }
start_inhibitor() {
    bed_probe_bg "$1" inhibit
    INHIBITOR_PID=$BED_LAST_PID
    bed_wait 10 inhibit_active "$1"
    bed_wait 10 probe_focused
}
ordinary_suppressed() {   # SUPER+P (-> hyprpicker stub) must not run while inhibited
    : > "$BED_LOG"
    bed_probe chord SUPER+P
    sleep 2
    ! grep -q "^hyprpicker" "$BED_LOG"
}
stop_inhibitor() { bed_kill "$INHIBITOR_PID"; INHIBITOR_PID=""; }
INHIBITOR_PID=""

# ----------------------------------------------------------------------------------------------- 1. the fixed build
bed_start
bed_wait 15 binds_ready || no "the panic binds never registered (hyprctl configerrors: $(bed_ctl configerrors 2>&1 | head -3))"

# a. the binds carry the flag
bj=$(bed_ctl binds -j)
check "a: Bail bind is registered (SUPER+CTRL+ALT+B, modmask 76)" \
    jq -e '.[] | select(.key == "B" and .modmask == 76 and (.description | startswith("Bail:")))' <<< "$bj"
check "a: Unbail bind is registered (SUPER+CTRL+ALT+SHIFT+B, modmask 77)" \
    jq -e '.[] | select(.key == "B" and .modmask == 77 and (.description | startswith("Unbail:")))' <<< "$bj"
check "a: Bail bind flags: dont_inhibit ($(bind_flags 'Bail:'))" has_flag 'Bail:'
check "a: Unbail bind flags: dont_inhibit ($(bind_flags 'Unbail:'))" has_flag 'Unbail:'
check "a: an ordinary bind (the SUPER+/ shortcuts overlay) exists and is NOT dont_inhibit" plain_bind_ok "Show all shortcuts"

# b. control: no inhibitor
reset_marks
bed_probe chord "$BAIL"
bed_wait 3 marker_by_key
check "b: control, no inhibitor: Bail chord wrote the bailed marker (by=key)" marker_by_key
bed_wait 3 stub_logged "bro bail --from-key"
check "b: control: bro stub logged 'bail --from-key'" stub_logged "bro bail --from-key"

# c. fix under test: inhibitor active
reset_marks
start_inhibitor inhibit-fixed
check "c: the probe's inhibitor is active" inhibit_active inhibit-fixed
check "c: the inhibiting window has focus (activewindow class = shortcut-probe)" probe_focused
check "c: inhibited: an ordinary bind (SUPER+P -> hyprpicker) is suppressed" ordinary_suppressed
reset_marks
bed_probe chord "$BAIL"
bed_wait 3 marker_by_key
check "c: inhibited, Bail chord still wrote the bailed marker (by=key)" marker_by_key
bed_wait 3 stub_logged "bro bail --from-key"
check "c: inhibited: bro stub logged 'bail --from-key'" stub_logged "bro bail --from-key"

# e. Unbail under the inhibitor (the probe still holds it)
: > "$BED_LOG"
check "e: the inhibiting window still has focus" probe_focused
check "e: inhibited: the ordinary bind is still suppressed" ordinary_suppressed
: > "$BED_LOG"
bed_probe chord "$UNBAIL"
bed_wait 3 stub_logged "bro unbail"
check "e: inhibited, Unbail chord ran 'bro unbail' (stub)" stub_logged "bro unbail"
stop_inhibitor
bed_stop

# ----------------------------------------------------------------------------------------------- 2. negative control
# a sandbox copy of hyprbro.lua without dont_inhibit on any bind: Bail, Unbail and the stopped lock screen's
n=$(grep -c ', dont_inhibit = true' "$BED_HYPR/hyprbro.lua")
[ "$n" = 3 ] && ok "d: hyprbro.lua has exactly three ', dont_inhibit = true' to strip" || no "d: expected 3 ', dont_inhibit = true' in hyprbro.lua, found $n"
sed -i 's/, dont_inhibit = true//' "$BED_HYPR/hyprbro.lua"
check_not "d: the stripped copy has no dont_inhibit left on a bind" grep -q "dont_inhibit = true" "$BED_HYPR/hyprbro.lua"

reset_marks
bed_start
bed_wait 15 binds_ready || no "d: the panic binds never registered in the stripped build"
check "d: stripped build: Bail bind exists without dont_inhibit (flags: '$(bind_flags 'Bail:')')" plain_bind_ok "Bail:"
# without an inhibitor the stripped build bails (so the chord itself is fine; only the inhibitor can stop it)
bed_probe chord "$BAIL"
bed_wait 3 marker_by_key
check "d: stripped build, no inhibitor: Bail chord bails" marker_by_key
reset_marks
start_inhibitor inhibit-stripped
check "d: the probe's inhibitor is active (stripped build)" inhibit_active inhibit-stripped
check "d: the inhibiting window has focus (stripped build)" probe_focused
check "d: inhibited: an ordinary bind (SUPER+P) is suppressed (stripped build)" ordinary_suppressed
reset_marks
bed_probe chord "$BAIL"
sleep 3
check "d: stripped build, inhibited: Bail chord did NOT write the marker (the inhibitor is real)" marker_absent
check_not "d: stripped build, inhibited: bro stub did not log bail" grep -q "^bro bail" "$BED_LOG"
stop_inhibitor
sleep 1
bed_probe chord SUPER+P
bed_wait 3 stub_logged "hyprpicker -a -n"
check "d: no inhibitor: the ordinary bind SUPER+P ran hyprpicker (stub)" stub_logged "hyprpicker -a -n"
bed_stop

# ----------------------------------------------------------------------------------------------- f. nothing escaped
# every stubbed system tool that was called (information, and none of these may be a destructive one)
bad=$(grep -E '^(sudo|pkexec|pacman|reboot|poweroff|shutdown|loginctl) ' "$BED_LOG" || true)
check "f: no sudo/pkexec/pacman/reboot/poweroff/shutdown/loginctl stub was called" test -z "$bad"
check "f: the compositor and probes are gone" test -z "$(bed_survivors)"
check "f: nothing under the real hypr, hyprbro, noctalia, .local/bin, .local/lib/hyprbro paths changed" bed_canary_check
check "f: the bed lives in the guarded sandbox ($BED)" bash -c 'case $(realpath -m "$1") in "$2"/*) true ;; *) false ;; esac' _ "$BED" "$HYPRBRO_TEST_SANDBOX"
check_not "f: no system bus socket exists in the jail" test -S /run/dbus/system_bus_socket

echo "-- $pass ok, $fail FAIL, $((SECONDS - T0)) s"
[ "$fail" = 0 ]
