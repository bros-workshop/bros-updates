#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Welcome's test world and wallpaper, with Top Shelf's hidden parent-output configuration.
# Run all states, or pass state names to capture a subset. STUDIO_SHOTS can override the output directory.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
# shellcheck disable=SC1091
. "$here/../../welcome/test/world.sh"

parent_runtime=${XDG_RUNTIME_DIR:?No parent XDG runtime}
parent_socket=${WAYLAND_DISPLAY:?No parent Wayland display}
[[ "$parent_socket" = /* ]] || parent_socket="$parent_runtime/$parent_socket"
[[ -S "$parent_socket" ]] || { echo "Parent Wayland socket missing" >&2; exit 1; }
export TMPDIR=${TMPDIR_STUDIO:-$HOME/.cache/hyprbro/tmp/studio}
mkdir -p "$TMPDIR"
out=$(mktemp -d "$TMPDIR/layout.XXXXXX")
shots=${STUDIO_SHOTS:-$here/../shots}
mkdir -p "$shots"
printf 'Session evidence in %s\n' "$out"

# Isolate the initial deck resolution as well as all subsequent owner calls.
mkdir -m 700 "$out/setup-runtime"
XDG_RUNTIME_DIR="$out/setup-runtime" world_setup "$out/world"
for component in "$REPO"/*/component.json; do
    dir=${component%/component.json}
    [[ -e "$TR/${dir##*/}" ]] || ln -s "$dir" "$TR/${dir##*/}"
done
# Snapshot the UI so concurrent source edits cannot hot-reload a measured window.
rm -f "$TR/studio"
mkdir "$TR/studio"
cp -rL "$REPO/studio/ui" "$TR/studio/ui"
ln -s "$REPO/studio/bin" "$REPO/studio/share" "$REPO/studio/model.py" "$REPO/studio/component.json" "$REPO/studio/lingo.toml" "$TR/studio/"
# The success page still queries its actual provider. Only this test-exclusive page fails.
pages="$SB/.local/share/hyprbro/customize"
jq '.id = "studio-test-failure" | .title = "Provider failure" | .sections[0].options[0].choices_from.argv = ["/usr/bin/false"]' \
    "$pages/boombox.json" >"$out/studio-test-failure.json"

runtime=$(mktemp -d "/run/user/$(id -u)/st.XXXXXX")
WENV+=(XDG_RUNTIME_DIR="$runtime" PATH="$TR/bin:/usr/bin:/bin" WELCOME_BRO= HYPRBRO_NO_LIVE=1)
mapfile -t bus < <(wenv dbus-daemon --session --fork --print-address=1 --print-pid=1)
WENV+=(DBUS_SESSION_BUS_ADDRESS="${bus[0]}")
compositor='' studio='' wallpaper=''
cleanup() {
    local result=$?
    for pid in "$studio" "$wallpaper" "$compositor" "${bus[1]}"; do
        [[ -z "$pid" ]] || kill "$pid" 2>/dev/null || true
    done
    wait 2>/dev/null || true
    if [[ -n "${signature:-}" ]]; then
        cp "$runtime/hypr/$signature/hyprland.log" "$out/hyprland-runtime.log" 2>/dev/null || true
    fi
    rm -rf -- "$runtime"
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

sed -e 's|^hl\.monitor({ output = "WAYLAND-1".*|hl.monitor({ output = "WAYLAND-1", disabled = true })|' \
    -e 's/@SIZE@/1920x1080/' -e 's/@SCALE@/1.5/' "$REPO/welcome/test/nested.lua" >"$out/nested.lua"
cat >>"$out/nested.lua" <<'LUA'
hl.config({ decoration = { active_opacity = 1.0, inactive_opacity = 1.0 } })
hl.window_rule({
    match = { title = "^BrOS Studio$" },
    float = true, center = true,
})
LUA
"${WENV[@]}" WAYLAND_DISPLAY="$parent_socket" HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 \
    nice -n 10 Hyprland -c "$out/nested.lua" >"$out/hyprland.log" 2>&1 &
compositor=$!

signature='' socket=''
for (( attempt=0; attempt<100; attempt++ )); do
    for lock in "$runtime"/hypr/*/hyprland.lock; do
        [[ -r "$lock" ]] || continue
        { read -r pid; read -r socket; } < "$lock" || continue
        [[ "$pid" = "$compositor" ]] || continue
        signature=${lock%/hyprland.lock}
        signature=${signature##*/}
        break 2
    done
    kill -0 "$compositor" || { tail -20 "$out/hyprland.log" >&2; exit 1; }
    sleep 0.1
done
[[ -n "$signature" && -S "$runtime/$socket" ]] || { echo "Nested socket missing" >&2; exit 1; }
WENV+=(WAYLAND_DISPLAY="$socket" HYPRLAND_INSTANCE_SIGNATURE="$signature" HYPRBRO_HYPR_SIG="$signature")
hc() { wenv hyprctl -i "$signature" "$@"; }
hc output create headless WLC >/dev/null
hc dispatch 'hl.dsp.focus({ monitor = "WLC" })' >/dev/null
"${WENV[@]}" WELCOME_TEST_WALLPAPER="$REPO/longboard/decks/golden-era/wallpaper.jpg" \
    nice -n 10 qs -p "$REPO/welcome/test/bg/shell.qml" >"$out/wallpaper.log" 2>&1 &
wallpaper=$!

size() {
    local mode=$1 scale=$2
    hc eval "hl.monitor({ output = \"WLC\", mode = \"$mode\", position = \"4000x0\", scale = $scale })" >/dev/null
    for (( attempt=0; attempt<50; attempt++ )); do
        if hc monitors -j | jq -e --argjson w "${mode%x*}" --argjson h "${mode#*x}" --argjson s "$scale" \
            'any(.[]; .name == "WLC" and .width == $w and .height == $h and .scale == $s)' >/dev/null; then return; fi
        sleep 0.1
    done
    echo "Output never reached $mode at $scale" >&2
    return 1
}

window() {
    hc clients -j | jq -ce --arg title "${1:-BrOS Studio}" 'first(.[] | select(.title == $title)) // empty'
}

verify_motion() {
    local window_json=$1 evidence=$2 area first second
    # Compare only the center of the animated surface after the window's opening transition.
    area=$(jq -er '
        (.size[0] / 4 | floor) as $x | (.size[1] / 4 | floor) as $y
        | "\(.at[0] + $x),\(.at[1] + $y) \(2 * $x)x\(2 * $y)"
    ' "$window_json")
    sleep 0.35
    wenv grim -g "$area" "$evidence-motion-1.png"
    sleep 0.17
    wenv grim -g "$area" "$evidence-motion-2.png"
    first=$(magick identify -format '%#' "$evidence-motion-1.png")
    second=$(magick identify -format '%#' "$evidence-motion-2.png")
    [[ "$first" != "$second" ]] || { echo "Effects demo produced identical frames" >&2; return 1; }
}

capture() {
    local state=$1 tag=$2 log="$out/$2-$1.log" key='' value='' search='' spin='' page='' image area geometry=''
    local -a args=() region=(-o WLC)
    local bro_override=''
    local width=1280 height=760 io_stamp ready_ms diagnostic filter
    case "$state" in
        slow-lock) page=bouncer; key=prism_shape; value=d8; bro_override="$out/slow-renderer" ;;
        updates) page=updates; key=update.trust ;;
        boot) page=boot; key=dropin.limine.style ;;
        palette) page=longboard; key=palette.rainbow ;;
        window-color) page=windows; key=window.shadow_color ;;
        live-window) page=windows; key=window.rounding ;;
        jazz-entrance|jazz-curtain)
            page=boombox; key=welcome_chime; value=jazz-entrance
            local label="The Entrance"
            if [[ $state = jazz-curtain ]]; then value=jazz-curtain-up; label="Curtain Up"; fi
            wenv python3 -IB "$TR/studio/model.py" choices "$page" "$key" |
                jq -e --arg value "$value" --arg label "$label" '
                    all(.choices[]; .label | contains("Call and Answer") | not)
                    and any(.choices[]; .value == $value and (.label | contains($label)))' >/dev/null
            ;;
        crystal|playing|alerts|password|wrong) page=bouncer; key=prism_shape; value=d20 ;;
        market) page=bouncer; key=nightmarket_props; value=true ;;
        tube) page=bouncer; key=crt; value=full ;;
        lock) page=bouncer; key=background; value=plasma ;;
        sounds) page=boombox; key=pack; value=glass ;;
        landing) ;;
        search) page=drip; key=open_pool; value=glitch; search=glitch ;;
        spin) page=drip; key=open_pool; value=stardust; spin=1 ;;
        failure) page='studio-test-failure'; key=pack ;;
        *) echo "Unknown state $state" >&2; return 1 ;;
    esac
    [[ -z "$page" ]] || args+=("$page")
    if [[ $state = failure ]]; then
        cp "$out/studio-test-failure.json" "$pages/studio-test-failure.json"
    fi
    case "$tag" in
        1280x720) width=1240; height=680 ;;
        1920x1080) width=1880; height=1040 ;;
        2560x1440) width=2008; height=1112 ;;
        900x600) width=900; height=600 ;;
    esac
    case "$state" in
        landing) filter='.showroom and .showroomReady' ;;
        slow-lock) filter='(.error | startswith("Preview unavailable")) and (.stageImage | endswith("prism_shape-d8-idle.jpg")) and (.composed | not)' ;;
        updates|boot|palette|window-color) filter='.error == "" and (.factsPending | not)' ;;
        jazz-entrance|jazz-curtain) filter='(.stageImage | length > 0) and .error == ""' ;;
        live-window) filter='.page == "windows"' ;;
        crystal|market|tube) filter='.composed and .pose == "idle"' ;;
        playing|alerts|password|wrong) filter=".composed and .pose == \"$state\"" ;;
        lock) filter='.error == "" and .composed and (.stageImage | length > 0)' ;;
        sounds) filter='.wave and .error == "" and (.stageImage | length > 0)' ;;
        search) filter='.search == "glitch" and .rows > 0' ;;
        spin) filter='.spin and .error == ""' ;;
        failure) filter='(.error | length > 0)' ;;
    esac
    io_stamp=$(date +%s%3N)
    "${WENV[@]}" STUDIO_BRO="$bro_override" STUDIO_TEST_WIDTH="$width" STUDIO_TEST_HEIGHT="$height" STUDIO_TEST_LAYOUT=1 STUDIO_TEST_SEARCH="$search" STUDIO_TEST_KEY="$key" \
        STUDIO_TEST_VALUE="$value" STUDIO_TEST_SPIN="$spin" nice -n 10 "$TR/bin/bro" studio "${args[@]}" >"$log" 2>&1 &
    studio=$!
    for (( attempt=0; attempt<100; attempt++ )); do
        geometry=$(window) && break
        kill -0 "$studio" || { cat "$log" >&2; return 1; }
        sleep 0.1
    done
    [[ -n "$geometry" ]] || { cat "$log" >&2; echo "No Studio window" >&2; return 1; }
    local selector
    selector=$(jq -r '.address' <<<"$geometry")
    hc dispatch "hl.dsp.window.resize({ x = $width, y = $height, window = \"address:$selector\" })" >/dev/null
    hc dispatch "hl.dsp.window.center({ window = \"address:$selector\" })" >/dev/null
    for (( attempt=0; attempt<300; attempt++ )); do
        geometry=$(window) || { sleep 0.1; continue; }
        diagnostic=$(sed -n 's/^.*STUDIO_LAYOUT //p' "$log" | tail -n1)
        if [[ -n "$diagnostic" ]] && jq -e \
            --arg page "$page" --arg key "$key" --arg value "$value" --argjson w "$width" --argjson h "$height" \
            "(.width == \$w and .height == \$h and .stageWidth * .stageHeight >= .width * .height * 0.4
            and .stageFits and (.showroom or .viewport > 0)
            and (.showroom or .optionCount * 34 <= .viewport or .scrollExtent > .viewport)
            and (\$page == \"\" or .page == \$page) and (\$key == \"\" or .key == \$key)
            and (\$value == \"\" or (.value|tostring) == \$value)) and ($filter)" <<<"$diagnostic" >/dev/null; then
            break
        fi
        sleep 0.1
    done
    if (( attempt == 300 )); then tail -20 "$log" >&2; return 1; fi
    if [[ $state = spin ]]; then
        jq -en --argjson win "$geometry" --argjson probe "$diagnostic" '
            $probe.demoRect as $d | select($d[2] > 0 and $d[3] > 0)
            | {at:[($win.at[0]+$d[0]|floor),($win.at[1]+$d[1]|floor)],size:[($d[2]|floor),($d[3]|floor)]}
        ' > "$out/$tag-$state.preview-window.json"
    fi
    local monitor
    monitor=$(hc monitors -j | jq -ce 'first(.[] | select(.name == "WLC"))')
    jq -e --argjson m "$monitor" --argjson w "$width" --argjson h "$height" '
        .size == [$w, $h] and .at[0] >= $m.x and .at[1] >= $m.y
        and .at[0] + $w <= $m.x + ($m.width / $m.scale)
        and .at[1] + $h <= $m.y + ($m.height / $m.scale)
    ' <<<"$geometry" >/dev/null || {
        echo "Studio window is clipped on $tag: $geometry" >&2
        return 1
    }
    ready_ms=$(( $(date +%s%3N) - io_stamp ))
    printf '%s\n' "$diagnostic" >"$out/$tag-$state.layout.json"
    if [[ $tag = 900x600 ]]; then
        area=$(jq -er 'select(.size == [900, 600]) | "\(.at[0]),\(.at[1]) 900x600"' <<<"$geometry")
        region=(-g "$area")
    fi
    if [[ $state = window-color ]]; then
        for ((attempt=0; attempt<40; attempt++)); do
            rg -q SUPPORT_PICKER "$log" && break
            sleep .1
        done
        rg -q SUPPORT_PICKER "$log" || return 1
    fi
    if [[ $state = jazz-* ]]; then
        for (( attempt=0; attempt<100; attempt++ )); do
            rg -q JAZZ_ERROR "$log" && { tail -10 "$log"; return 1; }
            rg -q JAZZ_KEEP "$log" && break
            sleep .1
        done
        rg JAZZ_KEEP "$log" || return 1
        [[ $(wenv "$TR/bin/bro" boombox get "$key") = "$value" ]]
        wenv python3 -IB "$TR/studio/model.py" choices "$page" "$key" |
            jq -e --arg v "$value" '.current == $v' >/dev/null
        wenv python3 -IB - "$TR/boombox" "$value" <<'VERIFY_CUE'
import sys
sys.path.insert(0, sys.argv[1])
import settings
data = settings.load()
audition = settings.preview_choice(data, "welcome_chime", sys.argv[2])
assert audition.is_file() and settings.selected(data, "welcome", preview=True).samefile(audition)
VERIFY_CUE
    fi
    if [[ $state = live-window ]]; then
        for (( attempt=0; attempt<170; attempt++ )); do
            rg -q LIVE_ERROR "$log" && { tail -12 "$log"; return 1; }
            rg -q LIVE_DRAG "$log" && break
            sleep .1
        done
        rg LIVE_DRAG "$log" || return 1
    fi
    if [[ $state = spin ]]; then
        verify_motion "$out/$tag-$state.preview-window.json" "$out/$tag-$state"
    else
        sleep 0.3
    fi
    image="$out/$tag-$state.png"
    wenv grim "${region[@]}" "$image"
    nice -n 10 magick "$image" -quality 88 "$shots/${capture_prefix:-}$tag-$state.webp"
    window >"$out/$tag-$state.window.json"
    if rg -n 'ReferenceError|TypeError|Cannot read|Unable to assign|Cannot open: file:' "$log"; then
        echo "QML diagnostics for $tag $state" >&2
        return 1
    fi
    printf '%s %s %s %sms ready\n' "$tag" "$state" "$(magick identify -format '%wx%h' "$image")" "$ready_ms"
    if [[ $state = failure ]]; then
        rm -- "$pages/studio-test-failure.json"
    fi
    kill "$studio"
    wait "$studio" 2>/dev/null || true
    studio=
    for (( attempt=0; attempt<50; attempt++ )); do
        window >/dev/null || return 0
        sleep 0.1
    done
    echo "Studio window lingered after exit" >&2
    return 1
}

