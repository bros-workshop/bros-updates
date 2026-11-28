#!/usr/bin/env bash
# fit/tests/dolphin.sh — Dolphin with the Fit (folders v5, live folder previews, HyprBro colors) inside a
# NESTED Hyprland, throwaway HOME, headless 1920x1080@1.5 output. Same safety model as tests/nested.sh:
# env -i everywhere, apps in dbus-run-session with keyfile GSettings, real-home canary before/after.
#
#   tests/dolphin.sh            -> fit/tests/out/dolphin/*.png
# Scenes: dark deck at preview sizes 96/160/256, light deck at 160, and a liveness check (a new photo is
# dropped into ~/Pictures while Dolphin shows ~).
set -uo pipefail
FIT="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(dirname "$FIT")"
OUT="$FIT/tests/out/dolphin"
T="${TMPDIR:-$HOME/.cache/hyprbro/tmp/fit}/dolphin"
rm -rf "$OUT" "$T"; mkdir -p "$OUT" "$T/home/.config" "$T/tmp"
H="$T/home"
# shellcheck source=canary.sh
. "$FIT/tests/canary.sh"
CANARY=$(fit_canary)
NPID="" NSIG="" NSOCK=""
CLIENTS=()
log() { printf '[%(%H:%M:%S)T] %s\n' -1 "$*"; }
command -v dolphin >/dev/null || { log "dolphin not installed"; exit 2; }
LIVE_SIG=${HYPRLAND_INSTANCE_SIGNATURE:-}
if [ -n "$LIVE_SIG" ] && hyprctl -i "$LIVE_SIG" clients -j 2>/dev/null | grep -q '"class": "steam_app_'; then
    log "a Steam game is running - not starting a nested Hyprland"; exit 3
fi

# ---- 1. throwaway HOME with generated sample files and default desktop settings
mkdir -p "$H/.local/share" "$H/.config/uwsm" && : >"$H/.config/uwsm/env"
cat >"$H/.config/user-dirs.dirs" <<'EOF'
XDG_DESKTOP_DIR="$HOME/Desktop"
XDG_DOCUMENTS_DIR="$HOME/Documents"
XDG_DOWNLOAD_DIR="$HOME/Downloads"
XDG_MUSIC_DIR="$HOME/Music"
XDG_PICTURES_DIR="$HOME/Pictures"
XDG_VIDEOS_DIR="$HOME/Videos"
XDG_TEMPLATES_DIR="$HOME/Templates"
XDG_PUBLICSHARE_DIR="$HOME/Public"
EOF
python3 - "$H" <<'EOF'
import os, sys, zipfile
from PIL import Image, ImageDraw
H = sys.argv[1]
for d in ("Desktop", "Documents", "Downloads", "Music", "Pictures", "Videos", "Templates", "Public", "Projects/hyprbro/src",
          "Empty", "Wallpapers"):
    os.makedirs(os.path.join(H, d), exist_ok=True)
rb = [(255, 69, 69), (255, 146, 43), (255, 223, 68), (69, 218, 114), (56, 217, 222), (81, 133, 255), (182, 105, 255)]
def art(path, k, w=900, h=600):
    im = Image.new("RGB", (w, h), (12, 14, 22)); d = ImageDraw.Draw(im)
    for i in range(14):
        c = rb[(i + k) % 7]
        d.polygon([(i * 70 - 200, h), (i * 70 + 40, 0), (i * 70 + 110, 0), (i * 70 - 130, h)], fill=c)
    d.ellipse((w * 0.55, h * 0.15, w * 0.85, h * 0.6), fill=rb[(k + 3) % 7])
    im.save(path)
for k in range(5):
    art(os.path.join(H, "Pictures", "shot-%02d.jpg" % k), k)
for k in range(3):
    art(os.path.join(H, "Wallpapers", "deck-%d.png" % k), k + 2, 1600, 900)
for n, t in (("notes.txt", "hyprbro notes\n" * 30), ("todo.md", "# todo\n- send it\n" * 10), ("budget.csv", "a,b\n1,2\n" * 20)):
    open(os.path.join(H, "Documents", n), "w").write(t)
art(os.path.join(H, "Downloads", "screenshot.png"), 5, 800, 500)
with zipfile.ZipFile(os.path.join(H, "Downloads", "pack.zip"), "w") as z:
    z.writestr("a.txt", "x")
open(os.path.join(H, "Downloads", "installer.sh"), "w").write("#!/bin/sh\necho hi\n")
for n in ("track01.mp3", "track02.flac"):
    open(os.path.join(H, "Music", n), "wb").write(b"\0" * 2048)
