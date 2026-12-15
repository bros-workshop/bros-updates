#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Long desktop and plugin lifecycle test. Run explicitly; each effect gets its own nested compositor.
# soak.sh WALLPAPER BUILD [adhd|hellfire|zalgo ...]
set -euo pipefail
here=$(realpath "$(dirname "$0")")
wall=${1:?wallpaper path required} build=${2:?test build path required}
for entry in cursor-fluid perf-pattern perf-window hypr-outline.so capture-damage.so; do
    [[ -r $build/$entry ]] || { echo "Missing $build/$entry. Build the harness with PERF_VERIFY=1 first." >&2; exit 2; }
done
shift 2
if (( $# == 0 )); then set -- adhd hellfire zalgo; fi
for effect in "$@"; do
    case "$effect" in adhd|hellfire|zalgo) ;; *) echo "Unknown soak effect: $effect" >&2; exit 2 ;; esac
    PERF_BAR=1 PERF_TILED=1 PERF_VERIFY=1 OUTLINE_SOAK_EFFECT="$effect" \
        "$here/perf.sh" "$wall" "$build"
done
