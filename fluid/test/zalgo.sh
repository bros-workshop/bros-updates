#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# fluid/test/zalgo.sh — Zalgo's offscreen checks (headless fxbook in a throwaway home; nothing live).
#
#   fluid/test/zalgo.sh [FXBOOK]     default: fluid/tools/fxbook (built here with `make -C fluid fxbook`)
#
# Manifest == compiled params, presets in range; the pass buffers (ZALGO_VIEW=distort|glitch, raw RGBA, exactly what
# Outline's plugin receives) are neutral outside the reach, carry only legal mode/op/arg bytes, smooth where they
# should be; the resting sequence turns, winds down, shimmers and settles to nothing on time at its own frame rates;
# the ring and the orbit; a hidden cursor fades it; GPU budget.
# Exit 0 = all passed.
set -u
here=$(cd "$(dirname "$0")" && pwd)
fluid=$(dirname "$here")
FXB=${1:-$fluid/tools/fxbook}
if [ -z "${1:-}" ]; then nice -n 10 make -s -C "$fluid" fxbook >/dev/null || { echo "zalgo: fxbook build failed"; exit 2; }; fi
W=$(mktemp -d "${TMPDIR:-/tmp}/zalgo-test.XXXXXX")
[ -n "${KEEP:-}" ] || trap 'rm -rf "$W"' EXIT
pass=0 fail=0
check() { local what=$1; shift; if "$@" >/dev/null 2>&1; then pass=$((pass + 1)); echo "  ok   $what"; else fail=$((fail + 1)); echo "  FAIL $what"; fi; }
h=$W/home
mkdir -p "$h/.config" "$h/.local/state" "$h/.cache" "$h/.local/share"
F() { local view=$1 out=$2; shift 2; mkdir -p "$out"; env -i PATH=/usr/bin:/bin HOME="$h" XDG_CONFIG_HOME="$h/.config" XDG_STATE_HOME="$h/.local/state" \
      XDG_CACHE_HOME="$h/.cache" XDG_DATA_HOME="$h/.local/share" ZALGO_VIEW="$view" ${REC:+CF_CURSOR_SHAPE=$REC} nice -n 10 "$FXB" zalgo "$out" "$@"; }
stat_of() { sed -n "s/.* $1=\([-0-9.]*\).*/\1/p"; }
PY() { python3 -I - "$@"; }

echo "zalgo: manifest and parameters"
"$FXB" --params | grep '^zalgo\.' >"$W/params.txt"
check "26 parameters compiled" test "$(wc -l <"$W/params.txt")" -eq 26
check "manifest matches the C table (names, defaults, ranges, choices)" PY "$fluid/effects/zalgo.toml" "$W/params.txt" <<'EOF'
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
    assert "-" not in n, "setting words are spoken: no hyphens (%s)" % n
EOF
check "presets: four, values in range, one BrOS pick" PY "$fluid/effects/zalgo.toml" <<'EOF'
import sys, tomllib
d = tomllib.load(open(sys.argv[1], "rb")); m = {p["name"]: p for p in d["param"]}
assert [p["name"] for p in d["preset"]] == ["elegant", "zalgo", "max", "steady"]
assert sum(1 for p in d["preset"] if p.get("pick")) == 1
for pr in d["preset"]:
    for k, v in pr["settings"].items():
        p = m[k]
        assert (v in [c[0] for c in p["choices"]]) if p["type"] == "choice" else p["min"] <= v <= p["max"], (pr["name"], k, v)
EOF

echo "zalgo: the pass buffers"
printf '0 400 300\n0.3 420 310\n' >"$W/rest.txt"
python3 -I -c 'import math
print("".join("%.4f %.1f %.1f\n" % (i / 60, 200 + 800 * (i / 18) ** 2 * (3 - 2 * i / 18), 300 + 60 * math.sin(i / 18 * 3)) for i in range(19)))' >"$W/whip.txt"
for v in distort glitch; do F $v "$W/r-$v" --path "$W/rest.txt" --frames 601 --every 600 --rgba >/dev/null 2>&1 || true; done
F glitch "$W/rr" --path "$W/rest.txt" --frames 601 --every 600 --rgba --set zalgo.planes=rgb >/dev/null 2>&1 || true
F distort "$W/rc" --path "$W/rest.txt" --frames 601 --every 600 --rgba --set zalgo.glitch_cursor=off >/dev/null 2>&1 || true
for v in distort glitch; do F $v "$W/rq-$v" --path "$W/rest.txt" --frames 601 --every 600 --rgba --set zalgo.reduce_flashing=on >/dev/null 2>&1 || true; done
check "at rest (10 s): the field is there, and exactly neutral beyond the reach" PY "$W/r-distort/f0600.rgba" "$W/r-glitch/f0600.rgba" <<'EOF'
import sys
import numpy as np
D = np.fromfile(sys.argv[1], np.uint8).reshape(1080, 1920, 4).astype(int); X = np.fromfile(sys.argv[2], np.uint8).reshape(1080, 1920, 4).astype(int)
yy, xx = np.mgrid[0:1080, 0:1920]; d = np.hypot(xx - 420 * 1.5, yy - 310 * 1.5)
act = (D[..., 0] != 128) | (D[..., 1] != 128) | (X[..., 0] != 128) | (X[..., 1] != 128) | (X[..., 2] != 0)
assert act.sum() > 20000, act.sum()
far = d > (576 + 2) * 1.5
assert not act[far].any()
assert not ((d > 230 * 1.5) & act).any(), "the resting field reaches beyond its box"
EOF
check "glitch bytes are legal (mode 0-2, op 0-5, arg 0-3), theme planes by default, rgb when asked" PY "$W/r-glitch/f0600.rgba" "$W/rr/f0600.rgba" <<'EOF'
import sys
import numpy as np
for f, rgb in ((sys.argv[1], 0), (sys.argv[2], 1)):
    X = np.fromfile(f, np.uint8).reshape(1080, 1920, 4).astype(int); b = X[..., 2]
    act = (X[..., 0] != 128) | (X[..., 1] != 128) | (b != 0)
    assert act.sum() > 20000
    assert ((b[act] & 3) <= 2).all() and (((b[act] >> 2) & 7) <= 5).all()
    assert (((b[act] >> 5) & 1) == rgb).all(), f
