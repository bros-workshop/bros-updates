#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh" || exit 3  # test guard: docs/TEST-GUARD.md
# LongBoard tests: python unit tests + the bro-longboard CLI against a sandbox HOME, with FAKE hyprctl and
# noctalia binaries that record every call (so the "live" paths are exercised without a live session).
#   longboard/test/run.sh [unit|cli|nested]        (nested = live apply in a nested Hyprland, see nested.sh)
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
lb="$(dirname "$here")"
repo="$(dirname "$lb")"
export TMPDIR="${TMPDIR_LONGBOARD:-$HOME/.cache/hyprbro/tmp/longboard}"
mkdir -p "$TMPDIR"
W="$(mktemp -d "$TMPDIR/run.XXXXXX")"
pass=0 fail=0
ok() { pass=$((pass + 1)); printf '  ok   %s\n' "$*"; }
no() { fail=$((fail + 1)); printf '  FAIL %s\n' "$*"; }
check() { local d="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$d"; else no "$d"; fi; }

# sandbox: HOME and all four XDG dirs together (a split env once wrote the live ~/.config)
export HOME="$W/home" XDG_CONFIG_HOME="$W/home/.config" XDG_DATA_HOME="$W/home/.local/share" \
       XDG_STATE_HOME="$W/home/.local/state" XDG_CACHE_HOME="$W/home/.cache" HYPRBRO_TEST=1
mkdir -p "$HOME"
unset HYPRBRO_CONFIG HYPRBRO_STATE HYPRBRO_DECK HYPRBRO_SEND HYPRBRO_HYPR HYPRBRO_LIB HYPRLAND_INSTANCE_SIGNATURE NOCTALIA_CONFIG_HOME NOCTALIA_STATE_HOME
# a test root with only core + longboard + send, and lingo for the terminal colors (other components' hooks never run in these tests)
mkdir -p "$W/root"
for c in core lingo longboard send; do ln -s "$repo/$c" "$W/root/$c"; done
export HYPRBRO_ROOT="$W/root"
BL="$W/root/longboard/bin/bro-longboard"
ST="$HOME/.local/state/hyprbro"
CF="$HOME/.config"
# runtime hooks (deck) only run for registered components (core's registry, docs/COMPONENTS.md)
mkdir -p "$ST/installed"
for c in core longboard send; do echo "time=test" >"$ST/installed/$c"; done

# fakes
mkdir -p "$W/bin"
cat >"$W/bin/hyprctl" <<EOF
#!/bin/sh
echo "\$*" | tee -a "$W/both.log" >>"$W/hyprctl.log"
echo ok
EOF
cat >"$W/bin/noctalia" <<EOF
#!/bin/sh
echo "\$*" | tee -a "$W/both.log" >>"$W/noctalia.log"
case "\$*" in
  "msg status") echo '{"barVisible": true, "locked": false}' ;;
  "msg afterglow-status")
      if grep -q '^held_by = ' "$CF/noctalia/hyprbro.toml"; then
          echo '{"held_by":"Business in the Front"}'
      else
          echo '{"held_by":""}'
      fi ;;
  *) echo ok ;;
esac
EOF
chmod +x "$W/bin/hyprctl" "$W/bin/noctalia"

t_unit() {
    echo "== unit"
    if HYPRBRO_ROOT="$W/root" python3 -I "$here/test_unit.py" >"$W/unit.log" 2>&1; then ok "unit tests ($(grep -o 'Ran [0-9]* tests' "$W/unit.log"))"
    else no "unit tests"; tail -40 "$W/unit.log"; fi
    # opt-in decks (house rule 9) + the Zalgo deck, the Zalgo text helper, and tolerance of saved settings; each builds its own sandbox
    for t in test_optin test_zalgo test_tolerant test_tryon; do
        if python3 -I "$here/$t.py" >"$W/$t.log" 2>&1; then ok "$t ($(grep -o 'Ran [0-9]* tests' "$W/$t.log"))"
        else no "$t"; tail -40 "$W/$t.log"; fi
    done
}

