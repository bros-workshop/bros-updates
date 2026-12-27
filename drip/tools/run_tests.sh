#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh" || exit 3  # test guard: docs/TEST-GUARD.md
# tools/run_tests.sh - drip's offline tests. Never touches the real system: no install into ~/.config or
# ~/.local, no sudo, never talks to a running Hyprland (HYPRBRO_NO_LIVE=1, scratch XDG_RUNTIME_DIR, no instance
# signature). Everything happens in a scratch dir.
#   tools/run_tests.sh [scratch-dir]      (default: $TMPDIR/drip-tests)
# Sections: 1 unit (safety gate, rules) · 2 sentinel · 3 check_so · 4 shaders · 5 burn A/B · 6 make install ·
#           7 hooks + fragment · 8 fragment under HyprBro's loader · 9 Hyprland --verify-config
set -uo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
repo=$(pwd)
B=${BUILD:-build}   # the installer builds in a fresh directory, never in the tree
export BUILD=$B SHADERS_GEN=$B/shaders.gen.cpp
root=$(cd .. && pwd)
export TMPDIR="${TMPDIR:-$HOME/.cache/hyprbro/tmp/drip}"
mkdir -p "$TMPDIR"
T=${1:-$TMPDIR/drip-tests}
case $T in /*) ;; *) T=$repo/$T ;; esac
rm -rf -- "$T"; mkdir -p -- "$T"
LUA=$(command -v lua5.5 || command -v lua)
pass=0; fail=0; skip=0
ok()   { pass=$((pass + 1)); printf '\033[32mPASS\033[0m %s\n' "$*"; }
bad()  { fail=$((fail + 1)); printf '\033[31mFAIL\033[0m %s\n' "$*"; }
skp()  { skip=$((skip + 1)); printf '\033[33mSKIP\033[0m %s\n' "$*"; }
t()    { local name=$1; shift; if "$@"; then ok "$name"; else bad "$name"; fi; }
# A PC with Halfpipe loads Drip from its package and never builds one here.
packaged() { compgen -G "/usr/lib/bros-halfpipe/*/hypr-drip.so" >/dev/null; }
# Building and installing one takes Hyprland's headers, which such a PC doesn't have. An old build left in build/ is no use there.
headers() { [ -f "${HYPRLAND_HEADERS:-/usr/include/hyprland}/src/plugins/PluginAPI.hpp" ]; }
# The Hyprland commit this PC runs: from the headers, or the folder its package put the module in.
running_commit() {
    local so
    if headers; then sed -n 's/^#define GIT_COMMIT_HASH *"\(.*\)"/\1/p' "${HYPRLAND_HEADERS:-/usr/include/hyprland}/src/version.h"
    else so=$(compgen -G "/usr/lib/bros-halfpipe/*/hypr-drip.so" | head -n 1); basename "$(dirname "$so")"; fi
}
hdr()  { printf '\n\033[1m## %s\033[0m\n' "$*"; }
# a clean environment for hooks: throwaway HOME, no Hyprland reachable
jail() { # HOME_DIR cmd...
    local h=$1; shift
    mkdir -p "$h/run"; chmod 700 "$h/run"
    env -i HOME="$h" PATH=/usr/local/bin:/usr/bin:/bin XDG_RUNTIME_DIR="$h/run" HYPRBRO_ROOT="$root" HYPRBRO_NO_LIVE=1 \
        HYPRBRO_STAGED_UPDATE="${HYPRBRO_STAGED_UPDATE:-}" HYPRBRO_INSTALL_LOCKED="${HYPRBRO_INSTALL_LOCKED:-}" \
        TMPDIR="$TMPDIR" LANG=C.UTF-8 "$@"
}

# Check the caller's Drip and deck files. Hyprland owns the mutable guard ledger,
# which also changes during a staged update. Section 2 checks the ledger in isolation.
canary_state=${HYPRBRO_STATE:-${XDG_STATE_HOME:-$HOME/.local/state}/hyprbro}
canary() {
    local p config=${XDG_CONFIG_HOME:-$HOME/.config} data=${XDG_DATA_HOME:-$HOME/.local/share}/hyprbro
    for p in "${HYPRBRO_HYPR:-$config/hypr}/hyprbro/60-drip.lua" \
        "${HYPRBRO_CONFIG:-$config/hyprbro}/deck-overrides.json" \
        "${HYPRBRO_LIB:-$HOME/.local/lib/hyprbro}/drip" "$data/drip" "$data/customize/drip.json" \
        "$canary_state/drip" "${HYPRBRO_DECK:-$canary_state/deck.json}" "$canary_state/manifest/drip.tsv"; do
        if [ -e "$p" ]; then find "$p" -printf '%p %T@ %s\n'; else printf 'absent %s\n' "$p"; fi
    done | sort
}
canary >"$T/canary.before"
# the sentinel tests force the sentinel on: make sure a forgotten *_STATE_DIR can never reach a real home
export HYPRBRO_STATE="$T/never-real-state" XDG_STATE_HOME="$T/never-real-xdg-state"

# ------------------------------------------------------------------------------------------------------
hdr "1. unit: safety gate (versionAllowed, ABI) + option parsers"
if packaged && ! headers; then
    skp "safety gate and crash guard: this PC has the packaged module and no Hyprland headers"
elif make -s -f plugin/plugin.mk test-safety >"$T/test-safety.build.log" 2>&1; then
    t "versions table" $B/test_safety versions
    t "ABI-hash mismatch refused" $B/test_safety abi-mismatch
else bad "build test_safety (see $T/test-safety.build.log)"; fi
if g++ -std=c++23 -O1 -o $B/test_rules tools/test_rules.cpp plugin/rules.cpp effect/Kinds.cpp >"$T/test-rules.build.log" 2>&1; then
    out=$($B/test_rules); echo "$out" | tail -n 3 | sed 's/^/    /'
    t "per_app rules, random pools (glitch opt-in only), palette, kinds" grep -q "RULES TEST PASSED" <<<"$out"
else bad "build test_rules (see $T/test-rules.build.log)"; fi
if make -s BUILD=$B $B/test_silk >"$T/test-silk.build.log" 2>&1; then
    out=$($B/test_silk); echo "$out" | tail -n 5 | sed 's/^/    /'
    t "every silk trick stays a cloth, starts as the window and leaves nothing behind" grep -q "^silk: ok" <<<"$out"
else bad "build test_silk (see $T/test-silk.build.log)"; fi

