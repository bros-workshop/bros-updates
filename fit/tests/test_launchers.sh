#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# fit/tests/test_launchers.sh — launcher overrides / in-place patches (lib/launchers.py) in a throwaway HOME.
# Fast: a stand-in theme dir (stamp + the tile files) instead of a full icon build; tests/test_hooks.sh covers
# the real build end to end. env -i everywhere, fixture system dir via XDG_DATA_DIRS.
set -uo pipefail
FIT="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(dirname "$FIT")"
T="${TMPDIR:-$HOME/.cache/hyprbro/tmp/fit}/launchers-test"
rm -rf "$T" && mkdir -p "$T/home" "$T/sys/applications" "$T/sys/pixmaps" "$T/opt" "$T/tmp" "$T/stock"
ln -s /usr/share/icons "$T/stock/icons"      # stock themes for the remap fallback, but none of the real launchers
H="$T/home"
pass=0 fail=0
ok() { echo "  ok   $*"; pass=$((pass + 1)); }
bad() { echo "  FAIL $*"; fail=$((fail + 1)); }
check() { local what="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$what"; else bad "$what"; fi; }
run() {
    env -i PATH="$PATH" HOME="$H" LANG=C.UTF-8 TMPDIR="$T/tmp" HYPRBRO_ROOT="$ROOT" HYPRBRO_NO_LIVE=1 \
        XDG_DATA_DIRS="$T/sys:$T/stock" "$@"
}
fa() { run python3 "$FIT/toolkit/fitapply.py" "$@"; }

# ---- fixtures: icons, a stand-in theme, launcher entries
python3 - "$T" <<'EOF'
import sys
from PIL import Image, ImageDraw
T = sys.argv[1]
for name, col in (("sys/pixmaps/sysapp.png", (255, 120, 40)), ("opt/homeapp.png", (40, 200, 255)),
                  ("opt/rewriter.png", (180, 90, 255))):
    im = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((8, 8, 120, 120), 28, fill=col)
    im.save(f"{T}/{name}")
EOF
TH="$H/.local/share/icons/HyprBro"
mkdir -p "$TH/96x96/apps" "$H/.local/share/applications"
echo stamp >"$TH/.hyprbro-fit-stamp"
for n in hyprbro-app-sysapp hyprbro-app-homeapp hyprbro-app-rewriter hyprbro-app-qt6ct hyprbro-app-ghost; do
    cp "$T/opt/homeapp.png" "$TH/96x96/apps/$n.png"
done
cat >"$T/sys/applications/sysapp.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Sys App
Name[de]=System-App
Exec=sysapp %U
Icon=$T/sys/pixmaps/sysapp.png
StartupWMClass=org.example.SysApp
Categories=Utility;

[Desktop Action new]
Name=New window
Icon=$T/sys/pixmaps/sysapp.png
Exec=sysapp --new
EOF
cat >"$T/sys/applications/qt6ct.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Qt6 Settings
Exec=qt6ct
Icon=preferences-desktop-theme
EOF
cat >"$T/sys/applications/plain.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Plain
Exec=plain
Icon=utilities-terminal
EOF
printf '[Desktop Entry]\r\nType=Application\r\nName=Home App\r\nExec="%s/opt/homeapp" %%U\r\nIcon=%s/opt/homeapp.png\r\nTerminal=false\r\n' \
    "$T" "$T" >"$H/.local/share/applications/homeapp.desktop"     # CRLF on purpose: bytes must survive
cat >"$H/.local/share/applications/rewriter.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Rewriter (Beta)
Exec=$T/opt/rewriter %U
Icon=$T/opt/rewriter.png
NoDisplay=true
MimeType=x-scheme-handler/rewriter;
EOF
chmod 0600 "$H/.local/share/applications/rewriter.desktop"
cp -a "$H" "$T/before"
sha() { sha256sum <"$1" | cut -c1-64; }
ORIG_HOME=$(sha "$H/.local/share/applications/homeapp.desktop")
icon_of() { tr -d '\r' <"$1" | awk -F= '/^\[/{m=($0=="[Desktop Entry]")} m && $1=="Icon"{print $2; exit}'; }

