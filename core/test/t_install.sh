#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# bro install / uninstall in throwaway homes: round trips leave $HOME exactly as before (except HyprBro's
# own logs), adopt preserves the fixture configuration byte-for-byte, resume, --only, the root step, dry run.
T_NAME=install
. "$(dirname "$0")/lib.sh"
set -u
snapshot() { # DIR -> sorted "sha path" of everything except HyprBro's state/logs and the runtime dir
    (cd "$1" && find . \( -path ./.run -o -path ./.cache \) -prune -o \( -type f -o -type l \) -print0 |
        sort -z | xargs -0 -r sha256sum 2>/dev/null; find . \( -path ./.run -o -path ./.cache \) -prune -o -type d -print | sort)
}

# --- A. fresh sandbox home, fake components, round trip
t_world inst-a
t_fake_component alpha 20
t_fake_component bravo 30
cat >>"$R/bravo/hooks/install" <<'HOOK'
if flock -n "$HOME" true; then exit 1; fi
sleep 45 </dev/null >/dev/null 2>&1 &
echo "$!" >"$CALLS.worker"
HOOK
H="$W/sandbox"
mkdir -p "$H/.config" && echo keep >"$H/.config/unrelated"
mkdir -p "$H/.config/uwsm"
printf '%s\n' 'export PLAYER=personal' >"$H/.config/uwsm/env"
mkdir -p "$H/.config/hyprbro"
printf '%s\n' '{"monitors":[{"connector":"eDP-1","suggested_scale":1.25}]}' >"$H/.config/hyprbro/rig-overrides.json"
snapshot "$H" >"$W/before"
out=$("$R/bin/bro" install --home "$H" --only alpha,bravo 2>&1)
rc=$?
check "A: install exit 0 (got $rc)" test "$rc" -eq 0
if read -r worker <"$CALLS.worker" && kill -0 "$worker" 2>/dev/null; then
    check "A: a surviving hook worker releases the home to the next install" flock -n "$H" true
    kill "$worker" 2>/dev/null || true
else
    no "A: install hook did not start its background worker"
fi
check "A: base hyprland.lua" grep -q "HyprBro base config" "$H/.config/hypr/hyprland.lua"
check "A: loader" test -f "$H/.config/hypr/hyprbro.lua"
check "A: rig fragment" test -f "$H/.config/hypr/hyprbro/05-rig.lua"
check "A: local monitors from rig" grep -Fq 'hl.monitor({ output = "eDP-1", mode = "preferred", position = "auto", scale = 1.25 })' "$H/.config/hypr/local/monitors.lua"
check "A: bro on PATH" test -L "$H/.local/bin/bro"
uwsm_path="$H/.config/uwsm/env.d/90-hyprbro-path"
check "A: installed the UWSM PATH fragment" cmp "$R/core/session/90-hyprbro-path" "$uwsm_path"
check "A: preserves the user's UWSM environment" grep -Fxq 'export PLAYER=personal' "$H/.config/uwsm/env"
check "A: PATH fragment works in a POSIX shell and does not duplicate the existing entry" \
    env HOME="$H" PATH=/usr/bin:/bin sh -c '. "$1"; . "$1"; test "$PATH" = "$HOME/.local/bin:/usr/bin:/bin"' sh "$uwsm_path"
check "A: PATH fragment preserves the order of an existing local bin entry" \
    env HOME="$H" PATH="/usr/bin:$H/.local/bin/:/bin" sh -c '. "$1"; test "$PATH" = "/usr/bin:$HOME/.local/bin/:/bin"' sh "$uwsm_path"
check "A: alpha hook ran" contains "$CALLS" "hook alpha install"
check "A: root skipped in sandbox" grep -q "skipped (--no-root)" <<<"$out"
check "A: pin allow written" grep -q 0.57 "$H/.local/state/hyprbro/pin/allow"
"$R/bin/bro" uninstall --home "$H" --purge >"$W/un.log" 2>&1
check "A: uninstall exit 0" test $? -eq 0
snapshot "$H" >"$W/after"
if diff -u "$W/before" "$W/after" >"$W/diff"; then ok; else no "A: home not restored: $(head -n 20 "$W/diff")"; fi
check "A: uninstall hooks ran" contains "$CALLS" "hook alpha install --uninstall"

