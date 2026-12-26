#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# run.sh BUILD: the peek with its boxes, its window, then Space in the real Dolphin.
here=$(cd "$(dirname "$0")" && pwd)
bad=0
bash "$here/t_bro.sh" || bad=1
"$here/t_peek.py" "$1" || bad=1
"$here/t_window.py" "$1" || bad=1
if command -v dolphin >/dev/null && [ -f "$1/hyprbropeek.so" ]; then bash "$here/dolphin.sh" "$1" || bad=1; fi
exit "$bad"