EOF
check "who bends: 1 (the cursor glitches too) by default, 0.5 with glitch_cursor off, 0 where nothing is bent" PY "$W/r-distort/f0600.rgba" "$W/rc/f0600.rgba" <<'EOF'
import sys
import numpy as np
for f, want in ((sys.argv[1], 255), (sys.argv[2], 128)):
    D = np.fromfile(f, np.uint8).reshape(1080, 1920, 4).astype(int)
    neutral = (D[..., 0] == 128) & (D[..., 1] == 128)
    vals = set(np.unique(D[..., 2][~neutral]).tolist())
    assert vals <= {0, want}, (f, vals)
EOF
check "reduce flashing at rest: smooth sampling only (mode 0, no tears), offsets never step" PY "$W/rq-distort/f0600.rgba" "$W/rq-glitch/f0600.rgba" <<'EOF'
import sys
import numpy as np
D = np.fromfile(sys.argv[1], np.uint8).reshape(1080, 1920, 4).astype(int); X = np.fromfile(sys.argv[2], np.uint8).reshape(1080, 1920, 4).astype(int)
act = (X[..., 0] != 128) | (X[..., 1] != 128) | (X[..., 2] != 0)
assert ((X[..., 2][act] & 3) == 0).all()
r, g = D[..., 0], D[..., 1]
assert max(np.abs(np.diff(r, axis=1)).max(), np.abs(np.diff(g, axis=0)).max()) <= 6, "offsets step"
sx = X[..., 0]
assert np.abs(np.diff(sx, axis=1)).max() <= 6, "split steps"
EOF

echo "zalgo: the resting sequence"
F "" "$W/s1" --set zalgo.bursts=0 --path "$W/rest.txt" --frames 18600 --every 100000 >"$W/full.log" 2>&1 || true
F "" "$W/s2" --path "$W/rest.txt" --frames 6000 --every 100000 --set zalgo.shimmer=one --set zalgo.spin=20 --set zalgo.bursts=0 >"$W/one.log" 2>&1 || true
F "" "$W/s3" --path "$W/rest.txt" --frames 6000 --every 100000 --set zalgo.shimmer=one --set zalgo.spin=20 --set zalgo.bursts=0 --chill >"$W/chill.log" 2>&1 || true
F "" "$W/s4" --set zalgo.bursts=0 --path "$W/rest.txt" --frames 3600 --every 100000 >"$W/turn.log" 2>&1 || true
check "default: the shimmer lasts five minutes, fades, and the surface settles (304 s)" sh -c "s=\$(sed -n 's/.*settled_s=\([0-9.]*\).*/\1/p' '$W/full.log'); python3 -I -c 'import sys; sys.exit(0 if 303 < float(sys.argv[1]) < 306 else 1)' \"\$s\""
check "shimmer one minute: settles at about 64 s" sh -c "s=\$(sed -n 's/.*settled_s=\([0-9.]*\).*/\1/p' '$W/one.log'); python3 -I -c 'import sys; sys.exit(0 if 63 < float(sys.argv[1]) < 66 else 1)' \"\$s\""
check "while turning: about 20 fps (first 60 s draw 1100-1400 frames)" sh -c "n=\$(sed -n 's/.* drawn=\([0-9]*\).*/\1/p' '$W/turn.log'); [ \"\$n\" -gt 1100 ] && [ \"\$n\" -lt 1400 ]"
check "the whole five minutes draw fewer than 4600 frames (12 fps shimmer)" sh -c "n=\$(sed -n 's/.* drawn=\([0-9]*\).*/\1/p' '$W/full.log'); [ \"\$n\" -lt 4600 ]"
F "" "$W/s5" --path "$W/rest.txt" --frames 3600 --every 100000 >"$W/turnb.log" 2>&1 || true
check "idle bursts at rest: some (more frames than with bursts 0), but under 1900 frames in the first minute" sh -c "a=\$(sed -n 's/.* drawn=\([0-9]*\).*/\1/p' '$W/turnb.log'); b=\$(sed -n 's/.* drawn=\([0-9]*\).*/\1/p' '$W/turn.log'); [ \"\$a\" -gt \"\$b\" ] && [ \"\$a\" -lt 1900 ]"
check "chill draws fewer frames" sh -c "[ \$(sed -n 's/.* drawn=\([0-9]*\).*/\1/p' '$W/chill.log') -lt \$(sed -n 's/.* drawn=\([0-9]*\).*/\1/p' '$W/one.log') ]"
F front "$W/ring" --set zalgo.bursts=0 --path "$W/rest.txt" --frames 1201 --every 1200 --rgba >/dev/null 2>&1 || true
F front "$W/noring" --set zalgo.bursts=0 --path "$W/rest.txt" --frames 1201 --every 1200 --rgba --set zalgo.ring=off >/dev/null 2>&1 || true
check "the ring turns around the cursor at rest (cyan and magenta arcs), and is gone when off" PY "$W/ring/f1200.rgba" "$W/noring/f1200.rgba" <<'EOF'
import sys
import numpy as np
a = np.fromfile(sys.argv[1], np.uint8).reshape(1080, 1920, 4).astype(int); b = np.fromfile(sys.argv[2], np.uint8).reshape(1080, 1920, 4).astype(int)
lit = a[..., 3] > 60
cy = lit & (a[..., 2] > a[..., 0] + 40); mg = lit & (a[..., 0] > a[..., 1] + 40)
assert cy.sum() > 150 and mg.sum() > 150, (cy.sum(), mg.sum())
ys, xs = np.nonzero(lit); r = np.hypot(xs - (420 * 1.5 + 18), ys - (310 * 1.5 + 25))
assert 35 < np.median(r) < 70, np.median(r)
assert (b[..., 3] > 60).sum() == 0
EOF
for t in 1200 1290; do F glitch "$W/o$t" --set zalgo.bursts=0 --path "$W/rest.txt" --frames $((t + 1)) --every $t --from $t --rgba >/dev/null 2>&1 || true; done
check "orbit: the split's direction turns (a quarter turn in 1.5 s at 6 s per turn)" PY "$W/o1200/f1200.rgba" "$W/o1290/f1290.rgba" <<'EOF'
import sys, math
import numpy as np
def ang(f):
    X = np.fromfile(f, np.uint8).reshape(1080, 1920, 4).astype(float)
    sx, sy = X[..., 0] - 128, X[..., 1] - 128
    return math.atan2(sy.sum(), sx.sum())