# --- B. adopt a copy of a hand-built setup (the read-only adoption fixture), then undo it
t_world inst-b
H="$W/sandbox"
t_adopt_home "$H"
snapshot "$H" >"$W/before"
(cd "$H/.config/hypr/config" && sha256sum ./*.lua) >"$W/config-before"
# B0. without --adopt/--fresh it must refuse and change nothing
out=$("$R/bin/bro" install --home "$H" --only pacer,fluid 2>&1)
check "B0: refuses a foreign config" test $? -ne 0
check "B0: says --adopt / --fresh" grep -q -- "--adopt" <<<"$out"
snapshot "$H" >"$W/mid"
check "B0: nothing changed" diff -q "$W/before" "$W/mid"
# B1. adopt
out=$("$R/bin/bro" install --home "$H" --adopt --only pacer,fluid 2>&1)
rc=$?
check "B1: adopt exit 0 (got $rc: $(tail -n3 <<<"$out" | tr '\n' ' '))" test "$rc" -eq 0
hl="$H/.config/hypr/hyprland.lua"
check "B1: loader line in hyprland.lua" grep -q 'pcall(require, "hyprbro")' "$hl"
check "B1: pacer block moved out" bash -c "! grep -q 'hypr-pacer/loader.lua' '$hl'"
check "B1: burn block moved out" bash -c "! grep -q 'config.hypr-burn' '$hl'"
check "B1: 40-pacer = verbatim block" grep -q 'pacer.setup({ border_fps = 15, partial_preblur = true, partial_preblur_max_pct = 90 })' "$H/.config/hypr/hyprbro/40-pacer.lua"
check "B1: 49-legacy-burn" grep -q 'neighbor_delay = 1.2' "$H/.config/hypr/hyprbro/49-legacy-burn.lua"
(cd "$H/.config/hypr/config" && sha256sum ./*.lua) >"$W/config-after"
check "B1: your config/*.lua untouched" diff -q "$W/config-before" "$W/config-after"
check "B1: no base files over yours" test ! -e "$H/.config/hypr/local/monitors.lua"
check "B1: fluid binary copied byte-identical" cmp "$H/.local/bin/cursor-fluid" "$H/.local/lib/hyprbro/fluid/cursor-fluid"
check "B1: unit points at the copy (%h form)" grep -q "^ExecStart=%h/.local/lib/hyprbro/fluid/cursor-fluid$" "$H/.config/systemd/user/cursor-fluid.service"
check "B1: no restart/enable during adopt" bash -c "! grep -Eq 'systemctl --user (restart|start|enable)' '$CALLS'"
check "B1: deck/send not applied" grep -q "deck and Send level NOT applied" <<<"$out"
check "B1: no 45-fluid keybind fragment" test ! -e "$H/.config/hypr/hyprbro/45-fluid.lua"
if command -v Hyprland >/dev/null; then
    vrc=0
    vout=$(env -i HOME="$H" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" PATH=/usr/bin:/bin timeout 30 Hyprland --verify-config -c "$hl" 2>&1) || vrc=$?
    if [ "$vrc" -eq 0 ] && grep -q "config ok" <<<"$vout"; then ok
    else no "B1: adopted config failed verification (exit $vrc): $(tail -n3 <<<"$vout")"; fi
fi
storage="$H/.config/noctalia/bros-storage.toml" own="$H/.config/noctalia/own.toml"
check "B1: the shell's history key is a file" grep -Fxq "key_file = \"$H/.local/state/noctalia/storage.key\"" "$storage"
printf '[storage]\nkey_source = "secret-service"\n' >"$own"
# re-running is harmless (idempotent, nothing new)
"$R/bin/bro" install --home "$H" --adopt --only pacer,fluid >/dev/null 2>&1
check "B1: your own place for the history key wins" test ! -e "$storage"
rm -f "$own"
check "B1: second run keeps exactly one loader line" test "$(grep -c 'require, "hyprbro")' "$hl")" -eq 1
# B2. undo
"$R/bin/bro" uninstall --home "$H" --purge >"$W/un.log" 2>&1; rc=$?
check "B2: uninstall exit 0 ($(tail -n2 "$W/un.log" | tr '\n' ' '))" test "$rc" -eq 0
snapshot "$H" >"$W/after"
if diff -u "$W/before" "$W/after" >"$W/diff"; then ok; else no "B2: adopt round trip not byte-identical: $(head -n 30 "$W/diff")"; fi

# --- C. --fresh moves a foreign config away; uninstall brings it back
t_world inst-c
H="$W/sandbox"
mkdir -p "$H/.config/hypr" && echo 'hl.config({})' >"$H/.config/hypr/hyprland.lua"
snapshot "$H" >"$W/before"
"$R/bin/bro" install --home "$H" --fresh --only nothing >/dev/null 2>&1
check "C: fresh exit 0" test $? -eq 0
check "C: old config backed up" bash -c "ls -d '$H'/.config/hypr.bak-hyprbro-* >/dev/null"
check "C: base installed" grep -q "HyprBro base config" "$H/.config/hypr/hyprland.lua"
"$R/bin/bro" uninstall --home "$H" --purge >/dev/null 2>&1
snapshot "$H" >"$W/after"
if diff -u "$W/before" "$W/after" >"$W/diff"; then ok; else no "C: fresh round trip: $(head -n 20 "$W/diff")"; fi

# --- D. resume after a failure, --only
t_world inst-d
t_fake_component alpha 20
t_fake_component bravo 30
t_fake_component charlie 40
printf '#!/usr/bin/env bash\n[ -e "%s/fail-bravo" ] && { echo "bravo exploded" >&2; exit 7; }\necho "hook bravo install $*" >>"%s"\n' "$W" "$CALLS" >"$R/bravo/hooks/install"
touch "$W/fail-bravo"
H="$W/sandbox"
# A new PC runs this before its first sign-in screen. The installer's own file says when that is over.
ready="$W/new-pc/desktop-ready" owes="$H/.local/state/hyprbro/updates/finish.json"
mkdir "${ready%/*}"
sed -i "s|^READY = .*|READY = Path('$ready')|" "$R/core/lib/finish_update.py"
out=$("$R/bin/bro" install --home "$H" --only alpha,bravo 2>&1)
check "D: failing required component stops the install" test $? -ne 0
check "D: says it resumes" grep -q "picks up right here" <<<"$out"
check "D: charlie not selected" bash -c "! grep -q 'hook charlie' '$CALLS'"
rm -f "$W/fail-bravo"
: >"$CALLS"
out=$("$R/bin/bro" install --home "$H" --only alpha,bravo 2>&1)
check "D: second run ok" test $? -eq 0
check "D: resumed" grep -q "Picking up where the last install stopped" <<<"$out"
check "D: alpha not re-run" bash -c "! grep -q 'hook alpha install' '$CALLS'"
check "D: bravo ran now" grep -q "hook bravo install" "$CALLS"
check "D: progress cleared after success" test ! -e "$H/.local/state/hyprbro/install/progress"
check "D: a new PC owes no restart before its first sign-in" test ! -e "$owes"
touch "$ready"
out=$("$R/bin/bro" install --home "$H" --only alpha,bravo 2>&1)
check "D: later, a person's own install does" jq -e '.level == "full"' "$owes"
check "D: and says so" test "$(tail -n1 <<<"$out")" = "Restart to finish. Say: bro restart"

keys="$H/.config/hypr/config/shortcuts-overrides.lua"
printf '%s\n' 'return { binds = { ["SUPER + T"] = { keys = "SUPER + U" } } }' >"$keys"
cp "$keys" "$W/edited-keys"
"$R/bin/bro" uninstall --home "$H" --purge >"$W/uninstall.log" 2>&1
check "D: uninstall with edited shortcuts succeeds" test $? -eq 0
check "D: uninstall keeps edited shortcuts" cmp "$W/edited-keys" "$keys"

# --- E. the root step uses ONE sudo with root-hooks.sh (stub sudo only logs), packages via pacman -T
t_world inst-e
t_fake_component alpha 20
printf '#!/bin/sh\nexit 0\n' >"$R/alpha/hooks/install-root"
chmod +x "$R/alpha/hooks/install-root"
"$R/bin/bro" install --only alpha --no-packages >"$W/out" 2>&1; rc=$?
check "E: install exit 0 ($(tail -n2 "$W/out" | tr '\n' ' '))" test "$rc" -eq 0
check "E: exactly one root run" test "$(grep -c 'root-hooks.sh' "$CALLS")" -eq 1
check "E: sudo runs root-hooks.sh for core + alpha (non-interactive: -n)" grep -q "^sudo -n env .*root-hooks.sh core alpha" "$CALLS"
check "E: user passed to root hooks" grep -q "HYPRBRO_USER=$(id -un)" "$CALLS"

# Once the verified updater is there, only it changes the system.
t_world inst-fixed
t_fake_component alpha 20
mkdir "$W/fixed-state"
printf '{}\n' >"$R/core/update/fixed-release.json"
sed -i -e "s|/var/lib/bros-fixed-release|$W/fixed-state|g" \
    -e "s|/usr/lib/bros/fixed-release|$W/fixed-runtime|g" "$R/core/libexec/bro-install"
HYPRBRO_STAGED_UPDATE=1 HYPRBRO_UPDATE_SUDO=1 \
    "$R/bin/bro" install --only alpha --no-packages --force-root >"$W/out" 2>&1
check "E: a staged update can't run root steps past the installed verifier" test "$?" -ne 0
check "E: it says what to use" grep -q 'installed fixed-release verifier' "$W/out"
check_not "E: no root step ran" grep -q 'root-hooks.sh' "$CALLS"

# --- F. root-hooks.sh itself, as namespace root (fake component writes into the world)
t_world inst-f
t_fake_component alpha 20
t_fake_component bravo 30
printf '#!/bin/sh\necho "alpha root $(id -u) $HYPRBRO_USER" >>"%s/root.log"\n' "$W" >"$R/alpha/hooks/install-root"
printf '#!/bin/sh\nexit 4\n' >"$R/bravo/hooks/install-root"
chmod +x "$R"/*/hooks/install-root
unshare --user --map-root-user env HYPRBRO_ROOT="$R" HYPRBRO_USER=tester bash "$R/core/lib/root-hooks.sh" alpha bravo >"$W/rh.out" 2>&1
rc=$?
check "F: runner reports 1 failure (rc=$rc)" test "$rc" -eq 1
check "F: alpha ran as root" grep -q "alpha root 0 tester" "$W/root.log"
check "F: bravo failure named" grep -q -- "--- bravo: FAILED" "$W/rh.out"

# --- G. dry run (adopt) on a world home: nothing changes, the plan shows the edits
if unshare --user --map-root-user true 2>/dev/null; then
    t_world inst-g
    t_require_dry_run_world
    # This fixture previews an ordinary install's root registration.
    rm -f -- "$R/core/update/fixed-release.json"
    t_adopt_home "$HOME"
    snapshot "$HOME" >"$W/before"
    etc_before=$(ls -l --time-style=+%s /etc/pacman.d/hooks /etc/hyprbro 2>/dev/null | sha256sum)
    "$R/bin/bro" install --dry-run --adopt --only nothing --no-packages --report "$W/plan.txt" >"$W/out" 2>&1
    check "G: dry run completes both install phases" test $? -eq 0
    snapshot "$HOME" >"$W/after"
    check "G: dry run changed nothing in HOME" diff -q "$W/before" "$W/after"
    check "G: plan shows hyprland.lua changed" grep -q "^CHANGED ~/.config/hypr/hyprland.lua" "$W/plan.txt"
    check "G: plan shows the diff" grep -q '^  +pcall(require, "hyprbro")' "$W/plan.txt"
    # the root step registers this world's repo for the pacman hook: NEW, or CHANGED where HyprBro is live already
    check "G: plan shows the root step's users file" grep -Eq "^(NEW    |CHANGED) /etc/hyprbro/users" "$W/plan.txt"
    check "G: real /etc untouched" test "$(ls -l --time-style=+%s /etc/pacman.d/hooks /etc/hyprbro 2>/dev/null | sha256sum)" = "$etc_before"
    check "G: no live command ran" bash -c "! grep -q . '$CALLS'"
    t_fake_component partial 20
    cat >"$R/partial/hooks/install-root" <<'HOOK'
#!/bin/sh
echo partial >"$HYPRBRO_USER_HOME/partial-root-write"
exit 7
HOOK
    "$R/bin/bro" install --dry-run --adopt --only partial --no-packages --report "$W/partial-plan" >"$W/partial-log" 2>&1
    check "G: a failed root phase fails the public dry run" test $? -eq 1
    check "G: partial plan records which phase failed" grep -Fxq 'Incomplete plan. User phase exited 0. Root phase exited 1.' "$W/partial-plan"
    check "G: failed hook and original exit are visible" grep -Fq -- '--- partial: FAILED (exit 7)' "$W/partial-log"
    check "G: partial plan includes the simulated write" grep -Fq 'NEW     ~/partial-root-write' "$W/partial-plan"
    check "G: failed root hook leaves the real home alone" test ! -e "$HOME/partial-root-write"
    check "G: jail cleaned up" bash -c "! ls -d /var/tmp/hyprbro-dry.* 2>/dev/null | grep -q ."

    # Public media observes before entering its private PID namespace. Replay those exact values here.
    t_fake_component observed 20
    cat >"$R/observed/hooks/install" <<'HOOK'
#!/bin/bash
set -eu
jq -r .inputs.hyprland "$HYPRBRO_DRY_SEND_INPUTS" >"$HOME/observed-session"
for unit in hyprbro-bouncer-watch.service hyprbro-sendd.service; do
    if ! systemctl --user is-enabled --quiet "$unit" || ! systemctl --user is-active --quiet "$unit"; then
        systemctl --user enable --now "$unit"
    fi
done
systemctl --user is-enabled --quiet cursor-fluid.service || systemctl --user enable cursor-fluid.service
HOOK
    obs="$W/observations"
    mkdir "$obs"
    printf '{"inputs":{"hyprland":"first"}}\n' >"$obs/power.json"
    echo first >"$HOME/observed-session"
    for unit in hyprbro-bouncer-watch.service hyprbro-sendd.service cursor-fluid.service; do
        touch "$obs/is-active.$unit" "$obs/is-enabled.$unit"
    done
    observe_plan() {
        HYPRBRO_NO_LIVE=0 HYPRBRO_DRY_OBSERVATIONS="$obs" "$R/bin/bro" install --dry-run --only observed --adopt \
            --no-packages --no-root --report "$W/observed-plan" >"$W/observed-log" 2>&1
    }
    check "G: observed active session can be replayed inside the jail" observe_plan
    check_not "G: active repeat does not plan a service enable" grep -q '^  would run: systemctl --user enable' "$W/observed-plan"
    check_not "G: active repeat keeps the same Send observation" grep -q '^[A-Z]* *~/observed-session$' "$W/observed-plan"
    rm "$obs/is-active.hyprbro-bouncer-watch.service" "$obs/is-enabled.hyprbro-sendd.service" "$obs/is-enabled.cursor-fluid.service"
    printf '{"inputs":{"hyprland":"second"}}\n' >"$obs/power.json"
    check "G: changed session and inactive services can be replayed" observe_plan
    for command in 'enable --now hyprbro-bouncer-watch.service' 'enable --now hyprbro-sendd.service' 'enable cursor-fluid.service'; do
        check "G: changed service plans $command" grep -Fxq "  would run: systemctl --user $command" "$W/observed-plan"
    done
    check "G: a genuinely changed Send observation is reported" grep -Fq 'CHANGED ~/observed-session' "$W/observed-plan"
    check "G: preview leaves the real observation intact" grep -Fxq first "$HOME/observed-session"
else
    echo "install: unprivileged user namespaces unavailable, skipping the dry-run test"
fi
# --- H. adopt WITH the drip component selected: no legacy-burn fragment (drip owns the fire)
t_world inst-h
t_fake_component drip 50
H="$W/sandbox"
t_adopt_home "$H"
"$R/bin/bro" install --home "$H" --adopt --only drip >"$W/out" 2>&1; rc=$?
check "H: adopt with drip ok ($(tail -n2 "$W/out" | tr '\n' ' '))" test "$rc" -eq 0
check "H: no 49-legacy-burn when drip is installed" test ! -e "$H/.config/hypr/hyprbro/49-legacy-burn.lua"
check "H: burn block still moved out of hyprland.lua" bash -c "! grep -q 'config.hypr-burn' '$H/.config/hypr/hyprland.lua'"
# A failed component must not replace the saved deck or mark its application complete.
t_world inst-look
cp -a "$REPO/longboard" "$R/"
t_fake_component lamps 80
H="$W/sandbox"
state="$H/.local/state/hyprbro"
"$R/longboard/bin/bro-longboard" --home "$H" ride vaporwave --no-hooks >"$W/seed.log" 2>&1 || no "could not select the fixture deck"
cp "$state/longboard/current" "$W/selected-deck.before"
# Older installations can have a resolved deck without the name cache.
rm -f "$state/longboard/current"
cat >"$R/lamps/hooks/deck" <<'HOOK'
#!/usr/bin/env bash
jq -r .name "$1" >>"$CALLS.decks"
[ ! -e "$HOME/fail-lamps" ]
HOOK
touch "$H/fail-lamps"
"$R/bin/bro" install --home "$H" --only longboard,lamps >"$W/failed.log" 2>&1
check "look: an incomplete deck application fails the install" test $? -ne 0
check "look: original hook error reaches the install log" contains "$W/failed.log" "lamps: deck hook failed"
check "look: only the saved deck was applied" diff -u <(echo vaporwave) "$CALLS.decks"
check "look: failure preserves the saved selection" cmp -s "$W/selected-deck.before" "$state/longboard/current"
check "look: failed application has a resume checkpoint" test -f "$state/install/progress"
rm -f "$H/fail-lamps"
"$R/bin/bro" install --home "$H" --only longboard,lamps >"$W/retry.log" 2>&1
check "look: retry succeeds" test $? -eq 0
check "look: retry applies the same selection once" diff -u <(printf '%s\n' vaporwave vaporwave) "$CALLS.decks"
check "look: retry clears the checkpoint" test ! -e "$state/install/progress"

# The installed dispatcher must resume a failed Send reapply with the user's saved pin.
t_world inst-send
cp -a "$REPO/send" "$R/"
t_fake_component lamps 90 noreg
cat >"$R/lamps/hooks/send" <<'HOOK'
#!/usr/bin/env bash
echo "$1" >>"$CALLS.levels"
[ ! -e "$HOME/fail-lamps" ] || exit 7
HOOK
git -C "$R" init -q
git -C "$R" add -- bin core hypr hardware send lamps VERSION
git -C "$R" -c user.name=t -c user.email=t@example.invalid commit -qm fixture
export HYPRBRO_SEND_DBUS=0 HYPRBRO_NO_SYSTEMCTL=1
state="$XDG_STATE_HOME/hyprbro"
installed_bro=(env -u HYPRBRO_ROOT "$HOME/.local/bin/bro")
"$R/bin/bro" install --home "$HOME" --only send >"$W/seed.log" 2>&1
check "send: Core and Send installed" test $? -eq 0
check "send: public dispatcher points to the release" test "$(readlink "$HOME/.local/bin/bro")" = "$HOME/.local/lib/hyprbro/release/current/bin/bro"
"${installed_bro[@]}" send locked-in >"$W/pin.log" 2>&1
check "send: public command sets the pin" test $? -eq 0

# Lamps registers after Send's install hook. Its first Send call is the final installer step.
touch "$HOME/fail-lamps"
"${installed_bro[@]}" install --home "$HOME" --only send,lamps >"$W/failed.log" 2>&1
check "send: public install returns failure" test $? -ne 0
check "send: the failed hook is reported" contains "$W/failed.log" "send: hooks failed: lamps (exit 7)"
check "send: failure preserves the pin" grep -qx locked-in "$state/send.pin"
check "send: the failed reconciliation can resume" grep -qx 'done user:lamps' "$state/install/progress"
check_not "send: failed look step stays pending" grep -qx 'done look' "$state/install/progress"
rm "$HOME/fail-lamps"
"${installed_bro[@]}" install --home "$HOME" --only send,lamps >"$W/retry.log" 2>&1
check "send: public retry succeeds" test $? -eq 0
check "send: retry preserves pinned policy" jq -e '.mode == "pinned" and .level == "locked-in" and .hook_failures == []' "$state/send.json"
check "send: both hook attempts saw the saved pin" diff -u <(printf '%s\n' locked-in locked-in) "$CALLS.levels"
check "send: successful retry clears the checkpoint" test ! -e "$state/install/progress"

# --- never silent (was t_errtrap.sh; integrator incident 2026-11-25 06:57: exit 2, no output): whatever stops
# bro install says where (file:line), during which step, and which command.
t_world errtrap
printf '#!/usr/bin/env bash\nexit 3\n' >"$R/core/libexec/bro-pin"     # a move the installer calls with >/dev/null
"$R/bin/bro" install --only nothing --no-packages --no-root >"$W/o1" 2>&1; rc=$?
check "a failing command deep in the installer: exit $rc (non-zero)" test "$rc" -ne 0
check "  …and it says where and what ran" grep -Eq "bro install: stopped \(exit 3\) at .*core/libexec/bro-install:[0-9]+ — while running: .*pin allow" "$W/o1"
check "  …and what to do next" grep -q "Fix it and run bro install again (it resumes)" "$W/o1"

t_world errtrap2
printf '\nbro_registry_sync_holds() { local x; x=$(cat /nonexistent/file); }\n' >>"$R/core/lib/hooks.sh"   # runtime error in the library
"$R/bin/bro" install --only nothing --no-packages --no-root >"$W/o2" 2>&1; rc=$?
check "a runtime error inside a sourced library function: exit $rc" test "$rc" -ne 0
check "  …named with the library's file:line" grep -Eq "stopped \(exit 1\) at .*core/lib/hooks.sh:[0-9]+ — while running: .*cat /nonexistent/file" "$W/o2"

t_world errtrap3
printf '\nbroken() { if then; }\n' >>"$R/core/lib/hooks.sh"   # a syntax error in the library
"$R/bin/bro" install --only nothing --no-packages --no-root >"$W/o3" 2>&1; rc=$?
check "a syntax error in the library: exit $rc, and bash's message is on screen" bash -c "[ $rc -ne 0 ] && grep -q 'syntax error' '$W/o3'"

t_world errtrap4
"$R/bin/bro" install --only nothing --no-packages --no-root >"$W/o4" 2>&1; rc=$?
check "a clean install says nothing about stopping (rc=$rc)" bash -c "[ $rc -eq 0 ] && ! grep -q 'stopped (exit' '$W/o4'"
t_done
