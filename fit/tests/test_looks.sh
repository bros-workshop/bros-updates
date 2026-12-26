#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh" || exit 3  # test guard: docs/TEST-GUARD.md
# fit/tests/test_looks.sh — the cursor looks and `bro cursor`, in a throwaway HOME (env -i, all XDG_* inside it).
# No compositor: builds run synchronously (HYPRBRO_NO_LIVE=1). The live animation witness is tests/nested_animation.sh.
#   - every look builds both stances, every shape loads through libXcursor + libhyprcursor
#   - goofy = mirrored hotspot (decoded from the files), both motion variants keep the hotspot fixed
#   - list / set / size / stance / get / status, the old flag form (+ session-only without --save)
#   - choices count for every deck (a per-deck override is kept), survive a ride to another deck
#   - env drop-in, X11 fallback, GTK settings.ini and the Hyprland fragment name the new theme
#   - the rainbow keeps its names; uninstall removes every look
set -uo pipefail
FIT="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="$(dirname "$FIT")"
T="$HOME/.cache/hyprbro/tmp/fit/looks"
rm -rf "$T"; mkdir -p "$T/home" "$T/tmp"
H="$T/home" C="$T/home/.config" I="$T/home/.local/share/icons" K="$T/kept/.local/share/icons"
mkdir -p "$K"
P=0 F=0
ok() { P=$((P + 1)); echo "  ok   $*"; }
bad() { F=$((F + 1)); echo "  FAIL $*"; }
check() { local d="$1" said; shift; if said="$("$@" 2>&1)"; then ok "$d"; else bad "$d"; tail -4 <<<"$said" | sed 's/^/       /'; fi; }
E=(env -i PATH="/usr/bin:/bin" HOME="$H" LANG=C.UTF-8 TMPDIR="$T/tmp" HYPRBRO_ROOT="$ROOT" HYPRBRO_NO_LIVE=1
   GSETTINGS_BACKEND=memory NO_COLOR=1)
cur() { "${E[@]}" "$FIT/lib/cursorcli" "$@"; }
# Fit removes pointers no Deck uses, so the ones to compare are copied to $K as they come.
keep() { for d in "$I"/HyprBro-*; do if [ -d "$d/hyprcursors" ]; then cp -a --reflink=auto "$d" "$K/"; fi; done; }
LB() { "${E[@]}" "$ROOT/longboard/bin/bro-longboard" "$@"; }

mirror() {
    local look="$1" base="$2" suffix="$3" style="${4:-sharp}"
    python3 "$FIT/tests/check_cursor_mirror.py" "$K/$base$suffix" "$K/$base-Goofy$suffix" \
        --look "$look" --style "$style" >"$T/mirror-$base$suffix.txt" 2>&1 \
        && ok "$base$suffix: all frames, hotspots and aliases match across stances" \
        || bad "$base$suffix: $(tail -2 "$T/mirror-$base$suffix.txt")"
}

echo "== setup"
LB ride golden-era --no-hooks >/dev/null && ok "sandbox rides golden-era (pairs rainbow)" || bad "ride"

echo "== list / get (nothing built yet)"
out=$(cur list); echo "$out" | head -3 | sed 's/^/       /'
for k in rainbow deck twotone neon pink chrome phosphor brimstone ice crosstalk; do grep -q " $k " <<<"$out" && ok "list shows $k" || bad "list: $k"; done
grep -q '▶ *rainbow' <<<"$out" && ok "list marks rainbow as yours" || bad "list mark"
check "bare bro cursor = list" bash -c "\"\${@}\" | grep -q 'cursor looks'" _ "${E[@]}" "$FIT/lib/cursorcli"
[ "$(cur get look)" = rainbow ] && ok "get look = rainbow" || bad "get look"
[ "$(cur get size)" = 48 ] && ok "get size = 48 (house default)" || bad "get size $(cur get size)"

echo "== every alternate look, both stances"
LOOKS=${LOOKS:-deck twotone neon pink chrome phosphor brimstone ice crosstalk}   # LOOKS="twotone deck": only these
for look in $LOOKS; do
    s=$(date +%s%N)
    cur set "$look" >"$T/set-$look.txt" 2>&1 || bad "set $look: $(tail -1 "$T/set-$look.txt")"
    keep
    cur goofy >>"$T/set-$look.txt" 2>&1 || bad "goofy $look"
    keep
    ms=$(( ($(date +%s%N) - s) / 1000000 ))
    base=$(python3 -c "import sys; sys.path.insert(0,'$FIT/cursors'); import looks; print(looks.LOOKS['$look']['base'])")
    for th in "$base" "$base-Chill" "$base-Still" "$base-Goofy" "$base-Goofy-Chill" "$base-Goofy-Still"; do
        st=(); [[ $th == *Goofy* ]] && st=(--stance goofy)
        python3 "$FIT/tests/check_cursors.py" "$K" "$th" "${st[@]}" >"$T/check-$th.txt" 2>&1 \
            && ok "$th: every name loads (libXcursor + libhyprcursor)" || bad "$th: $(tail -2 "$T/check-$th.txt")"
    done
    python3 "$FIT/tests/check_stance.py" "$K/$base-Goofy" --expect goofy >/dev/null && ok "$base-Goofy decodes mirrored" || bad "$base-Goofy stance"
    python3 "$FIT/tests/check_stance.py" "$K/$base" --expect regular >/dev/null && ok "$base decodes regular" || bad "$base stance"
    mirror "$look" "$base" ""
    mirror "$look" "$base" -Chill
    mirror "$look" "$base" -Still
    echo "       $look: both stances in $ms ms, $(du -sh "$K/$base" | cut -f1) per theme"
    cur regular >/dev/null 2>&1