# ------------------------------------------------------------------------------------------------------
hdr "2. crash-guard sentinel (static ctor/dtor in safety.cpp; file shared with HyprBro's loader)"
if [ -x $B/test_safety ]; then
    S1=$T/sentinel-clean
    out=$(HYPRBRO_SENTINEL=force HYPRBRO_DRIP_STATE_DIR=$S1 $B/test_safety sentinel-hold "$S1/armed")
    t "armed while loaded (1 line, own pid)" grep -q "armed-lines-while-loaded=1 " <<<"$out"
    t "line format: boot_id pid starttime time so" grep -Eq "^armed-line: [0-9a-f-]{36} [0-9]+ [0-9]+ [0-9]+ [^ ]+$" <<<"$out"
    t "clean exit -> destructor removed the line" test ! -e "$S1/armed"
    S2=$T/sentinel-crash
    (ulimit -c 0; HYPRBRO_SENTINEL=force HYPRBRO_DRIP_STATE_DIR=$S2 exec $B/test_safety sentinel-crash) >"$T/crash.out" 2>&1
    rc=$?
    crashed_pid=$(sed -n 's/.*pid=\([0-9]*\).*/\1/p' "$T/crash.out")
    t "simulated crash died by SIGABRT (rc $rc)" test "$rc" -eq 134
    t "crash -> line for pid $crashed_pid left behind" grep -q " $crashed_pid " "$S2/armed"
    S3=$T/sentinel-notcompositor
    HYPRBRO_DRIP_STATE_DIR=$S3 $B/test_safety sentinel-hold "$S3/armed" >/dev/null
    t "not a Hyprland process (no force) -> inactive" test ! -e "$S3"
    S4=$T/sentinel-off
    HYPRBRO_SENTINEL=off HYPRBRO_DRIP_STATE_DIR=$S4 $B/test_safety sentinel-hold "$S4/armed" >/dev/null
    t "HYPRBRO_SENTINEL=off -> inactive" test ! -e "$S4"
    HYPRBRO_DRIP_SENTINEL=off HYPRBRO_SENTINEL=force HYPRBRO_DRIP_STATE_DIR=$S4 $B/test_safety sentinel-hold "$S4/armed" >/dev/null
    t "HYPRBRO_DRIP_SENTINEL=off beats HYPRBRO_SENTINEL" test ! -e "$S4"
    S5=$T/sentinel-hbstate
    HYPRBRO_SENTINEL=force HYPRBRO_STATE=$S5 $B/test_safety sentinel-hold "$S5/armed" >"$T/hbstate.out"
    t "default state dir follows \$HYPRBRO_STATE (HyprBro's armed file)" grep -q "armed-lines-while-loaded=1 " "$T/hbstate.out"
    cp "$S2/armed" "$T/two-armed"
    HYPRBRO_SENTINEL=force HYPRBRO_DRIP_STATE_DIR=$S2 $B/test_safety sentinel-hold "$S2/armed" >"$T/hold2.out"
    t "clean session disarms only itself (crashed line kept)" bash -c "cmp -s '$T/two-armed' '$S2/armed' && grep -q 'armed-lines-while-loaded=2 ' '$T/hold2.out'"
    S6=$T/sentinel-peer
    HYPRBRO_SENTINEL=force HYPRBRO_DRIP_STATE_DIR=$S6 $B/test_safety sentinel-peer "$S6/armed" >"$T/peer.out"
    t "two plugins in one process: our exit keeps the other plugin's line" bash -c "[[ \$(wc -l <'$S6/armed') == 1 ]] && grep -q 'hypr-kickflip' '$S6/armed'"
    # HyprBro's loader (core) must parse our line and judge it the way the crash ladder expects: the line alone
    # is no proof of a crash, a crash report of the same process is
    if [ -f "$root/hypr/hyprbro.lua" ]; then
        mkdir -p "$T/crash-cache/hyprland"; echo "test crash" >"$T/crash-cache/hyprland/hyprlandCrashReport$crashed_pid.txt"
        out=$(HYPRBRO_NO_AUTORUN=1 "$LUA" - "$root/hypr/hyprbro.lua" "$S2" "$crashed_pid" "$T/crash-cache" <<'EOF'
local M = dofile(arg[1])
local p = M.paths({ state = arg[2], home = "/nonexistent", cache = arg[4] })
local list = M.read_armed(p)
local crashed
for _, a in ipairs(list) do if a.pid == arg[3] then crashed = a end end
local me = M.self_identity(M.paths({}))
local alone = M.decide(p, me, {}, list)
crashed.sig = "-"
local d = M.decide(p, me, { crashed }, list)
print("found=" .. tostring(crashed ~= nil) .. " alone=" .. alone.decision .. " decision=" .. d.decision)
EOF
)
        echo "    $out"
        t "core loader reads the crashed drip line and benches the next session" grep -q "found=true alone=ok decision=bench$" <<<"$out"
    else skp "core loader not present"; fi
fi

# ------------------------------------------------------------------------------------------------------
hdr "3. check_so: load-safety check of a built .so"
# the one this PC loads: its package's, or the one built here
so=$B/hypr-drip.so
packaged && ! headers && so=$(compgen -G "/usr/lib/bros-halfpipe/*/hypr-drip.so" | head -n 1)
if [ -f $so ]; then
    t "check_so passes on $so (exports, built for this Hyprland, all symbols resolve)" bash -c "tools/check_so.sh $so >'$T/check-ok.out' 2>&1"
    own=$(nm -D --defined-only $so | c++filt | grep -cE 'hyprdrip::|drip::|burn::|hbsafety' || true)
    t "none of our own symbols are exported (hidden visibility)" test "$own" = 0
    t "exports pluginInit/pluginExit/pluginAPIVersion" bash -c "nm -D --defined-only $so | grep -qw pluginInit && nm -D --defined-only $so | grep -qw pluginExit"
    t "linked with -z now (BIND_NOW)" bash -c "readelf -d $so | grep -qE 'BIND_NOW|FLAGS.*NOW'"
else skp "$so not built (make build)"; fi
mkdir -p "$T/neg"
cat >"$T/neg/missing_sym.cpp" <<'EOF'
#include <string>
extern "C" void hyprland_function_removed_in_next_release();
extern "C" __attribute__((visibility("default"))) std::string pluginAPIVersion() { return "0.2"; }
extern "C" __attribute__((visibility("default"))) void* pluginInit(void*) { hyprland_function_removed_in_next_release(); return nullptr; }
EOF
g++ -std=c++26 -shared -fPIC -o "$T/neg/missing_sym.so" "$T/neg/missing_sym.cpp"
out=$(tools/check_so.sh "$T/neg/missing_sym.so" 2>&1)
t "check_so rejects an unresolvable symbol" grep -q "hyprland_function_removed_in_next_release" <<<"$out"
printf 'int x;\n' >"$T/neg/noexp.cpp" && g++ -shared -fPIC -o "$T/neg/noexp.so" "$T/neg/noexp.cpp"
out=$(tools/check_so.sh "$T/neg/noexp.so" 2>&1)
t "check_so rejects a .so without pluginInit / build info" grep -q 'does not export pluginInit' <<<"$out"
if [ -f $so ]; then
    /usr/bin/Hyprland --version-json | sed 's/"commit": "[0-9a-f]*"/"commit": "0123456789abcdef0123456789abcdef01234567"/' >"$T/fake-upgraded.json"
    out=$(HYPRBRO_DRIP_VERSION_JSON=$T/fake-upgraded.json HYPR_BURN_VERSION_JSON=$T/fake-upgraded.json tools/check_so.sh $so 2>&1)
    t "check_so rejects a .so built for another Hyprland commit" grep -q "rebuild needed" <<<"$out"
