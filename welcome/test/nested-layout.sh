#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Every chapter, every options page, at 1280x720 logical (1920x1080 at scale 1.5) and at 1920x1080 logical:
# no option label may be covered by the coach card's header, lil bro, the gem rail, the footer, the pager or a toast,
# cut off by the options area, elided, or off screen (test/layout_check.py on Welcome's own `measure` snapshot).
# Also: a toast never lands on an option, sample windows stay clear of the card, the lock chapter's "try it" docks
# the card out of the preview window's way and closing it puts the preview away.
# Runs in a hidden nested Hyprland (special workspace, headless output WLC, never the live IPC).
#   test/nested-layout.sh            -> ~/.cache/hyprbro/tmp/welcome/layout/ (stills <size>-<chapter>-p<n>.png)
set -u
here=$(cd "$(dirname "$0")" && pwd)
export TMPDIR="${TMPDIR_WELCOME:-$HOME/.cache/hyprbro/tmp/welcome}"; mkdir -p "$TMPDIR"
OUT="$TMPDIR/layout"; rm -rf "$OUT"; mkdir -p "$OUT/snap"
. "$here/nested-lib.sh"
. "$here/world.sh"
fails=0 checks=0
ok() { printf '  ✓ %s\n' "$*"; }
no() { printf '  ✗ %s\n' "$*"; fails=$((fails + 1)); }
world_setup "$OUT/world"
nested_start "$OUT" "$SB" "$here/nested.lua" 1920x1080 1.5 || exit 1
trap 'nested_stop' EXIT
N=(WAYLAND_DISPLAY="$NSOCK" HYPRLAND_INSTANCE_SIGNATURE="$NSIG" HYPRBRO_HYPR_SIG="$NSIG" HYPRBRO_NO_LIVE=0)
wenv "${N[@]}" WELCOME_TEST_WALLPAPER="$REPO/longboard/decks/golden-era/wallpaper.jpg" qs -p "$here/bg/shell.qml" >"$OUT/bg.log" 2>&1 &
CLIENT_PIDS+=($!)
QML="$REPO/welcome/ui/shell.qml"
wenv "${N[@]}" "$TR/bin/bro" welcome --route full --chapter hello >"$OUT/welcome.log" 2>&1 &
CLIENT_PIDS+=($!)
ipc() { wenv "${N[@]}" qs -p "$QML" ipc call welcome "$@" 2>>"$OUT/ipc.err"; }
jq_() { python3 -c "import json,sys; d=json.loads(sys.argv[1]); print(eval(sys.argv[2]))" "$1" "$2" 2>/dev/null; }
for _ in $(seq 1 120); do [ "$(jq_ "$(ipc where)" 'd["chapter"]')" = hello ] && break; sleep 0.25; done
chapters=$(python3 -c "import json; print(' '.join(json.load(open('$REPO/welcome/data/chapters.json'))['routes']['full']))")