open(os.path.join(H, "Projects", "hyprbro", "README.md"), "w").write("# hyprbro\n" * 20)
open(os.path.join(H, "Projects", "hyprbro", "src", "main.py"), "w").write("print('bro')\n")
EOF
magick -size 620x877 xc:'#f4f6fb' -fill '#202430' -pointsize 46 -annotate +60+120 'HyprBro' \
    -fill '#38d9de' -draw 'rectangle 60,160 560,176' "$H/Documents/manual.pdf" 2>/dev/null || true

henv=(env -i PATH="$PATH" HOME="$H" LANG="${LANG:-C.UTF-8}" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" TMPDIR="$T/tmp"
      HYPRBRO_ROOT="$ROOT" HYPRBRO_NO_LIVE=1 GSETTINGS_BACKEND=keyfile HYPRBRO_DECK="$T/deck.json")
log "installing the Fit into $H"
"${henv[@]}" "$FIT/hooks/install" >"$OUT/install.log" 2>&1 || { log "install failed"; tail "$OUT/install.log"; exit 1; }
PLUG="$H/.local/lib/hyprbro/fit/plugins"
[ -f "$PLUG/kf6/thumbcreator/hyprbrofolderthumbnail.so" ] || { log "plugin not built"; tail "$OUT/install.log"; exit 1; }
grep -E '^Plugins=|^ColorScheme=' "$H/.config/dolphinrc" >"$OUT/dolphinrc-keys.txt"
# icon view with previews everywhere
mkdir -p "$H/.local/share/dolphin/view_properties/global"
printf '[Dolphin]\nPreviewsShown=true\nViewMode=0\nVersion=4\n' >"$H/.local/share/dolphin/view_properties/global/.directory"
python3 - "$H/.config/dolphinrc" <<'EOF'
import sys
p = sys.argv[1]
s = open(p).read()
if "[General]" in s:
    s = s.replace("[General]", "[General]\nGlobalViewProps=true\nShowFullPath=true\nRememberOpenedTabs=false", 1)
else:
    s += "\n[General]\nGlobalViewProps=true\nRememberOpenedTabs=false\n"
open(p, "w").write(s)
EOF
set_size() {   # icon-view preview size for the next Dolphin start
    python3 - "$H/.config/dolphinrc" "$1" <<'EOF'
import re, sys
p, n = sys.argv[1], sys.argv[2]
s = open(p).read()
s = re.sub(r"\n\[IconsMode\]\n(?:[^\[\n].*\n?)*", "\n", s)
s = s.rstrip("\n") + "\n\n[IconsMode]\nIconSize=%s\nPreviewSize=%s\n" % (n, n)
open(p, "w").write(s)
EOF
}

# ---- 2. nested Hyprland
stop_nested() {
    for p in "${CLIENTS[@]}"; do pkill -P "$p" 2>/dev/null; kill "$p" 2>/dev/null; done
    CLIENTS=()
    [ -n "$NPID" ] || return 0
    if kill -0 "$NPID" 2>/dev/null; then
        [ -n "$NSIG" ] && hyprctl -i "$NSIG" dispatch 'hl.dsp.exit()' >/dev/null 2>&1
        for _ in $(seq 1 30); do kill -0 "$NPID" 2>/dev/null || break; sleep 0.1; done
        kill -0 "$NPID" 2>/dev/null && kill "$NPID"
        sleep 0.5; kill -0 "$NPID" 2>/dev/null && kill -9 "$NPID"
    fi
    NPID=""
}
trap stop_nested EXIT
hc() { hyprctl -i "$NSIG" "$@"; }
dsp() { hyprctl -i "$NSIG" dispatch "$1" >/dev/null; }
before=$(hyprctl instances -j | python3 -c 'import json,sys; print(" ".join(i["instance"] for i in json.load(sys.stdin)))')
read -r CTHEME CSIZE _a _s _y < <("${henv[@]}" python3 "$FIT/toolkit/fitapply.py" cursor-theme)
env -u DISPLAY -u HYPRLAND_INSTANCE_SIGNATURE HOME="$H" XDG_CONFIG_HOME="$H/.config" XDG_DATA_HOME="$H/.local/share" \
    XDG_STATE_HOME="$H/.local/state" XDG_CACHE_HOME="$H/.cache" HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 \
    GSETTINGS_BACKEND=keyfile HYPRCURSOR_THEME="$CTHEME" HYPRCURSOR_SIZE="$CSIZE" \
    Hyprland -c "$FIT/tests/nested.lua" >"$OUT/hyprland.stdout" 2>&1 &