t_cli() {
    echo "== cli (sandbox HOME, no live session)"
    export HYPRBRO_NO_LIVE=1
    check "list shows six decks" bash -c "[ \$('$BL' list | wc -l) -ge 6 ]"
    check "lint --all --strict passes" "$BL" lint --all --strict
    "$BL" ride golden-era >"$W/ride.log" 2>&1
    check "ride golden-era" grep -q "riding Golden Era" "$W/ride.log"
    check "resolved deck written" python3 -c "import json,sys; d=json.load(open('$ST/deck.json')); sys.exit(d['name']!='golden-era')"
    check "fragment written" test -f "$CF/hypr/hyprbro/20-longboard.lua"
    check "send fragment written by send's deck hook" test -f "$CF/hypr/hyprbro/80-send.lua"
    check "noctalia baseline written" grep -q 'source = "wallpaper"' "$CF/noctalia/hyprbro.toml"
    check "wallpaper in baseline = its store copy" bash -c "grep -q 'path = \"$HOME/.local/share/hyprbro/wallpapers/files/[0-9a-f]\{16\}.jpg\"' '$CF/noctalia/hyprbro.toml'"
    check "store copy = the deck's picture, byte for byte" bash -c "cmp -s \"\$(python3 -c 'import json; print(json.load(open(\"$ST/deck.json\"))[\"wallpaper\"])')\" '$repo/longboard/decks/golden-era/wallpaper.jpg'"
    check "no live calls in a sandbox" test ! -e "$W/hyprctl.log"
    check "current" bash -c "'$BL' current | grep -q '^golden-era'"
    "$BL" ride hellfire >/dev/null 2>&1
    check "custom palette written" test -f "$CF/noctalia/palettes/hyprbro-hellfire.json"
    check "baseline switched to custom" grep -q 'custom_palette = "hyprbro-hellfire"' "$CF/noctalia/hyprbro.toml"
    check "fragment follows the deck" grep -q '"decoration.rounding", 6 }' "$CF/hypr/hyprbro/20-longboard.lua"
    # overrides
    "$BL" set window.rounding 22 >/dev/null 2>&1
    check "set: override stored for the riding deck" grep -q '"rounding": 22' "$CF/hyprbro/deck-overrides.json"
    check "set: re-rode with the override" grep -q '"decoration.rounding", 22 }' "$CF/hypr/hyprbro/20-longboard.lua"
    check "set: invalid value refused" bash -c "! '$BL' set window.rounding 999"
    check "set: refused value not stored" bash -c "! grep -q 999 '$CF/hyprbro/deck-overrides.json'"
    "$BL" set --all window.border 3 --no-apply >/dev/null 2>&1
    check "set --all" bash -c "'$BL' get window.border --deck business | grep -qx 3"
    "$BL" unset window.rounding >/dev/null 2>&1
    check "unset" grep -q '"decoration.rounding", 6 }' "$CF/hypr/hyprbro/20-longboard.lua"
    "$BL" unset --all window.border >/dev/null 2>&1
    "$repo/bin/bro" window look shape pill >/dev/null 2>&1
    check "window preset applies all five shape keys" jq -e '
        ._resolved.looks.shape == "pill" and (.window | .rounding == 52 and
        .rounding_power == 2 and .gaps_in == 12 and .gaps_out == 24 and .border == 3)
    ' "$ST/deck.json"
    check "window preset rejects unknown choices" bash -c "! '$repo/bin/bro' window look shape missing"
    check "rejected preset leaves the deck riding Pill" jq -e '._resolved.looks.shape == "pill"' "$ST/deck.json"
    check "every-deck preset is saved, Business included" bash -c "'$repo/bin/bro' window look --all glass clear --no-apply && '$BL' lint business"
    "$repo/bin/bro" window look --all glass default --no-apply >/dev/null 2>&1
    check "every-deck reset leaves no overrides" jq -e '.all.window == null' "$CF/hyprbro/deck-overrides.json"
    local choice="$CF/hyprbro/deck-overrides.json" look="$repo/bin/bro"
    "$BL" set window.glow false --no-apply >/dev/null 2>&1
    "$BL" set --all window.border 3 --no-apply >/dev/null 2>&1
    "$look" window look shape '{"group":"shape","deck":"hellfire","overrides":{"rounding":13}}' >/dev/null
    check "Undo restores just the fields set before the preset" jq -e '
        .decks.hellfire.window == {"rounding":13,"glow":false} and .all.window == {"border":3}' "$choice"
    cp "$choice" "$W/before-invalid"
    for bad in '{"group":"shape","deck":"hellfire","overrides":{"glow":true}}' \
               '{"group":"shape","deck":"hellfire","overrides":{"rounding":NaN}}' \
               '{"group":"shape","deck":"hellfire","overrides":{"rounding":999}}' \
               '{"group":"shape","deck":"golden-era","overrides":{}}' \
               '{"group":"glass","deck":"hellfire","overrides":{}}'; do
        if "$look" window look shape "$bad" >/dev/null 2>&1; then no "accepted invalid window Undo"; fi
        check "invalid window Undo preserved the previous settings" cmp "$choice" "$W/before-invalid"
    done
    "$look" window look shape default >/dev/null
    check "reset inherits the shared border and leaves glow alone" jq -e '
        .decks.hellfire.window == {"glow":false} and .all.window == {"border":3}' "$choice"
    "$BL" unset window.glow --no-apply >/dev/null 2>&1
    "$BL" unset --all window.border --no-apply >/dev/null 2>&1
    "$look" window look shape pill >/dev/null
    "$repo/bin/bro" deck set palette.rainbow '"#ddeeff, #ffccdd"' >/dev/null 2>&1
    check "Customize color text saves an ordered list" jq -e '.palette.rainbow == ["#ddeeff", "#ffccdd"]' "$ST/deck.json"
    "$BL" unset palette.rainbow >/dev/null 2>&1
    for key in rounding rounding_power gaps_in gaps_out border; do
        "$BL" unset "window.$key" --no-apply >/dev/null 2>&1
    done
    "$BL" ride hellfire >/dev/null 2>&1
    # new deck
    "$BL" new my-deck --from brain-freeze >/dev/null 2>&1
    check "new deck extends" bash -c "'$BL' get palette.accent --deck my-deck | grep -qx '#6fd6ff'"
    check "new deck lints" "$BL" lint my-deck
    check "new: existing name refused" bash -c "! '$BL' new my-deck"
    check "new: a name in two words" bash -c "'$BL' new 'night owl' && jq -e '.name == \"night-owl\" and .title == \"Night Owl\"' '$CF/hyprbro/decks/night-owl/deck.json'"
    check "new: bad name refused" bash -c "! '$BL' new 'bad/name'"
    # export / import
    (cd "$W" && "$BL" export sunset-cruise >/dev/null 2>&1)
    check "old deck name exports the current .deck" test -s "$W/vaporwave.deck"
    check "deck file holds wallpaper + preview" bash -c "tar tzf '$W/vaporwave.deck' | grep -q 'vaporwave/wallpaper.jpg' && tar xzOf '$W/vaporwave.deck' vaporwave/preview.webp | head -c 12 | grep -aq WEBP"
    "$BL" import "$W/vaporwave.deck" --as cruise2 >/dev/null 2>&1
    check "import --as" bash -c "'$BL' list | grep -q cruise2"
    check "imported deck rides" "$BL" ride cruise2
    check "import twice refused" bash -c "! '$BL' import '$W/vaporwave.deck' --as cruise2"
    check "preview (no tty) prints the look" bash -c "'$BL' preview hellfire | grep -q 'glass   blur kawase'"
    check "doctor ok" "$BL" doctor
    check "pick falls back to a prompt without a display" bash -c "echo 1 | env -u WAYLAND_DISPLAY -u DISPLAY '$BL' pick --ui auto"
    check "bro dispatcher alias: bro deck" bash -c "HYPRBRO_ROOT='$W/root' '$repo/bin/bro' deck list | grep -q hellfire"
    unset HYPRBRO_NO_LIVE
}