fi

# ------------------------------------------------------------------------------------------------------
hdr "4. shaders: every effect and fire variant builds and draws offscreen (EGL, no display)"
if make -s harness >"$T/harness.build.log" 2>&1; then
    mkdir -p $B/assets "$T/frames"
    [ $B/assets/window-terminal.rgba -nt assets/window-terminal.png ] || magick assets/window-terminal.png -depth 8 rgba:$B/assets/window-terminal.rgba
    [ $B/assets/bg.rgba -nt assets/bg.png ] || magick assets/bg.png -depth 8 rgba:$B/assets/bg.rgba
    WS=$(magick assets/window-terminal.png -format '%wx%h' info:)
    for fx in burn scatter glitch-out stardust liquid portal glitch spiral smoke shatter slime weave unravel silk sleeve pour nightcap; do
        out=$($B/harness --window $B/assets/window-terminal.rgba --wsize "$WS" --bg $B/assets/bg.rgba --fb 960x540 --box 120,80,640,380 \
              --scale 1 --effect "$fx" --progress 0.4 --out "$T/frames" 2>&1); rc=$?
        out=$(sed -E '/^MESA-EGL: warning: (egl: failed to create dri2 screen|DRI2: failed to create screen)$/d' <<<"$out")
        t "effect $fx builds + draws (no warnings, no GL error)" bash -c "[[ $rc == 0 ]] && ! grep -qiE 'disabled|GL error|failed' <<<\"\$1\"" _ "$out"
    done
    # Draw different phases in the same context, including one phase twice.
    # Once the last loop settles, the page must stop changing before handoff.
    weave_frames() {
        local dir="$T/weave"
        mkdir -p "$dir" &&
        "$B/harness" --window "$B/assets/window-terminal.rgba" --wsize "$WS" --bg "$B/assets/bg.rgba" --fb 960x540 \
            --box 120,80,640,380 --scale 1 --effect weave --at 0,.45,.45,.98,1 --out "$dir" &&
        ! cmp -s "$dir/frame_000.rgba" "$dir/frame_001.rgba" &&
        cmp -s "$dir/frame_001.rgba" "$dir/frame_002.rgba" &&
        ! cmp -s "$dir/frame_002.rgba" "$dir/frame_003.rgba" &&
        cmp -s "$dir/frame_003.rgba" "$dir/frame_004.rgba"
    }
    t "Weave changes with progress, repeats exactly and settles before handoff" weave_frames
    for fire in spirit hellfire palette rainbow "#00e8ff #ff2bd6" "#000000 #888888 #00e8ff #ff2bd6"; do
        out=$($B/harness --window $B/assets/window-terminal.rgba --wsize "$WS" --bg $B/assets/bg.rgba --fb 960x540 --box 120,80,640,380 \
              --scale 1 --effect burn --fire "$fire" --progress 0.4 --out "$T/frames" 2>&1); rc=$?
        out=$(sed -E '/^MESA-EGL: warning: (egl: failed to create dri2 screen|DRI2: failed to create screen)$/d' <<<"$out")
        t "burn fire=$fire builds + draws" bash -c "[[ $rc == 0 ]] && ! grep -qiE 'disabled|GL error|failed|falling back' <<<\"\$1\"" _ "$out"
    done
else bad "harness build (see $T/harness.build.log)"; fi

# ------------------------------------------------------------------------------------------------------
hdr "5. compare Burn against a separate reference renderer"
REF=${DRIP_BURN_REF:-$HOME/.cache/hyprbro/tmp/drip/permissive-burn-ref}
if [ -d "$REF" ]; then
    printf '    Burn reference: %s\n' "$REF"
    out=$(tools/ab_burn.sh "$REF" 2>&1); rc=$?
    echo "$out" | tail -n 2 | sed 's/^/    /'
    t "20 burn frames (2 windows x 2 seeds x 5 moments) identical" bash -c "[[ $rc == 0 ]] && [[ \$(grep -c '^ok' <<<\"\$1\") == 20 ]]" _ "$out"
else skp "set DRIP_BURN_REF to a separate reference component tree to compare Burn frames"; fi

# ------------------------------------------------------------------------------------------------------
hdr "6. make install: per-build file, current, builds"
if packaged && ! headers; then
    skp "make install: this PC has the packaged module and no Hyprland headers"