done
python3 - "$K" $LOOKS <<'EOF' && ok "full and chill animate arrows, hand and rings; still never animates" || bad "animation check"
from pathlib import Path
import re
import sys
import zipfile

def frames(path):
    return len(re.findall("^define_size = 48,", zipfile.ZipFile(path).read("meta.hl").decode(), re.M))

for look in map(str.capitalize, sys.argv[2:]):
    for suffix, counts in (("", (24, 24, 12, 8)), ("-Chill", (12, 12, 6, 4)), ("-Still", (1, 1, 1, 1))):
        folder = Path(sys.argv[1]) / f"HyprBro-{look}{suffix}" / "hyprcursors"
        assert tuple(frames(folder / f"{shape}.hlc") for shape in ("default", "pointer", "wait", "progress")) == counts
EOF

mb=$(du -scm "$I"/HyprBro-* "$H/.cache/hyprbro/tmp/fit/themes/cursors" | tail -1 | cut -f1)
[ "$mb" -le 100 ] && ok "nine looks later all pointers take $mb MB" || bad "the pointers take $mb MB"

echo "== choices stick: every deck, files, sizes"
LB set cursor.stance '"regular"' --deck vaporwave --no-apply >/dev/null
cur set pink >/dev/null 2>&1; cur goofy >/dev/null 2>&1
check "per-deck stance override survives a shared choice" python3 -c "
import json,sys; o=json.load(open('$C/hyprbro/deck-overrides.json'))
sys.exit(0 if o['all']['cursor'].get('stance')=='goofy' and o['decks']['sunset-cruise']['cursor']['stance']=='regular' else 1)"
check "env drop-in (next login)" grep -q '^export HYPRCURSOR_THEME=HyprBro-Pink-Goofy$' "$C/uwsm/env.d/50-hyprbro-fit"
check "Hyprland fragment (apps it starts)" grep -q '"HYPRCURSOR_THEME", "HyprBro-Pink-Goofy"' "$C/hypr/hyprbro/30-fit.lua"
check "X11 fallback" grep -q 'Inherits=HyprBro-Pink-Goofy' "$H/.icons/default/index.theme"
check "GTK3 settings.ini" grep -q 'gtk-cursor-theme-name=HyprBro-Pink-Goofy' "$C/gtk-3.0/settings.ini"
LB ride hellfire --no-hooks >/dev/null
[ "$(cur get theme)" = HyprBro-Pink-Goofy ] && ok "riding another deck keeps pink + goofy" || bad "after ride: $(cur get theme)"
cur size bigger >/dev/null 2>&1; [ "$(cur get size)" = 64 ] && ok "size bigger: 48 -> 64" || bad "bigger: $(cur get size)"
cur size smaller >/dev/null 2>&1; cur size smaller >/dev/null 2>&1; [ "$(cur get size)" = 32 ] && ok "size smaller x2: 64 -> 32" || bad "smaller: $(cur get size)"
cur size default >/dev/null 2>&1; [ "$(cur get size)" = 48 ] && ok "size default: 48" || bad "default: $(cur get size)"
cur size 300 >/dev/null 2>&1 && bad "size 300 accepted" || ok "size 300 refused"
cur set purple >/dev/null 2>&1 && bad "unknown look accepted" || ok "unknown look refused"
check "status line" bash -c "\"\${@}\" status 2>&1 | grep -q 'HyprBro-Pink-Goofy (pink'" _ "${E[@]}" "$FIT/lib/cursorcli"

echo "== deck pairings (round 8)"
cur regular >/dev/null 2>&1
cur set deck-default >/dev/null 2>&1
for pair in golden-era:rainbow vaporwave:deck hackerman:phosphor hellfire:brimstone hyperborea:ice business:chrome; do
    LB ride "${pair%%:*}" --no-hooks >/dev/null
    [ "$(cur get look)" = "${pair#*:}" ] && [ "$(cur get source)" = deck ] && ok "${pair%%:*} brings ${pair#*:}" \
        || bad "${pair%%:*}: $(cur get look) ($(cur get source))"
