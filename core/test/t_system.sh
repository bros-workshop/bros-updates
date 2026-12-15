#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Whole-system integration test (slow: runs every component's real hooks). `make test-system`.
# In an env -i sandbox home: install core, then `bro install --only X` for every component in the repo, one
# by one, in two orders:
#   * forward: a fresh production-order run that rides every deck and every Send level;
#   * adopt: the adoption/cleanup witness (pacer and fluid pre-adopted), riding one deck and two Send levels.
# Both: bail/unbail; take components out one by one; full uninstall. After EVERY step it asserts:
#   * no fragment exists for a component that isn't installed (core's own: rig, legacy-burn)
#   * the real loader (with a permissive stub hl) loads every fragment without error, and every plugin it
#     loads points at an existing .so (or the load was refused by the gate)
#   * an adopted pacer fragment stays the adopted one until a HyprBro build exists
# and at the end that the home is byte-identical to before, apart from LongBoard's retained wallpaper store.
# Round 3: every deck ride and every Send level change costs at most ONE reload-or-eval round
# ($HYPRBRO_STATE/reload.log; strict for Send once its loop batches — see core/patches/send-one-batch.patch).
# core/patches/*.patch (fixes core wrote for other components, applied by the integrator) are applied to the
# world's copy of the repo when the component doesn't contain them yet (already applied → skipped), so this tests
# the system as it is once they're in. HYPRBRO_SYSTEM_PATCHES=0: test the components exactly as they are.
if [ -z "${HYPRBRO_SYSTEM_TEST_CLEAN:-}" ]; then # charter: tests that run hooks start from env -i
    exec env -i HOME="$HOME" USER="$USER" PATH=/usr/local/bin:/usr/bin:/bin LANG=C.UTF-8 TERM=dumb \
        HYPRBRO_SYSTEM_TEST_CLEAN=1 HYPRBRO_SYSTEM_ORDERS="${HYPRBRO_SYSTEM_ORDERS:-}" HYPRBRO_SYSTEM_COMPS="${HYPRBRO_SYSTEM_COMPS:-}" \
        HYPRBRO_SYSTEM_PATCHES="${HYPRBRO_SYSTEM_PATCHES:-1}" bash "$0" "$@"