elif [ -f $B/hypr-drip.so ]; then
    P=$T/lib/drip
    make -s install PREFIX="$P" >"$T/install1.out" 2>&1
    cur=$(cat "$P/current" 2>/dev/null)
    t "current names a per-build file (hypr-drip-<sha12>.so)" bash -c "[[ '$cur' =~ ^hypr-drip-[0-9a-f]{12}\.so$ ]] && [[ -f '$P/$cur' ]]"
    commit=$(running_commit)
    t "builds maps it to the Hyprland commit it was built for (Pin's format: file, commit, version, time)" grep -qP "^$cur\t$commit\t[0-9][^\t]*\t[0-9]+\$" "$P/builds"
    marker=$(python3 tools/embed_shaders.py --source-id)
    t "staged binary carries this release's native source ID" env LC_ALL=C grep -aFq "$marker" "$P/$cur"
    packaged && skp "source checks before a native build: this PC has the packaged module"
    for state in $(packaged || echo current old legacy); do
        case $state in
            current) printf '%s\0' "$marker" >"$T/plugin-probe" ;;
            old) printf 'HYPRDRIP_SOURCE=%064d\0' 0 >"$T/plugin-probe" ;;
            legacy) printf 'ABI only\0' >"$T/plugin-probe" ;;
        esac
        probe=$T/source-id-home/.local/lib/hyprbro/drip
        mkdir -p "$probe"
        cp "$T/plugin-probe" "$probe/$cur"
        cp "$P/builds" "$P/current" "$probe/"
        out=$(jail "$T/source-id-home" HYPRBRO_DRY_RUN=1 bash hooks/install 2>&1)
        if [ "$state" = current ]; then
            t "matching Drip sources and ABI reuse the plugin" grep -q 'matches the Drip sources' <<<"$out"
        else
            t "$state sources with matching ABI schedule a native rebuild" grep -q 'would build:' <<<"$out"
        fi
    done
    make -s install PREFIX="$P" >/dev/null 2>&1
    t "re-install is idempotent (one builds line)" test "$(grep -c "^$cur" "$P/builds")" = 1
    for i in 1 2 3 4 5; do cp "$P/$cur" "$P/hypr-drip-00000000000$i.so"; printf 'hypr-drip-00000000000%s.so\t%s\n' "$i" "$commit" >>"$P/builds"; sleep 0.01; done
    make -s install PREFIX="$P" KEEP=3 >/dev/null 2>&1
    t "old builds pruned (current kept, builds lines follow the files)" bash -c "[[ -f '$P/$cur' ]] && [[ \$(ls '$P'/hypr-drip-*.so | wc -l) -le 3 ]] && [[ \$(wc -l <'$P/builds') == \$(ls '$P'/hypr-drip-*.so | wc -l) ]]"
    # live updates (REPORT round 2): stage next to the live build, swap, roll back
    S=$T/stage; mkdir -p "$S"; : >"$S/hypr-drip-0123456789ab.so"; printf 'hypr-drip-0123456789ab.so\t%s\n' "$commit" >"$S/builds"
    echo hypr-drip-0123456789ab.so >"$S/current"
    make -s stage PREFIX="$S" >/dev/null 2>&1
    t "stage: the new build + its builds line next to the live one, current untouched" \
        bash -c "[[ -f '$S/$cur' ]] && grep -q '^$cur	' '$S/builds' && [[ \$(cat '$S/current') == hypr-drip-0123456789ab.so ]] && [[ -f '$S/hypr-drip-0123456789ab.so' ]]"
    make -s swap PREFIX="$S" TO=hypr-drip-feedfeedfeed.so >/dev/null 2>&1; rc1=$?
    make -s swap PREFIX="$S" TO=../builds >/dev/null 2>&1; rc2=$?
    t "swap refuses a build that is not staged or a path (current untouched)" bash -c "[[ $rc1 != 0 && $rc2 != 0 ]] && [[ \$(cat '$S/current') == hypr-drip-0123456789ab.so ]]"
    make -s swap PREFIX="$S" TO="$cur" >/dev/null 2>&1
    t "swap: current names the new build" bash -c "[[ \$(cat '$S/current') == '$cur' ]]"
    make -s swap PREFIX="$S" TO=hypr-drip-0123456789ab.so >/dev/null 2>&1
    t "rollback: swap back to the previous build" bash -c "[[ \$(cat '$S/current') == hypr-drip-0123456789ab.so ]]"
    make -s uninstall PREFIX="$P" >/dev/null 2>&1
    t "uninstall removes it" test ! -e "$P/current"
else skp "make install (no build)"; fi

# ------------------------------------------------------------------------------------------------------
hdr "7. hooks + fragment (throwaway HOME, no Hyprland)"
H=$T/home; mkdir -p "$H"
cat >"$T/deck.json" <<'EOF'
{ "name": "t", "palette": { "rainbow": ["#ff0000", "#00ff00", "#0000ff"] },
  "drip": { "open": "portal", "close": "scatter", "fire": "spirit",
            "per_app": { "kitty": {"open": "liquid"}, "steam": "none", "firefox": {"close": "burn", "duration": 1.2} } } }
EOF
frag=$H/.config/hypr/hyprbro/60-drip.lua
# not registered (docs/COMPONENTS.md self-guard): runtime hooks do nothing, and never write a fragment
jail "$H" HYPRBRO_DECK="$T/deck.json" bash hooks/send chill >/dev/null 2>&1; rc1=$?
jail "$H" HYPRBRO_DECK="$T/deck.json" bash hooks/deck "$T/deck.json" >/dev/null 2>&1; rc2=$?
out=$(jail "$H" bash hooks/doctor 2>&1); rc3=$?
t "not registered: send/deck succeed without writing a fragment, doctor says so" \
    bash -c "[[ $rc1 == 0 && $rc2 == 0 && $rc3 == 0 ]] && [[ ! -e '$frag' ]] && grep -q 'not installed' <<<\"\$1\"" _ "$out"
mkdir -p "$H/.local/state/hyprbro/installed"; echo "by=drip tests" >"$H/.local/state/hyprbro/installed/drip"
jail "$H" HYPRBRO_DECK="$T/deck.json" bash hooks/install --fragment >"$T/frag.out" 2>&1
t "fragment written" test -f "$frag"
t "fragment compiles (luac5.5 -p)" luac5.5 -p "$frag"
t "deck effects + fire in the fragment" bash -c "grep -q 'open = \[==\[portal\]==\]' '$frag' && grep -q 'close = \[==\[scatter\]==\]' '$frag' && grep -q 'fire = \[==\[spirit\]==\]' '$frag'"
t "deck per_app -> rule string" grep -q 'per_app = \[==\[kitty => open=liquid ; steam => none ; firefox => close=burn duration=1.2\]==\]' "$frag"
t "deck palette -> palette string" grep -q 'palette = \[==\[#ff0000 #00ff00 #0000ff\]==\]' "$frag"
t "glitch stays opt-in by default" grep -q 'glitch_opt_in = false' "$frag"
t "live burn tuning carried over (neighbor_delay 1.2)" grep -q 'neighbor_delay = 1.2' "$frag"
jail "$H" HYPRBRO_DECK="$T/deck.json" bash hooks/send chill >/dev/null 2>&1
t "send chill -> quality 0.5, still enabled" bash -c "grep -q 'quality = 0.5' '$frag' && grep -q 'enabled = true' '$frag'"
t "send chill -> effects capped at 30 fps (max_fps, guarded for older builds)" grep -q 'if hl.get_config("plugin.drip.max_fps") ~= nil then hl.config({ plugin = { drip = { max_fps = 30 } } }) end' "$frag"
jail "$H" HYPRBRO_DECK="$T/deck.json" bash hooks/send locked-in >/dev/null 2>&1
t "send locked-in -> effects off" grep -q 'enabled = false' "$frag"
jail "$H" HYPRBRO_DECK="$T/deck.json" bash hooks/send full-send >/dev/null 2>&1
t "send full-send -> quality 1, every monitor's own refresh (max_fps 0)" bash -c "grep -q 'quality = 1.0' '$frag' && grep -q 'enabled = true' '$frag' && grep -q 'max_fps = 0 ' '$frag'"
mkdir -p "$H/.config/hyprbro"; echo '{"schema": 1, "tier": "potato"}' >"$H/.config/hyprbro/rig.json"
jail "$H" HYPRBRO_DECK="$T/deck.json" bash hooks/send full-send >/dev/null 2>&1
t "rig potato -> quality capped at 0.4" grep -q 'quality = 0.4' "$frag"
rm -f "$H/.config/hyprbro/rig.json"
echo '{ "drip": { "open": "fireworks", "close": "stardust", "fire": "plaid" } }' >"$T/bad-deck.json"
out=$(jail "$H" HYPRBRO_DECK="$T/bad-deck.json" bash hooks/deck "$T/bad-deck.json" 2>&1)
t "unknown deck values fall back (open stardust, close burn, fire inferno) with lint lines" bash -c "grep -q 'open = \[==\[stardust\]==\]' '$frag' && grep -q 'close = \[==\[burn\]==\]' '$frag' && grep -q 'fire = \[==\[inferno\]==\]' '$frag' && [[ \$(grep -c 'heads up' <<<\"\$1\") == 3 ]]" _ "$out"
jail "$H" HYPRBRO_DECK="$T/deck.json" bash hooks/deck "$T/deck.json" >/dev/null 2>&1
out=$(jail "$H" bash hooks/doctor 2>&1); rc=$?
packaged && skp "doctor without a build: this PC has the packaged module" ||
    t "doctor without a build: broken (exit 2)" bash -c "[[ $rc == 2 ]] && grep -q 'no build' <<<\"\$1\"" _ "$out"
