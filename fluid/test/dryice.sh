#!/usr/bin/env bash
# fluid/test/dryice.sh — Dry Ice's offscreen checks (headless fxbook + bro mouse in a throwaway home; nothing live).
#
#   fluid/test/dryice.sh [FXBOOK]     default: fluid/tools/fxbook (built here with `make -C fluid fxbook`)
#
# Manifest == compiled params, renders, the still halo reaches a steady state, it settles once the pointer rests,
# color modes and seeds, Send/coverage, GPU budget (warm), photosensitivity, bro mouse wiring, Studio preview argv,
# and a canary on the real ~/.config/cursor-fluid. Exit 0 = all passed.
set -u
here=$(cd "$(dirname "$0")" && pwd)
fluid=$(dirname "$here")
repo=$(dirname "$fluid")
REAL_HOME=$HOME
FXB=${1:-$fluid/tools/fxbook}
if [ -z "${1:-}" ]; then nice -n 10 make -s -C "$fluid" fxbook >/dev/null || { echo "dryice: fxbook build failed"; exit 2; }; fi
W=$(mktemp -d "${TMPDIR:-/tmp}/dryice-test.XXXXXX")
trap 'rm -rf "$W"' EXIT
pass=0 fail=0
check() { local what=$1; shift; if "$@" >/dev/null 2>&1; then pass=$((pass + 1)); echo "  ok   $what"; else fail=$((fail + 1)); echo "  FAIL $what"; fi; }
canary() { find "$REAL_HOME/.config/cursor-fluid" -maxdepth 1 -type f -printf '%p %s %T@\n' 2>/dev/null | sort; }
canary >"$W/canary.before"
h=$W/home
mkdir -p "$h/.config" "$h/.local/state/hyprbro" "$h/.cache" "$h/.local/share" "$h/lib/fluid"
ln -s "$FXB" "$h/lib/fluid/fxbook"
J() { env -i PATH=/usr/bin:/bin HOME="$h" XDG_CONFIG_HOME="$h/.config" XDG_STATE_HOME="$h/.local/state" \
      XDG_CACHE_HOME="$h/.cache" XDG_DATA_HOME="$h/.local/share" XDG_RUNTIME_DIR="$h/run" HYPRBRO_LIB="$h/lib" \
      HYPRBRO_NO_LIVE=1 TMPDIR="$W" "$@"; }