d = (ang(sys.argv[2]) - ang(sys.argv[1]) + math.pi) % (2 * math.pi) - math.pi
assert 0.9 < abs(d) < 2.2, d
EOF

echo "zalgo: the real cursor (CF_CURSOR_SHAPE records)"
REC="$W/rec-hidden"; python3 -I "$here/hellfire-record.py" "$REC" "$here/hellfire-cursors/arrow.png" 9 4 --hidden
F distort "$W/hid" --path "$W/rest.txt" --frames 301 --every 300 --rgba >/dev/null 2>&1 || true
REC="$W/rec-arrow"; python3 -I "$here/hellfire-record.py" "$REC" "$here/hellfire-cursors/arrow.png" 9 4
F distort "$W/vis" --path "$W/rest.txt" --frames 301 --every 300 --rgba >/dev/null 2>&1 || true
REC=""
check "hidden cursor: the field fades away; a visible one keeps it" PY "$W/hid/f0300.rgba" "$W/vis/f0300.rgba" <<'EOF'
import sys
import numpy as np
def n(f):
    D = np.fromfile(f, np.uint8).reshape(1080, 1920, 4).astype(int)
    if not D.any(): return 0   # settled: fxbook writes zeros (nothing on screen)
    return ((D[..., 0] != 128) | (D[..., 1] != 128)).sum()
assert n(sys.argv[1]) == 0 and n(sys.argv[2]) > 20000, (n(sys.argv[1]), n(sys.argv[2]))
EOF

# At the end of a fast stroke ghosts start directly on the pointer. Compare only
# the front layer so a change to the distortion pass cannot mask a regression.
REC="$W/rec-steady"
python3 -I "$here/hellfire-record.py" "$REC" "$here/hellfire-cursors/arrow.png" 9 4 --scale 1
for mode in off on; do
    F front "$W/layer-$mode" --size 960x540 --scale 0.5 --path showcase --frames 55 --from 51 --every 1 --rgba --seed 63 \
        --set zalgo.reduce_flashing=on --set zalgo.glitch_cursor="$mode" --set zalgo.idle=barely --set zalgo.tears=0 > "$W/layer-$mode.log" 2>&1 || true
done
REC=""
check "Steady keeps the cursor readable even when a landing spawns ghosts on top of it" PY "$W" "$here/hellfire-cursors/arrow.png" <<'EOF'
from pathlib import Path
import sys
import numpy as np
from PIL import Image
root = Path(sys.argv[1])
arrow = Image.open(sys.argv[2]).convert("RGBA").getchannel("A").resize((36, 36), Image.Resampling.BILINEAR)
# Showcase rests at x=.82 W, y=.22 H. The arrow has a (9,4) hotspot at 0.5 scale.
body = np.zeros((270, 480), dtype=bool)
body[57:93, 389:425] = np.asarray(arrow) > 244
reached = 0
for frame in range(51, 55):
    def front(mode):
        return np.fromfile(root / f"layer-{mode}/f{frame:04d}.rgba", np.uint8).reshape(270, 480, 4)
    bare, protected = front("on"), front("off")
    reached += (bare[body, 3] > 0).sum()
    assert not protected[body, 3].any(), frame
    assert np.array_equal(bare[:, :380], protected[:, :380]), frame
assert reached > 10, reached
EOF

echo "zalgo: bursts, shards, ghost cursors (stage B)"
F distort "$W/land" --path "$W/whip.txt" --frames 33 --every 3 --from 19 --rgba >/dev/null 2>&1 || true
F distort "$W/land0" --path "$W/whip.txt" --frames 33 --every 3 --from 19 --rgba --set zalgo.bursts=0 >/dev/null 2>&1 || true
check "a landing bursts (band slips: large hard offsets), and bursts 0 has none" PY "$W/land" "$W/land0" <<'EOF'
import sys, glob
import numpy as np
def big(d):
    n = 0
    for f in sorted(glob.glob(d + "/f*.rgba")):
        D = np.fromfile(f, np.uint8).reshape(1080, 1920, 4).astype(int)
        if D.any(): n += (np.abs(D[..., 0] - 128) > 20).sum()   # > 10 px at the hard range of 64
    return n