t_live_fake() {
    echo "== live paths against fake hyprctl/noctalia"
    rm -f "$W/hyprctl.log" "$W/noctalia.log"
    # Also work when requested on its own. Only our recording stand-ins
    # may run in this scope, under the guard's private home.
    [[ "$W" == "$HYPRBRO_TEST_SANDBOX/"* && -x "$W/bin/hyprctl" && -x "$W/bin/noctalia" ]] || { no "private test commands"; return 1; }
    # A first ride creates both fragments and asks for a full reload.
    # Prime them offline so this check always exercises a change of Deck.
    HYPRBRO_NO_LIVE=1 "$BL" ride golden-era >"$W/prime.log" 2>&1 || { no "prime the Deck fragments"; return 1; }
    local -x HYPRBRO_NO_LIVE=0
    export HYPRBRO_HYPR_SIG=fake_sig HYPRBRO_HYPRCTL="$W/bin/hyprctl" HYPRBRO_NOCTALIA="$W/bin/noctalia"
    ride_done() { for _ in {1..80}; do [ -e "$ST/ride.unfinished" ] || break; sleep .1; done; }   # the rest follows out of sight
    "$BL" ride business >"$W/live.log" 2>&1
    ride_done
    check "hyprctl eval dofile(longboard fragment)" grep -q "^-i fake_sig eval dofile(.*$CF/hypr/hyprbro/20-longboard.lua" "$W/hyprctl.log"
    check "one ride = one batch (reload.log: one eval round, no reload)" bash -c "tail -n1 '$ST/reload.log' | grep -q 'eval 2: 20-longboard.lua 80-send.lua'"
    check "hyprctl eval dofile(send fragment) after it" bash -c "grep -n eval '$W/hyprctl.log' | tail -1 | grep -q 80-send.lua"
    check "noctalia: wallpaper-set first (the store copy)" bash -c "grep -m1 -v -e status -e config-get '$W/noctalia.log' | grep -q '^msg wallpaper-set $HOME/.local/share/hyprbro/wallpapers/files/'"
    check "noctalia: custom palette selected" grep -q '^msg color-scheme-set custom hyprbro-business' "$W/noctalia.log"
    check "Business holds Afterglow off" grep -qx 'held_mode = "off"' "$CF/noctalia/hyprbro.toml"
    check "Business leaves the personal schedule alone" bash -c "! grep -q 'config-set nightlight' '$W/noctalia.log' && test ! -e '$ST/longboard/nightlight-before'"
    check "noctalia: transition set" grep -q 'config-set wallpaper.transition \[ "fade" \]' "$W/noctalia.log"
    : >"$W/noctalia.log"
    "$BL" ride golden-era >/dev/null 2>&1
    ride_done
    check "leaving Business removes the hold" bash -c "! grep -q '^held_' '$CF/noctalia/hyprbro.toml' && ! grep -q 'config-set nightlight' '$W/noctalia.log'"
    check "golden-era: wallpaper-derived colors" grep -q 'color-scheme-set wallpaper m3-tonal-spot' "$W/noctalia.log"
    check "night light state cleared" test ! -e "$ST/longboard/nightlight-before"
    # Halfpipe hears first and waits for the picture the shell is told to show right after
    mkdir -p "$W/halfpipe/fake"
    : >"$W/halfpipe/fake/manifest"
    : >"$W/both.log"
    HYPRBRO_HALFPIPE_DIR="$W/halfpipe" "$BL" ride hackerman >/dev/null 2>&1
    ride_done
    check "on Halfpipe one message holds the change until the shell's picture" awk '
        /wait = \{ "noctalia-wallpaper" \}/ { asked = asked ? asked : NR }
        /msg wallpaper-set/ { told = told ? told : NR }
        END { exit !(asked && told && asked < told) }' "$W/both.log"
    check "…and nothing reloads" bash -c "tail -n1 '$ST/reload.log' | grep -q 'switch <-'"
    # bailed: fragment written, no live eval
    mkdir -p "$ST"; touch "$ST/bailed"; : >"$W/hyprctl.log"
    "$BL" ride hellfire >/dev/null 2>&1
    check "bailed: no live eval" bash -c "! grep -q eval '$W/hyprctl.log'"
    check "bailed: fragment still written" grep -q '"decoration.rounding", 6 }' "$CF/hypr/hyprbro/20-longboard.lua"
    rm -f "$ST/bailed"
    unset HYPRBRO_HYPR_SIG HYPRBRO_HYPRCTL HYPRBRO_NOCTALIA
}