if [[ ${1:-} = --preflight ]]; then
    size 1920x1080 1.5
    size 1920x1080 1
    size 2560x1440 1.25
    size 1280x720 1
    wenv grim -o WLC "$out/preflight.png"
    exit 0
fi

# Time the first mapped normal window independently from asset completion or screenshot capture.
warm_maps(){
    size 1920x1080 1.5
    wenv python3 - "$runtime/hypr/$signature/.socket2.sock" "$TR/bin/bro" "$out" <<'PYTIME'
import pathlib, socket, subprocess, sys, time

socket_path, bro, directory = sys.argv[1:]
out = pathlib.Path(directory)
with socket.socket(socket.AF_UNIX) as events, (out / "timings").open("w") as timings:
    events.connect(socket_path)
    events.settimeout(8)
    with events.makefile("rb") as feed:
        for sample in range(8):
            with (out / f"warm-{sample}.log").open("wb") as log:
                start = time.monotonic()
                process = subprocess.Popen(["nice", "-n", "10", bro, "studio"], stdout=log, stderr=log)
                try:
                    while True:
                        event = feed.readline()
                        if not event:
                            raise RuntimeError("compositor disconnected")
                        if event.startswith(b"openwindow>>") and event.rstrip().endswith(b",BrOS Studio"):
                            elapsed = round(1000 * (time.monotonic() - start))
                            break
                    print("map", sample, elapsed, "ms", flush=True)
                    print(sample, elapsed, file=timings, flush=True)
                finally:
                    process.terminate()
                    process.wait(timeout=8)
                time.sleep(0.15)
PYTIME
}
if [[ ${1:-} = --sound-evidence || ${1:-} = --sound-fallbacks || ${1:-} = --sound-latency || ${1:-} = --sound-drafts || ${1:-} = --sound-controls || ${1:-} = --sound-pack-controls ]]; then
    logical=${2:?specify 1280x720 or 900x600}
    case "$logical" in
        1280x720) size 1920x1080 1.5 ;;
        900x600) size 1280x720 1 ;;
        *) exit 2 ;;
    esac
    mkdir -p "$SB/.local/lib/hyprbro/boombox" "$out/frames"
    if [[ $1 = --sound-fallbacks ]]; then
        mkdir "$out/import"
        echo 'name = "studio-sample"' > "$out/import/pack.toml"
        cp "$TR/boombox/packs/skate/lock.wav" "$out/import/"
        wenv "$TR/bin/bro" boombox add "$out/import"
        wenv "$TR/bin/bro" boombox set pack studio-sample
        wenv "$TR/bin/bro" boombox set custom-login "$TR/boombox/packs/crt/login.wav"
    fi
    if [[ $1 = --sound-drafts || $1 = --sound-controls || $1 = --sound-pack-controls ]]; then
        mkdir "$out/frames/pack"
        echo 'name = "studio-sample"' > "$out/frames/pack/pack.toml"
        cp "$TR/boombox/packs/glass/lock.wav" "$out/frames/pack/"
        wenv "$TR/bin/bro" boombox set pack glass
        wenv "$TR/bin/bro" boombox set custom-login "$TR/boombox/packs/glass/login.wav"
    fi
    wenv "$TR/bin/bro" boombox @install-page > "$pages/boombox.json"
    cp "$here/SoundEvidence.qml" "$TR/studio/ui/"
    sed -i -e "/^    id: app$/a\\    SoundEvidence { parent: win.contentItem; app: app; win: win; grid: choicesGrid; scroll: stageScroll; frame: frame }" \
        -e "s/width: Math.min(1280, Screen.width)/width: ${logical%x*}/" \
        -e "s/height: Math.min(760, Screen.height - 32)/height: ${logical#*x}/" "$TR/studio/ui/shell.qml"
    sed -i '/^    id: frame$/a\    readonly property var auditImage: front === 0 ? first : second' "$TR/studio/ui/PreviewFrame.qml"
    if [[ $1 = --sound-drafts || $1 = --sound-controls || $1 = --sound-pack-controls ]]; then
        cp "$here/SoundControls.qml" "$TR/studio/ui/"
        sed -i 's/SoundEvidence {.*$/SoundControls { id: controlsTest; parent: win.contentItem; app: app; win: win; frame: frame; editor: rangeLoader; rail: rowList }/' "$TR/studio/ui/shell.qml"
        sed -i 's/reply: callback/reply: r => { controlsTest.response(args, r); callback(r); }/' "$TR/studio/ui/shell.qml"
    fi
    completed='[]'
    offset=0
    verify_mode=$1
    if [[ ${3:-} = --refresh && $1 = --sound-evidence ]]; then
        completed=$(wenv python3 -IB "$here/sound-evidence.py" "$out" "$logical" --retained)
        offset=$(jq length <<<"$completed")
        verify_mode=--refresh
    elif [[ -n ${3:-} ]]; then
        # Recheck original pixels and source files in the disposable world before reuse.
        completed=$(wenv python3 -IB "$here/sound-evidence.py" "$3" "$logical" --resume "$out")
        offset=$(jq length <<<"$completed")
    fi
    wenv STUDIO_SOUND_MODE="$1" STUDIO_SOUND_COMPLETED="$completed" STUDIO_SOUND_OFFSET="$offset" STUDIO_PAGE=boombox STUDIO_EVIDENCE_DIR="$out/frames" timeout 2400 qs -p "$TR/studio/ui" >>"$out/sounds.log" 2>&1
    rg SOUND_DONE "$out/sounds.log"
    wenv python3 -IB "$here/sound-evidence.py" "$out" "$logical" "$verify_mode"
    exit