done
check "business: a HyprBro look (still, as the deck caps it), not stock Adwaita" bash -c "[ \"\$(\"\$@\" get theme)\" = HyprBro-Chrome-Still ]" _ "${E[@]}" "$FIT/lib/cursorcli"
LB ride hackerman --no-hooks >/dev/null
cur set phosphor >/dev/null 2>&1; cur set deck-default >/dev/null 2>&1; keep
echo "== hand as main pointer"
check "open hand sentence" "${E[@]}" "$ROOT/bin/bro" use the open hand as my pointer
check "keeps Phosphor" test "$(cur get theme)" = HyprBro-Phosphor-Hand
keep
check "hand aliases and hotspots through both loaders" python3 "$FIT/tests/check_cursors.py" "$K" HyprBro-Phosphor-Hand
check "hand uses grab art with an index fingertip hotspot and leaves all other cursors alone" python3 -B - "$FIT/tests" "$K" <<'PY'
from pathlib import Path
import sys
import tempfile
sys.path.insert(0, sys.argv[1])
from check_stance import x11, xcursor_images
temp = tempfile.TemporaryDirectory()
arrow, hand = Path(temp.name, "arrow"), Path(temp.name, "hand")
x11.write(Path(sys.argv[2], "HyprBro-Phosphor"), arrow)
x11.write(Path(sys.argv[2], "HyprBro-Phosphor-Hand"), hand)
assert {p.name for p in arrow.iterdir()} == {p.name for p in hand.iterdir()}
for file in arrow.iterdir():
    if file.resolve().name != "default":
        assert file.read_bytes() == (hand / file.name).read_bytes(), file
for img, grab in zip(xcursor_images(hand / "left_ptr"), xcursor_images(hand / "grab"), strict=True):
    assert img["px"] == grab["px"]
    assert abs(img["xhot"] - img["w"] * 18 / 64) <= 1
    assert abs(img["yhot"] - img["w"] * 11 / 64) <= 1
    assert abs(grab["yhot"] - grab["w"] / 2) <= 1
    assert img["px"][4 * (img["w"] * img["yhot"] + img["xhot"]) + 3] > 127
PY
check "restore the arrow" "${E[@]}" "$ROOT/bin/bro" reset cursor pointer
check "original theme returns" test "$(cur get theme)" = HyprBro-Phosphor
cur set pink >/dev/null 2>&1
LB ride hellfire --no-hooks >/dev/null
[ "$(cur get look)" = pink ] && [ "$(cur get source)" = yours ] && ok "your pick (pink) wins on another deck" || bad "pick lost: $(cur get look)"
check "status says whose" bash -c "\"\$@\" status 2>&1 | grep -q 'your pick (Hellfire pairs Brimstone'" _ "${E[@]}" "$FIT/lib/cursorcli"
LB set cursor.theme '"Bibata-Modern-Ice"' --no-apply >/dev/null
cur set neon >/dev/null 2>&1
[ "$(cur get theme)" = Bibata-Modern-Ice ] && ok "an explicit cursor theme survives" || bad "lost theme: $(cur get theme)"
LB unset cursor.theme --no-apply >/dev/null
cur set deck-default >/dev/null 2>&1
[ "$(cur get look)" = brimstone ] && [ "$(cur get source)" = deck ] && ok "deck-default: Hellfire's brimstone again" || bad "deck-default: $(cur get look)"
check "sentence: let the deck pick the cursor" bash -c "\"\$@\" let the deck pick the cursor --dry-run 2>/dev/null | grep -Eqx 'bro (cursor set deck-default|reset cursor look|set cursor deck-default)'" _ "${E[@]}" "$ROOT/lingo/bin/bro-say"
LB ride golden-era --no-hooks >/dev/null

echo "== an install from before pairings keeps its cursor (upgrade pin)"
U="$T/upgrade"; mkdir -p "$U/home/.local/state/hyprbro/fit"
EU=(env -i PATH="/usr/bin:/bin" HOME="$U/home" LANG=C.UTF-8 TMPDIR="$T/tmp" HYPRBRO_ROOT="$ROOT" HYPRBRO_NO_LIVE=1 NO_COLOR=1)
"${EU[@]}" "$ROOT/longboard/bin/bro-longboard" ride vaporwave --no-hooks >/dev/null
echo '{}' >"$U/home/.local/state/hyprbro/fit/ledger.json"            # Fit was installed before
printf '. "%s/core/lib/hooks.sh"; . "%s/fit/lib/fit.sh"; fit_pairing_upgrade; fit_pairing_upgrade\n' "$ROOT" "$ROOT" >"$U/up.sh"
"${EU[@]}" bash "$U/up.sh" 2>/dev/null
[ "$("${EU[@]}" "$FIT/lib/cursorcli" get look)" = rainbow ] && [ "$("${EU[@]}" "$FIT/lib/cursorcli" get source)" = yours ] \
    && ok "riding vaporwave, the old rainbow stays (kept as your pick)" || bad "upgrade changed the cursor"