t_wallpaper() {
    echo "== wallpaper library (bro wallpaper) — sample setup in a sandbox"
    local BW="$W/root/longboard/bin/bro-wallpaper" P="$HOME/Pictures/Wallpapers" S="$HOME/.local/share/hyprbro/wallpapers"
    export HYPRBRO_NO_LIVE=1
    : >"$W/noctalia.log"          # t_live_fake wrote to the stand-in on purpose; from here on nothing may
    mkdir -p "$P" "$CF/hyprbro"
    cp "$repo/longboard/wallpapers/mikes-shot.jpg" "$P/Sample wallpaper.jpg"
    python3 -c "
from PIL import Image
Image.new('RGB', (1920, 1080), (30, 60, 90)).save('$P/Glacier.jpg')
Image.new('RGB', (1600, 900), (90, 30, 60)).save('$P/Night Drive.jpg')"
    printf '{"version":1,"all":{},"decks":{"golden-era":{"wallpaper":"%s","wallpapers":{"mode":"continuation"}}}}\n' \
        "$P/Sample wallpaper.jpg" >"$CF/hyprbro/deck-overrides.json"
    "$BL" ride golden-era >/dev/null 2>&1
    "$BW" list --json >"$W/wl.json" 2>"$W/wl.err"
    check "list --json: three groups in order (This deck, BrOS collection, Yours)" python3 -c "
import json,sys; l=json.load(open('$W/wl.json')); g=[i['group'] for i in l]
sys.exit(not (g and g == sorted(g, key=['deck','collection','yours'].index) and set(g) == {'deck','collection','yours'}))"
    check "Mike's Shot: BrOS pick, credited, licensed" python3 -c "
import json,sys; l=json.load(open('$W/wl.json')); m=[i for i in l if i['id']=='bros:mikes-shot'][0]
sys.exit(not (m['pick'] is True and m['credit']=='photo by Mike' and m['license']=='CC0-1.0' and m['label'].startswith('★ ')))"
    check "the shipped photo carries no EXIF/GPS (only a JFIF header)" python3 -c "
from PIL import Image; import sys; im=Image.open('$repo/longboard/wallpapers/mikes-shot.jpg')
sys.exit(not (len(im.getexif()) == 0 and set(im.info) <= {'jfif','jfif_density','jfif_unit','jfif_version','progression','progressive'} and im.size == (1920, 1200)))"
    check "LICENSES.md credits it" grep -q "CC0-1.0" "$repo/longboard/LICENSES.md"
    check "the infinite set shows as current" python3 -c "
import json,sys; l=json.load(open('$W/wl.json')); sys.exit([i['id'] for i in l if i['current']] != ['deck:golden-era:continuation'])"
    check "sets are listed with their panels; the deck's own picture is in This deck" python3 -c "
import json,sys; l={i['id']:i for i in json.load(open('$W/wl.json'))}
sys.exit(not (l['deck:golden-era']['group']=='deck' and len(l['deck:golden-era:continuation']['files'])==3 and 'deck:hellfire:variants' in l))"
    # Wallpaper round trip: one picture brings the bundled photo back; infinite brings the set back
    "$BL" set wallpapers.mode single >/dev/null 2>&1
    check "bro make wallpapers one picture -> bundled photo (byte-identical store copy)" bash -c "f=\$(python3 -c 'import json; print(json.load(open(\"$ST/deck.json\"))[\"wallpaper\"])'); [[ \$f == $S/files/* ]] && cmp -s \"\$f\" '$P/Sample wallpaper.jpg'"
    "$BW" mode infinite >/dev/null 2>&1
    check "bro wallpaper mode infinite -> the set again, his override intact" python3 -c "
import json,sys; w=json.load(open('$ST/wallpapers.json')); o=json.load(open('$CF/hyprbro/deck-overrides.json'))['decks']['golden-era']
sys.exit(not (w['mode']=='continuation' and o['wallpaper'].endswith('Sample wallpaper.jpg')))"
    # picking: by title (punctuation-blind), by id, by path; always a store path in the overrides
    "$BW" set "mikes shot" >/dev/null 2>&1
    check "set by title ('mikes shot' = Mike's Shot): single mode, store path" python3 -c "
import json,sys; o=json.load(open('$CF/hyprbro/deck-overrides.json'))['decks']['golden-era']
sys.exit(not (o['wallpapers']['mode']=='single' and o['wallpaper'].startswith('$S/files/')))"
    "$BW" set "$P/Glacier.jpg" >/dev/null 2>&1
    check "set by path" bash -c "'$BW' | head -1 | grep -q Glacier"
    "$BW" set deck:golden-era >/dev/null 2>&1
    check "the deck's own picture = no pick in the overrides" python3 -c "
import json,sys; o=json.load(open('$CF/hyprbro/deck-overrides.json'))['decks'].get('golden-era',{}); sys.exit('wallpaper' in o)"
    check "unknown wallpaper refused (exit 2)" bash -c "'$BW' set 'no such picture' >/dev/null 2>&1; [ \$? = 2 ]"
    "$BL" set window.rounding 21 --no-apply >/dev/null
    "$BW" undo >/dev/null 2>&1
    check "undo: the previous pick (Glacier) is back" bash -c "'$BW' | head -1 | grep -q Glacier"
    local ov="$CF/hyprbro/deck-overrides.json"
    cp "$ov" "$W/before-shared-art"
    "$BW" set --every-deck "Night Drive" >/dev/null
    "$BW" undo >/dev/null
    check "one shared pick restored both layers" cmp "$W/before-shared-art" "$ov"
    cp "$CF/hyprbro/wallpapers.json" "$W/preferences" 2>/dev/null || printf '{"version":1}\n' >"$W/preferences"
    printf 'not json\n' >"$CF/hyprbro/wallpapers.json"
    if "$BW" follow-deck off >/dev/null 2>&1; then no "unreadable library accepted an edit"; fi
    check "unreadable wallpaper preferences remained intact" grep -qx 'not json' "$CF/hyprbro/wallpapers.json"
    cp "$W/preferences" "$CF/hyprbro/wallpapers.json"
    check "undo preserved a window change made afterwards" jq -e \
        '.decks["golden-era"].window.rounding == 21' "$CF/hyprbro/deck-overrides.json"
    "$BW" try "Night Drive" >/dev/null
    "$BW" try infinite >/dev/null
    "$BW" undo >/dev/null
    check "one undo returns to the picture before the first try" bash -c "'$BW' | head -1 | grep -q Glacier"
    "$BW" mode variants >/dev/null
    "$BL" set wallpapers.mode continuation --no-apply >/dev/null
    if "$BW" undo >/dev/null 2>&1; then no "a stale Undo replaced a later choice"; fi
    check "undo refused a newer mode" jq -e '.decks["golden-era"].wallpapers.mode == "continuation"' \
        "$CF/hyprbro/deck-overrides.json"
    "$BW" mode single >/dev/null
    # a user-made set: three pictures -> variants, valid for Kickflip's walls contract
    "$BW" set "Glacier" "Night Drive" "mikes shot" --name "my three" >/dev/null 2>&1
    check "three pictures -> your set (variants), wallpapers.json cycle = 3 store copies" python3 -c "
import json,sys,os; w=json.load(open('$ST/wallpapers.json'))
sys.exit(not (w['mode']=='variants' and len(w['cycle'])==3 and all(p.startswith('$S/files/') and os.path.isfile(p) for p in w['cycle'])
             and w['by_workspace']['4']==w['cycle'][0]))"
    check "your set is listed under Yours and is current" python3 -c "
import json,sys,subprocess; l=json.loads(subprocess.run(['$BW','list','--json'],capture_output=True,text=True).stdout)
m=[i for i in l if i['id']=='set:my three'][0]; sys.exit(not (m['group']=='yours' and m['current']))"
    # folders, thumbnails at add time
    mkdir -p "$HOME/More"; cp "$P/Glacier.jpg" "$HOME/More/Copy of Glacier.jpg"; python3 -c "from PIL import Image; Image.new('RGB',(800,600),(1,2,3)).save('$HOME/More/Small.png')"
    "$BW" add "$HOME/More" >"$W/add.log" 2>&1
    check "add a folder: remembered, thumbnails made then (not on open; a duplicate shares one)" bash -c "grep -q '\"~/More\"' '$CF/hyprbro/wallpapers.json' && [ \$(ls '$S'/thumbs/*/thumb.jpg | wc -l) -eq 2 ]"
    check "same picture in two folders is listed once" python3 -c "
import json,sys,subprocess; l=json.loads(subprocess.run(['$BW','list','--json','--group','yours'],capture_output=True,text=True).stdout)
sys.exit(sum(1 for i in l if i['kind']=='picture' and 'Glacier' in i['title']) != 1)"
    "$BW" refresh >/dev/null 2>&1
    check "refresh: every item has a thumbnail or set card ({dir}/thumb.jpg for HyprBro Customize)" python3 -c "
import json,sys,os,subprocess; l=json.loads(subprocess.run(['$BW','list','--json'],capture_output=True,text=True).stdout)
sys.exit(not all(i['thumb'] and os.path.isfile(i['thumb']) and i['path']==i['thumb'] and i['thumb'].endswith('/thumb.jpg') for i in l))"
    # colors + follow-deck
    "$BW" colors deck >/dev/null 2>&1
    check "colors deck -> noctalia.palette deck for this deck" python3 -c "
import json,sys; d=json.load(open('$ST/deck.json')); sys.exit(d['noctalia']['palette']!='deck')"
    "$BW" colors picture >/dev/null 2>&1
    "$BW" set "mikes shot" >/dev/null 2>&1
    "$BW" follow-deck off >/dev/null 2>&1
    check "follow-deck off: your pick moves to every deck (overrides all)" python3 -c "
import json,sys; o=json.load(open('$CF/hyprbro/deck-overrides.json')); sys.exit(not (o['all'].get('wallpaper','').startswith('$S/files/') and 'wallpaper' not in o['decks'].get('golden-era',{})))"
    "$BL" ride hellfire >/dev/null 2>&1
    check "...and rides with you: hellfire shows Mike's Shot" bash -c "'$BW' | head -1 | grep -q \"Mike's Shot\""
    "$BW" follow-deck on >/dev/null 2>&1
    "$BL" ride hellfire >/dev/null 2>&1
    check "follow-deck on: the pick goes back to its deck (hellfire's own art again elsewhere)" bash -c "'$BW' | head -1 | grep -q \"Mike's Shot\" && '$BL' ride golden-era >/dev/null 2>&1 && ! '$BW' | head -1 | grep -q \"Mike's Shot\""
    "$BW" set "mikes shot" >/dev/null 2>&1
    "$BW" mode infinite >/dev/null 2>&1
    check "mode default restores the deck's mode" "$BW" mode default
    check "mode reset preserves the picture" jq -e '
        .decks["golden-era"] | has("wallpaper") and (.wallpapers.mode == null)
    ' "$CF/hyprbro/deck-overrides.json"
    "$BW" follow-deck off >/dev/null 2>&1
    "$BW" colors deck >/dev/null 2>&1
    check "colors default clears the every-deck palette" "$BW" colors default
    check "colors reset preserves the every-deck picture" jq -e '
        .all | has("wallpaper") and (.noctalia.palette == null)
    ' "$CF/hyprbro/deck-overrides.json"
    "$BW" follow-deck on >/dev/null 2>&1
    check "choices JSON marks the current mode" python3 -c "
import json,sys,subprocess; c=json.loads(subprocess.run(['$BW','choices','mode'],capture_output=True,text=True).stdout); sys.exit(sum(x['current'] for x in c)!=1)"
    check "no Noctalia message from a sandbox without a test compositor" bash -c "[ ! -s '$W/noctalia.log' ] || ! grep -q wallpaper-set '$W/noctalia.log'"
    check "Customize pages parse and use only existing bro wallpaper commands" python3 -c "
import json,sys,subprocess
cmds = subprocess.run(['$BW','--help'],capture_output=True,text=True).stdout
for f in ('wallpapers','longboard'):
    pg = json.load(open('$repo/longboard/customize/'+f+'.json'))
    for sec in pg['sections']:
        for o in sec['options']:
            for argv in [o.get('set') or [], (o.get('choices_from') or {}).get('argv') or []]:
                if argv[:2] == ['bro','wallpaper'] and argv[2] != '{value}': assert argv[2] in cmds, argv
"
    rm -rf "$HOME/Pictures" "$HOME/More" "$CF/hyprbro/wallpapers.json"
    rm -f "$CF/hyprbro/deck-overrides.json"
    "$BL" ride golden-era >/dev/null 2>&1
}