fi
if [[ ${1:-} = --navigation ]]; then
    size 1280x720 1
    cp "$here/ShowroomNavigation.qml" "$TR/studio/ui/"
    sed -i -e 's/width: Math.min(1280, Screen.width)/width: 1280/' \
        -e 's/height: Math.min(760, Screen.height - 32)/height: 720/' \
        -e '/^    id: app$/a\    ShowroomNavigation { parent: win.contentItem; studio: app; rail: rail; lobby: lobby; grid: choicesGrid; field: search; results: rowList; previewPane: resultPane; openButton: openSetting; evidenceDir: Quickshell.env("STUDIO_EVIDENCE_DIR") }' "$TR/studio/ui/shell.qml"
    wenv STUDIO_EVIDENCE_DIR="$out" \
        timeout 120 "$TR/bin/bro" studio >"$out/navigation.log" 2>&1 || {
        cat "$out/navigation.log" >&2
        exit 1
    }
    cat "$out/navigation.log"
    rg -q STUDIO_NAVIGATION_PASS "$out/navigation.log"
    for entry in rail card; do
        [[ $(magick identify -format '%wx%h' "$out/decks-$entry.png") = 1280x720 ]]
        cp "$out/decks-$entry.png" "$shots/decks-$entry.png"
    done
    exit
