#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# End-to-end Fit hooks against a throwaway HOME (HYPRBRO_NO_LIVE=1: no hyprctl, no gsettings, no signals).
#   install -> doctor -> send chill/locked-in -> bail -> unbail -> deck (goofy+candy test deck)
#   -> install --uninstall, which must leave the seeded configs byte-identical.
set -euo pipefail
FIT="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(dirname "$FIT")"
T="${TMPDIR:-$HOME/.cache/hyprbro/tmp/fit}/test-hooks"
rm -rf "$T" && mkdir -p "$T/home/.config" "$T/home/.icons/default" "$T/before"
for d in gtk-3.0 gtk-4.0 qt6ct kitty uwsm; do [ -d "$HOME/.config/$d" ] && cp -r "$HOME/.config/$d" "$T/home/.config/"; done
[ -f "$HOME/.icons/default/index.theme" ] && cp "$HOME/.icons/default/index.theme" "$T/home/.icons/default/"
# round 6 fixtures: an app whose launcher uses an absolute icon path + a window class (the T3 Code shape),
# and one whose icon name no theme has
mkdir -p "$T/home/.local/share/applications" "$T/opt"
python3 -c "
from PIL import Image, ImageDraw
im = Image.new('RGBA', (256, 256), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
d.rounded_rectangle((8, 8, 248, 248), 56, fill=(0, 0, 0)); d.rectangle((60, 80, 196, 110), fill=(255, 255, 255))
d.rectangle((113, 80, 143, 190), fill=(255, 255, 255)); im.save('$T/opt/fixture-app.png')"
printf '[Desktop Entry]\nType=Application\nName=Fixture App\nExec=%s/opt/fixture-app %%U\nIcon=%s/opt/fixture-app.png\nStartupWMClass=org.example.FixtureApp\n' \
    "$T" "$T" >"$T/home/.local/share/applications/fixture-app.desktop"
printf '[Desktop Entry]\nType=Application\nName=Nameless Tool\nExec=nameless\nIcon=hyprbro-test-no-such-icon\n' \
    >"$T/home/.local/share/applications/nameless-tool.desktop"
cp -a "$T/home/." "$T/before/"
H="$T/home"
pass=0; fail=0
ok()  { pass=$((pass + 1)); echo "  ok   $*"; }
bad() { fail=$((fail + 1)); echo "  FAIL $*"; }
check() { local d="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$d"; else bad "$d"; fi; }
hook() {
    local h="$1"; shift
    env -i PATH="$PATH" HOME="$H" HYPRBRO_ROOT="$ROOT" HYPRBRO_NO_LIVE=1 TMPDIR="$T/tmp" LANG=C.UTF-8 \
        ${DECK:+HYPRBRO_DECK="$DECK"} ${SEND:+HYPRBRO_SEND="$SEND"} "$FIT/hooks/$h" "$@"
}
spent() { # CMD...: the processor time it takes, in ms; a busy computer does not change that
    local TIMEFORMAT='%U %S' t
    t=$({ time "$@" >/dev/null 2>&1; } 2>&1)
    awk '{ printf "%d", ($1 + $2) * 1000 }' <<<"$t"
}
mkdir -p "$T/tmp"
I="$H/.local/share/icons"
C="$H/.config"

echo "== install"
# An update replaces the former combined fragment and installs the rule once.
mkdir -p "$C/hypr/hyprbro"
echo 'hl.window_rule({ name = "fit-pictures" })' >"$C/hypr/hyprbro/30-fit.lua"
t0=$(date +%s); hook install >"$T/install.log" 2>&1 || { cat "$T/install.log"; exit 1; }
echo "  (install took $(( $(date +%s) - t0 )) s)"
for th in HyprBro-Rainbow HyprBro-Rainbow-Chill HyprBro-Rainbow-Still; do
    check "$th built" test -f "$I/$th/hyprcursors/default.hlc"
done
check "icon theme built" test -f "$I/HyprBro/index.theme" -a -f "$I/HyprBro/icon-theme.cache"
check "fragment written + compiles" luac -p "$C/hypr/hyprbro/30-fit.lua"
check "qView stays opaque" grep -Fq 'match = { class = "^com\\.interversehq\\.qView$" }, opacity = "1.0 override"' "$C/hypr/hyprbro/31-fit.lua"
check "qView rule left the cursor fragment" test "$(grep -c 'hl.window_rule' "$C/hypr/hyprbro/30-fit.lua")" = 0
check "folders v5 aero by default" grep -q 'aero folders' "$I/HyprBro/index.theme"
check "absolute-path icon tiled under hyprbro-app-<id>" test -s "$I/HyprBro/96x96/apps/hyprbro-app-fixture-app.png"
check "window-class alias (StartupWMClass) -> the tile" test -L "$I/HyprBro/96x96/apps/org.example.FixtureApp.png"
check "lowercase class alias" test -L "$I/HyprBro/96x96/apps/org.example.fixtureapp.png"
check "desktop-id alias" test -L "$I/HyprBro/96x96/apps/fixture-app.png"
check "monogram tile for an icon name no theme has" test -s "$I/HyprBro/96x96/apps/hyprbro-test-no-such-icon.png"
check "launcher points at its tile (patched in place)" grep -qx 'Icon=hyprbro-app-fixture-app' "$H/.local/share/applications/fixture-app.desktop"
check "nameless launcher left as is (the theme now has its name)" grep -qx 'Icon=hyprbro-test-no-such-icon' "$H/.local/share/applications/nameless-tool.desktop"
gtk_lookup() {   # THEME NAME -> the file GTK would load (headless GtkIconTheme over the sandbox HOME)
    env -i PATH="$PATH" HOME="$H" XDG_CACHE_HOME="$T/gtk-cache" python3 -c "
import gi, sys; gi.require_version('Gtk', '3.0'); from gi.repository import Gtk
t = Gtk.IconTheme.new(); t.set_search_path(['$H/.local/share/icons', '/usr/share/icons']); t.set_custom_theme(sys.argv[1])
i = t.lookup_icon(sys.argv[2], 48, 0); print(i.get_filename() if i else '')" "$@" 2>/dev/null
}
case "$(gtk_lookup HyprBro org.example.FixtureApp)" in */HyprBro/*/apps/org.example.FixtureApp.png) ok "GTK resolves the window class to the HyprBro tile" ;; *) bad "GTK class lookup: $(gtk_lookup HyprBro org.example.FixtureApp)" ;; esac
case "$(gtk_lookup Adwaita hyprbro-app-fixture-app)" in */hicolor/*/hyprbro-app-fixture-app.png) ok "under another theme (bail) the launcher still finds the app's own icon (hicolor)" ;; *) bad "fallback lookup: $(gtk_lookup Adwaita hyprbro-app-fixture-app)" ;; esac
check "launcher watcher written, not enabled from a test" test -f "$C/systemd/user/hyprbro-fit-launchers.path" -a ! -e "$C/systemd/user/graphical-session.target.wants/hyprbro-fit-launchers.path"
for s in 48 96 512; do
    check "folder layers back/front/mask @${s}" test -s "$I/HyprBro/${s}x${s}/places/hyprbro-folderlayer-back-folder-pictures.png" \
        -a -s "$I/HyprBro/${s}x${s}/places/hyprbro-folderlayer-front-folder-pictures.png" \
        -a -s "$I/HyprBro/${s}x${s}/places/hyprbro-folderlayer-mask-folder-pictures.png"
done
python3 - "$I/HyprBro/96x96/places/hyprbro-folderlayer-mask-folder-pictures.png" >"$T/mask-check.txt" 2>&1 <<'PY' \
    && ok "mask layer = tinted frost plaque, same place as the plain icon's" || bad "mask layer: $(cat "$T/mask-check.txt")"
import sys
from PIL import Image
im = Image.open(sys.argv[1]).convert("RGBA")
r, g, b, a = im.getpixel((48, 66))          # plaque center (128, 178) on the 256 grid
assert a == 255, ("plaque not opaque", a)
assert max(r, g, b) - min(r, g, b) > 6, ("frost tint missing", (r, g, b))
assert im.getpixel((48, 20))[3] == 0, "mask leaks above the pane"
PY
check "gtk4 import" grep -q 'hyprbro.css' "$C/gtk-4.0/gtk.css"
check "env drop-in full" grep -q 'XCURSOR_THEME=HyprBro-Rainbow$' "$C/uwsm/env.d/50-hyprbro-fit"
check "house default size 48" grep -q 'XCURSOR_SIZE=48$' "$C/uwsm/env.d/50-hyprbro-fit"
python3 "$FIT/tests/check_cursors.py" "$I" HyprBro-Rainbow --frames 24 --delay 67 >"$T/sharp-check.txt" && ok "sharp house set loads, 24 x 67 ms (border-locked)" || bad "sharp: $(tail -3 "$T/sharp-check.txt")"
env -i PATH="$PATH" HOME="$H" HYPRBRO_ROOT="$ROOT" HYPRBRO_NO_LIVE=1 TMPDIR="$T/tmp" LANG=C.UTF-8 \
    "$FIT/bin/bro-fit" cursors --soft >/dev/null 2>&1
python3 "$FIT/tests/check_cursors.py" "$I" HyprBro-Rainbow-Soft --frames 24 --style soft >"$T/soft-check.txt" \
    && ok "bro fit cursors --soft builds HyprBro-Rainbow-Soft" || bad "soft: $(tail -3 "$T/soft-check.txt")"
check "fontconfig" test -f "$C/fontconfig/conf.d/50-hyprbro-fit.conf"
python3 "$FIT/tests/check_cursors.py" "$I" HyprBro-Rainbow-Chill --frames 12 --delay 133 >"$T/chill-check.txt" && ok "chill variant loads (12 frames, 133 ms)" || bad "chill variant: $(cat "$T/chill-check.txt")"
python3 "$FIT/tests/check_cursors.py" "$I" HyprBro-Rainbow-Still --frames 1 >"$T/still-check.txt" && ok "still variant loads (1 frame)" || bad "still variant"

echo "== doctor"
rc=0; hook doctor >"$T/doctor.txt" 2>&1 || rc=$?; echo "  doctor (rc $rc): $(cat "$T/doctor.txt")"
[ "$rc" -le 1 ] && ok "doctor not broken" || bad "doctor broken"

echo "== send"
SEND=chill hook send chill >/dev/null 2>&1
check "send chill -> env" grep -q 'XCURSOR_THEME=HyprBro-Rainbow-Chill$' "$C/uwsm/env.d/50-hyprbro-fit"
check "send leaves the fragment alone (no reload churn)" grep -q '"XCURSOR_THEME", "HyprBro-Rainbow"' "$C/hypr/hyprbro/30-fit.lua"
SEND=locked-in hook send locked-in >/dev/null 2>&1
check "send locked-in -> still" grep -q 'XCURSOR_THEME=HyprBro-Rainbow-Still$' "$C/uwsm/env.d/50-hyprbro-fit"
ms=$(SEND=full-send spent hook send full-send)
check "send full-send -> full" grep -q 'XCURSOR_THEME=HyprBro-Rainbow$' "$C/uwsm/env.d/50-hyprbro-fit"
[ "$ms" -lt 2000 ] && ok "send hook fast (${ms} ms)" || bad "send hook slow (${ms} ms)"

echo "== bail / unbail"
mkdir -p "$H/.local/state/hyprbro" && touch "$H/.local/state/hyprbro/bailed"
ms=$(spent hook bail)
check "bail neutralizes CSS" grep -q 'bailed' "$C/gtk-4.0/hyprbro.css"
check "bail env -> Adwaita" grep -q 'XCURSOR_THEME=Adwaita$' "$C/uwsm/env.d/50-hyprbro-fit"
check "bail keeps Qt apps readable" grep -q '^export QT_QPA_PLATFORMTHEME=.*qt6ct' "$C/uwsm/env.d/50-hyprbro-fit"
[ "$ms" -lt 1000 ] && ok "bail fast (${ms} ms)" || bad "bail slow (${ms} ms)"
rm -f "$H/.local/state/hyprbro/bailed"
hook unbail >/dev/null 2>&1
check "unbail restores CSS" grep -q '@define-color accent_bg_color' "$C/gtk-4.0/hyprbro.css"
check "unbail env" grep -q 'XCURSOR_THEME=HyprBro-Rainbow$' "$C/uwsm/env.d/50-hyprbro-fit"

echo "== deck (goofy stance, candy icons, blue palette)"
cp "$FIT/tests/decks/spirit-goofy.json" "$T/deck.json"
t0=$(date +%s); DECK="$T/deck.json" hook deck "$T/deck.json" >"$T/deck.log" 2>&1 || { cat "$T/deck.log"; bad "deck hook"; }
echo "  (deck hook took $(( $(date +%s) - t0 )) s)"
check "goofy set built" test -f "$I/HyprBro-Rainbow-Goofy/hyprcursors/default.hlc"
python3 "$FIT/tests/check_cursors.py" "$I" HyprBro-Rainbow-Goofy --frames 24 --stance goofy --lean 30 >"$T/goofy-check.txt" \
    && ok "goofy set loads, hotspots mirrored" || bad "goofy: $(tail -3 "$T/goofy-check.txt")"
check "env -> goofy @32" grep -q 'XCURSOR_THEME=HyprBro-Rainbow-Goofy$' "$C/uwsm/env.d/50-hyprbro-fit"
check "gtk css recoloured" grep -q '#2b6cff\|#5aa9ff' "$C/gtk-4.0/hyprbro.css"
check "icons restyled (candy)" grep -q 'candy' "$I/HyprBro/index.theme"
check "fit.folder_glass smoked rebuilds the folders" grep -q 'smoked folders' "$I/HyprBro/index.theme"
DECK="$T/deck.json" hook deck "$T/deck.json" >/dev/null 2>&1
ms=$(DECK="$T/deck.json" spent hook deck "$T/deck.json")
[ "$ms" -lt 4000 ] && ok "deck re-apply (stamped) ${ms} ms" || bad "deck re-apply slow ${ms} ms"

echo "== guard: state dir outside HOME (the 2026-11-25 incident shape) must refuse and write nothing"
cp -a "$H/.config" "$T/cfg-before-guard"
for h in deck install send bail unbail; do
    rc=0
    env -i PATH="$PATH" HOME="$H" HYPRBRO_ROOT="$ROOT" HYPRBRO_NO_LIVE=1 TMPDIR="$T/tmp" \
        HYPRBRO_STATE="$T/elsewhere/state" "$FIT/hooks/$h" >/dev/null 2>&1 || rc=$?
    [ "$rc" = 3 ] && ok "$h refused (rc 3)" || bad "$h not refused (rc $rc)"
done
for h in deck install; do   # the charter's leak shape: HOME sandboxed, XDG_CONFIG_HOME inherited from elsewhere
    rc=0
    env -i PATH="$PATH" HOME="$H" HYPRBRO_ROOT="$ROOT" HYPRBRO_NO_LIVE=1 TMPDIR="$T/tmp" \
        XDG_CONFIG_HOME="$T/elsewhere/config" "$FIT/hooks/$h" >/dev/null 2>&1 || rc=$?
    [ "$rc" = 3 ] && ok "$h refused with foreign XDG_CONFIG_HOME" || bad "$h not refused for XDG leak (rc $rc)"
done
[ ! -e "$T/elsewhere/config" ] && ok "foreign XDG dir untouched" || bad "foreign XDG dir written"
diff -r "$T/cfg-before-guard" "$H/.config" >/dev/null && ok "nothing written while refusing" || bad "guard leaked writes"

echo "== a terminal that is still starting keeps its window when the look changes"
mkdir -p "$T/kitty"; cp "$(command -v sleep)" "$T/kitty/kitty"; cp "$(command -v bash)" "$T/kitty/late"
"$T/kitty/kitty" 60 & young=$!   # never holds the signal: USR1 would end it
mkdir -p "$T/kitty/2"; mv "$T/kitty/late" "$T/kitty/2/kitty"
"$T/kitty/2/kitty" -c 'sleep 0.4; trap "touch \"$0\"; exit" USR1; while :; do sleep 0.05; done' "$T/kitty/reloaded" &
(HYPRBRO_ROOT="$ROOT" HYPRBRO_NO_LIVE=1; . "$ROOT/core/lib/hooks.sh"; . "$FIT/lib/fit.sh"; fit_signal_kitty)
sleep 0.3
check "a kitty that is still starting is left running" kill -0 "$young"
check "one that is ready a moment later gets the new colors" test -e "$T/kitty/reloaded"
kill "$young" 2>/dev/null || true

echo "== uninstall"
check "icon builds leave no lock file beside the theme" test ! -e "$I/.HyprBro.build.lock"
touch "$I/.HyprBro.build.lock"  # emulate the previous builder
DECK="$T/deck.json" hook install --uninstall >/dev/null 2>&1
check "legacy icon build lock removed" test ! -e "$I/.HyprBro.build.lock"
check "themes removed" test ! -e "$I/HyprBro-Rainbow" -a ! -e "$I/HyprBro" -a ! -e "$I/HyprBro-Rainbow-Goofy"
check "fragments removed" test ! -e "$C/hypr/hyprbro/30-fit.lua" -a ! -e "$C/hypr/hyprbro/31-fit.lua"
core_bookkeeping() {   # what core's helpers (bro_fragment & co.) write: core's uninstall owns it, not Fit's
    local h="$1"
    sleep 1   # core's reload helper may still be writing reload.log
    rm -f "$h/.local/state/hyprbro/fragments.list" "$h/.local/state/hyprbro/reload/stamp" "$h/.local/state/hyprbro/reload.log" \
        "$h/.local/state/hyprbro/manifest/core.tsv"
    rmdir "$h/.local/state/hyprbro/reload" "$h/.local/state/hyprbro/manifest" "$h/.local/state/hyprbro" \
        "$h/.local/state" "$h/.local" "$h/.config/hypr/hyprbro" "$h/.config/hypr" 2>/dev/null || true
}
core_bookkeeping "$H"
# the guard scenes ran with state outside HOME: their leftovers are outside $H; anything else inside $H is a leak
if diff -r "$T/before" "$H" >"$T/diff.txt"; then ok "HOME byte-identical after uninstall (no leftover files or dirs)"
else bad "uninstall left changes:"; cat "$T/diff.txt"; fi

echo "== fresh empty HOME: install -> uninstall leaves nothing (core's system-test finding)"
H="$T/fresh"; rm -rf "$H"; mkdir -p "$H"
hook install >"$T/fresh-install.log" 2>&1 || bad "fresh install failed"
hook install --uninstall >/dev/null 2>&1
core_bookkeeping "$H"; rmdir "$H/.config" 2>/dev/null || true
left=$(cd "$H" && find . -mindepth 1 | sort)
[ -z "$left" ] && ok "fresh HOME empty again after uninstall" || { bad "leftovers in a fresh HOME:"; echo "$left" | head -20; }
echo "fit hooks: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
