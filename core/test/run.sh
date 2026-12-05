#!/usr/bin/env bash
# core/test/run.sh [NAME...] — every core test (or the named ones: loader bail spot hypr install dispatch).
# Everything runs in throwaway homes under ~/.cache/hyprbro/tmp/core; nothing touches the live desktop
# (the live Hyprland socket lives in the real /run/user/<uid>, which tests never point at).
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
export TMPDIR_TESTS="$HOME/.cache/hyprbro/tmp/core"
mkdir -p "$TMPDIR_TESTS"
unset HYPRLAND_INSTANCE_SIGNATURE WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS
names=("$@")
[ ${#names[@]} -gt 0 ] || names=(loader dispatch registry reload identity release update packages daily errtrap bail spot hypr install health pin usb shellcheck spelling)
failed=()
for n in "${names[@]}"; do
    case "$n" in
        loader)
            t=$(mktemp -d "$TMPDIR_TESTS/lua-XXXX")
            lua5.5 "$here/lua/test_loader.lua" "$repo" "$t" || failed+=("$n")
            rm -rf "$t" ;;
        shellcheck)
            if command -v shellcheck >/dev/null; then
                # Check BrOS scripts, including Qoopa packaging, outside the imported Noctalia tree.
                mapfile -t files < <(cd "$repo" && { ls bin/bro core/libexec/bro-* core/lib/*.sh core/hooks/* core/tools/* core/pin/*.sh \
                    pacer/hooks/* fluid/hooks/* fluid/tools/cursor-fluid-toggle usb/*.sh \
                    qoopa/packaging/*.sh qoopa/packaging/tests/*.sh 2>/dev/null; } | grep -v '\.py$' | sort -u |
                    while IFS= read -r f; do  # a hook may be Python without the suffix (fluid/hooks/lift)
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