if [ -f $B/hypr-drip.so ]; then
    make -s install PREFIX="$H/.local/lib/hyprbro/drip" >/dev/null 2>&1
    out=$(jail "$H" bash hooks/doctor 2>&1); rc=$?
    t "doctor with a build: ok (exit 0, names the effects)" bash -c "[[ $rc == 0 ]] && grep -q 'open portal, close scatter' <<<\"\$1\"" _ "$out"
    # Studio follows the installed preview path after activation. Give the fixture
    # its own current pointer so it can run while the outer release is still staged.
    active="$H/.local/lib/hyprbro/release/current"
    if mkdir -p "${active%/*}" && ln -s "$root" "$active" &&
        jail "$H" HYPRBRO_ROOT="$active" HYPRBRO_DECK="$T/deck.json" bash hooks/install >/dev/null; then
        t "installed advanced Drip controls through Studio and the owner CLI" \
            jail "$H" HYPRBRO_ROOT="$active" python3 -B tools/test_advanced.py
    else
        bad "install Drip for the Studio fixture"
    fi
    t "optional built-in burn sound is installed and addressed, off by default" bash -c '
       test -s "$1/.local/share/hyprbro/drip/fwoosh-default.wav" &&
       grep -q "sound = false" "$2" && grep -q "/drip/fwoosh-default.wav" "$2"
    ' _ "$H" "$frag"

fi
t "bail / unbail hooks are no-ops that succeed" bash -c "$(declare -f jail); root='$root'; jail '$H' bash hooks/bail && jail '$H' bash hooks/unbail"
out=$(jail "$H" bash hooks/install --uninstall 2>&1)
t "uninstall removes the fragment" test ! -e "$frag"
out=$(env -i HOME="$T/home4" PATH=/usr/bin:/bin XDG_CONFIG_HOME="$T/elsewhere/.config" HYPRBRO_ROOT="$root" HYPRBRO_NO_LIVE=1 bash hooks/install --fragment 2>&1); rc=$?
t "half-sandboxed env (XDG_CONFIG_HOME outside HOME) is refused (exit 3), nothing written" \
    bash -c "[[ $rc == 3 ]] && [[ ! -e '$T/elsewhere' ]] && [[ ! -e '$T/home4/.config/hypr' ]]"
t "shellcheck: hooks" shellcheck -x -e SC1091 hooks/install hooks/deck hooks/send hooks/bail hooks/unbail hooks/doctor

# ------------------------------------------------------------------------------------------------------
hdr "7b. Pool commands, migration and theme opt-in boundary"
P=$T/pools
mkdir -p "$P/.local/state/hyprbro/installed"
touch "$P/.local/state/hyprbro/installed/drip"
pool() { jail "$P" "$root/bin/bro" "$@"; }
install -Dm755 "$B/check-rules" "$P/.local/share/hyprbro/drip/check-rules" # as installed; the tree may hold no build
pool deck ride golden-era --no-hooks >/dev/null
pool drip set open portal >/dev/null
t "single selection becomes a one-chip pool" test "$(pool drip get open_pool | jq -c .)" = '["portal"]'
pool drip set open shuffle >/dev/null
t "shuffle keeps the stock drop-ins" test "$(pool drip get open_pool | jq -c .)" = '["stardust","liquid","portal"]'
pool drip set close shuffle >/dev/null
t "shuffle keeps the stock exits" test "$(pool drip get close_pool | jq -c .)" = '["burn","scatter"]'
# Model a deck saved by the alternate renderer before this upgrade.
deck_state=$P/.local/state/hyprbro/deck.json
deck_overrides=$P/.config/hyprbro/deck-overrides.json
cp "$deck_state" "$T/original-state.json"
cp "$deck_overrides" "$T/original-overrides.json"
jq '.drip.open = "pebbles|portal|ink" | .drip.close = "shatter" | .drip.shatter_force = "violent" | .drip.per_app.retired = "shatter" | .drip.random_open = "ink:2 portal:3"' "$T/original-state.json" > "$deck_state"
jq '.decks["golden-era"].drip += {"open":"pebbles|portal|ink","close":"shatter","shatter_force":"violent","combo":3,"random_open":"ink:2 portal:3","per_app":{"retired":"shatter"}}' "$T/original-overrides.json" > "$deck_overrides"
cp "$deck_overrides" "$T/legacy-overrides.json"
t "a saved mixed pool canonicalizes legacy openings" test "$(pool drip get open_pool | jq -c .)" = '["spiral","portal","smoke"]'
t "a saved Shatter selection is restored" test "$(pool drip get close | jq -r .)" = shatter
t "a saved app rule retains Shatter" test "$(pool drip get app_rules | jq -r .retired.close)" = shatter
t "a saved force preset resolves to a float" test "$(pool drip get shatter_force)" = 1.0
t "saved weights canonicalize legacy openings" test "$(pool drip get random_open | jq -r .)" = 'smoke:2 portal:3'
t "reading restored choices preserves all saved overrides" cmp "$T/legacy-overrides.json" "$deck_overrides"
mv "$T/original-state.json" "$deck_state"
mv "$T/original-overrides.json" "$deck_overrides"
for descriptor in "$repo/customize/drip.json" "$root/topshelf/plugin/assets/customize/drip.json"; do
    t "public opening choices in $(basename "$(dirname "$descriptor")")" jq -e '
        ([.sections[0].options[] | select(.key == "open_pool").choices[].value] |
          contains(["spiral", "smoke", "silk", "pour", "weave"]) and (index("pebbles") | not) and (index("ink") | not)) and
        ([.sections[0].options[] | select(.key == "close_pool").choices[].value] |
          contains(["shatter", "slime", "unravel", "sleeve", "nightcap"]))
    ' "$descriptor"
done
t "Shatter starts with Punchy force" test "$(pool fx get shatter_force)" = 0.5
for preset in calm punchy violent; do
    case "$preset" in calm) expected=0.0 ;; punchy) expected=0.5 ;; violent) expected=1.0 ;; esac
    pool fx set shatter_force "$preset" >/dev/null
    t "Shatter accepts force preset $preset" test "$(pool fx get shatter_force)" = "$expected"
    t "Shatter force preset $preset emits a Lua float" grep -Fq "shatter_force = $expected " "$P/.config/hypr/hyprbro/60-drip.lua"
