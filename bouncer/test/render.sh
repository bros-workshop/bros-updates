#!/bin/bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# test/render.sh - round 3 render + option checks, offscreen (surfaceless EGL, no compositor), with the test build:
# every line of the password step in both copy presets, long and UTF-8 custom copy kept inside its box, the
# label treatment, the font pairs, the CRT levels, the house-geometry parts, [text] validation and the
# placeholders. Runs under env -i with HOME + the XDG dirs in a sandbox; writes only there.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
COMP=$PWD
SB=${SB:-$HOME/.cache/hyprbro/tmp/bouncer/rendersb}
rm -rf "$SB"
mkdir -p "$SB"/{home/.config/hyprbro,home/.local/share,home/.local/state,home/.cache,out}
B="$COMP/build/bouncer-test"
[ -x "$B" ] || { echo "build first: make"; exit 2; }
pass=0 fail=0
ok() { echo "PASS $*"; pass=$((pass + 1)); }
bad() { echo "FAIL $*"; fail=$((fail + 1)); }
run() { env -i HOME="$SB/home" XDG_CONFIG_HOME="$SB/home/.config" XDG_DATA_HOME="$SB/home/.local/share" \
        XDG_STATE_HOME="$SB/home/.local/state" XDG_CACHE_HOME="$SB/home/.cache" PATH="$PATH" HYPRBRO_DECK=/nonexistent \
        BOUNCER_CONFIG="${CFG:-/dev/null}" "$@"; }
O="$SB/out"
rt() { run "$B" render-test --out "$O" --background monolith "$@" >/dev/null 2>"$SB/rt.err"; }
# bounding box (WxH+X+Y) of where two frames differ, or "none"
diffbox() { magick "$1" "$2" -compose difference -composite -colorspace gray -threshold 6% -format '%@' info: 2>/dev/null | sed 's/^0x0.*/none/'; }
same() { [ "$(diffbox "$1" "$2")" = none ]; }

run "$B" render-test --out "$O" --only scene-check && ok "all embedded scenes compile" || bad "scene shader compile"

for clock in neon classic; do
    shot=(--size 960x540 --background monolith --clock-style "$clock" --clock-format 12h --date true --seconds true)
    if run env TZ=Pacific/Kiritimati "$B" preview --shot "$O/$clock-east.png" "${shot[@]}" &&
        run env TZ=Etc/GMT+12 "$B" preview --shot "$O/$clock-west.png" "${shot[@]}" &&
        cmp -s "$O/$clock-east.png" "$O/$clock-west.png"; then
        ok "$clock preview uses the same local date and time in both time zones"
    else
        bad "$clock preview date or time depends on the machine clock"
    fi
done

# A swipe lock looks exactly like any other: no keyboard hint, ever. The slider still responds to custom words.
if rt --only hud --name custom --slide-text "Welcome home" &&
   rt --only hud --name swipe --swipe --slide-text "Welcome home" &&
   rt --only hud --name other --swipe --slide-text "Another label" &&
   ! same "$O/swipe.png" "$O/other.png" && cmp -s "$O/swipe.png" "$O/custom.png"; then
    ok "swipe shows no keyboard hint and keeps personal words"
else
    bad "swipe draws something extra or lost the personal words"
fi

# An accepted swipe shines across the track like an accepted password.
if rt --only swiped --swipe && ! same "$O/swiped-030.png" "$O/swiped-100.png" && ! same "$O/swiped-100.png" "$O/swiped-170.png"; then
    ok "an accepted swipe sweeps light across the track"
else
    bad "an accepted swipe has no moving light"
fi

# --- 1. the copy presets: every state renders, and the two presets differ where the words are
rt --only copy --name bro && rt --only copy --name plain --copy plain || bad "render-test copy failed: $(tail -2 "$SB/rt.err")"
for st in slide prompt checking caps empty wrong tries cooldown; do
    [ -s "$O/bro-$st.png" ] && [ -s "$O/plain-$st.png" ] || { bad "copy frame $st missing"; continue; }
    case $st in
    slide) same "$O/bro-$st.png" "$O/plain-$st.png" && ok "copy: the slide step is the same in both presets" || bad "copy: slide differs" ;;
    *) same "$O/bro-$st.png" "$O/plain-$st.png" && bad "copy: $st looks the same in bro and plain" || ok "copy: $st has its own words in each preset ($(diffbox "$O/bro-$st.png" "$O/plain-$st.png"))" ;;
    esac
