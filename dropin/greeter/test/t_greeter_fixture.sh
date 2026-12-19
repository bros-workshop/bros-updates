#!/usr/bin/env bash
. "$(dirname "$0")/../../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# t_greeter_fixture.sh [OUT]: build the greeter from Bouncer's kit and from its own fallback, render it in the
# offscreen Qt fixture (no SDDM, no compositor, no root) with dummy users, and check what can be checked:
#   the kit is used when valid and refused when it is not (schema, symlink, owner), a deck that isn't bundled and
#   a personal wallpaper never reach the page, the keyframe is the shared one with no page under it, the house
#   copy word for word (wrong password, no answer, caps lock), "uwsm" is never on screen, the session chooser
#   shows only with more than one real choice, Tab reaches every control, compact and HiDPI screens render.
set -euo pipefail
here=$(dirname "$(readlink -f "$0")"); dropin=$(readlink -f "$here/../.."); decks=$(readlink -f "$dropin/../longboard/decks")
bouncer=$(readlink -f "$dropin/../bouncer/build/bouncer" 2>/dev/null || true)
out=${1:-$(mktemp -d)}; mkdir -p "$out"; fails=0
ok() { echo "ok   $*"; }; bad() { echo "FAIL $*"; fails=$((fails + 1)); }
gen() { local d=$1; shift; HYPRBRO_CONFIG="$out/nocfg" python3 "$dropin/greeter/gen_greeter.py" "$out/$d" "$@" 2>&1 | tail -1; }
# Offscreen Qt in a headless jail has no GL context. These checks cover
# behavior and frame geometry. Keep shoot.py's RHI default for visual review
# of shader effects (such as the avatar crop), which software cannot render.
export FIXTURE_QT_BACKEND="${FIXTURE_QT_BACKEND:-software}"
shoot() {
    local log
    if ! log=$(python3 "$here/shoot.py" "$@" 2>&1) || ! grep -q 'fixture: fact' <<<"$log"; then
        printf 'Greeter fixture failed for %s.\n%s\n' "$4" "$log" >&2
        return 1
    fi
    grep 'fixture: fact' <<<"$log" | tee -a "$out/facts.txt"
}
fact() { sed -n "s/^qml: fixture: fact $1 //p" <<<"$2"; }

# --- the kit: Bouncer's when it is there, refused when it is not sound
if [ -x "$bouncer" ]; then
    HYPRBRO_DECK="$decks/golden-era/deck.json" XDG_CACHE_HOME="$out/cache" BOUNCER_CONFIG=/dev/null \
        "$bouncer" greeter-kit --out "$out/kit" --size 1280x800 --size 1024x600 --size 2560x1600@2 >/dev/null
    note=$(gen golden --deck "$decks/golden-era/deck.json" --size 1280x800 --kit "$out/kit" --kit-uid "$(id -u)")
    grep -q '^kit="bouncer"' "$out/golden/theme.conf" && [ -f "$out/golden/Kit.qml" ] && ok "Bouncer's kit builds the page ($note)" || bad "kit not used: $note"
    cp -r "$out/kit" "$out/kit-bad"; sed -i 's/"schema": 1/"schema": 9/' "$out/kit-bad/manifest.json"
    note=$(gen badschema --deck "$decks/golden-era/deck.json" --size 1280x800 --kit "$out/kit-bad")
    grep -q '^kit="self"' "$out/badschema/theme.conf" && ok "unknown schema refused, page drawn from the deck" || bad "bad schema accepted: $note"
    cp -r "$out/kit" "$out/kit-link"; p=$(ls "$out/kit-link"/plate-1280x800*.png); rm "$p"; ln -s /etc/hostname "$p"
    note=$(gen link --deck "$decks/golden-era/deck.json" --size 1280x800 --kit "$out/kit-link")
    grep -q '^kit="self"' "$out/link/theme.conf" && ok "symlinked plate refused" || bad "symlink accepted: $note"
    note=$(gen owner --deck "$decks/golden-era/deck.json" --size 1280x800 --kit "$out/kit" --kit-uid 4242)
    grep -q '^kit="self"' "$out/owner/theme.conf" && ok "kit owned by someone else refused" || bad "foreign kit accepted: $note"
    gen hidpi --deck "$decks/golden-era/deck.json" --size 2560x1600 --kit "$out/kit" >/dev/null
else
    echo "skip (bouncer not built): kit paths"; gen golden --deck "$decks/golden-era/deck.json" --size 1280x800 >/dev/null
    gen hidpi --deck "$decks/golden-era/deck.json" --size 2560x1600 >/dev/null
fi

# --- no personal pictures: a deck that is not bundled gets no art, its wallpaper key is never read
python3 - "$decks/golden-era/deck.json" "$out/personal.json" <<'PY'
import json, sys; d = json.load(open(sys.argv[1])); d["name"] = "my-own"; d["wallpaper"] = "/home/someone/private.jpg"
json.dump(d, open(sys.argv[2], "w"))
PY
gen personal --deck "$out/personal.json" --size 1280x800 >/dev/null
grep -q '^art=""' "$out/personal/theme.conf" && grep -q '^kit="self"' "$out/personal/theme.conf" \
    && ok "non-bundled deck: drawn frame, no art, personal wallpaper ignored" || bad "personal deck got art"