done
pool set fx shatter-force calm >/dev/null
t "Lingo accepts a force preset by friendly key" test "$(pool fx get shatter_force)" = 0.0
pool fx set shatter_force 0.37 >/dev/null
t "Shatter accepts a custom force" test "$(pool fx get shatter_force)" = 0.37
t "Shatter emits the custom force in Lua" grep -Fq 'shatter_force = 0.37 ' "$P/.config/hypr/hyprbro/60-drip.lua"
for invalid in true false '[]' '{"force":0.37}' NaN Infinity -Infinity 1e999 -0.01 1.01 unknown; do
    if jail "$P" bash "$repo/bin/bro-drip" set shatter_force "$invalid" >"$T/invalid-force.log" 2>&1; then
        bad "owner setter rejects invalid Shatter force $invalid"
    else
        t "invalid Shatter force $invalid is rejected cleanly" grep -Fq 'shatter_force expects calm, punchy, violent or a number from 0 to 1' "$T/invalid-force.log"
        t "rejected Shatter force $invalid preserves the saved force" test "$(pool fx get shatter_force)" = 0.37
    fi
done
pool fx unset shatter_force >/dev/null
t "unsetting Shatter force restores Punchy" test "$(pool fx get shatter_force)" = 0.5
pool fx set close only shatter >/dev/null
t "Shatter can be the sole close effect" test "$(pool fx get close_pool | jq -c .)" = '["shatter"]'
pool fx set close shuffle >/dev/null
t "Shatter stays out of the default close rotation" test "$(pool fx get close_pool | jq -c .)" = '["burn","scatter"]'
t "Slime starts with one cut" test "$(pool fx get combo)" = 1
pool fx set combo 3 >/dev/null
t "Slime cut count reaches the Lua fragment" grep -Fq 'combo = 3' "$P/.config/hypr/hyprbro/60-drip.lua"
for invalid in 0 4 1.5 true; do
    if pool fx set combo "$invalid" >"$T/combo-invalid.log" 2>&1; then
        bad "reject invalid Slime cut count $invalid"
    else
        t "rejected Slime cut count $invalid preserves the saved count" test "$(pool fx get combo)" = 3
    fi
done
pool fx unset combo >/dev/null
t "unsetting Slime cuts restores one" test "$(pool fx get combo)" = 1
pool fx set open_duration 0.4 >/dev/null
t "an optional setting reaches the Lua fragment under its own name" grep -Fq '{ open_duration = 0.4 }' "$P/.config/hypr/hyprbro/60-drip.lua"
t "no style is taken for an optional setting" bash -c '! grep -Eq "plugin\.drip\.(freestyle|neat|showtime|sleight)" "$1"' _ "$P/.config/hypr/hyprbro/60-drip.lua"
pool fx unset open_duration >/dev/null
pool fx set close only slime >/dev/null
t "Slime can be the sole close effect" test "$(pool fx get close_pool | jq -c .)" = '["slime"]'
pool fx set close shuffle >/dev/null
t "Slime stays out of the default close rotation" test "$(pool fx get close_pool | jq -c .)" = '["burn","scatter"]'
pool fx set open_pool '["weave"]' >/dev/null
t "Studio can select Weave alone" test "$(pool fx get open_pool | jq -c .)" = '["weave"]'
pool fx set close only unravel >/dev/null
t "Weave reaches the Lua fragment alongside Unravel" grep -Fq 'open = [==[weave]==]' "$P/.config/hypr/hyprbro/60-drip.lua"
jail "$P" HYPRBRO_MOTION=less bash hooks/install --fragment
t "less motion keeps Weave off" grep -Fq 'enabled = false,' "$P/.config/hypr/hyprbro/60-drip.lua"
pool fx unset open >/dev/null
t "resetting Weave restores the Deck's opening" test "$(pool fx get open_pool | jq -c .)" = '["stardust"]'

t "Unravel can be the sole close effect" test "$(pool fx get close_pool | jq -c .)" = '["unravel"]'
t "Unravel reaches the Lua fragment" grep -Fq 'close = [==[unravel]==]' "$P/.config/hypr/hyprbro/60-drip.lua"
t "Unravel starts as Freestyle" test "$(pool fx get unravel)" = '"freestyle"'
pool fx set unravel plain >/dev/null
t "the plain knit reaches the Lua fragment" grep -Fq '{ unravel = "plain" }' "$P/.config/hypr/hyprbro/60-drip.lua"
if pool fx set unravel fancy >"$T/unravel-invalid.log" 2>&1; then
    bad "reject an unknown Unravel style"
else
    t "a rejected Unravel style keeps the saved one" test "$(pool fx get unravel)" = '"plain"'
fi
pool fx unset unravel >/dev/null
t "unsetting the Unravel style brings Freestyle back" grep -Fq '{ unravel = "freestyle" }' "$P/.config/hypr/hyprbro/60-drip.lua"
pool fx set close shuffle >/dev/null
t "Pour starts as Freestyle" test "$(pool fx get pour)" = '"freestyle"'
pool fx set pour neat >/dev/null
t "a neat pour reaches the Lua fragment" grep -Fq '{ pour = "neat", pour_spots = "" }' "$P/.config/hypr/hyprbro/60-drip.lua"
if pool fx set pour shaken >"$T/pour-invalid.log" 2>&1; then
    bad "reject an unknown Pour style"
else
    t "a rejected Pour style keeps the saved one" test "$(pool fx get pour)" = '"neat"'