done
# the prompt (in the field) and the message tag (above it) stay in their place
box=$(diffbox "$O/bro-prompt.png" "$O/plain-prompt.png")
IFS='x+' read -r bw bh bx by <<<"$box"
[ "${bh:-999}" -lt 120 ] && [ "${by:-0}" -gt 800 ] && ok "copy: the prompt is drawn inside the field ($box)" || bad "copy: prompt drawn at $box"

# --- 2. long and UTF-8 custom copy: one line each, shrunk then cut, never outside its box
# just under the 191-byte limit (a longer line is refused, see section 5)
LONG="ünïcødé ✨ 這是一個很長很長的提示 — the quick brown fox jumps over the lazy dog, twice: the quick brown fox — بالعربية 🔥🔥"
[ "$(printf %s "$LONG" | wc -c)" -lt 175 ] || { bad "test string too long"; }
rt --only copy --name long --text.prompt "$LONG" --text.subtext "$LONG" --text.wrong "$LONG" --text.caps "$LONG" \
    --text.checking "$LONG" --text.cooldown "$LONG {time}" --text.tries "{tries}: $LONG" --text.empty "$LONG" \
    --slide-text "$LONG" && ! grep -q "not applied" "$SB/rt.err" && ok "long UTF-8 copy in every slot renders" || bad "long copy: $(tail -2 "$SB/rt.err")"
for st in prompt checking caps wrong cooldown slide; do
    [ -s "$O/long-$st.png" ] || { bad "long copy frame $st missing"; continue; }
    box=$(diffbox "$O/bro-$st.png" "$O/long-$st.png")
    IFS='x+' read -r bw bh bx by <<<"$box"
    # the frame is 1920 wide; the field / tag / slider column is ~1100 px wide around the center
    [ "$box" != none ] && [ "${bw:-9999}" -le 1760 ] && [ "${bx:-0}" -ge 80 ] && ok "long copy ($st) stays in its box ($box)" || bad "long copy ($st) spills: $box"
done
rt --only copy --name rtl --text.prompt "שלום, בוא הביתה" --text.wrong "مرحبا بك في البيت" && ok "right-to-left copy renders" || bad "RTL copy"
rt --only copy --name none --text.prompt "" --text.subtext "" --text.success "" --text.caps "" && same "$O/none-slide.png" "$O/bro-slide.png" &&
    ok "empty strings: nothing drawn, nothing breaks" || bad "empty strings"

# --- 3. the date line's treatment on the slide text; as written; the font pairs; CRT levels
rt --only hud --name up && rt --only hud --name aw --label-case as-written || bad "label case render"
same "$O/up.png" "$O/aw.png" && bad "label_case as-written changes nothing" || ok "label_case: spaced caps vs as written ($(diffbox "$O/up.png" "$O/aw.png"))"
prev=""
for f in chakra-petch orbitron michroma share-tech-mono; do
    rt --only hud --name font-$f --fonts $f || bad "fonts $f"
    [ -n "$prev" ] && { same "$O/font-$prev.png" "$O/font-$f.png" && bad "fonts $f = $prev" || ok "fonts: $f differs from $prev"; }
    prev=$f
done
for l in off subtle medium full; do rt --only hud --name crt-$l --crt $l || bad "crt $l"; done
same "$O/crt-subtle.png" "$O/crt-medium.png" && bad "crt medium = subtle" || ok "crt: medium differs from subtle"
same "$O/crt-medium.png" "$O/crt-full.png" && bad "crt medium = full" || ok "crt: medium differs from full"
# tube curvature overscans: the scene and the bands run past the frame, so no flat black at the glass's edge
# (count the pure-black pixels in the outer 2 px; before the overscan the corners and sides were black)
blackrim() { magick "$1" -alpha off -fill white -draw "rectangle 2,2 $(($2 - 3)),$(($3 - 3))" -threshold 0 -negate -format '%[fx:round(mean*w*h)]' info:; }
for bands in scanlines classic glass; do
    for cv in 0.45 1; do
        rt --only hud --size 1366x768 --scale 1 --name rim-$bands-$cv --crt full --crt_curvature $cv --bands $bands || { bad "crt rim $bands $cv"; continue; }
        n=$(blackrim "$O/rim-$bands-$cv.png" 1366 768)
        [ "$n" = 0 ] && ok "crt: curvature $cv with $bands bands reaches the screen edges" || bad "crt: $n black px at the edge (curvature $cv, $bands bands)"
    done