t_release() {
    echo "== releases come and go, the pictures stay (bro release keeps current + previous)"
    export HYPRBRO_NO_LIVE=1
    local L="$W/lib/release" c
    mkdir -p "$L/111111111111" "$CF/hyprbro"
    for c in core longboard send; do cp -r "$repo/$c" "$L/111111111111/$c"; done
    rm -rf "$L/111111111111/longboard/test" "$L/111111111111/longboard/shots"
    ln -sfn 111111111111 "$L/current"
    # infinite wallpapers on golden-era -> panels + the single picture all handed out
    printf '{"version":1,"all":{},"decks":{"golden-era":{"wallpapers":{"mode":"continuation"}}}}\n' >"$CF/hyprbro/deck-overrides.json"
    HYPRBRO_ROOT="$L/current" "$L/current/longboard/bin/bro-longboard" ride golden-era >"$W/rel.log" 2>&1
    check "ride from a release" grep -q "riding Golden Era" "$W/rel.log"
    for c in 222222222222 333333333333; do                       # two releases later the first one is pruned
        cp -r "$L/$(readlink "$L/current")" "$L/$c"; ln -sfn "$c" "$L/current"
    done
    rm -rf "$L/111111111111" "$L/222222222222"
    python3 -I - "$ST" "$CF" "$L" >"$W/rel-paths.txt" <<'PY'
import json, sys, tomllib, os
st, cf, rel = sys.argv[1:4]
d = json.load(open(f"{st}/deck.json")); w = json.load(open(f"{st}/wallpapers.json"))
b = tomllib.load(open(f"{cf}/noctalia/hyprbro.toml", "rb"))
paths = [d["wallpaper"], *d["wallpapers"]["active"], *w["cycle"], *w.get("display", []), w["fallback"],
         b["wallpaper.default"]["path"] if "wallpaper.default" in b else b.get("wallpaper", {}).get("default", {}).get("path", "")]
for p in paths:
    print(("ok " if os.path.isfile(p) and "/release/" not in p else "DEAD ") + p)
PY
    check "after two releases every handed-out path still resolves (deck, wallpapers.json, Noctalia)" bash -c "! grep -q '^DEAD' '$W/rel-paths.txt' && [ \$(grep -c '^ok' '$W/rel-paths.txt') -ge 8 ]"
    check "nothing handed out points into a release (only _resolved records where it came from)" bash -c "python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); d.pop(\"_resolved\"); sys.exit(\"/release/\" in json.dumps(d))' '$ST/deck.json' && ! grep -q '/release/' '$ST/wallpapers.json' '$CF/noctalia/hyprbro.toml'"
    check "deck source, directory and wallpaper source map survive pruning via current" python3 -I - "$ST/deck.json" "$L/current" <<'PYTEST'
import json, sys
from pathlib import Path
meta = json.loads(Path(sys.argv[1]).read_text())["_resolved"]
sources = list(meta["wallpaper_sources"].values())
assert sources
for path in map(Path, [meta["dir"], meta["source"], *sources]):
    assert path.is_relative_to(sys.argv[2]) and path.exists(), path
PYTEST
    rm -f "$CF/hyprbro/deck-overrides.json"
    rm -rf "$W/lib"
    "$BL" ride golden-era >/dev/null 2>&1
}

case "${1:-all}" in
    unit) t_unit ;; cli) t_cli ;; live) t_live_fake ;;
    nested) exec "$here/nested.sh" ;;
    release) t_release ;;
    wallpaper) t_wallpaper ;;
    all) t_unit; t_cli; t_live_fake; t_wallpaper; t_release ;;
esac
echo "longboard tests: $pass passed, $fail failed  (work dir $W)"
[ "$fail" -eq 0 ] && rm -rf "$W"
[ "$fail" -eq 0 ]