fi
if [[ ${1:-} = --hover ]]; then
    size 1920x1080 1.5
    source "$here/hover-audit.sh"
    hover_audit
    exit
fi
if [[ ${1:-} = --r2 ]]; then
    shift
    if [[ " $* " == *" window-color "* ]]; then
        sed -i '/id: editor/a\    Timer { running: option.key === "window.shadow_color"; interval: 900; onTriggered: editor.pick(0) }' "$TR/studio/ui/TextEditor.qml"
        sed -i '/id: colorPicker/a\        onVisibleChanged: if (visible) console.log("SUPPORT_PICKER")' "$TR/studio/ui/TextEditor.qml"
    fi
    if [[ " $* " == *" jazz-"* ]]; then
        mkdir -p "$SB/.local/lib/hyprbro/boombox"
        wenv "$TR/bin/bro" boombox @install-page > "$pages/boombox.json"
        cp "$here/JazzControls.qml" "$TR/studio/ui/"
        sed -i '/^    id: app$/a\    JazzControls { id: jazzTest; parent: win.contentItem; studio: app; stage: stage; grid: choicesGrid }' "$TR/studio/ui/shell.qml"
        sed -i 's/reply: callback/reply: r => { jazzTest.response(args, r); callback(r); }/' "$TR/studio/ui/shell.qml"
    fi
    if [[ " $* " == *" live-window "* ]]; then
        cp "$here/LiveDrag.qml" "$TR/studio/ui/"
        sed -i '/^    id: app$/a\    LiveDrag { parent: win.contentItem; editor: rangeLoader; display: liveFrame; session: demoSession; studio: app }' "$TR/studio/ui/shell.qml"
    fi
    if [[ " $* " == *" slow-lock "* ]]; then
        cat >"$out/slow-renderer" <<'SLOW'