echo "== first run"
fa launchers >"$T/run1.json" || bad "fitapply launchers failed"
A="$H/.local/share/applications"
check "system entry -> override in ~/.local/share/applications" test -f "$A/sysapp.desktop"
[ "$(icon_of "$A/sysapp.desktop")" = hyprbro-app-sysapp ] && ok "override Icon= -> hyprbro-app-sysapp" || bad "override icon: $(icon_of "$A/sysapp.desktop")"
diff <(grep -v '^Icon=' "$T/sys/applications/sysapp.desktop") <(grep -v '^Icon=' "$A/sysapp.desktop") >/dev/null \
    && ok "override = original verbatim except the main Icon= line" || bad "override differs beyond Icon="
grep -q "^Icon=$T/sys/pixmaps/sysapp.png" "$A/sysapp.desktop" && ok "action section's Icon= untouched" || bad "action Icon= changed"
[ "$(icon_of "$A/homeapp.desktop")" = hyprbro-app-homeapp ] && ok "home entry patched in place" || bad "home icon: $(icon_of "$A/homeapp.desktop")"
grep -q $'\r$' "$A/homeapp.desktop" && ok "CRLF line endings kept" || bad "CRLF lost"
[ "$(icon_of "$A/rewriter.desktop")" = hyprbro-app-rewriter ] && ok "NoDisplay entry patched too (window-class lookups use it)" || bad "nodisplay"
[ "$(stat -c %a "$A/rewriter.desktop")" = 600 ] && ok "file mode kept (0600)" || bad "mode $(stat -c %a "$A/rewriter.desktop")"
[ "$(icon_of "$A/qt6ct.desktop")" = hyprbro-app-qt6ct ] && ok "qt6ct remapped off the shared theme icon" || bad "qt6ct remap"
check "plain theme-icon entry left alone (no override)" test ! -e "$A/plain.desktop"
check "hicolor fallback for the tile name (any theme still finds it)" test -s "$H/.local/share/icons/hicolor/256x256/apps/hyprbro-app-sysapp.png"
check "hicolor fallback for a remapped name (stock icon)" test -s "$H/.local/share/icons/hicolor/256x256/apps/hyprbro-app-qt6ct.png"
check "watcher units written" test -f "$H/.config/systemd/user/hyprbro-fit-launchers.path" -a -f "$H/.config/systemd/user/hyprbro-fit-launchers.service"
grep -q "ExecStart=$ROOT/fit/bin/bro-fit launchers" "$H/.config/systemd/user/hyprbro-fit-launchers.service" && ok "service points at this checkout" || bad "service ExecStart"
check "never enabled from a test (no wants symlink)" test ! -e "$H/.config/systemd/user/graphical-session.target.wants/hyprbro-fit-launchers.path"

echo "== idempotent"
s1=$(cd "$H" && find . -type f -exec sha256sum {} + | sort)
fa launchers >/dev/null
s2=$(cd "$H" && find . -type f -exec sha256sum {} + | sort)
[ "$s1" = "$s2" ] && ok "second run changes nothing" || bad "second run changed files"

echo "== the app rewrites its file (T3 Code does on every start)"
cp "$T/before/.local/share/applications/rewriter.desktop" "$A/rewriter.desktop"
echo "X-Rewriter-Version=2" >>"$A/rewriter.desktop"
REWRITTEN=$(sha "$A/rewriter.desktop")
fa launchers >/dev/null
[ "$(icon_of "$A/rewriter.desktop")" = hyprbro-app-rewriter ] && ok "re-patched after the rewrite" || bad "not re-patched"
grep -q "X-Rewriter-Version=2" "$A/rewriter.desktop" && ok "the app's new content kept" || bad "app content lost"

echo "== the original changes upstream (package update)"
sed -i 's/^Name=Sys App$/Name=Sys App 2/' "$T/sys/applications/sysapp.desktop"
fa launchers >/dev/null
grep -q "^Name=Sys App 2" "$A/sysapp.desktop" && ok "override refreshed from the new original" || bad "override stale"
[ "$(icon_of "$A/sysapp.desktop")" = hyprbro-app-sysapp ] && ok "still on the tile" || bad "icon lost on refresh"