a, b = big(sys.argv[1]), big(sys.argv[2])
assert a > 20000 and b < a / 10, (a, b)
EOF
printf '1.0 0 0\n' >"$W/click.txt"
F distort "$W/clk" --path "$W/rest.txt" --frames 64 --every 1 --from 61 --rgba >/dev/null 2>&1 || true
mkdir -p "$W/clkp"; env -i PATH=/usr/bin:/bin HOME="$h" XDG_CONFIG_HOME="$h/.config" XDG_STATE_HOME="$h/.local/state" XDG_CACHE_HOME="$h/.cache" \
    XDG_DATA_HOME="$h/.local/share" ZALGO_VIEW=distort CF_PULSE="$W/click.txt" nice -n 10 "$FXB" zalgo "$W/clkp" --path "$W/rest.txt" --frames 64 --every 1 --from 61 --rgba >/dev/null 2>&1 || true
check "a click (CF_PULSE) bursts; without it the resting field stays smooth" PY "$W/clkp" "$W/clk" <<'EOF'
import sys, glob
import numpy as np
def big(d):
    n = 0
    for f in sorted(glob.glob(d + "/f*.rgba")):
        D = np.fromfile(f, np.uint8).reshape(1080, 1920, 4).astype(int)
        if D.any(): n += (np.abs(D[..., 0] - 128) > 12).sum()
    return n
a, b = big(sys.argv[1]), big(sys.argv[2])
assert a > 5000 and b < a / 10, (a, b)
EOF
F glitch "$W/ops" --path "$W/whip.txt" --frames 60 --every 2 --from 19 --rgba --set zalgo.glitch=1 >/dev/null 2>&1 || true
F glitch "$W/opsr" --path "$W/whip.txt" --frames 60 --every 2 --from 19 --rgba --set zalgo.glitch=1 --set zalgo.reduce_flashing=on >/dev/null 2>&1 || true
check "rotten blocks and shards write real ops (blocks, permute, ramp/posterize); reduce flashing drops the rotten blocks" PY "$W/ops" "$W/opsr" <<'EOF'
import sys, glob
import numpy as np
def ops(d):
    seen = {}
    for f in sorted(glob.glob(d + "/f*.rgba")):
        X = np.fromfile(f, np.uint8).reshape(1080, 1920, 4).astype(int)
        if not X.any(): continue
        op = (X[..., 2] >> 2) & 7
        for k in range(1, 6): seen[k] = seen.get(k, 0) + int((op == k).sum())
    return seen
a, b = ops(sys.argv[1]), ops(sys.argv[2])
assert a.get(4, 0) > 0 and a.get(1, 0) > 0 and (a.get(3, 0) + a.get(2, 0)) > 0, a
assert b.get(4, 0) == 0, b
EOF
F front "$W/gh" --path "$W/whip.txt" --frames 50 --every 4 --from 20 --rgba --set zalgo.dust=0 >/dev/null 2>&1 || true
F front "$W/gh0" --path "$W/whip.txt" --frames 50 --every 4 --from 20 --rgba --set zalgo.dust=0 --set zalgo.ghosts=0 >/dev/null 2>&1 || true
check "ghost cursors peel off on a landing (cyan/magenta copies of the cursor), none with ghosts 0" PY "$W/gh" "$W/gh0" <<'EOF'
import sys, glob
import numpy as np
def lit(d):
    n = 0
    for f in sorted(glob.glob(d + "/f*.rgba")):
        A = np.fromfile(f, np.uint8).reshape(1080, 1920, 4).astype(int)
        n += (A[..., 3] > 80).sum()
    return n
a, b = lit(sys.argv[1]), lit(sys.argv[2])
assert a > 500 and b == 0, (a, b)
EOF

echo "zalgo: the drag (stage C)"
for v in distort glitch; do F $v "$W/wk-$v" --path "$W/whip.txt" --frames 22 --every 3 --from 12 --rgba >/dev/null 2>&1 || true; done
F glitch "$W/wk0" --path "$W/whip.txt" --frames 22 --every 3 --from 12 --rgba --set zalgo.drag=0 >/dev/null 2>&1 || true
check "a swipe leaves a wake of stale blocks (mode 2), the cursor kept live there (who 0.5); drag 0 leaves none" PY "$W/wk-distort" "$W/wk-glitch" "$W/wk0" <<'EOF'
import sys, glob
import numpy as np
n = 0
for fd, fx in zip(sorted(glob.glob(sys.argv[1] + "/f*.rgba")), sorted(glob.glob(sys.argv[2] + "/f*.rgba"))):
    D = np.fromfile(fd, np.uint8).reshape(1080, 1920, 4).astype(int); X = np.fromfile(fx, np.uint8).reshape(1080, 1920, 4).astype(int)
    st = (X[..., 2] & 3) == 2
    n += st.sum()
    assert (D[..., 2][st] == 128).all(), set(np.unique(D[..., 2][st]).tolist())
    assert not (((X[..., 2] >> 2) & 7)[st] != 0).any() and not ((X[..., 0][st] != 128) | (X[..., 1][st] != 128)).any()