fi
pool fx unset pour >/dev/null
t "unsetting the Pour style brings Freestyle back" test "$(pool fx get pour)" = '"freestyle"'
t "Unravel stays out of the default close rotation" test "$(pool fx get close_pool | jq -c .)" = '["burn","scatter"]'
pool fx set close only silk >/dev/null
t "closing with silk means Sleeve" test "$(pool fx get close_pool | jq -c .)" = '["sleeve"]'
pool fx set open only silk >/dev/null
t "Silk can be the sole opening effect" grep -Fq 'open = [==[silk]==]' "$P/.config/hypr/hyprbro/60-drip.lua"
t "Silk starts as Showtime, with no point of its own" grep -Fq '{ silk = "showtime", silk_point = "" }' "$P/.config/hypr/hyprbro/60-drip.lua"
pool fx set silk sleight >/dev/null
t "the quiet pull reaches the Lua fragment" grep -Fq '{ silk = "sleight", silk_point = "" }' "$P/.config/hypr/hyprbro/60-drip.lua"
if pool fx set silk loud >"$T/silk-invalid.log" 2>&1; then bad "reject an unknown Silk style"
else t "a rejected Silk style keeps the saved one" test "$(pool fx get silk)" = '"sleight"'; fi
pool fx unset silk >/dev/null; pool fx unset open >/dev/null; pool fx set close shuffle >/dev/null
t "Silk and Sleeve stay out of the default rotations" test "$(pool fx get open_pool | jq -c .)$(pool fx get close_pool | jq -c .)" = '["stardust"]["burn","scatter"]'
pool fx set open only pebbles >/dev/null
t "the public only route accepts the hidden Pebbles alias" test "$(pool fx get open | jq -r .)" = spiral
pool fx set open only ink >/dev/null
t "the public only route accepts the hidden Ink alias" test "$(pool fx get open | jq -r .)" = smoke
pool fx set random_open 'pebbles:2 ink:1 portal:3' >/dev/null
t "legacy weight setters use canonical names" test "$(pool fx get random_open | jq -r .)" = 'spiral:2 smoke:1 portal:3'
pool fx set open shuffle >/dev/null
t "Smoke colors reach a guarded plugin fragment option" grep -Eq 'smoke_theme = .*#[0-9a-f]{6} #[0-9a-f]{6} #[0-9a-f]{6}' "$P/.config/hypr/hyprbro/60-drip.lua"
pool drip add open glitch >/dev/null
pool drip add open glitch >/dev/null
t "adding glitch twice only adds one member" test "$(pool drip get open_pool | jq -c .)" = '["stardust","liquid","portal","glitch"]'
pool drip remove open glitch >/dev/null
pool drip set close only glitch >/dev/null 2>&1
t "glitch only in the close selection" test "$(pool drip get close_pool | jq -c .)" = '["glitch-out"]'
pool drip set close_pool '{}' >/dev/null
t "empty GUI pool falls back to Hyprland" test "$(pool drip get close | jq -r .)" = 'none'
pool deck set drip.per_app.kitty.open '["portal","glitch"]' >/dev/null
t "explicit per-app pool reaches the Lua fragment" grep -q 'kitty => open=portal|glitch' "$P/.config/hypr/hyprbro/60-drip.lua"
pool drip set random_close 'burn:2 scatter:1' >/dev/null
pool drip set weighted_close true >/dev/null
t "weighted mode uses the closing weights" test "$(pool drip get close_pool | jq -c .)" = '["burn","scatter"]'
pool drip set weighted_close false >/dev/null
t "returning to stock shuffle keeps the weights" test "$(pool drip get random_close | jq -r .)" = 'burn:2 scatter:1'
pool deck set drip.per_app '{"class:^org\\.demo$":"portal","kitty":"scatter"}' >/dev/null
pool drip set per_app '{"class:^org\\.demo$":{"open":"portal","close_duration":1.35},"kitty":{"close":"scatter"}}' >/dev/null
t "editing a dotted matcher's duration keeps shorthand siblings verbatim" jq -e '
    .decks["golden-era"].drip.per_app == {"class:^org\\.demo$":{"open":"portal","close_duration":1.35},"kitty":"scatter"}
' "$P/.config/hyprbro/deck-overrides.json"
pool drip unset per_app >/dev/null
mkdir -p "$P/.local/state/hyprbro/welcome"
printf '%s\n' '{"motion":"less"}' >"$P/.local/state/hyprbro/welcome/state.json"
jail "$P" bash hooks/install --fragment
t "the Welcome preference activates reduced motion" grep -Fq 'enabled = false' "$P/.config/hypr/hyprbro/60-drip.lua"
t "the fragment permits the Shatter reduced-motion fallback" grep -Fq 'shatter_reduced_motion = true' "$P/.config/hypr/hyprbro/60-drip.lua"
jail "$P" HYPRBRO_SEND_NOW=locked-in bash hooks/install --fragment
t "Locked In suppresses the Shatter fallback" grep -Fq 'shatter_reduced_motion = false' "$P/.config/hypr/hyprbro/60-drip.lua"
jail "$P" HYPRBRO_MOTION=full bash hooks/install --fragment
t "an explicit full-motion ride takes precedence for that run" grep -Fq 'enabled = true' "$P/.config/hypr/hyprbro/60-drip.lua"
t "a full-motion ride clears the Shatter fallback flag" grep -Fq 'shatter_reduced_motion = false' "$P/.config/hypr/hyprbro/60-drip.lua"
rm "$P/.local/state/hyprbro/welcome/state.json"
pool drip set sound true >/dev/null
pool drip set scanlines false >/dev/null
pool drip set max_fps 24.0 >/dev/null
pool drip set quality 0.35 >/dev/null
t "configured tuning stays consistent with the fragment" bash -c 'grep -q "sound = true" "$1" && grep -q "scanlines = false" "$1" && grep -q "max_fps = 24" "$1" && grep -q "quality = 0.35" "$1"' _ "$P/.config/hypr/hyprbro/60-drip.lua"
cat >"$T/theme-glitch.json" <<'EOF'
{"name":"theme-glitch","drip":{"open":"glitch","close":"glitch-out|scatter","glitch_opt_in":true,
 "per_app":{"kitty":{"open":"liquid|glitch","close":"glitch-out"},"demo":"glitch"}}}
EOF
jail "$H" HYPRBRO_DECK="$T/theme-glitch.json" bash hooks/deck "$T/theme-glitch.json" >/dev/null
t "a theme cannot pick glitch directly, in a pool, in a rule or via the legacy toggle" bash -c 'grep -Fq "open = [==[stardust]==]" "$1" &&
    grep -Fq "close = [==[scatter]==]" "$1" && grep -Fq "per_app = [==[kitty => open=liquid]==]" "$1" && grep -Fq "glitch_opt_in = false" "$1"' _ "$frag"

mkdir -p "$P/.config/hyprbro/decks"
cat >"$P/.config/hyprbro/decks/zalgo-fixture.json" <<'EOF'
{"name":"zalgo-fixture","extends":"golden-era","opt_in":"glitch","tags":[],"blurb":"Glitches on purpose.",
 "drip":{"open":"portal|glitch","close":"glitch-out"}}
EOF
pool deck ride zalgo-fixture </dev/null >/dev/null 2>&1
t "the opt-in ride requires consent" test "$?" = 3
pool deck ride zalgo-fixture --yes >/dev/null || bad "consented glitch fixture ride"
t "an explicitly labeled glitch deck can shuffle glitch or use it alone" bash -c 'grep -Fq "open = [==[portal|glitch]==]" "$1" &&
    grep -Fq "close = [==[glitch-out]==]" "$1"' _ "$P/.config/hypr/hyprbro/60-drip.lua"
pool deck ride golden-era >/dev/null
t "leaving the opt-in deck restores the previous safe pool" test "$(pool drip get open_pool | jq -c .)" = '["stardust","liquid","portal"]'
pool drip add open glitch >/dev/null
pool deck ride zalgo-fixture --yes >/dev/null 2>&1
pool deck ride golden-era >/dev/null
t "leaving the opt-in deck preserves personally selected glitch" test "$(pool drip get open_pool | jq -c .)" = '["stardust","liquid","portal","glitch"]'