#!/bin/sh
if [ "$1 $2" = "lock preview" ]; then
    sleep 3
    echo "fixture renderer failed" >&2
    exit 1
fi
exec "$HYPRBRO_ROOT/bin/bro" "$@"
SLOW
        chmod +x "$out/slow-renderer"
    fi
    capture_prefix=r2-
    states=("$@")
    (( ${#states[@]} )) || states=(crystal playing alerts password wrong market tube failure)
    warm_maps
    size 1920x1080 1.5
    for state in "${states[@]}"; do capture "$state" 1280x720; done
    size 1280x720 1
    for state in "${states[@]}"; do capture "$state" 900x600; done
    awk '$1 > 0 && $2 >= 700 { failed=1 } END { exit failed }' "$out/timings"
    exit
fi
states=("$@")
(( ${#states[@]} )) || states=(lock sounds landing search spin failure)
# Render the Bouncer owner page and its thumbnails against this world's resolved deck.
bouncer=${STUDIO_TEST_BOUNCER:-$REPO/bouncer/build/bouncer}
if [[ -x "$bouncer" ]]; then
    wenv BOUNCER_CONFIG=/dev/null nice -n 10 timeout 120 "$bouncer" customize \
        --thumbs "$pages/bouncer" --page "$pages/bouncer.json" >"$out/bouncer.log" 2>&1 ||
        [[ -s "$pages/bouncer.json" ]] || { cat "$out/bouncer.log" >&2; exit 1; }
elif [[ " ${states[*]} " = *" lock "* ]]; then
    echo "Bouncer build missing. Build bouncer/build/bouncer or set STUDIO_TEST_BOUNCER." >&2
    exit 1
fi
warm_maps
size 1920x1080 1.5
for state in "${states[@]}"; do capture "$state" 1280x720; done
size 1920x1080 1
for state in "${states[@]}"; do capture "$state" 1920x1080; done
size 2560x1440 1.25
for state in "${states[@]}"; do capture "$state" 2560x1440; done
size 1280x720 1
for state in "${states[@]}"; do capture "$state" 900x600; done

awk '$1 > 0 && $2 >= 700 { failed=1 } END { exit failed }' "$out/timings"