size() { # WxH SCALE
    nhc eval "hl.monitor({ output = \"WLC\", mode = \"$1\", position = \"4000x0\", scale = $2 })" >/dev/null
    sleep 1.5
}
ready_pages() {
    local chapter=$1 count last='' stable=0 deadline=$((SECONDS + 60))
    while (( SECONDS < deadline )); do
        if count=$(ipc measure | python3 -I "$here/layout_check.py" --ready-pages "$chapter" 2>/dev/null); then
            if [[ $count == "$last" ]]; then
                stable=$((stable + 1))
                if (( stable >= 2 )); then echo "$count"; return 0; fi
            else
                last=$count
                stable=0
            fi
        else
            last=
            stable=0
        fi
        sleep 0.4
    done
    return 1
}
sweep() { # TAG
    local tag=$1 c n p snap probs
    for c in $chapters; do
        ipc go "$c"
        if ! n=$(ready_pages "$c"); then no "$tag $c: page count never settled on visible content"; continue; fi
        for ((p=0; p<n || p==0; p++)); do
            [ "$n" -gt 1 ] && { ipc page "$p"; sleep 0.7; }
            snap="$OUT/snap/$tag-$c-p$((p + 1)).json"
            for _ in 1 2 3 4; do ipc measure >"$snap" && python3 -c "import json,sys; json.load(open(sys.argv[1]))" "$snap" 2>/dev/null && break; sleep 0.8; done
            nested_shot "$OUT/$tag-$c-p$((p + 1)).png"
            checks=$((checks + 1))
            if probs=$(python3 -I "$here/layout_check.py" "$snap" --expect-chapter "$c" --expect-page "$p" --expect-pages "$n"); then
                ok "$tag $c$([ "$n" -gt 1 ] && echo " page $((p + 1))/$n"): $(jq_ "$(cat "$snap")" 'len(d["labels"])') labels readable"
            else
                no "$tag $c page $((p + 1))/$n:"; printf '%s\n' "$probs" | head -8 | sed 's/^/      /'
            fi
        done
    done
    # a toast must never land on an option (it takes over lil bro's speech line)
    ipc go glass; sleep 2.2; ipc say "applied the recommendations: 52 BrOS picks (a long toast to see where it goes)"; sleep 0.6
    snap="$OUT/snap/$tag-toast.json"; ipc measure >"$snap"; checks=$((checks + 1))
    if probs=$(python3 -I "$here/layout_check.py" "$snap"); then ok "$tag toast on glass: no option covered"; else no "$tag toast:"; printf '%s\n' "$probs" | head -5; fi
    nested_shot "$OUT/$tag-toast.png"
    # Both panes must fit beside the coach, with a clear gutter for the beam.
    python3 - "$(ipc measure)" "$(nhc -j clients)" "$(nhc -j monitors)" <<'PY' && ok "$tag sample split" || no "$tag sample geometry"
import json, sys
m, clients, monitors = map(json.loads, sys.argv[1:])
mon = next(x for x in monitors if x["name"] == "WLC")
card = m["card"]
def pane(tag):
    w = next(w for w in clients if w["title"] == "bro-welcome-sample-" + tag)
    return (w["at"][0] - mon["x"], w["at"][1] - mon["y"], *w["size"])
a, b = pane("a"), pane("b")
beam = m["sampleBeam"]
for x, y, width, height in (a, b):
    assert 8 <= x - card["x"] - card["w"] <= 16, (x, card)
    assert 8 <= m["screen"]["w"] - x - width <= 16, (x, width)
assert abs(a[1] - card["y"]) <= 3 and abs(b[1] + b[3] - card["y"] - card["h"]) <= 3, (a, b, card)
assert 8 <= b[1] - a[1] - a[3] <= 16, (a, b)
assert a[1] + a[3] < beam["y"] < b[1] and a[0] < beam["x"] < a[0] + a[2], (a, b, beam)
PY
}

echo "== 1920x1080 at scale 1.5 (1280x720 logical)"
size 1920x1080 1.5; sweep 1280x720
echo "== the lock screen chapter: try it docks the card, closing puts the preview away"
ipc go lock; sleep 2.4
base=$(nhc -j clients | python3 -c 'import json,sys; print(len(json.load(sys.stdin)))')
ipc action try; sleep 2.5
pv=$(nhc -j clients | python3 -c 'import json,sys; print(sum(1 for c in json.load(sys.stdin) if c["class"] == "hyprbro-bouncer-preview"))')
[ "$pv" = 1 ] && ok "try it: one preview window" || no "try it: $pv preview windows"
ipc action try; sleep 2.5
pv=$(nhc -j clients | python3 -c 'import json,sys; print(sum(1 for c in json.load(sys.stdin) if c["class"] == "hyprbro-bouncer-preview"))')
[ "$pv" = 1 ] && ok "try it twice: still one preview (the first one went away; no stacking)" || no "try it twice: $pv preview windows"
w=$(ipc where); [ "$(jq_ "$w" 'd["docked"]')" = True ] && ok "the card docked to a pill while the preview is up" || no "card not docked: $w"
avoid=$(python3 - "$(nhc -j clients)" "$(nhc -j monitors)" <<'PY'
import json, sys
cl, mons = json.loads(sys.argv[1]), json.loads(sys.argv[2])
mon = next(x for x in mons if x["name"] == "WLC")
w = next(c for c in cl if c["class"] == "hyprbro-bouncer-preview")
print(f'{w["at"][0] - mon["x"]},{w["at"][1] - mon["y"]},{w["size"][0]},{w["size"][1]}')
PY
)
ipc measure >"$OUT/snap/lock-docked.json"; nested_shot "$OUT/1280x720-lock-try.png"
if probs=$(python3 -I "$here/layout_check.py" "$OUT/snap/lock-docked.json" --avoid "$avoid"); then ok "the docked card stays clear of the preview window ($avoid)"; else no "docked:"; printf '%s\n' "$probs"; fi
ipc go saver; sleep 2.5
after=$(nhc -j clients | python3 -c 'import json,sys; print(len(json.load(sys.stdin)))')
[ "$after" = "$base" ] && ok "leaving the chapter put the preview away ($base windows, as before)" || no "windows: $base before, $after after leaving"

echo "== 1920x1080 at scale 1"
size 1920x1080 1; sweep 1920x1080
ipc quit >/dev/null 2>&1; sleep 0.8
while IFS= read -r line; do no "QML: $line"; done < <(grep -m5 -E "TypeError|ReferenceError|Cannot read|unavailable" "$OUT/welcome.log")
echo
[ $fails = 0 ] && echo "welcome layout: all $checks snapshots passed" || echo "welcome layout: $fails failed ($checks snapshots)"
exit $((fails > 0))