hdr "8. the fragment under HyprBro's loader (core's plugin_path + gate stubbed hl)"
if [ -f "$root/hypr/hyprbro.lua" ] && { [ -f $B/hypr-drip.so ] || packaged; }; then
    H2=$T/home2; mkdir -p "$H2"
    jail "$H2" HYPRBRO_DECK="$T/deck.json" bash hooks/install --fragment >/dev/null 2>&1
    if headers; then make -s install PREFIX="$H2/.local/lib/hyprbro/drip" >/dev/null 2>&1; fi
    commit=$(running_commit)
    run_frag() { # SIG LOADED(true/false)
        env -i HOME="$H2" PATH=/usr/bin:/bin HYPRBRO_NO_AUTORUN=1 HYPRLAND_INSTANCE_SIGNATURE="$1" \
            "$LUA" - "$root/hypr/hyprbro.lua" "$H2" "$H2/.config/hypr/hyprbro/60-drip.lua" "$2" <<'EOF'
local M = dofile(arg[1])
HyprBro = M
M.paths_used = M.paths({ home = arg[2], lib = arg[2] .. "/.local/lib/hyprbro" })
M.status = { plugins = {} }
local loads, cfg = {}, nil
-- arg[4]: false = options not registered yet, true = a round-1 build (no max_fps), new = this build
local known = { ["plugin.drip.enabled"] = arg[4] ~= "false", ["plugin.drip.max_fps"] = arg[4] == "new" }
hl = { plugin = { load = function(p) loads[#loads + 1] = p end },
       get_config = function(k) if known[k] then return true end return nil end,
       config = function(t)
           cfg = cfg or { plugin = { drip = {} } }
           for k, v in pairs(t.plugin.drip) do
               if k == "max_fps" and not known["plugin.drip.max_fps"] then error("max_fps set on a build that does not know it") end
               cfg.plugin.drip[k] = v
           end
       end }
dofile(arg[3])
print("loads=" .. #loads .. " path=" .. tostring(loads[1]))
if cfg then print("open=" .. tostring(cfg.plugin.drip.open) .. " quality=" .. tostring(cfg.plugin.drip.quality) .. " enabled=" .. tostring(cfg.plugin.drip.enabled) .. " max_fps=" .. tostring(cfg.plugin.drip.max_fps)) end
for _, p in ipairs(M.status.plugins) do print("notloaded=" .. tostring(p.why)) end
EOF
    }
    out=$(run_frag "${commit}_1_2" true); echo "$out" | sed 's/^/    /'
    t "loads the per-build .so for the running Hyprland and applies the settings" bash -c "grep -qE 'loads=1 path=(.*/hypr-drip-[0-9a-f]{12}|/usr/lib/bros-halfpipe/$commit/hypr-drip)\.so' <<<\"\$1\" && grep -q 'open=portal quality=1.0 enabled=true' <<<\"\$1\"" _ "$out"
    out=$(run_frag "${commit}_1_2" new); echo "$out" | sed 's/^/    /'
    t "this build: max_fps applied too (0 at full-send)" grep -q 'open=portal quality=1.0 enabled=true max_fps=0' <<<"$out"
    t "a round-1 build (no max_fps option): the fragment never sets it" grep -q 'open=portal quality=1.0 enabled=true max_fps=nil' <<<"$(run_frag "${commit}_1_2" true)"
    out=$(run_frag "${commit}_1_2" false)
    t "first parse (options not registered yet): load only, no config call" bash -c "grep -q 'loads=1' <<<\"\$1\" && ! grep -q '^open=' <<<\"\$1\"" _ "$out"
    # with only the packaged module there is no build of our own to call old
    why='built for a different Hyprland'; headers || why='not built'
    out=$(run_frag "0123456789abcdef0123456789abcdef01234567_1_2" true); echo "$out" | sed 's/^/    /'
    t "a build for another Hyprland is NOT loaded (relogin hint recorded)" bash -c "grep -q 'loads=0' <<<\"\$1\" && grep -q 'notloaded=$why' <<<\"\$1\"" _ "$out"
    out=$(env -i HOME="$H2" PATH=/usr/bin:/bin HYPRBRO_NO_AUTORUN=1 "$LUA" -e 'hl = { plugin = { load = function() error("must not load") end }, get_config = function() return nil end }' \
          -e "dofile('$H2/.config/hypr/hyprbro/60-drip.lua') print('ok-no-loader')" 2>&1)
    t "without HyprBro's loader the fragment does nothing (no error, no load)" grep -q "ok-no-loader" <<<"$out"
else skp "core loader or build missing"; fi

# ------------------------------------------------------------------------------------------------------
hdr "9. Hyprland --verify-config with HyprBro's loader + the drip fragment (isolated runtime dir)"
if [ -f "$root/hypr/hyprbro.lua" ]; then
    V=$T/verify; mkdir -p "$V/cfg/hyprbro" "$V/xdg" "$V/state"; chmod 700 "$V/xdg"
    cp "$root/hypr/hyprbro.lua" "$V/cfg/hyprbro.lua"
    jail "$T/home3" HYPRBRO_DECK="$T/deck.json" bash hooks/install --fragment >/dev/null 2>&1
    cp "$T/home3/.config/hypr/hyprbro/60-drip.lua" "$V/cfg/hyprbro/60-drip.lua"
    printf -- '-- test config\nhl.config({ general = { gaps_in = 5 } })\nrequire("hyprbro")\n' >"$V/cfg/hyprland.lua"
    out=$(cd "$V" && env -i PATH=/usr/bin:/bin HOME="$V" XDG_RUNTIME_DIR="$V/xdg" XDG_CONFIG_HOME="$V/.config" XDG_DATA_HOME="$V/.local/share" \
          XDG_CACHE_HOME="$V/.cache" XDG_STATE_HOME="$V/.local/state" HYPRBRO_STATE="$V/state" HYPRBRO_HYPR="$V/cfg" \
          HYPRBRO_GUARD=off HYPRBRO_NO_TRACK=1 HYPRBRO_SENTINEL=off timeout 30 /usr/bin/Hyprland --verify-config -c "$V/cfg/hyprland.lua" 2>&1)
    echo "$out" | tail -n 3 | sed 's/^/    /'
    t "verify-config: 'config ok' with the drip fragment" grep -q "^config ok" <<<"$out"
else skp "core loader not present"; fi

hdr "10. canary: the caller's Drip and shared deck files were not touched"
canary >"$T/canary.after"
t "caller's Drip and shared deck files unchanged" diff -u "$T/canary.before" "$T/canary.after"

printf '\n\033[1m%s: %d passed, %d failed, %d skipped\033[0m (scratch: %s)\n' "$( ((fail)) && echo FAILED || echo ALL PASSED)" "$pass" "$fail" "$skip" "$T"
exit $((fail ? 1 : 0))
