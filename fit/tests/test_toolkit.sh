#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Toolkit layer round trip against a throwaway HOME seeded with copies of the real configs:
# apply -> apply (must be a no-op) -> restore (must be byte-exact). gsettings run on the in-memory
# backend, so the live dconf is never touched.
set -euo pipefail
FIT="$(cd "$(dirname "$0")/.." && pwd)"
T="${TMPDIR:-$HOME/.cache/hyprbro/tmp/fit}/test-toolkit"
rm -rf "$T" && mkdir -p "$T/home/.config" "$T/home/.icons/default" "$T/before"
for d in gtk-3.0 gtk-4.0 qt6ct kitty uwsm; do
    [ -d "$HOME/.config/$d" ] && cp -r "$HOME/.config/$d" "$T/home/.config/"
done
[ -f "$HOME/.icons/default/index.theme" ] && cp "$HOME/.icons/default/index.theme" "$T/home/.icons/default/"
cp -a "$T/home/." "$T/before/"

run() {
    # env -i: agent shells export XDG_* pointing at the real home (charter incident 2026-11-25)
    env -i PATH="$PATH" HOME="$T/home" LANG=C.UTF-8 GSETTINGS_BACKEND=memory \
        HYPRBRO_STATE="$T/home/.local/state/hyprbro" python3 "$FIT/toolkit/fitapply.py" "$@"
}
run apply >"$T/apply1.json"
run apply >"$T/apply2.json"
python3 - "$T/apply2.json" <<'EOF'
import json, sys
c = json.load(open(sys.argv[1]))["changed"]
assert c == [], "second apply not idempotent: %s" % c
EOF
grep -q 'hyprbro.css' "$T/home/.config/gtk-4.0/gtk.css"
tail -n1 "$T/home/.config/kitty/kitty.conf" | grep -qx 'include hyprbro-fit.conf'
run status >/dev/null || true
# A fresh install has no CachyOS skeleton to name the Qt theme, and no Konsole for terminal apps.
grep -qx 'export QT_QPA_PLATFORMTHEME="${QT_QPA_PLATFORMTHEME:-qt6ct}"' "$T/home/.config/uwsm/env.d/50-hyprbro-fit"
grep -q '"QT_QPA_PLATFORMTHEME", "qt6ct"' < <(run fragment)
if grep -q hl.window_rule < <(run fragment); then echo "toolkit: window rule in cursor fragment"; exit 1; fi
grep -qx 'TerminalApplication=kitty' "$T/home/.config/kdeglobals"
grep -qx 'TerminalService=kitty.desktop' "$T/home/.config/kdeglobals"
# Files opens archives like folders, until the person turns that off (Files then removes the key)
if [ -f "$T/home/.config/dolphinrc" ]; then
    grep -qx 'BrowseThroughArchives=true' "$T/home/.config/dolphinrc"
    sed -i '/^BrowseThroughArchives=/d' "$T/home/.config/dolphinrc"; run apply >/dev/null
    if grep -q BrowseThroughArchives "$T/home/.config/dolphinrc"; then echo "toolkit: archives turned back on"; exit 1; fi
fi
# the shell colors GTK apps too, but light or dark stays Fit's choice
mkdir -p "$T/shell/bin" "$T/shell/themes/adw-gtk3-dark"; cp -r "$T/home/.config" "$T/shell/config"
touch "$T/shell/config/gtk-3.0/noctalia.css" "$T/shell/config/gtk-4.0/noctalia.css"
printf '#!/bin/sh\necho "org.gnome.desktop.interface $*" | tee -a "$CALLS"\n' >"$T/shell/bin/gsettings"; chmod +x "$T/shell/bin/gsettings"
CALLS="$T/shell/calls" PATH="$T/shell/bin:$PATH" HOME="$T/shell" XDG_CONFIG_HOME="$T/shell/config" XDG_DATA_DIRS="$T/shell" \
    bash "$FIT/../qoopa/assets/templates/gtk/apply.sh" dark >/dev/null
if grep -s ' set .*gtk-theme' "$T/shell/calls"; then echo "toolkit: the shell chose the GTK theme"; exit 1; fi

printf '%s\n' '{"cursor":{"buttons":"lefty"},"fit":{"font_ui_size":14,"color_scheme":"light","gtk":"Adwaita","colors":"noctalia"}}' >"$T/appearance.json"
run apply --deck "$T/appearance.json" >"$T/appearance-applied.json"
grep -q '^gtk-theme-name=Adwaita$' "$T/home/.config/gtk-3.0/settings.ini"
grep -q '^gtk-application-prefer-dark-theme=0$' "$T/home/.config/gtk-3.0/settings.ini"
grep -q ' 14$' "$T/home/.config/gtk-3.0/settings.ini"
! grep -q '^color_scheme_path=.*hyprbro.conf$' "$T/home/.config/qt6ct/qt6ct.conf"
grep -q 'left_handed = true' < <(run fragment --deck "$T/appearance.json")
! grep -q 'left_handed' < <(run fragment)
printf '%s\n' '{"cursor":{"buttons":"righty"}}' >"$T/appearance.json"
grep -q 'left_handed = false' < <(run fragment --deck "$T/appearance.json")
run restore >"$T/restore.txt"
rm -rf "$T/home/.local"
if diff -r "$T/before" "$T/home" >"$T/diff.txt"; then
    echo "toolkit: apply idempotent, restore exact ($(wc -l <"$T/restore.txt") undo steps)"
else
    echo "toolkit: restore NOT exact:"; cat "$T/diff.txt"; exit 1
fi
