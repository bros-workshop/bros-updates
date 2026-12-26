#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# core/test/run.sh [NAME...] — every core test (or the named ones: loader bail spot hypr install dispatch shortcuts lid).
# drivebundle is the release size gate: it builds the one-commit pack and the drive bundle (about 1 GB of scratch, a few minutes).
# pinbuilds is a release-only selector (real Pacer/Fluid rebuild and rollback): it runs only when named.
# Everything runs in throwaway homes under ~/.cache/hyprbro/tmp/core; nothing touches the live desktop
# (the live Hyprland socket lives in the real /run/user/<uid>, which tests never point at).
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
export TMPDIR_TESTS="$HOME/.cache/hyprbro/tmp/core"
mkdir -p "$TMPDIR_TESTS"
unset HYPRLAND_INSTANCE_SIGNATURE WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS
names=("$@")
[ ${#names[@]} -gt 0 ] || names=(loader dispatch registry reload switch identity release release_store update update_finish packages daily bail spot hypr install saved_history staged_build_torn health pin usb fixed_release privacy privacy_cmd clock keyboard contacts signin drivebundle shortcuts lid shellcheck spelling)
if [ "$#" -eq 0 ] && [ -f "$repo/outline/Makefile" ]; then names+=(install_paths); fi
failed=()
for n in "${names[@]}"; do
    case "$n" in
        loader)
            t=$(mktemp -d "$TMPDIR_TESTS/lua-XXXX")
            lua5.5 "$here/lua/test_loader.lua" "$repo" "$t" || failed+=("$n")
            rm -rf "$t" ;;
        install_paths) python3 -IB "$repo/tools/test/t_install_paths.py" || failed+=("$n") ;;
        clock) python3 -IB "$here/t_clock.py" && python3 -IB "$here/t_clock_form.py" || failed+=("$n") ;;
        keyboard) python3 -IB "$here/t_keyboard.py" || failed+=("$n") ;;
        contacts) HYPRBRO_NO_LIVE=1 python3 -IB "$here/quiet/test_contacts.py" || failed+=("$n") ;;
        release_store) python3 -IB "$here/test_release_store.py" || failed+=("$n") ;;
        saved_history) python3 -IB "$here/t_saved_history.py" || failed+=("$n") ;;
        drivebundle) python3 -IB "$here/test_update_drive_bundle.py" || failed+=("$n") ;;
        shortcuts) # the shortcut registry, its migration module and the classic-map generator: plain lua5.4, stub hl
            t=$(mktemp -d "$TMPDIR_TESTS/lua-XXXX")
            lua5.4 "$repo/hypr/test/t_shortcut_registry.lua" "$repo" "$t" || failed+=("$n")
            lua5.4 "$repo/hypr/test/t_shortcut_carry.lua" "$repo" "$t" || failed+=("$n")
            python3 -IB "$here/t_shortcut_migrate.py" || failed+=("$n")
            lua5.4 "$repo/hypr/tools/gen-shortcut-classic.lua" --check --root "$repo" || failed+=("$n")
            python3 -IB "$repo/hypr/test/t_shortcut_overlay.py" || failed+=("$n")
            python3 -IB "$repo/hypr/test/t_shortcut_editions_overlay.py" || failed+=("$n")
            python3 -IB "$repo/hypr/test/t_shortcut_overlay_reset.py" || failed+=("$n")
            python3 -IB "$repo/hypr/test/t_search_prefix.py" || failed+=("$n")
            rm -rf "$t" ;;
        lid) lua5.4 "$repo/hypr/test/t_lid.lua" "$repo" || failed+=("$n") ;;
        shellcheck)
            if command -v shellcheck >/dev/null; then
                # Check BrOS scripts, including Qoopa packaging, outside the imported Noctalia tree.
                mapfile -t files < <(cd "$repo" && { ls -d bin/bro core/libexec/bro-* core/lib/*.sh core/hooks/* core/tools/* core/pin/*.sh \
                    pacer/hooks/* fluid/hooks/* fluid/tools/cursor-fluid-toggle usb/*.sh \
                    qoopa/packaging/*.sh qoopa/packaging/tests/*.sh 2>/dev/null; } | grep -Ev '\.(py|json)$' | sort -u |
                    while IFS= read -r f; do  # a hook may be Python without the suffix (fluid/hooks/lift)
                        [ -f "$f" ] || continue  # skip directories such as core/tools/builder-pins
                        head -n1 "$f" | grep -Eq '^#!.*(python|lua)' || printf '%s\n' "$f"
                    done)
                if (cd "$repo" && shellcheck -x -e SC1091 "${files[@]}"); then echo "shellcheck: ${#files[@]} scripts clean"; else failed+=("$n"); fi
            else
                echo "shellcheck: not installed, skipped"
            fi ;;
        spelling) # American spelling over the whole repo (HOUSE-STYLE.md 13); allowlist: core/spelling-allow.txt
            python3 -I "$repo/core/tools/spellcheck.py" --root "$repo" --max 25 || failed+=("$n") ;;
        *) bash "$here/t_$n.sh" || failed+=("$n") ;;
    esac
done
# leftover worlds from passing runs are noise; keep them when something failed (for a look)
# (only worlds older than 2 h: a slow suite running in parallel may still be using its own)
if [ "${#failed[@]}" -eq 0 ]; then
    find "$TMPDIR_TESTS" -maxdepth 1 -name 'world-*' -mmin +120 -exec rm -rf {} + 2>/dev/null
    echo "core tests: ALL GREEN"
else
    echo "core tests: failed suites: ${failed[*]}"
fi
exit "${#failed[@]}"