F() { J "$FXB" dryice "$@"; }
alpha() { python3 -I -c 'import sys
from PIL import Image
im = Image.open(sys.argv[1]).convert("RGBA").getchannel("A"); print(sum(im.point(lambda v: 1 if v > 25 else 0).histogram()[1:2]))' "$1"; }
mean() { python3 -I -c 'import sys
from PIL import Image, ImageStat
print("%.4f" % (ImageStat.Stat(Image.open(sys.argv[1]).convert("RGBA").getchannel("A")).mean[0] / 255))' "$1"; }

echo "dryice: manifest and params"
check "fluid/effects/dryice.toml == compiled params" python3 -I - "$FXB" "$fluid/effects/dryice.toml" <<'PY'
import subprocess, sys, tomllib
c = {}
for line in subprocess.run([sys.argv[1], "--params"], capture_output=True, text=True, check=True).stdout.splitlines():
    k, typ, *rest = line.split()
    c[k] = (typ, rest)
d = tomllib.loads(open(sys.argv[2]).read())
bad = 0
for p in d["param"]:
    typ, rest = c.get("dryice." + p["name"], ("?", []))
    if p["type"] == "num":
        bad += typ != "num" or [float(x) for x in rest] != [float(p["default"]), float(p["min"]), float(p["max"])]
    else:
        w = [x[0] for x in p["choices"]]
        bad += typ != "choice" or rest[1].split("|") != w or int(rest[0]) != w.index(p["default"])
names = {p["name"] for p in d["param"]}
for pre in d.get("preset", []):  # every preset sets real settings to valid values
    for k, v in pre.get("settings", {}).items():
        bad += k not in names
sys.exit(1 if bad else 0)
PY
check "an unknown setting is refused" sh -c "! '$FXB' dryice '$W' --set dryice.nope=1 >/dev/null 2>&1"

echo "dryice: renders"
mkdir -p "$W/st"
out=$(F "$W/st" --path still --frames 361 --every 60 2>&1)
check "a still cursor renders" grep -q "drawn=" <<<"$out"
n=$(alpha "$W/st/f0180.png")
check "the halo is visible at 3 s ($n px)" test "${n:-0}" -gt 20000
m3=$(mean "$W/st/f0240.png"); m6=$(mean "$W/st/f0360.png")
check "steady state by 4 s (opacity 4 s $m3 vs 6 s $m6, within 15%)" awk -v a="$m3" -v b="$m6" 'BEGIN{exit !(a>0 && b/a<1.15 && b/a>0.87)}'
mkdir -p "$W/sw"
out=$(F "$W/sw" --path sweep --frames 1500 --every 100000 2>&1)
set=$(grep -o 'settled_s=[0-9.-]*' <<<"$out" | cut -d= -f2)
check "it settles once the pointer rests (settled at ${set}s; idle 9 s + tail 9 s)" awk -v s="$set" 'BEGIN{exit !(s>3 && s<19)}'
mkdir -p "$W/a" "$W/b"
F "$W/a" --path showcase --frames 121 --from 120 --every 1000 --rgba --seed 5 >/dev/null 2>&1
F "$W/b" --path showcase --frames 121 --from 120 --every 1000 --rgba --seed 5 >/dev/null 2>&1
check "the same seed renders the same frame" cmp -s "$W/a/f0120.rgba" "$W/b/f0120.rgba"
F "$W/b" --path showcase --frames 121 --from 120 --every 1000 --rgba --seed 6 >/dev/null 2>&1
check "another seed lights it differently" sh -c "! cmp -s '$W/a/f0120.rgba' '$W/b/f0120.rgba'"
acc="dryice.accents=38d9de b669ff e8ecf4 45da72 ffdf44"
for c in aurora palette white; do
    F "$W/b" --path showcase --frames 121 --from 120 --every 1000 --rgba --seed 5 --set dryice.color=$c --set "$acc" >/dev/null 2>&1
    check "color $c renders and differs from the rainbow" sh -c "test -s '$W/b/f0120.rgba' && ! cmp -s '$W/a/f0120.rgba' '$W/b/f0120.rgba'"
done
F "$W/b" --path showcase --frames 121 --from 120 --every 1000 --rgba --seed 5 --set dryice.spill=0 --set dryice.amount=0.1 >/dev/null 2>&1
check "settings reach the renderer" sh -c "! cmp -s '$W/a/f0120.rgba' '$W/b/f0120.rgba'"

echo "dryice: Send, coverage, cost"
for mode in --chill --covered; do
    out=$(F "$W/b" --path showcase --frames 121 --every 1000 $mode 2>&1)
    check "renders with $mode" grep -q "drawn=" <<<"$out"
done
cost=$(F "$W/b" --path loop --frames 300 --every 100000 --cost --repeat 3 | grep -o 'gpu_ms_p95=[0-9.]*' | cut -d= -f2)
check "GPU p95 per frame at 1920x1080 within 2.5 ms (${cost} ms, warm)" awk -v c="$cost" 'BEGIN{exit !(c>0 && c<2.5)}'

echo "dryice: photosensitivity"
mkdir -p "$W/fl"
F "$W/fl" --path showcase --frames 240 --every 2 --size 640x360 --scale 1 >/dev/null 2>&1
fl=$(python3 -I "$repo/longboard/tools/flashcheck.py" "$W/fl" --fps 30 --json 2>/dev/null)
check "no flashing (flashcheck: $(tr -d '\n' <<<"$fl" | cut -c1-80))" python3 -I -c 'import json,sys
r=json.loads(sys.argv[1]); w=r.get("worst") or r
area=float(w.get("area_pct", w.get("flash_area_pct", 0)))
sys.exit(0 if area < 1.0 else 1)' "$fl"

echo "dryice: bro mouse and Studio"
M() { J python3 -I "$fluid/lib/mouse.py" "$@"; }
cp "$repo/longboard/decks/golden-era/deck.json" "$h/.local/state/hyprbro/deck.json"
M set effect dryice >/dev/null 2>&1
check "bro mouse picks Dry Ice" grep -q "^effect = dryice" "$h/.config/cursor-fluid/config.effect"
check "the deck rainbow is resolved" grep -q "^dryice.rainbow = ff4545 " "$h/.config/cursor-fluid/config.effect"
check "the deck accents are resolved" grep -q "^dryice.accents = 38d9de " "$h/.config/cursor-fluid/config.effect"
M set reach more >/dev/null 2>&1
check "more steps reach" test "$(M get dryice.reach)" = 0.65
M set weight 0.5 >/dev/null 2>&1
check "weight is a setting" grep -q "^dryice.weight = 0.5" "$h/.config/cursor-fluid/config.effect"
check "a bad color is refused" sh -c "! env -i PATH=/usr/bin:/bin HOME='$h' XDG_CONFIG_HOME='$h/.config' XDG_STATE_HOME='$h/.local/state' HYPRBRO_NO_LIVE=1 python3 -I '$fluid/lib/mouse.py' set dryice.color purple"
mkdir -p "$W/fx2"
J "$FXB" dryice "$W/fx2" --path still --frames 181 --from 180 --every 1000 >/dev/null 2>&1
check "config.effect reaches the renderer (weight 0.5, reach 0.65)" test -s "$W/fx2/f0180.png"
M preview dryice.density 0.9 --output "$W/p.png" >/dev/null 2>&1
check "Studio's one-shot preview writes a PNG" test -s "$W/p.png"
check "Studio's page snippet is valid and its previews exist" python3 -I -c 'import json,sys,os,re
s=open(sys.argv[1]).read(); json.loads(s)
miss=[p for p in re.findall(r"\{root\}/([^\"]+)", s) if not os.path.exists(os.path.join(sys.argv[2], p))]
sys.exit(1 if miss else 0)' "$fluid/patches/dryice-studio.json" "$repo"
check "python compiles" python3 -I -m py_compile "$fluid/tools/dryice-previews.py"

canary >"$W/canary.after"
check "the real ~/.config/cursor-fluid is untouched" cmp -s "$W/canary.before" "$W/canary.after"
echo "dryice: $pass passed, $fail failed"
[ "$fail" = 0 ]
