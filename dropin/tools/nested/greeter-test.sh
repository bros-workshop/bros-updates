#!/usr/bin/env bash
# greeter-test.sh THEME_DIR OUT [SHOT_TIMES] [KEYS] — run sddm-greeter-qt6 --test-mode on a copy of the theme in
# a nested Hyprland (tools/nested/run.sh). The copy shows the form on every screen, because the nested
# instance's own window output is Qt's primary screen while the shots come from the headless output.
set -euo pipefail
here=$(dirname "$(readlink -f "$0")")
src=$(readlink -f "$1") out=$2 times=${3:-"0.3 1 1.6 3"}
work="$out/theme"; mkdir -p "$work"; cp -a "$src"/. "$work"/
sed -i 's/^form_on_every_screen=.*/form_on_every_screen="true"/' "$work/theme.conf"
exec "$here/run.sh" "$out" "$times" sddm-greeter-qt6 --test-mode --theme "$work"
