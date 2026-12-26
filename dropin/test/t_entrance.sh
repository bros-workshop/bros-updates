#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# t_entrance.sh [WORKDIR] — checks for the desktop entrance overlay (no root, no live session):
#   1. offscreen self-test renders both reveals; the first frame is the opaque keyframe (ring on the deck bg)
#   2. crt-warmup scanlines = bouncer/shaders/scanlines.glsl: pitch 3 logical px at scale 1 and at 1.5
#   3. with NESTED=1: in a nested Hyprland on a 1.5x output the buffer is the output's pixel size
#      (1920x1080, not 2560x1440) and the overlay leaves by itself
set -uo pipefail
here=$(dirname "$(readlink -f "$0")")
dropin=$(dirname "$here")
W=${1:-${TMPDIR:-/var/tmp}/dropin-t-entrance}
mkdir -p "$W"; W=$(readlink -f "$W")
fails=0
ok() { echo "ok   $*"; }
bad() { echo "FAIL $*"; fails=$((fails + 1)); }
make -s -C "$dropin/entrance" >/dev/null || { bad "build"; exit 1; }
bin="$dropin/entrance/build/hyprbro-entrance"
grep -q 'hb_scanline' "$dropin/entrance/build/scanlines-glsl.h" && ok "scanlines compiled from bouncer/shaders/scanlines.glsl" || bad "scanlines header"

# Exercise the installed start callback using the loader's own session reader.
# An established account without a Welcome file must not wait for the tour.
(
    set -eu
    export HYPRBRO_ROOT="$dropin/.." HYPRBRO_NO_LIVE=1 HYPRBRO_NO_AUTORUN=1
    export HYPRBRO_STATE="$HOME/test-first-state" HYPRBRO_HYPR="$HOME/test-first-hypr"
    export HYPRBRO_CONFIG="$HOME/test-first-config" HYPRBRO_LIB="$HOME/test-first-lib"
    mkdir -p "$HYPRBRO_CONFIG" "$HYPRBRO_LIB/dropin" "$HYPRBRO_STATE/installed" "$HYPRBRO_STATE/welcome"
    touch "$HYPRBRO_LIB/dropin/hyprbro-entrance" "$HYPRBRO_STATE/installed/welcome"
    "$dropin/hooks/deck" "$HYPRBRO_ROOT/longboard/decks/golden-era/deck.json"
    test "$(stat -c %s "$HYPRBRO_STATE/dropin/first.xrgb")" = 1048576
    # The still is made once, and again when the deck changes.
    still="$HYPRBRO_STATE/dropin/first.xrgb"; touch -d @1 "$still"
    "$dropin/hooks/deck" "$HYPRBRO_ROOT/longboard/decks/golden-era/deck.json"
    test "$(stat -c %Y "$still")" = 1
    "$dropin/hooks/deck" "$HYPRBRO_ROOT/longboard/decks/hackerman/deck.json"
    test "$(stat -c %Y "$still")" != 1
    # The ring's own first frame takes over from it without a jump.
    conf=$(find "$HYPRBRO_STATE" "$HYPRBRO_CONFIG" -type f -exec grep -l '^first_frame=' {} +)
    "$bin" --config "$conf" --selftest "$HOME/still" --size 1024x1024 --fps 20 >/dev/null
    python3 -I - "$still" "$HOME/still/000.ppm" <<'PY'
import sys, numpy as np
from PIL import Image
a = np.fromfile(sys.argv[1], np.uint8).reshape(512, 512, 4)[:, :, 2::-1].astype(int)
b = np.asarray(Image.open(sys.argv[2])).astype(int)[256:768, 256:768]
d = np.abs(a - b)
print("     still <-> first frame: mean %.2f, p99 %.0f, corner %s %s" % (d.mean(), np.percentile(d, 99), a[0, 0], b[0, 0]))
assert d.mean() < 2 and np.percentile(d, 99) < 24 and a.max() > 180
PY
    lua - "$HYPRBRO_ROOT/hypr/hyprbro.lua" "$HYPRBRO_HYPR/hyprbro/80-dropin.lua" "$HYPRBRO_ROOT/welcome/hypr/welcome.lua" <<'LUA'
local loader = dofile(arg[1])
local state = os.getenv("HYPRBRO_STATE")
local guard = { decision = "ok", first_parse = true }
loader.status = { guard = guard }
loader.paths_used = loader.paths()
local start, cmd, early
local rule, still
hl = {
    config = function() end,
    layer_rule = function(r) rule = r end,
    animation = function(a) still = a.leaf == "monitorAdded" and a.enabled == false end,
    on = function(event, cb) if event == "monitor.added" then early = cb else assert(event == "hyprland.start"); start = cb end end,
    exec_cmd = function(command) cmd = command end
}
dofile(os.getenv("HYPRBRO_ROOT") .. "/dropin/entrance/rule.lua")
dofile(arg[2])
assert(rule.no_anim and rule.match.namespace == "^hyprbro-entrance$" and still, "the ring fades in or shrinks")
still, early, guard.first_parse = nil, nil, false
dofile(arg[2])
assert(still == nil and early == nil, "a screen plugged in later starts it")
guard.first_parse = true
local function write(path, text)
    local f = assert(io.open(path, "w"))
    f:write(text)
    f:close()
end
local function check(expected, fragment)
    early = nil
    dofile(fragment or arg[2])
    cmd = nil
    if early then early() end
    local first = cmd
    cmd = nil
    start()
    assert(not (first and cmd), "it started twice")
    cmd = first or cmd
    local actual = not cmd and "skip" or cmd:find("%-%-wait%-welcome$") and "first" or "normal"
    assert(expected == actual, "expected " .. expected .. ", got " .. actual)
end
local session = "boot 42 101 202 sig ok\n"
write(state .. "/sessions", session)
check("first")
guard.decision = "bench"
check("skip")
guard.decision = "ok"
write(os.getenv("HYPRBRO_CONFIG") .. "/welcome.off", "")
check("normal")
os.remove(os.getenv("HYPRBRO_CONFIG") .. "/welcome.off")
write(state .. "/sessions", session .. session)
check("normal")
write(state .. "/sessions", session)
write(state .. "/welcome/state.json", "{}")
check("normal")
hl.window_rule = function() end
guard.decision = "bench"
check("skip", arg[3])
guard.decision = "ok"
check("normal", arg[3])
assert(cmd:find("welcome %-%-first%-login$"))
LUA
)
if [[ $? == 0 ]]; then ok "first session only, recovery and returning users bypass it"; else bad "first session"; fi

