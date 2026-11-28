#!/usr/bin/env bash
# check_so.sh SO: every undefined symbol of SO must be defined by the installed Hyprland binary or one of
# the libraries it (or SO) links. Nothing is loaded anywhere.
set -euo pipefail
so=$1
hl=$(command -v Hyprland)
libs=$( { ldd "$hl"; ldd "$so"; } | awk '/=>/ {print $3}' | sort -u)
defined=$( { nm -D --defined-only "$hl"; for l in $libs; do nm -D --defined-only "$l" 2>/dev/null; done; } | awk '{print $NF}' | sed 's/@.*//' | sort -u)
missing=$(nm -D --undefined-only "$so" | awk '{print $NF}' | sed 's/@.*//' | sort -u | comm -23 - <(echo "$defined") | grep -v '^_ITM_\|^__gmon_start__\|^__cxa_finalize' || true)
if [ -n "$missing" ]; then
    echo "UNRESOLVED symbols (plugin would fail to load):" >&2
    echo "$missing" | c++filt >&2
    exit 1
fi
exported=$(nm -D --defined-only "$so" | awk '{print $NF}' | grep -vc '^_init$\|^_fini$' || true)
echo "symbol check OK: $(nm -D --undefined-only "$so" | wc -l) undefined symbols resolve; $exported symbols exported"