check "pinned once (marker)" test -f "$U/home/.local/state/hyprbro/fit/pairings-v1"
F2="$T/fresh"; mkdir -p "$F2/home"
EF=(env -i PATH="/usr/bin:/bin" HOME="$F2/home" LANG=C.UTF-8 TMPDIR="$T/tmp" HYPRBRO_ROOT="$ROOT" HYPRBRO_NO_LIVE=1 NO_COLOR=1)
"${EF[@]}" "$ROOT/longboard/bin/bro-longboard" ride vaporwave --no-hooks >/dev/null
"${EF[@]}" python3 "$FIT/lib/pairing.py" upgrade >/dev/null
[ "$("${EF[@]}" "$FIT/lib/cursorcli" get source)" = deck ] && ok "a fresh install gets the pairings (no pin)" || bad "fresh install pinned"

echo "== the launcher unit never names a release snapshot that gets pruned"
RL="$T/rel/release"; mkdir -p "$RL/0123abcd"; cp -r "$FIT" "$RL/0123abcd/fit"; mkdir -p "$RL/0123abcd/core/lib"; cp "$ROOT/core/lib/quick_args.py" "$RL/0123abcd/core/lib/"; ln -sfn 0123abcd "$RL/current"
out=$(python3 -I - "$RL/0123abcd/fit/toolkit" <<'PYC'
import sys; sys.path.insert(0, sys.argv[1]); import fitapply
print(dict(fitapply.launcher_units())["hyprbro-fit-launchers.service"])
PYC
)
grep -q "ExecStart=$RL/current/fit/bin/bro-fit" <<<"$out" && ok "ExecStart names release/current" || bad "unit: $(grep ExecStart= <<<"$out")"

echo "== the old flag form (Welcome's chip) and session-only"
cur set rainbow >/dev/null 2>&1
s=$(date +%s)
cur --regular --save >/dev/null 2>&1 && [ "$(cur get theme)" = HyprBro-Rainbow ] && ok "--regular --save -> HyprBro-Rainbow ($(( $(date +%s) - s )) s incl. the rainbow build)" || bad "--regular --save: $(cur get theme)"
keep
cur --goofy >/dev/null 2>&1; keep
[ "$(cur get stance)" = regular ] && ok "without --save nothing is saved" || bad "session-only saved"
check "session-only built the goofy rainbow" test -f "$K/HyprBro-Rainbow-Goofy/hyprcursors/default.hlc"
python3 "$FIT/tests/check_cursors.py" "$K" HyprBro-Rainbow-Goofy --frames 24 --stance goofy >/dev/null 2>&1 \
    && ok "rainbow goofy: 24 frames, mirrored hotspots" || bad "rainbow goofy check"
cur --goofy --save >/dev/null 2>&1; keep; [ "$(cur get theme)" = HyprBro-Rainbow-Goofy ] && ok "--goofy --save -> HyprBro-Rainbow-Goofy" || bad "--goofy --save"
for suffix in '' -Chill -Still; do mirror rainbow HyprBro-Rainbow "$suffix"; done
cur --soft --save >/dev/null 2>&1; keep; [ "$(cur get theme)" = HyprBro-Rainbow-Soft-Goofy ] && ok "--soft keeps the rainbow soft set" || bad "soft: $(cur get theme)"
cur regular >/dev/null 2>&1; keep
for suffix in '' -Chill -Still; do mirror rainbow HyprBro-Rainbow-Soft "$suffix" soft; done
cur set neon >/dev/null 2>&1; [ "$(cur get style)" = sharp ] && ok "a static look is always sharp" || bad "neon style"

echo "== guard + uninstall"
env -i PATH="/usr/bin:/bin" HOME="$H" XDG_CONFIG_HOME=/tmp/elsewhere HYPRBRO_ROOT="$ROOT" HYPRBRO_NO_LIVE=1 \
    "$FIT/lib/cursorcli" set pink >/dev/null 2>&1; [ $? = 3 ] && ok "guard: XDG outside HOME -> exit 3" || bad "guard"
"${E[@]}" "$FIT/hooks/install" --uninstall >/dev/null 2>&1
left=$(find "$I" -maxdepth 1 -name 'HyprBro*' -printf '%f ' 2>/dev/null || true)
[ -z "$left" ] && ok "uninstall removes every look" || bad "left after uninstall: $left"
echo "== $P ok, $F failed"
exit $(( F > 0 ))