fi
T_NAME=system
. "$(dirname "$0")/lib.sh"
set -u
LUA=$(command -v lua5.5 || command -v lua)
COMPS=()
for d in "$REPO"/*/; do d=${d%/}; [ -f "$d/component.json" ] && [ -x "$d/hooks/install" ] && [ "${d##*/}" != core ] && COMPS+=("${d##*/}"); done
if [ -n "${HYPRBRO_SYSTEM_COMPS:-}" ]; then read -ra COMPS <<<"$HYPRBRO_SYSTEM_COMPS"; fi   # e.g. "pacer fluid send"
log() { printf '[%(%H:%M:%S)T] %s\n' -1 "$*"; }

# the stub-hl loader check: prints "ok" or the problems
loader_check() {
    cat >"$W/probe.lua" <<'LUA'
HYPRBRO_NO_AUTORUN = true
local L = dofile(arg[1])
local function proxy()
    return setmetatable({}, { __index = function() return proxy() end, __call = function() return nil end })
end
hl = setmetatable({ plugin = { load = function() end }, get_config = function() return nil end,
                    version = function() return "0.57.2" end }, { __index = function() return proxy() end })
local st = L.run({ guard = "off" }, hl)
local bad = {}
for _, f in ipairs(st.fragments) do if not f.ok then bad[#bad + 1] = "fragment " .. f.file .. ": " .. tostring(f.error) end end
for _, p in ipairs(st.plugins) do
    if p.loaded and p.path then
        local fh = io.open(p.path, "rb")
        if fh then fh:close() else bad[#bad + 1] = "plugin load of a missing file: " .. p.path .. " (" .. tostring(p.comp) .. ")" end
    end
end
print(#bad == 0 and "ok" or table.concat(bad, "\n"))
LUA
    HYPRBRO_NO_TRACK=1 HYPRBRO_NO_SPOT=1 "$LUA" "$W/probe.lua" "$HOME/.config/hypr/hyprbro.lua" 2>&1
}

assert_state() { # STEP-NAME
    local step="$1" f c bad=""
    for f in "$HOME/.config/hypr/hyprbro/"[0-9]*-*.lua; do
        [ -e "$f" ] || continue
        c=$(basename "$f" .lua)
        c=${c#*-}
        case "$c" in rig | legacy-burn) continue ;; esac
        [ -e "$XDG_STATE_HOME/hyprbro/installed/$c" ] || bad="$bad ${f##*/}"
    done
    if [ -z "$bad" ]; then ok; else no "$step: fragment(s) of components that aren't installed:$bad"; fi
    if [ -f "$HOME/.config/hypr/hyprbro.lua" ]; then
        local r
        r=$(loader_check)
        if [ "$r" = ok ]; then ok; else no "$step: loader: $r"; fi
    fi
    if [ -n "${ADOPTED_PACER:-}" ] && [ ! -f "$HOME/.local/lib/hyprbro/pacer/current" ] && [ -e "$HOME/.config/hypr/hyprbro/40-pacer.lua" ]; then
        if grep -q 'hypr-pacer/loader.lua' "$HOME/.config/hypr/hyprbro/40-pacer.lua"; then ok; else no "$step: adopted pacer fragment was rewritten"; fi
    fi
}

# reload.log lines = reload-or-eval rounds HyprBro caused; one_round STEP BEFORE STRICT
rounds() { local n; n=$(grep -c . "$XDG_STATE_HOME/hyprbro/reload.log" 2>/dev/null); echo "${n:-0}"; }
one_round() {
    local n=$(($(rounds) - $2))
    if [ "$n" -le 1 ]; then ok
    elif [ "$3" = 1 ]; then no "$1: $n reload/eval rounds, want at most 1: $(tail -n "$n" "$XDG_STATE_HOME/hyprbro/reload.log" | cut -d' ' -f3- | tr '\n' ';')"
    else echo "  (note) $1: $n reload rounds (one per hook until send batches: core/patches/send-one-batch.patch)"; fi
}

snapshot() {
    (cd "$1" || exit 1
     find . \( -path ./.run -o -path ./.cache \) -prune -o \( -type f -o -type l \) -print0 | sort -z | xargs -0 -r sha256sum 2>/dev/null
     find . \( -path ./.run -o -path ./.cache \) -prune -o -type d -print | sort)
}

run_order() { # NAME ADOPT COMP...   (duplicates dropped, first one wins)
    local name="$1" adopt="$2" c deck lv decks levels seen=" " uniq=()
    shift 2
    for c in "$@"; do [[ "$seen" == *" $c "* ]] || { uniq+=("$c"); seen="$seen$c "; }; done
    set -- "${uniq[@]}"
    t_world "sys-$name"
    for c in "${COMPS[@]}"; do cp -a "$REPO/$c" "$R/"; done
    if [ "${HYPRBRO_SYSTEM_PATCHES:-1}" != 0 ]; then
        local pf applied=""
        for pf in "$REPO"/core/patches/*.patch; do
            [ -f "$pf" ] || continue
            [ -d "$R/$(sed -n 's#^+++ b/\([^/]*\)/.*#\1#p' "$pf" | head -n1)" ] || continue
            if (cd "$R" && patch -s -f -R -p1 --dry-run <"$pf" >/dev/null 2>&1); then continue   # already in
            elif (cd "$R" && patch -s -f -N -p1 --dry-run <"$pf" >/dev/null 2>&1 && patch -s -f -N -p1 <"$pf" >/dev/null); then ok; applied="$applied ${pf##*/}"
            else no "$name: ${pf##*/} doesn't apply to the component any more (regenerate it)"; fi
        done
        [ -n "$applied" ] && log "$name: with pending core/patches:$applied"
    fi
    [ "$adopt" = 1 ] && t_adopt_home "$HOME"
    local wallpapers="$XDG_DATA_HOME/hyprbro/wallpapers"
    mkdir -p "$wallpapers"
    printf 'personal wallpaper data\n' >"$wallpapers/user-canary"
    snapshot "$HOME" >"$W/before"
    local aflag=()
    [ "$adopt" = 1 ] && aflag=(--adopt) && ADOPTED_PACER=1 || ADOPTED_PACER=""
    log "$name: core$([ "$adopt" = 1 ] && echo ' (adopt)')"
    "$R/bin/bro" install "${aflag[@]}" --only nothing --no-packages --no-root >"$W/core.out" 2>&1 || no "$name: core install failed: $(tail -n3 "$W/core.out" | tr '\n' ' ')"
    assert_state "$name/core"
    for c in "$@"; do
        log "$name: + $c"
        if "$R/bin/bro" install --only "$c" --no-packages --no-root >"$W/$c.out" 2>&1; then ok
        else no "$name: installing $c failed in the sandbox: $(grep -v '^\s*$' "$W/$c.out" | tail -n2 | tr '\n' ' ')"; fi
        assert_state "$name/+$c"
    done
    if [ -x "$R/longboard/bin/bro-longboard" ] && [ -e "$XDG_STATE_HOME/hyprbro/installed/longboard" ]; then
        decks=$(ls "$R/longboard/decks")
        if [ "$adopt" = 1 ]; then decks=$(printf '%s\n' "$decks" | head -n1); fi   # adopted: the first deck only
        for deck in $decks; do
            b=$(rounds)
            "$R/bin/bro" deck ride "$deck" --yes >"$W/ride.out" 2>&1 || no "$name: ride $deck: $(tail -n1 "$W/ride.out")"
            one_round "$name/ride:$deck" "$b" 1
            assert_state "$name/ride:$deck"
        done
    fi
    if [ -x "$R/send/bin/bro-send" ] && [ -e "$XDG_STATE_HOME/hyprbro/installed/send" ]; then
        levels="chill locked-in full-send auto"
        if [ "$adopt" = 1 ]; then levels="chill auto"; fi   # adopted: two Send levels
        for lv in $levels; do
            b=$(rounds)
            "$R/bin/bro" send "$lv" >"$W/send.out" 2>&1 || no "$name: send $lv: $(tail -n1 "$W/send.out")"
            one_round "$name/send:$lv" "$b" "$(grep -qs bro_reload_commit "$R/send/lib/send/state.py" && echo 1 || echo 0)"
            assert_state "$name/send:$lv"
        done
    fi
    cp -f "$XDG_STATE_HOME/hyprbro/reload.log" "$W/reload.log" 2>/dev/null || true
    log "$name: reload.log so far: $(grep -c ' reload <- ' "$W/reload.log" 2>/dev/null || true) reloads, $(grep -c ' eval ' "$W/reload.log" 2>/dev/null || true) eval rounds (installs + rides + levels; kept in $W/reload.log)"
    "$R/bin/bro" bail >/dev/null 2>&1 || no "$name: bail failed"
    assert_state "$name/bail"
    "$R/bin/bro" unbail >/dev/null 2>&1 || no "$name: unbail failed"
    assert_state "$name/unbail"
    snapshot "$wallpapers" >"$W/wallpapers-before-uninstall"
    # take them out again one by one (reverse), then everything
    local rev=()
    for c in "$@"; do rev=("$c" "${rev[@]}"); done
    for c in "${rev[@]}"; do
        "$R/bin/bro" uninstall --only "$c" >"$W/un-$c.out" 2>&1 || no "$name: uninstall --only $c failed: $(tail -n2 "$W/un-$c.out" | tr '\n' ' ')"
        [ -e "$XDG_STATE_HOME/hyprbro/installed/$c" ] && no "$name: $c still registered after uninstall --only"
        assert_state "$name/-$c"
    done
    "$R/bin/bro" uninstall --purge >"$W/un.out" 2>&1 || no "$name: full uninstall failed: $(tail -n2 "$W/un.out" | tr '\n' ' ')"
    # Noctalia can still reference any imported image after uninstall. Verify
    # the entire store, then isolate its generated additions in this test home.
    snapshot "$wallpapers" >"$W/wallpapers-after-uninstall"
    check "$name: uninstall preserved wallpaper store" cmp -s "$W/wallpapers-before-uninstall" "$W/wallpapers-after-uninstall"
    if [ -d "$wallpapers" ] && [ ! -L "$wallpapers" ]; then
        mkdir "$W/retained-wallpapers"
        find "$wallpapers" -mindepth 1 -maxdepth 1 ! -name user-canary -exec mv -t "$W/retained-wallpapers" -- {} +
    fi
    snapshot "$HOME" >"$W/after"
    if diff -u "$W/before" "$W/after" >"$W/diff"; then ok; else no "$name: home not byte-identical after uninstall: $(grep '^[-+][^-+]' "$W/diff" | head -n 12 | tr '\n' ' ')"; fi
}

log "components: ${COMPS[*]}"
orders="${HYPRBRO_SYSTEM_ORDERS:-forward adopt}"
for o in $orders; do
    case "$o" in
        forward) run_order forward 0 "${COMPS[@]}" ;;
        adopt) run_order adopt 1 pacer fluid "${COMPS[@]}" ;;
        *) no "unknown order '$o' (the orders are: forward adopt)" ;;
    esac
done
t_done
