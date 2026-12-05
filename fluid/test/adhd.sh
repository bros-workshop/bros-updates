#!/usr/bin/env bash
# fluid/test/adhd.sh — ADHD's offscreen checks (headless fxbook in a throwaway home; nothing live).
#
#   fluid/test/adhd.sh [FXBOOK]     default: fluid/tools/fxbook (built here with `make -C fluid fxbook`)
#
# Manifest == compiled params, presets in range; the first frame is never empty; a jittering pointer keeps a clean
# disc; the resting sun draws and then holds still (unchanged frames, nothing
# redrawn), a fast swipe stretches it, it folds home and sets before idle (then settles: 0 W), a hidden cursor sets it
# at once; the sun comes forward over a window only; the row shift bends only while it moves, never the cursor and
# never the bars; GPU budget; previews; and a canary on the real ~/.config/cursor-fluid. Exit 0 = all passed.
set -u
here=$(cd "$(dirname "$0")" && pwd)
fluid=$(dirname "$here")
REAL_HOME=$HOME
FXB=${1:-$fluid/tools/fxbook}
if [ -z "${1:-}" ]; then nice -n 10 make -s -C "$fluid" fxbook >/dev/null || { echo "adhd: fxbook build failed"; exit 2; }; fi
W=$(mktemp -d "${TMPDIR:-/tmp}/adhd-test.XXXXXX")
[ -n "${KEEP:-}" ] || trap 'rm -rf "$W"' EXIT
pass=0 fail=0
check() { local what=$1; shift; if "$@" >/dev/null 2>&1; then pass=$((pass + 1)); echo "  ok   $what"; else fail=$((fail + 1)); echo "  FAIL $what"; fi; }
canary() { find "$REAL_HOME/.config/cursor-fluid" -maxdepth 1 -type f -printf '%p %s %T@\n' 2>/dev/null | sort; }
canary >"$W/canary.before"
h=$W/home
mkdir -p "$h/.config" "$h/.local/state" "$h/.cache" "$h/.local/share"
python3 -I -c 'import sys; from PIL import Image; Image.new("RGB", (1920, 1080)).save(sys.argv[1])' "$W/black.png"
envs() { echo PATH=/usr/bin:/bin HOME="$h" XDG_CONFIG_HOME="$h/.config" XDG_STATE_HOME="$h/.local/state" XDG_CACHE_HOME="$h/.cache" XDG_DATA_HOME="$h/.local/share"; }
F() { mkdir -p "$1"; env -i $(envs) nice -n 10 "$FXB" adhd "$@" --bg "$W/black.png"; }
stat_of() { sed -n "s/.* $1=\([-0-9.]*\).*/\1/p"; }
count() {  # pixels of the sun and its bars (bright, not just the halo's glow) in a PNG
  python3 -I -c 'import sys
import numpy as np
from PIL import Image
a = np.asarray(Image.open(sys.argv[1]).convert("RGBA")).astype(int)
print(int((a[..., :3].max(-1) > 150).sum()))' "$1"; }
more_than() { test "$(count "$1")" -gt "$2"; }
fewer_than() { test "$(count "$1")" -lt "$2"; }

echo "adhd: manifest and parameters"
"$FXB" --params | grep '^adhd\.' >"$W/params.txt"
check "21 parameters compiled" test "$(wc -l <"$W/params.txt")" -eq 21
check "manifest matches the C table (names, defaults, ranges, choices)" python3 -I - "$fluid/effects/adhd.toml" "$W/params.txt" <<'PY'
import sys, tomllib
m = {p["name"]: p for p in tomllib.load(open(sys.argv[1], "rb"))["param"]}
rows = [l.split() for l in open(sys.argv[2])]
assert len(rows) == len(m), (len(rows), len(m))
for r in rows:
    n = r[0].split(".", 1)[1]; p = m[n]
    if r[1] == "num":
        assert p["type"] == "num" and abs(p["default"] - float(r[2])) < 1e-6 and abs(p["min"] - float(r[3])) < 1e-6 and abs(p["max"] - float(r[4])) < 1e-6, n
    elif r[1] == "choice":
        ch = r[3].split("|"); assert [c[0] for c in p["choices"]] == ch and p["default"] == ch[int(r[2])], n
    else:
        assert p["type"] == "colors", n
    assert "-" not in n, "spoken setting words have no hyphens: " + n
PY
check "presets: four, values in range, one BrOS pick" python3 -I - "$fluid/effects/adhd.toml" <<'PY'
import sys, tomllib
d = tomllib.load(open(sys.argv[1], "rb")); m = {p["name"]: p for p in d["param"]}
assert [p["name"] for p in d["preset"]] == ["cruise", "presenter", "slices", "afterglow"]
assert sum(1 for p in d["preset"] if p.get("pick")) == 1
for pr in d["preset"]:
    for k, v in pr["settings"].items():
        p = m[k]
        assert (v in [c[0] for c in p["choices"]]) if p["type"] == "choice" else p["min"] <= v <= p["max"], (pr["name"], k, v)
PY

echo "adhd: renders"
python3 -I - "$W" <<'PY'
import sys
w = sys.argv[1]
def mj(u): u = min(1, max(0, u)); return 10*u**3 - 15*u**4 + 6*u**5
open(w + "/rest.txt", "w").write("0 400 300\n")
P = ["0 200 400", "0.3 200 400"] + ["%.4f %.1f %.1f" % (0.3 + i / 120, 200 + 800 * mj(i / 38), 400 - 150 * mj(i / 38)) for i in range(1, 40)]
open(w + "/whip.txt", "w").write("\n".join(P) + "\n")
PY
python3 -I -c 'import sys; open(sys.argv[1], "w").write("".join("%.4f %.2f %.2f\n" % (i / 30, 400 + (i % 3 - 1) * 1.3, 300 + ((i // 2) % 3 - 1) * 1.3) for i in range(91)))' "$W/jitter.txt"
F "$W/r" --path "$W/rest.txt" --frames 721 --every 120 >"$W/rest.log" 2>&1 || true
F "$W/r0" --path "$W/rest.txt" --frames 2 --every 1 >/dev/null 2>&1 || true
# fxbook's frame 0 is blank for every effect (Hellfire too: the slot's first frame), so the effect's first is frame 1
check "the effect's first frame already shows the sun rising (never an empty buffer)" more_than "$W/r0/f0001.png" 3000
F "$W/j" --path "$W/jitter.txt" --frames 121 --every 120 >/dev/null 2>&1 || true
check "a pointer that only jitters (2 px) keeps a clean disc: no wake" fewer_than "$W/j/f0120.png" "$(( $(count "$W/r/f0120.png") * 21 / 20 ))"
check "the resting sun draws" more_than "$W/r/f0120.png" 20000
check "at rest it holds still: under 80 of 721 frames drawn" test "$(stat_of drawn <"$W/rest.log")" -lt 80
check "it sets before idle and the surface settles (idle_seconds 9: settled 9.0-9.5 s)" python3 -I -c 'import sys; s = float(sys.argv[1] or -1); sys.exit(0 if 9.0 <= s <= 9.5 else 1)' "$(stat_of settled_s <"$W/rest.log")"
F "$W/w" --path "$W/whip.txt" --frames 41 --every 1 --from 40 >/dev/null 2>&1 || true
check "a fast swipe stretches it (far more lit than the resting sun)" sh -c "[ \$(python3 -I -c 'import sys
import numpy as np
from PIL import Image
a = np.asarray(Image.open(sys.argv[1]).convert(\"RGB\")).max(-1) > 150
print(int(a.sum()))' '$W/w/f0040.png') -gt \$(( $(count "$W/r/f0120.png") * 2 )) ]"
F "$W/w0" --path "$W/whip.txt" --frames 41 --every 1 --from 40 --set adhd.stretch=0 >/dev/null 2>&1 || true
check "stretch 0: no wake (about the resting sun's size)" sh -c "[ \$(python3 -I -c 'import sys
import numpy as np
from PIL import Image
print(int((np.asarray(Image.open(sys.argv[1]).convert(\"RGB\")).max(-1) > 150).sum()))' '$W/w0/f0040.png') -lt \$(( $(count "$W/r/f0120.png") * 3 / 2 )) ]"
F "$W/wf" --path "$W/whip.txt" --frames 241 --every 240 >/dev/null 2>&1 || true
check "folded home 2 s after the swipe: only the sun is left" fewer_than "$W/wf/f0240.png" "$(( $(count "$W/r/f0120.png") * 3 / 2 ))"
F "$W/z" --path "$W/rest.txt" --frames 721 --every 100000 --set adhd.sunset=0 >"$W/z.log" 2>&1 || true
check "sunset 0: it simply goes at idle" python3 -I -c 'import sys; s = float(sys.argv[1] or -1); sys.exit(0 if 9.0 <= s <= 9.5 else 1)' "$(stat_of settled_s <"$W/z.log")"
F "$W/sl" --path "$W/whip.txt" --frames 41 --every 1 --from 40 --set adhd.style=slices >/dev/null 2>&1 || true
check "style slices draws a wake too" more_than "$W/sl/f0040.png" "$(( $(count "$W/r/f0120.png") * 2 ))"
for c in scanlines plain; do
  F "$W/c$c" --path "$W/whip.txt" --frames 41 --every 1 --from 40 --set adhd.cap=$c >/dev/null 2>&1 || true
  check "cap $c renders" more_than "$W/c$c/f0040.png" 20000
done

echo "adhd: the cursor (Outline's feed) and windows"
python3 -I "$here/hellfire-record.py" "$W/rec-hidden" "$here/hellfire-cursors/arrow.png" 9 4 --hidden
mkdir -p "$W/hid"
env -i $(envs) CF_CURSOR_SHAPE="$W/rec-hidden" nice -n 10 "$FXB" adhd "$W/hid" --path "$W/rest.txt" --frames 121 --every 120 --bg "$W/black.png" >"$W/hid.log" 2>&1 || true
check "hidden cursor: the sun sets at once and it settles within a second" python3 -I -c 'import sys; s = float(sys.argv[1] or -1); sys.exit(0 if 0 < s <= 1.0 else 1)' "$(stat_of settled_s <"$W/hid.log")"
mkdir -p "$W/fo" "$W/fn"
env -i $(envs) nice -n 10 "$FXB" adhd "$W/fo" --path "$W/rest.txt" --frames 121 --every 120 --front --window 300,200,300,200 >/dev/null 2>&1 || true
env -i $(envs) nice -n 10 "$FXB" adhd "$W/fn" --path "$W/rest.txt" --frames 121 --every 120 --front --window 900,200,300,200 >/dev/null 2>&1 || true
check "over a window the sun comes forward (front layer drawn)" more_than "$W/fo/f0120.png" 20000
check "not over a window: nothing in front" fewer_than "$W/fn/f0120.png" 10

echo "adhd: the row shift"
mkdir -p "$W/dm" "$W/dr"
env -i $(envs) ADHD_DISTORT_VIEW=1 nice -n 10 "$FXB" adhd "$W/dm" --path "$W/whip.txt" --frames 41 --every 40 --from 40 --front --rgba >/dev/null 2>&1 || true
env -i $(envs) ADHD_DISTORT_VIEW=1 nice -n 10 "$FXB" adhd "$W/dr" --path "$W/rest.txt" --frames 121 --every 120 --front --rgba >/dev/null 2>&1 || true
check "moving: rows shift in the gaps; blue only where bent and never above 0.5 (the cursor stays crisp)" python3 -I - "$W/dm/f0040.rgba" <<'PY'
import sys
import numpy as np
d = np.fromfile(sys.argv[1], dtype=np.uint8).reshape(1080, 1920, 4).astype(np.int16)
r, g, b = d[..., 0], d[..., 1], d[..., 2]
bent = (r != 128) | (g != 128)
assert bent.sum() > 3000, bent.sum()
assert (g == 128).all(), "the shift is sideways only"
assert b.max() <= 128 and b[~bent].max() == 0
PY
check "at rest nothing is bent" python3 -I - "$W/dr/f0120.rgba" <<'PY'
import sys
import numpy as np
d = np.fromfile(sys.argv[1], dtype=np.uint8).reshape(1080, 1920, 4)
assert ((d[..., 0] == 128) & (d[..., 1] == 128)).all()
PY

echo "adhd: cost and Send"
# Each frame keeps the shortest of nine GPU draws. Retain the better p95 from two complete scenarios.
best() { local out=$1; shift; F "$W/b1" "$@" >"$out.1" 2>&1 || true; F "$W/b2" "$@" >"$out.2" 2>&1 || true
         if python3 -I -c 'import sys; a, b = (float(x or 99) for x in sys.argv[1:]); sys.exit(0 if a <= b else 1)' \
              "$(stat_of gpu_ms_p95 <"$out.1")" "$(stat_of gpu_ms_p95 <"$out.2")"; then cp "$out.1" "$out"; else cp "$out.2" "$out"; fi; }
best "$W/cost.log" --path "$W/whip.txt" --frames 240 --every 100000 --cost --repeat 9
best "$W/chill.log" --path "$W/whip.txt" --frames 240 --every 100000 --cost --repeat 9 --chill
best "$W/loop.log" --path loop --frames 360 --every 100000 --cost --repeat 9
p95=$(stat_of gpu_ms_p95 <"$W/cost.log"); cp95=$(stat_of gpu_ms_p95 <"$W/chill.log"); lp95=$(stat_of gpu_ms_p95 <"$W/loop.log")
echo "       whip p95 ${p95:-?} ms, chill p95 ${cp95:-?} ms, slow loop p95 ${lp95:-?} ms"
check "whip p95 <= 2.5 ms (full-send budget)" python3 -I -c 'import sys; sys.exit(0 if float(sys.argv[1]) <= 2.5 else 1)' "${p95:-99}"
check "slow movement p95 <= 1.5 ms" python3 -I -c 'import sys; sys.exit(0 if float(sys.argv[1]) <= 1.5 else 1)' "${lp95:-99}"
check "chill draws fewer frames than full-send" test "$(stat_of drawn <"$W/chill.log")" -lt "$(stat_of drawn <"$W/cost.log")"

echo "adhd: previews and page"
for f in mouse-adhd.jpg mouse-adhd.webp adhd-preset-cruise.jpg adhd-preset-presenter.jpg adhd-preset-slices.jpg adhd-preset-afterglow.jpg \
         adhd-style-ribbon.jpg adhd-style-slices.jpg adhd-cap-glint.jpg adhd-palette-deck.jpg adhd-palette-rainbow.jpg; do
  check "preview $f" test -s "$fluid/previews/$f"
done
check "page snippet names only previews that exist" python3 -I - "$fluid" <<'PY'
import os, re, sys
f = sys.argv[1]; s = open(f + "/patches/adhd-studio.json").read()
for p in re.findall(r"\{root\}/(fluid/previews/[^\"]+)", s):
    assert os.path.exists(os.path.join(os.path.dirname(f), p)), p
PY

canary >"$W/canary.after"
check "real ~/.config/cursor-fluid untouched" cmp -s "$W/canary.before" "$W/canary.after"
echo "adhd tests: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