echo "== an app update takes its image away"
mv "$T/opt/rewriter.png" "$T/opt/rewriter.kept"
cp "$T/before/.local/share/applications/rewriter.desktop" "$A/rewriter.desktop"
REWRITTEN=$(sha "$A/rewriter.desktop")
fa launchers >/dev/null
[ "$(icon_of "$A/rewriter.desktop")" = hyprbro-app-rewriter ] && ok "still on its tile, from the copy Fit kept" || bad "lost the tile with the image"
mv "$T/opt/rewriter.kept" "$T/opt/rewriter.png"
printf '[Desktop Entry]\nType=Application\nName=Moved\nExec=moved\nIcon=%s/opt/gone.png\nStartupWMClass=homeapp\n' "$T" >"$A/moved.desktop"
cp "$T/opt/homeapp.png" "$TH/96x96/apps/hyprbro-app-moved.png"
fa launchers >/dev/null
[ "$(icon_of "$A/moved.desktop")" = hyprbro-app-moved ] && ok "a dead image borrows the app's other entry" || bad "moved: $(icon_of "$A/moved.desktop")"
fa launchers >/dev/null
[ "$(icon_of "$A/moved.desktop")" = hyprbro-app-moved ] && ok "and stays on the next run" || bad "moved flapped: $(icon_of "$A/moved.desktop")"
rm "$A/moved.desktop"; fa launchers >/dev/null

echo "== an app that goes away"
cp "$T/sys/applications/plain.desktop" "$T/sys/applications/ghost.desktop"
sed -i "s|^Icon=.*|Icon=$T/opt/homeapp.png|" "$T/sys/applications/ghost.desktop"
fa launchers >/dev/null
check "ghost override written" test -f "$A/ghost.desktop"
rm "$T/sys/applications/ghost.desktop"
fa launchers >/dev/null
check "override removed with its original (no resurrected launcher)" test ! -e "$A/ghost.desktop"

echo "== a user's own edit after Fit's patch survives uninstall"
fa launchers >/dev/null
echo "# my note" >>"$A/homeapp.desktop"

echo "== uninstall (fitapply restore)"
fa restore >"$T/restore.txt" || bad "restore failed"
check "override removed" test ! -e "$A/sysapp.desktop"
check "qt6ct override removed" test ! -e "$A/qt6ct.desktop"
[ "$(icon_of "$A/homeapp.desktop")" = "$T/opt/homeapp.png" ] && ok "edited home entry: only Icon= reverted" || bad "homeapp icon after restore"
grep -q "# my note" "$A/homeapp.desktop" && ok "the user's edit kept" || bad "user edit lost"
[ "$(sha "$A/rewriter.desktop")" = "$REWRITTEN" ] && ok "rewritten entry restored byte-exact to the app's latest version" || bad "rewriter not byte-exact"
check "hicolor fallbacks removed" test ! -e "$H/.local/share/icons/hicolor/256x256/apps/hyprbro-app-sysapp.png"
check "units removed" test ! -e "$H/.config/systemd/user/hyprbro-fit-launchers.path"

echo "== byte-exact round trip (no user edits in between)"
rm -rf "$H" && cp -a "$T/before" "$H"
sed -i 's/^Name=Sys App 2$/Name=Sys App/' "$T/sys/applications/sysapp.desktop"
fa launchers >/dev/null
fa launchers >/dev/null
fa restore >/dev/null
# the stand-in theme is the test's own; everything else must be exactly as before
# (Fit's own state dir is the uninstall hook's to remove, see test_hooks.sh)
d=$(diff -r --no-dereference -x state "$T/before" "$H" 2>&1 || true)
[ -z "$d" ] && ok "HOME byte-identical after restore (incl. CRLF + 0600 entries)" || { bad "HOME differs"; echo "$d" | head; }
[ "$(sha "$A/homeapp.desktop")" = "$ORIG_HOME" ] && ok "in-place entry restored byte-exact" || bad "homeapp sha"

echo "== guard"
rc=0; env -i PATH="$PATH" HOME="$H" LANG=C.UTF-8 HYPRBRO_ROOT="$ROOT" HYPRBRO_NO_LIVE=1 XDG_DATA_HOME="$T/elsewhere" \
    python3 "$FIT/toolkit/fitapply.py" launchers >/dev/null 2>&1 || rc=$?
[ "$rc" = 3 ] && ok "refuses a data home outside HOME (rc 3)" || bad "guard rc $rc"

echo "fit launchers: $pass passed, $fail failed"
[ "$fail" = 0 ]