z = sum(int(((np.fromfile(f, np.uint8).reshape(1080, 1920, 4)[..., 2] & 3) == 2).sum()) for f in glob.glob(sys.argv[3] + "/f*.rgba"))
assert n > 20000 and z == 0, (n, z)
EOF
F glitch "$W/wkh" --path "$W/whip.txt" --frames 140 --every 1000 --from 139 --rgba >/dev/null 2>&1 || true
check "the wake heals block by block: nothing stale 2 s after the landing" PY "$W/wkh/f0139.rgba" <<'EOF'
import sys
import numpy as np
X = np.fromfile(sys.argv[1], np.uint8).reshape(1080, 1920, 4).astype(int)
assert not X.any() or ((X[..., 2] & 3) == 2).sum() == 0
EOF
F glitch "$W/wkr" --path "$W/whip.txt" --frames 60 --every 4 --from 30 --rgba --set zalgo.reduce_flashing=on >/dev/null 2>&1 || true
check "reduce flashing: blocks heal by a dither (part-filled blocks), not a snap" PY "$W/wkr" <<'EOF'
import sys, glob
import numpy as np
part = 0
for f in sorted(glob.glob(sys.argv[1] + "/f*.rgba")):
    X = np.fromfile(f, np.uint8).reshape(1080, 1920, 4).astype(int)
    st = ((X[..., 2] & 3) == 2)[:1080 // 24 * 24, :1920 // 24 * 24].reshape(45, 24, 80, 24).sum((1, 3))
    part += int(((st > 0) & (st < 24 * 24)).sum())
assert part > 3, part
EOF
check "during a swipe nothing reaches beyond the reach (400 logical px at default)" PY "$W/wk-distort" "$W/wk-glitch" "$W/wk-distort/pointer.txt" <<'EOF'
import sys, glob
import numpy as np
ptr = {int(l.split()[0]): (float(l.split()[1]), float(l.split()[2])) for l in open(sys.argv[3])}
yy, xx = np.mgrid[0:1080, 0:1920]
for fd, fx in zip(sorted(glob.glob(sys.argv[1] + "/f*.rgba")), sorted(glob.glob(sys.argv[2] + "/f*.rgba"))):
    fr = int(fd[-9:-5]); px, py = ptr[fr]
    D = np.fromfile(fd, np.uint8).reshape(1080, 1920, 4).astype(int); X = np.fromfile(fx, np.uint8).reshape(1080, 1920, 4).astype(int)
    act = (D[..., 0] != 128) | (D[..., 1] != 128) | (X[..., 0] != 128) | (X[..., 1] != 128) | (X[..., 2] != 0)
    assert not (act & (np.hypot(xx - px, yy - py) > (400 + 2) * 1.5)).any(), fr
EOF

echo "zalgo: max's own extremes (stage D)"
for v in distort glitch; do F $v "$W/mx-$v" --path "$W/whip.txt" --frames 28 --every 2 --from 19 --rgba --set zalgo.glitch=1 >/dev/null 2>&1 || true; done
for v in distort glitch; do F $v "$W/mxr-$v" --path "$W/whip.txt" --frames 28 --every 2 --from 19 --rgba --set zalgo.glitch=1 --set zalgo.reduce_flashing=on >/dev/null 2>&1 || true; done
check "a max landing loses hold (sawtooth offsets past 40 px, white-hot sync lines, pure RGB planes); not with reduce flashing" PY "$W/mx-distort" "$W/mx-glitch" "$W/mxr-distort" "$W/mxr-glitch" <<'EOF'
import sys, glob
import numpy as np
def look(dd, dx):
    big = add = rgb = 0
    for fd, fx in zip(sorted(glob.glob(dd + "/f*.rgba")), sorted(glob.glob(dx + "/f*.rgba"))):
        D = np.fromfile(fd, np.uint8).reshape(1080, 1920, 4).astype(int); X = np.fromfile(fx, np.uint8).reshape(1080, 1920, 4).astype(int)
        big += int((np.abs(D[..., 0] - 128) > 32).sum())      # > 40 logical px at the max hard range (160)
        add += int((((X[..., 2] >> 2) & 7) == 5).sum())
        rgb += int((((X[..., 2] >> 5) & 1) == 1).sum())
    return big, add, rgb
a, b = look(sys.argv[1], sys.argv[2]), look(sys.argv[3], sys.argv[4])
assert a[0] > 100000 and a[1] > 1000 and a[2] > 100000, a
assert b[1] == 0 and b[0] < a[0] / 2, (a, b)   # reduce flashing keeps the slabs, held per burst, and drops loss of hold
EOF
for f in 30 70 160; do F glitch "$W/bl$f" --path "$W/whip.txt" --frames $((f + 1)) --every 1000 --from $f --rgba --set zalgo.glitch=1 >/dev/null 2>&1 || true; done
check "max: the wake holds, blooms outward (more stale blocks 0.85 s after landing than 0.2 s), then heals" PY "$W/bl30/f0030.rgba" "$W/bl70/f0070.rgba" "$W/bl160/f0160.rgba" <<'EOF'
import sys
import numpy as np
def st(f):
    X = np.fromfile(f, np.uint8).reshape(1080, 1920, 4).astype(int)
    return int(((X[..., 2] & 3) == 2).sum()) if X.any() else 0
a, b, c = (st(f) for f in sys.argv[1:])
assert b > a * 1.3 and c == 0, (a, b, c)
EOF
F front "$W/gm" --path "$W/whip.txt" --frames 80 --every 4 --from 24 --rgba --set zalgo.dust=0 --set zalgo.glitch=1 >/dev/null 2>&1 || true
F front "$W/gd" --path "$W/whip.txt" --frames 80 --every 4 --from 24 --rgba --set zalgo.dust=0 >/dev/null 2>&1 || true
check "max: ghost cursors multiply (more ghost pixels than at default)" PY "$W/gm" "$W/gd" <<'EOF'
import sys, glob
import numpy as np
lit = lambda d: sum(int((np.fromfile(f, np.uint8).reshape(1080, 1920, 4)[..., 3] > 80).sum()) for f in glob.glob(d + "/f*.rgba"))
a, b = lit(sys.argv[1]), lit(sys.argv[2])
assert a > 2 * b > 0, (a, b)
EOF
check "max: nothing reaches beyond its reach (560 logical px)" PY "$W/mx-distort" "$W/mx-glitch" "$W/mx-distort/pointer.txt" <<'EOF'
import sys, glob
import numpy as np
ptr = {int(l.split()[0]): (float(l.split()[1]), float(l.split()[2])) for l in open(sys.argv[3])}
yy, xx = np.mgrid[0:1080, 0:1920]
for fd, fx in zip(sorted(glob.glob(sys.argv[1] + "/f*.rgba")), sorted(glob.glob(sys.argv[2] + "/f*.rgba"))):
    fr = int(fd[-9:-5]); px, py = ptr[fr]
    D = np.fromfile(fd, np.uint8).reshape(1080, 1920, 4).astype(int); X = np.fromfile(fx, np.uint8).reshape(1080, 1920, 4).astype(int)
    act = (D[..., 0] != 128) | (D[..., 1] != 128) | (X[..., 0] != 128) | (X[..., 1] != 128) | (X[..., 2] != 0)
    assert not (act & (np.hypot(xx - px, yy - py) > (560 + 2) * 1.5)).any(), fr
EOF

echo "zalgo: how far the pass reads (fx_pass.bleed)"
BL() { local tag=$1 path=$2 frames=$3 from=$4 every=$5; shift 5; rm -f "$W/bl-$tag.log"
       for v in distort glitch; do mkdir -p "$W/b-$tag-$v"; env -i PATH=/usr/bin:/bin HOME="$h" XDG_CONFIG_HOME="$h/.config" XDG_STATE_HOME="$h/.local/state" \
           XDG_CACHE_HOME="$h/.cache" XDG_DATA_HOME="$h/.local/share" ZALGO_VIEW=$v ZALGO_BLEED_LOG="$W/bl-$tag-$v.log" nice -n 10 "$FXB" zalgo "$W/b-$tag-$v" \
           --path "$path" --frames "$frames" --from "$from" --every "$every" --rgba "$@" >/dev/null 2>&1 || true; done; }
BL rest "$W/rest.txt" 601 590 5
BL swipe "$W/whip.txt" 60 18 3
BL max "$W/whip.txt" 60 18 3 --set zalgo.glitch=1
check "the bleed it reports bounds what the buffers really read, at rest, in a swipe and at max (and is small at rest)" PY "$W" <<'EOF'
import sys, glob
import numpy as np
W = sys.argv[1]
report = []
for tag, hard in (("rest", 64), ("swipe", 64), ("max", 160)):
    rows = sorted((float(l.split()[0]), float(l.split()[1])) for l in open(f"{W}/bl-{tag}-distort.log"))
    worst = 0
    for fd in sorted(glob.glob(f"{W}/b-{tag}-distort/f*.rgba")):
        f = int(fd[-9:-5]); fx = f"{W}/b-{tag}-glitch/f{f:04d}.rgba"
        D = np.fromfile(fd, np.uint8).reshape(1080, 1920, 4).astype(float); X = np.fromfile(fx, np.uint8).reshape(1080, 1920, 4).astype(int)
        if not D.any(): continue
        mode = X[..., 2] & 3; op = (X[..., 2] >> 2) & 7
        ro = np.where(mode == 0, 8.0, hard); rs = np.where(mode == 0, 16.0, 64.0)
        ox, oy = np.abs(D[..., 0] - 128) / 127 * ro, np.abs(D[..., 1] - 128) / 127 * ro
        sx, sy = np.abs(X[..., 0] - 128) / 127 * rs, np.abs(X[..., 1] - 128) / 127 * rs
        need = np.maximum(ox + sx, oy + sy) + np.where(op == 4, 16, 0)
        neutral = (D[..., 0] == 128) & (D[..., 1] == 128) & (X[..., 0] == 128) & (X[..., 1] == 128) & (X[..., 2] == 0)
        need[neutral] = 0
        prior = [v for t, v in rows if t <= f / 60 + 1e-6]   # at rest the effect updates at 12-20 fps: the frame shown is the last drawn
        assert prior, (tag, f)
        b = prior[-1]
        n = need.max()
        assert n <= b + 0.6, (tag, f, n, b)
        worst = max(worst, b)
    report.append((tag, worst))
print(report)
assert report[0][1] <= 12, report   # at rest the redraw stays small
EOF

echo "zalgo: where the extra strips changed (extra_footprint)"
FP() { local tag=$1 path=$2 frames=$3 from=$4 every=$5; shift 5; rm -f "$W/fp-$tag-"*.log
       for v in distort glitch front; do mkdir -p "$W/f-$tag-$v"; env -i PATH=/usr/bin:/bin HOME="$h" XDG_CONFIG_HOME="$h/.config" XDG_STATE_HOME="$h/.local/state" \
           XDG_CACHE_HOME="$h/.cache" XDG_DATA_HOME="$h/.local/share" ZALGO_VIEW=$v ZALGO_FOOTPRINT_LOG="$W/fp-$tag-$v.log" nice -n 10 "$FXB" zalgo "$W/f-$tag-$v" \
           --path "$path" --frames "$frames" --from "$from" --every "$every" --rgba "$@" >/dev/null 2>&1 || true; done; }
FP rest "$W/rest.txt" 1201 1180 4
FP swipe "$W/whip.txt" 92 18 3
FP max "$W/whip.txt" 92 18 3 --set zalgo.glitch=1
check "the footprint covers every nonneutral pass pixel and every visible front pixel (rest, swipe and its stale wake, max)" PY "$W" <<'EOF'
import sys, glob
import numpy as np
W = sys.argv[1]
def rows(f):
    out = []
    for l in open(f):
        t, rest = l.split(" ", 1)
        fr, ps = rest.split(" P")
        nums = lambda s: [int(v) for v in s.split()]
        fl = nums(fr[1:].strip() if fr.startswith("F") else fr); pl = nums(ps)
        out.append((float(t), [fl[i:i + 4] for i in range(0, len(fl), 4)], [pl[i:i + 4] for i in range(0, len(pl), 4)]))
    return sorted(out)
def mask(rects):
    m = np.zeros((1080, 1920), bool)
    for x, y, w, h in rects:
        m[max(0, y):max(0, y + h), max(0, x):max(0, x + w)] = True
    return m
report = []
for tag in ("rest", "swipe", "max"):
    log = rows(f"{W}/fp-{tag}-distort.log")
    stale_seen = 0; pend = []; prev = None
    for fd in sorted(glob.glob(f"{W}/f-{tag}-distort/f*.rgba")):
        f = int(fd[-9:-5])
        D = np.fromfile(fd, np.uint8).reshape(1080, 1920, 4).astype(int)
        X = np.fromfile(f"{W}/f-{tag}-glitch/f{f:04d}.rgba", np.uint8).reshape(1080, 1920, 4).astype(int)
        Fr = np.fromfile(f"{W}/f-{tag}-front/f{f:04d}.rgba", np.uint8).reshape(1080, 1920, 4).astype(int)
        prior = [r for r in log if r[0] <= f / 60 + 1e-6]
        assert prior, (tag, f)
        _, fr, ps = prior[-1]
        if not D.any():   # settled: nothing in the strips
            continue
        act = (D[..., 0] != 128) | (D[..., 1] != 128) | (X[..., 0] != 128) | (X[..., 1] != 128) | (X[..., 2] != 0)
        P = mask(ps); Fm = mask(fr)
        assert not (act & ~P).any(), (tag, f, int((act & ~P).sum()), "pass pixels outside the footprint")
        assert not ((Fr[..., 3] > 0) & ~Fm).any(), (tag, f, "front pixels outside the footprint")
        stale_seen += int(((X[..., 2] & 3) == 2).sum())
        if len(prior) > 1:
            pend.append(int((mask(ps + prior[-2][2]) | mask(fr + prior[-2][1])).sum()))
    report.append((tag, stale_seen, (int(np.mean(pend)), max(pend)) if pend else None))
print(report)
assert report[1][1] > 0, "the swipe's stale wake was exercised"
assert report[0][2][1] < 0.92 * (2 * (200 + 4) * 1.5) ** 2, report   # tight at rest: the restless field's disc (radius 200), not its box
EOF

echo "zalgo: through the real pass (fxbook --pass: Outline's own shader)"
python3 -I -c 'import sys
from PIL import Image, ImageDraw
im = Image.new("RGB", (1920, 1080), (20, 18, 30)); d = ImageDraw.Draw(im)
for x in range(0, 1920, 24): d.line([(x, 0), (x, 1080)], fill=(238, 237, 255), width=3)
im.save(sys.argv[1])' "$W/bg.png"
python3 -I "$here/hellfire-record.py" "$W/rec-pass" "$here/hellfire-cursors/arrow.png" 9 4
REC="$W/rec-pass" F "" "$W/pp" --pass --bg "$W/bg.png" --path "$W/rest.txt" --frames 601 --every 600 >/dev/null 2>&1 || true
check "the screen splits into cyan and magenta near the pointer, and is untouched far away" PY "$W/pp/f0600.png" "$W/bg.png" <<'EOF'
import sys
import numpy as np
from PIL import Image
a = np.asarray(Image.open(sys.argv[1]).convert("RGB")).astype(int); b = np.asarray(Image.open(sys.argv[2]).convert("RGB")).astype(int)
near = a[380:560, 520:760]; far = a[:, 1500:]
cy = (near[..., 2] > 150) & (near[..., 0] < 90); mg = (near[..., 0] > 150) & (near[..., 1] < 90)
assert cy.sum() > 200 and mg.sum() > 200, (cy.sum(), mg.sum())
assert (far == b[:, 1500:]).all()
EOF

python3 -I -c 'import sys
from PIL import Image
im = Image.new("RGB", (1920, 1080)); px = im.load()
for y in range(1080):
    for x in range(1920): px[x, y] = ((x * 7) % 256, (y * 5) % 256, ((x + y) * 3) % 256)
im.save(sys.argv[1])' "$W/tex.png"
printf '0 400 300\n0.49 400 300\n0.5 700 300\n' >"$W/jump.txt"
P() { local out=$1 probe=$2; mkdir -p "$out"; env -i PATH=/usr/bin:/bin HOME="$h" XDG_CONFIG_HOME="$h/.config" XDG_STATE_HOME="$h/.local/state" \
      XDG_CACHE_HOME="$h/.cache" XDG_DATA_HOME="$h/.local/share" CF_CURSOR_SHAPE="$W/rec-pass" ZALGO_PROBE="$probe" nice -n 10 "$FXB" zalgo "$out" \
      --pass --bg "$W/tex.png" --path "$W/jump.txt" --frames 34 --every 1 --from 28 --set zalgo.ring=off --set zalgo.dust=0 --set zalgo.ghosts=0 >/dev/null 2>&1 || true; }
P "$W/hold" "2 0 0 0 0 0 0 0 400 300"; P "$W/drift" "2 0 0 0 0 0 10 0 400 300"
check "stale pixels (mode 2) hold exactly the last output, cursor and all, after the cursor jumps away; an offset drifts it exactly" PY "$W/hold" "$W/drift" <<'EOF'
import sys
import numpy as np
from PIL import Image
L = lambda d, f: np.asarray(Image.open("%s/f%04d.png" % (d, f)).convert("RGB")).astype(int)
ys, xs = slice(406, 494), slice(556, 644)
for f in range(29, 34):
    assert (L(sys.argv[1], f)[ys, xs] == L(sys.argv[1], f - 1)[ys, xs]).all(), ("hold", f)
    assert (L(sys.argv[2], f)[ys, 556:629] == L(sys.argv[2], f - 1)[ys, 571:644]).all(), ("drift", f)   # out(x) = previous(x + 15 px)
assert (L(sys.argv[1], 33)[ys, xs].sum(-1) < 60).sum() > 300, "the held cursor"
EOF

echo "zalgo: cost"
# A frame's time means something only on a real graphics card. The test sandbox has none.
if [ -e /dev/dri ]; then
    repeat=9
    budget() { check "$@"; }
else
    repeat=1
    budget() { echo "  skip $1: needs a graphics card"; }
fi
# Each frame keeps the shortest of nine GPU draws. Retain the better p95 from two complete scenarios. ZALGO_VIEW=cost draws
# both pass buffers and the front in one go (what one frame costs the effect; the plugin's pass is the integrator's).
best() { local out=$1; shift; F cost "$W/b1" "$@" >"$out.1" 2>&1 || true; F cost "$W/b2" "$@" >"$out.2" 2>&1 || true
         if python3 -I -c 'import sys; a, b = (float(x or 99) for x in sys.argv[1:]); sys.exit(0 if a <= b else 1)' \
              "$(stat_of gpu_ms_p95 <"$out.1")" "$(stat_of gpu_ms_p95 <"$out.2")"; then cp "$out.1" "$out"; else cp "$out.2" "$out"; fi; }
best "$W/cost.log" --path "$W/whip.txt" --frames 240 --every 100000 --cost --repeat "$repeat"
best "$W/rcost.log" --path "$W/rest.txt" --frames 600 --every 100000 --cost --repeat "$repeat"
best "$W/mcost.log" --path "$W/whip.txt" --frames 240 --every 100000 --cost --repeat "$repeat" --set zalgo.glitch=1
p95=$(stat_of gpu_ms_p95 <"$W/cost.log"); rp95=$(stat_of gpu_ms_p95 <"$W/rcost.log"); mp95=$(stat_of gpu_ms_p95 <"$W/mcost.log")
echo "       swipe p95 ${p95:-?} ms, max swipe p95 ${mp95:-?} ms, rest p95 ${rp95:-?} ms ($(sed -n 's/.*timer=\([a-z]*\).*/\1/p' "$W/cost.log") timer)"
budget "swipe p95 <= 2.5 ms (full-send budget)" python3 -I -c 'import sys; sys.exit(0 if float(sys.argv[1]) <= 2.5 else 1)' "${p95:-99}"
budget "max swipe p95 <= 2.5 ms" python3 -I -c 'import sys; sys.exit(0 if float(sys.argv[1]) <= 2.5 else 1)' "${mp95:-99}"
budget "rest p95 <= 1.0 ms" python3 -I -c 'import sys; sys.exit(0 if float(sys.argv[1]) <= 1.0 else 1)' "${rp95:-99}"

echo "zalgo: previews and page"
check "every preview the page names exists (tile, presets, every choice value)" PY "$fluid" <<'EOF'
import json, os, re, sys
f = sys.argv[1]; s = open(f + "/patches/zalgo-studio.json").read()
names = re.findall(r"\{root\}/(fluid/previews/[^\"]+)", s)
assert len(names) > 25, len(names)
for p in names:
    assert os.path.exists(os.path.join(os.path.dirname(f), p)), p
EOF
check "the page snippet has every visible setting and the presets, with the manifest's defaults" PY "$fluid" <<'EOF'
import json, sys, tomllib
f = sys.argv[1]
d = json.load(open(f + "/patches/zalgo-studio.json")); m = tomllib.load(open(f + "/effects/zalgo.toml", "rb"))
opts = {o["key"]: o for sec in d["sections"] for o in sec["options"]}
want = {"zalgo." + p["name"]: p for p in m["param"] if not p.get("hidden")}
assert set(opts) == set(want) | {"zalgo.preset"}, set(opts) ^ (set(want) | {"zalgo.preset"})
for k, p in want.items():
    assert opts[k]["default"] == p["default"], k
assert d["effect_choice"]["value"] == "zalgo"
EOF

echo "zalgo tests: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