NPID=$!
for _ in $(seq 1 100); do
    read -r NSIG NSOCK < <(hyprctl instances -j 2>/dev/null | python3 -c "
import json,sys
before=set('$before'.split())
for i in json.load(sys.stdin):
    if i['pid']==$NPID and i['instance'] not in before: print(i['instance'], i['wl_socket'])" 2>/dev/null) || true
    [ -n "$NSIG" ] && [ -n "$NSOCK" ] && break
    kill -0 "$NPID" 2>/dev/null || { log "nested Hyprland died"; exit 1; }
    sleep 0.1
done
[ -n "$NSIG" ] || { log "nested instance never appeared"; exit 1; }
for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor" && break; sleep 0.1; done
hc output create headless FIT >/dev/null
for _ in $(seq 1 50); do hc monitors 2>/dev/null | grep -q "^Monitor FIT" && break; sleep 0.1; done
dsp 'hl.dsp.focus({ monitor = "FIT" })'
dsp 'hl.dsp.cursor.move({ x = 4900, y = 1000 })'
log "nested pid $NPID sig $NSIG"

dolphin_shot() { # name size [path]
    set_size "$2"
    env -i PATH="$PATH" HOME="$H" LANG="${LANG:-C.UTF-8}" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" WAYLAND_DISPLAY="$NSOCK" \
        QT_QPA_PLATFORM=wayland QT_QPA_PLATFORMTHEME=qt6ct QT_PLUGIN_PATH="$PLUG" GSETTINGS_BACKEND=keyfile \
        XCURSOR_THEME="$CTHEME" XCURSOR_SIZE="$CSIZE" dbus-run-session -- dolphin --new-window "${3:-$H}" \
        >>"$OUT/dolphin.log" 2>&1 &
    CLIENTS+=($!)
    for _ in $(seq 1 100); do hc clients 2>/dev/null | grep -q "class: org.kde.dolphin" && break; sleep 0.1; done
    if [ -z "${PANELS_DONE:-}" ]; then   # first start in a fresh HOME: hide terminal (F4) + folder tree (F7)
        sleep 1.5
        for k in F4 F7; do dsp "hl.dsp.send_shortcut({ mods = \"\", key = \"$k\", window = \"class:org.kde.dolphin\" })"; sleep 0.4; done
        PANELS_DONE=1
    fi
    sleep "${WAIT:-6}"   # previews render asynchronously
    WAYLAND_DISPLAY="$NSOCK" grim -o FIT "$OUT/$1.png"
}
key() { dsp "hl.dsp.send_shortcut({ mods = \"${2:-}\", key = \"$1\", window = \"class:org.kde.dolphin\" })"; }
close_dolphin() {
    local a
    for a in $(hc clients -j | python3 -c 'import json,sys; print(" ".join(c["address"] for c in json.load(sys.stdin)))'); do
        dsp "hl.dsp.window.close({ window = \"address:$a\" })"
    done
    sleep 1.0
    for p in "${CLIENTS[@]}"; do pkill -P "$p" 2>/dev/null; kill "$p" 2>/dev/null; done
    CLIENTS=(); sleep 0.3
}

# ---- 3. scenes
for sz in 96 160 256; do dolphin_shot "dark-home-$sz" "$sz"; close_dolphin; done
dolphin_shot dark-small-48 48; close_dolphin
dolphin_shot dark-pictures-256 256 "$H/Wallpapers"; close_dolphin
# liveness: Dolphin shows ~, a new picture lands in ~/Pictures, wait, shoot again (no restart)
set_size 160
WAIT=6 dolphin_shot live-before 160
python3 - "$H/Pictures/zz-new.png" <<'EOF'
import sys
from PIL import Image, ImageDraw
im = Image.new("RGB", (800, 800), (255, 255, 255)); d = ImageDraw.Draw(im)
d.rectangle((60, 60, 740, 740), fill=(255, 0, 170)); d.text((100, 380), "NEW", fill=(255, 255, 255))
im.save(sys.argv[1])
EOF
touch "$H/Pictures/zz-new.png"
sleep 8
WAYLAND_DISPLAY="$NSOCK" grim -o FIT "$OUT/live-after-8s.png"
key F5; sleep 5
WAYLAND_DISPLAY="$NSOCK" grim -o FIT "$OUT/live-after-f5.png"
close_dolphin
WAIT=6 dolphin_shot live-after-reopen 160
close_dolphin
# light deck
python3 - "$T/deck.json" <<'EOF'
import json, sys
json.dump({"name": "light-test", "fit": {"color_scheme": "light"},
           "palette": {"bg": "#e9edf5", "surface": "#f6f8fc", "fg": "#141824", "muted": "#5c6478", "accent": "#0f9fb0",
                       "accent2": "#8b3fe0"}}, open(sys.argv[1], "w"))
EOF
"${henv[@]}" "$FIT/hooks/deck" "$T/deck.json" >>"$OUT/install.log" 2>&1
dolphin_shot light-home-160 160; close_dolphin
stop_nested
trap - EXIT
[ "$(fit_canary)" = "$CANARY" ] && log "real ~/.config untouched (canary)" || log "WARNING: REAL HOME CHANGED during the test"
log "shots in $OUT"
ls "$OUT"/*.png