done
# ... and the items on the top edge (the padlock, the battery) stay on the glass where the flat layout puts
# them: bright-pixel box top within 2 px of the flat frame's, and the padlock keeps its full height
bbox() { magick "$1" -crop "$2" +repage -colorspace gray -threshold 30% -format '%@' info:; }
geo() { local b=${1%%+*} r=${1#*+}; echo "${b#*x} ${r#*+}"; }   # WxH+X+Y -> "H Y"
rt --only hud --size 1366x768 --scale 1 --name rim-flat --crt off || bad "crt rim flat"
read -r lh0 ly0 < <(geo "$(bbox "$O/rim-flat.png" 80x34+643+0)")
read -r _ by0 < <(geo "$(bbox "$O/rim-flat.png" 200x40+1166+0)")
for cv in 0.45 1; do
    read -r lh ly < <(geo "$(bbox "$O/rim-scanlines-$cv.png" 80x34+643+0)")
    read -r _ by < <(geo "$(bbox "$O/rim-scanlines-$cv.png" 200x40+1166+0)")
    if [ "$ly" -ge 1 ] && [ $((ly - ly0)) -le 2 ] && [ $((ly0 - ly)) -le 2 ] && [ "$lh" -ge $((lh0 - 1)) ] &&
        [ $((by - by0)) -le 2 ] && [ $((by0 - by)) -le 2 ]; then
        ok "crt: curvature $cv keeps the padlock and battery on the glass (lock y $ly vs $ly0, battery y $by vs $by0)"
    else
        bad "crt: curvature $cv moves the top-edge items (lock ${lh}px at y $ly vs ${lh0}px at $ly0, battery y $by vs $by0)"
    fi
done
rt --only hud --name crt-default && same "$O/crt-default.png" "$O/crt-medium.png" && ok "crt: medium is the default" || bad "crt default is not medium"
# the field + its tags are protected: the medium CRT leaves the battery corner's pixels like the off level
# (no aberration there), give or take the scanlines
c1=$(magick "$O/crt-off.png" -crop 220x45+1700+0 +repage -colorspace gray -format '%[fx:mean]' info:)
c2=$(magick "$O/crt-medium.png" -crop 220x45+1700+0 +repage -colorspace gray -format '%[fx:mean]' info:)
awk -v a="$c1" -v b="$c2" 'BEGIN{exit !((a-b)<0.03 && (b-a)<0.03)}' && ok "crt: the status row stays clean ($c1 vs $c2)" || bad "crt status row changed: $c1 vs $c2"

# --- 4. house geometry: the HUD's parts differ from the golden-era ones (bands classic keeps the rounded card)
MEDIA="Midnight City|M83|"
rt --only hud --name media-hud --media "$MEDIA" && rt --only hud --name media-classic --media "$MEDIA" --bands classic || bad "media render"
same "$O/media-hud.png" "$O/media-classic.png" && bad "the media card looks the same on both" || ok "media card: house geometry on the HUD, rounded on the iOS 6 bars"
rt --only password --name pw || bad "password render"
[ -s "$O/password-crt.png" ] && [ -s "$O/wrong-crt-1.png" ] && ok "password + wrong frames (caps line, layout tag, message tag)" || bad "password frames"

# --- 5. [text] validation ([text] in bouncer.toml): problems reported, the lock screen keeps its words
printf '[text]\ncopy = "plain"\nprompt = "say it"\nwrong = "nope\\tagain"\ncaps = "%s"\nsubtext = "ok \\u2713"\ntries = 5\nbogus = "x"\n' \
    "$(head -c 300 /dev/zero | tr '\0' 'x')" >"$SB/home/.config/hyprbro/bouncer.toml"
out=$(CFG="$SB/home/.config/hyprbro/bouncer.toml" run "$B" config --check 2>&1); rc=$?
grep -q "one line only" <<<"$out" && grep -q "longer than" <<<"$out" && grep -q "should be a string" <<<"$out" && grep -q "unknown option text.bogus" <<<"$out" &&
    [ $rc = 1 ] && ok "[text] problems reported (control char, too long, wrong type, unknown key)" || bad "[text] validation: rc=$rc $out"
out=$(CFG="$SB/home/.config/hyprbro/bouncer.toml" run "$B" config --get text.prompt 2>/dev/null)
[ "$out" = "say it" ] && ok "a good [text] line still applies next to bad ones" || bad "text.prompt: $out"
out=$(CFG="$SB/home/.config/hyprbro/bouncer.toml" run "$B" config --get text.wrong 2>/dev/null)
[ "$out" = "Wrong password. Try again." ] && ok "a bad line falls back to the copy preset (plain)" || bad "text.wrong fallback: $out"
out=$(CFG="$SB/home/.config/hyprbro/bouncer.toml" run "$B" config --get text.subtext 2>/dev/null)
[ "$out" = "ok ✓" ] && ok "UTF-8 escapes in [text] (\\u2713)" || bad "text.subtext: $out"
out=$(run "$B" config --get text.success); [ "$out" = "welcome home, bro" ] && ok "default success line: welcome home, bro" || bad "success: $out"
out=$(run "$B" config --get text.caps); grep -q "no cap" <<<"$out" && ok "default caps line has the no-cap pun: $out" || bad "caps: $out"
out=$(run "$B" config --get copy); [ "$out" = bro ] && ok "default copy preset: bro" || bad "copy: $out"
out=$(HYPRBRO_DECK=x run env BOUNCER_COPY=plain "$B" config --get text.prompt); [ "$out" = Password ] && ok "copy = plain is one option away (Password)" || bad "plain prompt: $out"

# --- 6. placeholders: never a printf format, cut cleanly
out=$(run "$B" text-expand '{tries} / {n} / {time} / {x} / %s %n %%' 1 95 | head -1)
[ "$out" = "1 try / 1 / 1:35 / {x} / %s %n %%" ] && ok "placeholders: {tries} {n} {time}; unknown ones and % kept as text" || bad "expand: $out"
out=$(run "$B" text-expand '{tries}' 2 0 | head -1); [ "$out" = "2 tries" ] && ok "placeholders: plural" || bad "plural: $out"
out=$(run "$B" text-expand 'wait {time}' 0 3725 | head -1); [ "$out" = "wait 1:02:05" ] && ok "placeholders: hours" || bad "hours: $out"
out=$(run "$B" text-expand "ü✨ $(printf '✨%.0s' $(seq 1 30))" 0 0 | sed -n 2p)
python3 -I -c 'import sys; b = sys.argv[1].encode("utf-8", "surrogateescape"); b.decode("utf-8"); sys.exit(0 if 40 <= len(b) <= 47 else 1)' "$out" 2>/dev/null &&
    ok "a cut never splits a UTF-8 character ($out)" || bad "utf-8 cut: $out"

# Prism: a valid concave OBJ reaches the same render path as the built-in cuts.
obj="$SB/dented-cube.obj"
cat >"$obj" <<'OBJ'
v -1 -1 -1
v 1 -1 -1
v 1 -1 1
v -1 -1 1
v -1 1 -1
v 1 1 -1
v 1 1 1
v -1 1 1
v 0 .25 0
f 1 2 3
f 1 3 4
f 2 1 5
f 2 5 6
f 3 2 6
f 3 6 7
f 4 3 7
f 4 7 8
f 1 4 8
f 1 8 5
f 6 5 9
f 7 6 9
f 8 7 9
f 5 8 9
OBJ
[ "$(run "$B" config --validate prism-shape "$obj")" = "prism_shape" ] &&
    ok "Prism accepts a closed concave OBJ" || bad "Prism mesh validation"
sed '$d' "$obj" >"$SB/open.obj"
mkfifo "$SB/pipe.obj"
if run "$B" config --validate prism-shape "$SB/open.obj" >/dev/null 2>&1 ||
   run timeout 2 "$B" config --validate prism-shape "$SB/pipe.obj" >/dev/null 2>&1; then
    bad "Prism accepted an open mesh or a pipe"
elif [ "$?" = 124 ]; then
    bad "Prism blocked opening a pipe"
else
    ok "Prism rejects an open mesh and a pipe"
fi

scene_frame() {
    local name=$1 scene=$2
    shift 2
    mkdir -p "$O/$name"
    run env HYPRBRO_MOTION="${TEST_MOTION:-full}" "$B" render-test --out "$O/$name" --size 640x360 --scale 1 --quality 1 --only scenes \
        --background "$scene" --times 23 "$@" >/dev/null 2>"$SB/rt.err"
}
for shape in crystal d20 d6 d8 mesh; do
    cut=$shape
    [ "$shape" != mesh ] || cut=$obj
    scene_frame "$shape" prism --prism-shape "$cut" || bad "Prism frame $shape failed to render"
done
prism_frame=bg-prism-q1-t23000.png
for shape in d20 d6 d8 mesh; do
    if [ -s "$O/crystal/$prism_frame" ] && [ -s "$O/$shape/$prism_frame" ] &&
       ! same "$O/crystal/$prism_frame" "$O/$shape/$prism_frame"; then
        ok "Prism $shape renders distinctly"
    else
        bad "Prism $shape missing or matches the crystal"
    fi
done

if scene_frame d20-glitch prism --prism-shape d20 --clock glitch &&
   [ -s "$O/d20-glitch/$prism_frame" ] && ! same "$O/d20/$prism_frame" "$O/d20-glitch/$prism_frame"; then
    ok "Prism uses different engraving with the opt-in glitch clock"
else
    bad "Prism glitch engraving missing or unchanged"
fi

if TEST_MOTION=less scene_frame d20-calm prism --prism-shape d20 --clock glitch &&
   [ -s "$O/d20-calm/$prism_frame" ] && same "$O/d20/$prism_frame" "$O/d20-calm/$prism_frame"; then
    ok "Prism less-motion keeps the ordinary engraving"
else
    bad "Prism less-motion engraving missing or animated"
fi

market_frame=bg-nightmarket-q1-t23000.png
scene_frame market nightmarket && scene_frame walk nightmarket --nightmarket-walk true &&
    scene_frame props nightmarket --nightmarket-props true || bad "Night Market frame failed to render"
for option in walk props; do
    if [ -s "$O/market/$market_frame" ] && [ -s "$O/$option/$market_frame" ] &&
       ! same "$O/market/$market_frame" "$O/$option/$market_frame"; then
        ok "Night Market $option changes the hero independently"
    else
        bad "Night Market $option missing or matches the stock scene"
    fi
done
if TEST_MOTION=less scene_frame market-calm nightmarket --nightmarket-walk true &&
   [ -s "$O/market-calm/$market_frame" ] && same "$O/market/$market_frame" "$O/market-calm/$market_frame"; then
    ok "Night Market less-motion keeps the stationary camera"
else
    bad "Night Market less-motion camera moved"
fi
scene_frame market-amb nightmarket --ambient &&
    scene_frame market-amb-opt nightmarket --ambient --nightmarket-walk true --nightmarket-props true &&
    [ -s "$O/market-amb/bg-nightmarket-q1-amb-t23000.png" ] &&
    [ -s "$O/market-amb-opt/bg-nightmarket-q1-amb-t23000.png" ] &&
    same "$O/market-amb/bg-nightmarket-q1-amb-t23000.png" "$O/market-amb-opt/bg-nightmarket-q1-amb-t23000.png" &&
    ok "Night Market options preserve the ambient companion" || bad "Night Market ambient companion"

# --- the greeter kit (KIT.md): a manifest Drop In accepts, a plate per size, never the user's own picture
magick -size 64x36 xc:'#ff00ff' "$SB/secret.png"
printf '[background]\nscene = "%s"\n' "$SB/secret.png" > "$SB/kit.toml"
if CFG="$SB/kit.toml" run "$B" greeter-kit --out "$O/kit" --size 1280x800 --size 2560x1600@2 >/dev/null 2>"$SB/kit.err"; then
    python3 -I - "$O/kit" "$COMP/../dropin/greeter" <<'PY' && ok "greeter kit: valid for Drop In, a plate per size, a procedural scene (not the user's picture)" || bad "greeter kit check"
import sys
sys.path.insert(0, sys.argv[2])
import kit
from PIL import Image, ImageStat
k = kit.load_kit(sys.argv[1])
assert [e["tag"] for e in k["sizes"]] == ["1280x800@1", "2560x1600@2"], k["sizes"]
assert k["meta"]["scene"] == "monolith", k["meta"]
im = Image.open(k["sizes"][0]["plate"]).convert("RGB")
r, g, b = ImageStat.Stat(im).mean
assert not (r > 120 and b > 120 and g < 60), ("the plate looks like the magenta test picture", r, g, b)
PY
else
    bad "greeter-kit export failed: $(tail -2 "$SB/kit.err")"
fi
run "$B" greeter-kit --size 10x10 --out "$O/k2" >/dev/null 2>&1; [ $? = 64 ] && ok "greeter kit: a bad size is a usage error" || bad "greeter kit accepted 10x10"
echo "render: $pass passed, $fail failed"
[ $fail = 0 ]