for m in iris crt-warmup; do
    rm -rf "${W:?}/${m:?}"; "$bin" --selftest "$W/$m" --size 960x540 --fps 20 --mode "$m" --send full-send >/dev/null &&
        [ "$(find "$W/$m" -name '*.ppm' | wc -l)" -gt 20 ] && ok "$m self-test renders" || bad "$m self-test"
done
python3 -I - "$W/iris/000.ppm" <<'EOF' && ok "first frame = keyframe (deck bg, lit ring at the center)" || bad "first frame"
import sys, numpy as np
from PIL import Image
a = np.asarray(Image.open(sys.argv[1])).astype(int)
h, w = a.shape[:2]
bg_ok = np.abs(a[5, 5] - [0x0b, 0x0d, 0x12]).max() <= 2          # corner: the deck background (opaque)
ring = a[h // 2 - int(0.10 * h) - 2:h // 2 - int(0.10 * h) + 3, w // 2 - 3:w // 2 + 4].max(axis=(0, 1))
sys.exit(0 if bg_ok and ring.max() > 180 else 1)                  # top of the ring: bright
EOF
# the BrOS wordmark: in the keyframe, gone by the time the reveal is under way, and a missing file changes nothing
python3 "$dropin/lib/dropin_common.py" entrance-conf "" "$W/wm.pgm" > "$W/wm.conf" 2>/dev/null
ref=$(sed -n 's/^wordmark_ref=//p' "$W/wm.conf")
if [ -s "$W/wm.pgm" ] && [ -n "$ref" ]; then
    for m in iris crt-warmup; do
        rm -rf "${W:?}/wm-$m"; "$bin" --selftest "$W/wm-$m" --size 960x540 --fps 20 --mode "$m" --send full-send \
            --wordmark "$W/wm.pgm" --wordmark-ref "$ref" >/dev/null
    done
    python3 -I - "$W" <<'PY' && ok "wordmark: in the keyframe, gone early in both reveals, the rest unchanged" || bad "wordmark"
import sys, numpy as np
from PIL import Image
W = sys.argv[1]
ld = lambda p: np.asarray(Image.open(p)).astype(int)
k0, k1 = ld(W + "/wm-iris/000.ppm"), ld(W + "/iris/000.ppm")
h, w = k0.shape[:2]
c = (slice(h // 2 - 12, h // 2 + 12), slice(w // 2 - 40, w // 2 + 40))
word_in = k0[c].max() > 200 and k1[c].max() < 120                  # "BrOS" lights the ring's middle
same_ring = np.abs(k0[:h // 2 - 30] - k1[:h // 2 - 30]).max() <= 1  # and nothing else moves
late = all((ld("%s/wm-%s/%03d.ppm" % (W, m, f)) == ld("%s/%s/%03d.ppm" % (W, m, f))).all()
           for m, f in (("iris", 20), ("iris", 30), ("crt-warmup", 16), ("crt-warmup", 25)))
print("     word %s, ring same %s, late frames same %s" % (word_in, same_ring, late))
sys.exit(0 if word_in and same_ring and late else 1)
PY
    rm -rf "$W/wm-missing"; "$bin" --selftest "$W/wm-missing" --size 960x540 --fps 20 --mode iris --send full-send \
        --wordmark "$W/nope.pgm" --wordmark-ref 1080 >/dev/null && cmp -s "$W/wm-missing/000.ppm" "$W/iris/000.ppm" &&
        ok "missing wordmark file: same frames as without one" || bad "missing wordmark file"
else
    echo "skip wordmark checks (no Pango/brandart here)"
fi

for sc in 1 1.5; do
    rm -rf "$W/crt-$sc"; "$bin" --selftest "$W/crt-$sc" --size 1920x1080 --scale "$sc" --fps 25 --mode crt-warmup --send full-send >/dev/null
    python3 -I - "$W/crt-$sc" "$sc" <<'EOF' && ok "scanline pitch 3 logical px at scale $sc" || bad "scanline pitch at scale $sc"
import sys, numpy as np
from PIL import Image
d, sc = sys.argv[1], float(sys.argv[2])
a = np.asarray(Image.open("%s/%03d.ppm" % (d, 26))).astype(float)     # picture just opened: lines strongest
col = a[300:812, 20:140].mean(axis=(1, 2))
f = np.abs(np.fft.rfft(col - np.convolve(col, np.ones(15) / 15, mode="same")))
fr = np.fft.rfftfreq(len(col))
band = (fr > 1 / 10) & (fr < 1 / 2)
period = 1 / fr[np.argmax(np.where(band, f, 0))]
print("     period %.2f px (expect %.2f)" % (period, 3 * sc))
sys.exit(0 if abs(period - 3 * sc) < 0.15 else 1)
EOF
done

if [ "${NESTED:-0}" = 1 ] && command -v Hyprland >/dev/null 2>&1; then
    rm -rf "$W/n15"
    NESTED_CFG=nested-15.lua timeout 60 "$dropin/tools/nested/run.sh" "$W/n15" "0.5 3.5" \
        env HYPRBRO_ENTRANCE_DEBUG=1 "$bin" --mode crt-warmup --ready-timeout 1 --send full-send >/dev/null 2>&1
    grep -q 'output 1280x720 logical, buffer 1920x1080 (scale 1.500' "$W/n15/client.log" &&
        ok "nested 1.5x output: buffer 1920x1080 (was 2560x1440 with the integer scale)" || { bad "nested buffer size"; cat "$W/n15/client.log"; }
fi
echo "$fails failure(s)"
exit $fails