gen compact --deck "$decks/hellfire/deck.json" --size 1024x600 >/dev/null

# --- the page, in the fixture
# SDDM can start at a wider aspect ratio than the panel detected during installation.
gen laptop --deck "$decks/golden-era/deck.json" --size 1280x800 >/dev/null
for mode in 1280x800@1 1920x1080@1 1280x720@1.5; do
    f=$(FIXTURE_SCALE=${mode#*@} shoot "$out/laptop" "$out/$mode" "${mode%@*}" form)
    [ "$(fact markFits "$f")" = true ] && ok "BrOS mark clears the frame on $mode" || bad "BrOS mark on $mode"
    [ "$(fact fieldFits "$f")" = true ] && ok "settled field fits $mode" ||
        bad "password field reaches $(fact fieldBottom "$f") on $mode"
done
f=$(shoot "$out/golden" "$out/err" 1280x800 error)
grep -q '"That password didn’t work. Try again."' <<<"$(fact texts "$f")" && ok "wrong password: house copy" || bad "wrong-password copy: $(fact texts "$f")"
f=$(shoot "$out/golden" "$out/lockout" 1280x800 lockout)
# Main.qml strips the parentheses and puts each PAM notice on its own line.
grep -Fq '"The account is locked due to 6 failed logins.\n1 minute left to unlock"' <<<"$(fact texts "$f")" \
    && ok "lockout: PAM message survives the generic failure" || bad "lockout copy: $(fact texts "$f")"
f=$(shoot "$out/golden" "$out/to" 1280x800 timeout)
grep -q '"Sign-in is taking too long. Starting over."' <<<"$(fact texts "$f")" && ok "no answer: house copy" || bad "timeout copy: $(fact texts "$f")"
f=$(shoot "$out/golden" "$out/caps" 1280x800 caps)
grep -q '"caps lock is on"' <<<"$(fact texts "$f")" && ok "caps lock: house copy" || bad "caps copy: $(fact texts "$f")"
f=$(shoot "$out/golden" "$out/hy" 1280x800 hyprland)
[ "$(fact sessionChip "$f")" = false ] && ok "two Hyprland sessions are one choice: no chooser" || bad "chooser shown for one real choice"
f=$(shoot "$out/golden" "$out/mu" 1280x800 multi)
t=$(fact texts "$f")
[ "$(fact sessionChip "$f")" = true ] && grep -q '"BrOS"' <<<"$t" && ok "BrOS + Plasma: the chooser shows, the normal session reads BrOS" || bad "chooser: $t"
f=$(shoot "$out/golden" "$out/fo" 1280x800 focus)
seen=$(fact focus "$f" | sort -u | tr '\n' ' ')
miss=""; for c in password sessionChip sleep restart shutdown userPrev userNext userPlate; do grep -qw "$c" <<<"$seen" || miss+=" $c"; done
[ -z "$miss" ] && ok "Tab reaches every control ($seen)" || bad "Tab never reached:$miss (saw $seen)"
n=$(grep -c 'fact texts' "$out/facts.txt" || true)
if grep 'fact texts' "$out/facts.txt" | grep -qi uwsm; then bad "uwsm on screen"; else ok "no \"uwsm\" in any text on screen ($n states)"; fi
f=$(shoot "$out/compact" "$out/c" 1024x600 typed)
f=$(FIXTURE_SCALE=2 shoot "$out/hidpi" "$out/hd" 1280x800 form)
python3 - "$out" "$dropin" <<'PY' && ok "keyframe = the shared keyframe, no page under it; compact and HiDPI frames drawn" || fails=$((fails + 1))
import subprocess, sys
from PIL import Image, ImageChops, ImageStat
o, dropin = sys.argv[1], sys.argv[2]
k = Image.open(o + "/err-keyframe.png").convert("RGB")
subprocess.run([sys.executable, dropin + "/tools/keyframe.py", "1280x800", o + "/ref.png", "--deck",
                dropin + "/../longboard/decks/golden-era/deck.json"], check=True, capture_output=True)
ref = Image.open(o + "/ref.png").convert("RGB")
d = ImageStat.Stat(ImageChops.difference(k, ref)).mean
assert max(d) <= 2.0, ("keyframe differs from tools/keyframe.py", d)
corner = lambda im: ImageStat.Stat(im.crop((im.width - 200, 60, im.width - 20, 260))).stddev
assert max(corner(k)) < 1.0, ("keyframe corner not flat", corner(k))
f = Image.open(o + "/err-error.png").convert("RGB")
assert max(corner(f)) > 3.0, ("the page has no plate", corner(f))
assert Image.open(o + "/c-typed.png").size == (1024, 600)
assert Image.open(o + "/hd-form.png").size in ((2560, 1600), (1280, 800)), Image.open(o + "/hd-form.png").size
PY
echo "$fails failure(s); frames in $out"; [ "$fails" = 0 ]
