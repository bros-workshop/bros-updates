# shellcheck shell=bash
# HyprBro shared shell helpers. Source me from bash:  . "$HYPRBRO_ROOT/core/lib/hooks.sh"
# Owned by the core component. Stable contract (other components rely on these names; only add, never
# rename): the HYPRBRO_* variables below, bro_components, bro_run_hook, bro_bailed, bro_installed,
# bro_installed_components, bro_fragment, bro_put*, bro_unput_all. Full contract: docs/COMPONENTS.md.
# Everything else here is a convenience for hook authors and is documented in core/README.md.
# Works without jq/python (Bail depends on that).

: "${HYPRBRO_ROOT:?HYPRBRO_ROOT is not set (run through bro, or export it)}"
# A staged installer reads its exact candidate before activation. Files it leaves
# for the next login must still refer to the movable current pointer.
_bro_output_root=${HYPRBRO_ROOT%/}
if [[ $_bro_output_root == */release/* ]]; then
    # Locate this helper beside the sourced hooks (also works with a stale env root).
    # shellcheck source=core/lib/release-path.sh
    . "${BASH_SOURCE[0]%/*}/release-path.sh"
    bro_stable_root "$_bro_output_root"
    _bro_output_root=$BRO_STABLE_ROOT
    if [[ ${HYPRBRO_STAGED_UPDATE:-} != 1 || ${HYPRBRO_INSTALL_LOCKED:-} != 1 ]]; then
        export HYPRBRO_ROOT=$_bro_output_root
    fi
fi
case "${XDG_CONFIG_HOME:-}" in /*) ;; *) unset XDG_CONFIG_HOME ;; esac   # relative XDG paths are invalid
case "${XDG_STATE_HOME:-}" in /*) ;; *) unset XDG_STATE_HOME ;; esac
export HYPRBRO_CONFIG="${HYPRBRO_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/hyprbro}"
export HYPRBRO_STATE="${HYPRBRO_STATE:-${XDG_STATE_HOME:-$HOME/.local/state}/hyprbro}"
export HYPRBRO_LIB="${HYPRBRO_LIB:-$HOME/.local/lib/hyprbro}"
export HYPRBRO_RIG="${HYPRBRO_RIG:-$HYPRBRO_CONFIG/rig.json}"
export HYPRBRO_DECK="${HYPRBRO_DECK:-$HYPRBRO_STATE/deck.json}"
if [ -z "${HYPRBRO_SEND:-}" ]; then  # every move and every hook comes through here: no program for one word
    { read -r HYPRBRO_SEND <"$HYPRBRO_STATE/send"; } 2>/dev/null || [ -n "${HYPRBRO_SEND:-}" ] || HYPRBRO_SEND=full-send
fi
export HYPRBRO_SEND
# Where the Hyprland side lives (fragments go to $HYPRBRO_HYPR/hyprbro/<order>-<comp>.lua).
export HYPRBRO_HYPR="${HYPRBRO_HYPR:-${XDG_CONFIG_HOME:-$HOME/.config}/hypr}"

# Installed files decide whether to build. Leave existing local builds and
# their commit records intact for a running stock session and for undo.
# (HYPRBRO_HALFPIPE_DIR: for tests, where Halfpipe's modules are looked for.)
bro_halfpipe_module() {
    local file="hypr-$1.so" path
    [[ $1 != showoff ]] || file=hypr-showoff-mixer.so
    for path in "${HYPRBRO_HALFPIPE_DIR:-/usr/lib/bros-halfpipe}"/*/"$file"; do
        [[ -s $path && -s ${path%/*}/manifest ]] && return 0
    done
    return 1
}

# ---------------------------------------------------------------------------------------- components
# bro_component_order DIR: the "order" of a component (default 50). Uses jq when present, else a sed
# fallback that understands the one-line `"order": 40` form every component.json uses.
bro_component_order() {
    local f="$1/component.json" o=""
    if command -v jq >/dev/null 2>&1; then
        o=$(jq -r '.order // 50' "$f" 2>/dev/null)
    else
        o=$(sed -n 's/.*"order"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$f" 2>/dev/null | head -n1)
    fi
    case "$o" in '' | *[!0-9]*) o=50 ;; esac
    echo "$o"
}

# bro_components: component dirs in run order (component.json "order", then name).
# Honors HYPRBRO_ONLY="comp,comp" (used by `bro install --only`).
bro_components() {
    local d name hook="${1:-}" dirs=() rows=()
    for d in "$HYPRBRO_ROOT"/*/; do
        d="${d%/}"
        [ -f "$d/component.json" ] || continue
        # Runtime batches need no order lookup (a jq process) for components
        # that cannot participate. Install and registry walks still list all.
        [ -z "$hook" ] || [ -x "$d/hooks/$hook" ] || continue
        name="${d##*/}"
        if [ -n "${HYPRBRO_ONLY:-}" ]; then
            case ",$HYPRBRO_ONLY," in *",$name,"*) ;; *) continue ;; esac
        fi
        dirs+=("$d")
    done
    [ "${#dirs[@]}" -gt 0 ] || return 0
    # one jq for all of them; a file it can't read sends every one through bro_component_order instead
    mapfile -t rows < <(jq -r '"\(.order // 50 | tostring | if test("^[0-9]+$") then . else "50" end)\t\(input_filename | rtrimstr("/component.json"))"' \
        "${dirs[@]/%//component.json}" 2>/dev/null)
    if [ "${#rows[@]}" != "${#dirs[@]}" ]; then
        rows=()
        for d in "${dirs[@]}"; do rows+=("$(bro_component_order "$d")"$'\t'"$d"); done
    fi
    printf '%s\n' "${rows[@]}" | sort -n -k1,1 -k2,2 | cut -f2
}

bro_install_components() {
    local d missing defer_qs=0
    # The published controllers use this selector to discover new desktop defaults.
    # On the frozen profiles without Welcome, neither UI dependency is installed.
    # Only defer automatic additions on that exact result. A failed package query,
    # a partial installation, or an explicit request still gets the normal checks.
    if [[ -z ${HYPRBRO_ONLY:-} && ${HYPRBRO_STAGED_UPDATE:-} == 1 &&
          ${HYPRBRO_INSTALL_LOCKED:-} == 1 && -f $HYPRBRO_ROOT/core/update/fixed-release.json ]]; then
        if missing=$(LC_ALL=C pacman -T quickshell qt6-imageformats); then
            :
        elif [[ $? == 127 && ( $missing == $'quickshell\nqt6-imageformats' ||
                              $missing == $'qt6-imageformats\nquickshell' ) ]]; then
            defer_qs=1
        fi
    fi
    while IFS= read -r d; do
        [ -x "$d/hooks/install" ] || continue
        if [ -z "${HYPRBRO_ONLY:-}" ] && [ -e "$HYPRBRO_STATE/removed/${d##*/}" ]; then continue; fi
        if [[ $defer_qs == 1 && ! -e $HYPRBRO_STATE/installed/${d##*/} ]]; then
            case ${d##*/} in
                apps|bigbro|pipeup|showoff|studio|walkthrough|welcome) continue ;;
            esac
        fi
        printf '%s\n' "$d"
    done < <(bro_components)
}

# Detect a split HOME/XDG environment before a hook writes across sandbox boundaries.
# The dry-run jail and explicit HYPRBRO_ALLOW_SPLIT_HOME setting permit split paths.
bro_env_sane() {
    [ -n "${HYPRBRO_IN_JAIL:-}" ] && return 0
    [ "${HYPRBRO_ALLOW_SPLIT_HOME:-0}" = 1 ] && return 0
    local v val bad=""
    for v in XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XDG_CACHE_HOME HYPRBRO_CONFIG HYPRBRO_STATE HYPRBRO_LIB HYPRBRO_HYPR; do
        val="${!v:-}"
        [ -n "$val" ] || continue
        case "$val" in "$HOME" | "$HOME"/*) ;; *) bad="$bad $v=$val" ;; esac
    done
    [ -z "$bad" ] && return 0
    echo "bro: refusing to run hooks: not under HOME=$HOME:$bad" >&2
    echo "     A half-sandboxed environment writes into the wrong home. Set HOME and all four XDG_* dirs to the same" >&2
    echo "     place (env -i ... or unset them), or HYPRBRO_ALLOW_SPLIT_HOME=1 if this really is what you want." >&2
    return 1
}

# bro_component_json COMP JQ_FILTER: read a field from a component.json (needs jq).
bro_component_json() {
    jq -r "$2" "$HYPRBRO_ROOT/$1/component.json" 2>/dev/null
}

# ---------------------------------------------------------------------------------------- registry
# The one authoritative list of installed components: $HYPRBRO_STATE/installed/<comp> (one small file per
# component, "key=value" lines). `bro install` registers a component once its hooks/install succeeded;
# `bro uninstall` removes it. Runtime hooks (everything but install / install-root) only ever run for
# registered components. Plain files on purpose: Bail reads them without jq or python.
# $HYPRBRO_STATE/hold/<comp> is an explicit override: registered, but skipped by runtime hooks (an
# emergency brake; `bro hooks hold|release COMP`).
_bro_legacy_registry() {
    [ -f "$HYPRBRO_STATE/installed.json" ] || return 0
    sed -nE 's/.*"components"[[:space:]]*:[[:space:]]*"([^"]*)".*/\1/p' "$HYPRBRO_STATE/installed.json" | head -n1
}
_bro_registry_seed() { # one-time migration from installed.json (written before the registry existed)
    [ "${HYPRBRO_DOCTOR_READ_ONLY:-0}" != 1 ] || return 0
    local r="$HYPRBRO_STATE/installed" comps c
    [ -d "$r" ] || [ ! -f "$HYPRBRO_STATE/installed.json" ] && return 0
    comps=$(_bro_legacy_registry)
    [ -n "$comps" ] || return 0
    mkdir -p "$r" || return 0
    for c in $comps; do printf 'time=%s\nby=migrated from installed.json\n' "$(date -Is)" >"$r/$c"; done
}
bro_installed() {
    if [ "${HYPRBRO_DOCTOR_READ_ONLY:-0}" = 1 ] && [ ! -d "$HYPRBRO_STATE/installed" ]; then
        [[ " $(_bro_legacy_registry) " == *" $1 "* ]]
    else
        _bro_registry_seed
        [ -e "$HYPRBRO_STATE/installed/$1" ]
    fi
}
# a hold someone put on purpose (not one of the registry's own "not installed" markers below)
bro_held() { [ -e "$HYPRBRO_STATE/hold/$1" ] && ! grep -qx 'by=registry' "$HYPRBRO_STATE/hold/$1" 2>/dev/null; }
# Compatibility bridge for runners that don't ask the registry yet but do honor hold markers (send's own
# loop, as of 2026-11-25): every component that is NOT installed gets hold/<comp> with "by=registry";
# registering removes that marker again. Holds put by a person (bro hooks hold) are never touched.
bro_registry_sync_holds() {
    local d c h
    [ -d "$HYPRBRO_STATE" ] || return 0
    mkdir -p "$HYPRBRO_STATE/hold"
    while IFS= read -r d; do
        c="${d##*/}" h="$HYPRBRO_STATE/hold/${d##*/}"
        if bro_installed "$c"; then
            grep -qx 'by=registry' "$h" 2>/dev/null && rm -f "$h"
        elif [ ! -e "$h" ]; then
            printf 'by=registry\nreason=not installed (bro install --only %s)\n' "$c" >"$h"
        fi
    done < <(HYPRBRO_ONLY="" bro_components)
    return 0
}
# bro_register COMP [key=value...] / bro_unregister COMP (the installer calls these; `bro hooks register`)
bro_register() {
    local c="$1" r="$HYPRBRO_STATE/installed" tmp instance
    shift
    _bro_registry_seed   # never let a first register skip the one-time migration
    mkdir -p "$r" || return 1
    if [ -f "$r/$c" ] && [ ! -e "$HYPRBRO_STATE/removed/$c" ]; then
        # A refresh keeps the existing instance, including tokenless legacy registrations.
        instance=$(sed -n 's/^instance=//p' "$r/$c") || return 1
    elif [ -f "$HYPRBRO_STATE/dormant-components/$c" ] && [ ! -e "$HYPRBRO_STATE/removed/$c" ]; then
        instance=$(sed -n 's/^instance=//p' "$HYPRBRO_STATE/dormant-components/$c") || return 1
    else
        instance=${HYPRBRO_UPDATE_COMPONENT_INSTANCE:-}
        # Older controllers only know how to undo a tokenless automatic addition.
        if [ -z "$instance" ] && [ "${HYPRBRO_STAGED_UPDATE:-}" != 1 ]; then
            IFS= read -r instance </proc/sys/kernel/random/uuid || return 1
        fi
    fi
    tmp=$(mktemp "$r/.$c.XXXXXX") || return 1
    {
        printf 'time=%s\n' "$(date -Is)"
        if [ -n "$instance" ]; then printf 'instance=%s\n' "$instance"; fi
        if [ "$#" -gt 0 ]; then printf '%s\n' "$@"; fi
    } >"$tmp" || { rm -f "$tmp"; return 1; }
    if [ -f "$r/$c" ] && grep -q '^time=' "$r/$c" &&
        cmp -s <(tail -n +2 "$tmp") <(tail -n +2 "$r/$c"); then
        rm -f "$tmp"
    else
        mv -f "$tmp" "$r/$c" || { rm -f "$tmp"; return 1; }
    fi
    rm -f -- "$HYPRBRO_STATE/removed/$c" || return 1
    if [ "${HYPRBRO_STAGED_UPDATE:-}" != 1 ]; then rm -f -- "$HYPRBRO_STATE/dormant-components/$c"; fi
}
bro_unregister() {
    _bro_registry_seed
    rm -f -- "$HYPRBRO_STATE/installed/$1" || return 1
    if [ "${HYPRBRO_STAGED_UPDATE:-}" != 1 ]; then rm -f -- "$HYPRBRO_STATE/dormant-components/$1"; fi
}
bro_record_removal() {
    mkdir -p -- "$HYPRBRO_STATE/removed" &&
        touch -- "$HYPRBRO_STATE/removed/$1" &&
        rm -f -- "$HYPRBRO_STATE/dormant-components/$1"
}
# bro_installed_components: registered component dirs, in run order (honors HYPRBRO_ONLY)
bro_installed_components() {
    local d
    _bro_registry_seed
    while IFS= read -r d; do bro_installed "${d##*/}" && echo "$d"; done < <(bro_components)
    return 0
}
# bro_hook_targets HOOK: the component dirs a runtime HOOK runs in: registered, not on hold, hook executable.
# HYPRBRO_HOOKS_ALL=1 ignores the registry (tests only).
bro_hook_targets() {
    local hook="$1" d
    while IFS= read -r d; do
        [ -x "$d/hooks/$hook" ] || continue
        if [ "${HYPRBRO_HOOKS_ALL:-0}" != 1 ]; then
            bro_installed "${d##*/}" || continue
            bro_held "${d##*/}" && continue
        fi
        echo "$d"
    done < <(bro_components "$hook")
    return 0
}

# bro_repo: the git checkout HyprBro is developed / updated in. HYPRBRO_ROOT may be a release (no .git): then the
# checkout it was made from (its .hyprbro-release "from=").
bro_repo() {
    local from=""
    [ -n "${HYPRBRO_REPO:-}" ] && { echo "$HYPRBRO_REPO"; return 0; }
    [ -f "$HYPRBRO_ROOT/.hyprbro-release" ] && from=$(sed -n 's/^from=//p' "$HYPRBRO_ROOT/.hyprbro-release" | head -n1)
    if [ -n "$from" ] && [ -d "$from" ]; then echo "$from"; else echo "$HYPRBRO_ROOT"; fi
}
# bro_release_root: the HYPRBRO_ROOT a long-running service gets — $HYPRBRO_LIB/release/current, the committed
# snapshot `bro release` / `bro install` made (a stable path: the symlink moves, the path doesn't), or the repo
# itself before the first release. Use it for ExecStart= and Environment=HYPRBRO_ROOT= (docs/COMPONENTS.md §10).
bro_release_root() {
    if [ -f "$HYPRBRO_LIB/release/current/.hyprbro-release" ]; then echo "$HYPRBRO_LIB/release/current"; else echo "$HYPRBRO_ROOT"; fi
}

# bro_build_dir COMP: print a fresh, empty build directory for COMP's install; the staged release tree is read-only
# source, so every build or generated output goes here, never into "$comp/build". It is
# $XDG_CACHE_HOME/hyprbro/build/COMP/<commit>.<pid>; directories of earlier attempts whose pid is gone (a cut, a kill)
# are removed first, and nothing from them is reused. Call it once per COMP per process, then
# make BUILD="$dir"; call bro_build_done "$dir" after the artifacts are installed (a failed build is kept for
# inspection until the next attempt). Needs a few hundred MB free there.
bro_build_dir() {
    local comp="$1" base id d p dir avail
    base="${XDG_CACHE_HOME:-$HOME/.cache}/hyprbro/build/$comp"
    id=$(sed -n 's/^commit=//p' "$HYPRBRO_ROOT/.hyprbro-release" 2>/dev/null | head -n1)
    dir="$base/${id:-tree}.$$"
    # Record only parents we create under the user's home. Uninstall can then
    # remove them once empty, including after adopting an existing installation.
    if [[ "$base" == "$HOME/"* ]]; then _bro_mkdirs "$base"; fi
    mkdir -p -- "$base" 2>/dev/null || { bro_warn "$comp: cannot write ${base/#$HOME/\~}; the install needs a few hundred MB of free space there"; return 1; }
    for d in "$base"/*.*; do
        [ -d "$d" ] || continue
        p=${d##*.}
        case "$p" in '' | *[!0-9]*) continue ;; esac   # not ours: leave it
        kill -0 "$p" 2>/dev/null && continue            # a live attempt
        rm -rf --one-file-system -- "$d"
    done
    avail=$(df -Pk -- "$base" 2>/dev/null | awk 'NR==2 {print int($4 / 1024)}')
    if [ "${avail:-0}" -lt 300 ] || ! mkdir -- "$dir" 2>/dev/null; then
        bro_warn "$comp: no room to build in ${base/#$HOME/\~} (${avail:-0} MB free); the install needs a few hundred MB of free space there"
        return 1
    fi
    printf '%s\n' "$dir"
}
# bro_build_done DIR: remove a build directory bro_build_dir made (only under hyprbro/build).
bro_build_done() {
    case "$1" in */hyprbro/build/*/*) rm -rf --one-file-system -- "$1" ;; esac
}

# bro_run_hook HOOK [ARGS...]: run a runtime HOOK (deck, send, bail, unbail, lift, doctor, rebuilt, ...) in
# every registered, not-held component that has it, in order. A failing hook is reported and does not stop
# the others. Returns the number of failures (capped at 124); 125 = refused (half-sandboxed environment).
# Each hook gets HYPRBRO_COMPONENT, HYPRBRO_COMPONENT_DIR and HYPRBRO_BATCH=1 and is killed after
# HYPRBRO_HOOK_TIMEOUT seconds (default 120). Fragment writes inside the batch cause ONE Hyprland reload
# at the end (bro_reload_commit), not one per file. install/install-root are the installer's, not this.
bro_run_hook() {
    local hook="$1" d fails=0
    shift
    bro_env_sane || return 125
    case "$hook" in install | install-root) echo "bro: bro_run_hook won't run $hook hooks (that's bro install's job)" >&2; return 125 ;; esac
    while IFS= read -r d; do
        _bro_run_one "$d" "$hook" "$@" || fails=$((fails + 1))
    done < <(bro_hook_targets "$hook")
    [ -n "${HYPRBRO_BATCH:-}" ] || bro_reload_commit
    [ "$fails" -gt 124 ] && fails=124
    return "$fails"
}

_bro_run_one() {
    local d="$1" hook="$2" rc=0
    shift 2
    HYPRBRO_COMPONENT="${d##*/}" HYPRBRO_COMPONENT_DIR="$d" HYPRBRO_BATCH=1 \
        bro_timeout "${HYPRBRO_HOOK_TIMEOUT:-120}" "$d/hooks/$hook" "$@" || rc=$?
    if [ "$rc" -eq 124 ]; then echo "bro: ${d##*/}: $hook hook timed out after ${HYPRBRO_HOOK_TIMEOUT:-120}s" >&2
    elif [ "$rc" -ne 0 ]; then echo "bro: ${d##*/}: $hook hook failed (exit $rc)" >&2; fi
    return "$rc"
}

# bro_run_ride FILE: every deck hook for LongBoard's full ride, desktop first. The painters run side by side. As
# soon as everything a person sees change is on disk, it changes at one moment: windows and pointer here
# (bro_ride_commit), bar and wallpaper by LongBoard's end of the ride (longboard/lib/longboard/moment.py, which
# lists the words the two say on HYPRBRO_RIDE_LINE). Fit says on HYPRBRO_RIDE_CUE when it is that far. What changes
# inside programs comes right after: the rest of Fit, Fluid, Lingo, Rain and Welcome. The rest (entrance artwork, spare
# cursor levels, open helper windows) follows in bro_finish_ride: detached and at low priority in a session, before
# returning anywhere else. Each hook writes only its own files. Two orders matter: Kickflip reads the wallpaper
# list LongBoard writes, and Send's window overrides must exist before the moment.
_BRO_RIDE_LATER=" longboard fit dropin arcade boombox bouncer roam zone "
bro_run_ride() {
    local d c id lock fails=0 unpainted=() paint=() painters=() after=() kickflip="" ordered=""
    local line="${HYPRBRO_RIDE_LINE:-}" lead="" word="" pointer="" stamp="" fit="" sig="" cue said
    unset HYPRBRO_RIDE_LINE
    bro_env_sane || return 125
    if [ -n "${HYPRBRO_BATCH:-}" ]; then bro_run_hook deck "$1"; return $?; fi
    while IFS= read -r d; do
        c=${d##*/}
        case "$c" in
            kickflip) kickflip=$d ;;
            fit) fit=$d ;;
            longboard|topshelf|drip|pacer|send|dropin) paint+=("$d") ;;
            fluid|lingo|rain|welcome) after+=("$d") ;;
            *) case "$_BRO_RIDE_LATER" in *" $c "*) ;; *) ordered=1 ;; esac ;;   # unknown dependencies
        esac
    done < <(bro_hook_targets deck)
    mkdir -p -- "$HYPRBRO_STATE"
    # Rides started together paint one after the other. The newest id tells an older ride's leftovers to stop.
    exec {lock}>"$HYPRBRO_STATE/ride.lock"
    flock -w 60 "$lock" || true
    id="$$.$EPOCHREALTIME"
    printf 'paint %s\n' "$id" >"$HYPRBRO_STATE/ride.unfinished"
    case "$line" in '' | *[!0-9]*) exec {line}</dev/null ;; *) lead=1 ;; esac
    if [ -n "$ordered" ]; then
        exec {line}>&-
        flock -w 120 "$HYPRBRO_STATE/ride-finish.lock" true || true
        bro_run_hook deck "$1" {lock}>&- || fails=$?
        rm -f -- "$HYPRBRO_STATE/ride.unfinished"
        exec {lock}>&-
        return "$fails"
    fi
    if [ -n "$lead" ]; then
        _bro_ride_say "$line" turn
        IFS= read -r -t 10 -u "$line" word || true
        [ "$word" = lead ] || lead=""
    fi
    if [ -z "$fit" ]; then exec {said}</dev/null; else
        exec {word}<> <(:)   # a pipe. Nobody but Fit writes to it, and nothing the painters leave running may read it.
        exec {said}<"/dev/fd/$word" {cue}>"/dev/fd/$word" {word}>&-
        HYPRBRO_RIDE_CUE="$cue" _bro_run_one "$fit" deck "$1" --selected {lock}>&- {line}>&- {said}<&- &
        fit=$!
        exec {cue}>&-
    fi
    for d in "${paint[@]}"; do
        c=${d##*/}
        case "$c" in
            longboard)
                if [ -n "$lead" ]; then
                    _bro_run_one "$d" deck "$1" --files {lock}>&- {line}>&- {said}<&- &
                else
                    {
                        rc=0
                        _bro_run_one "$d" deck "$1" --paint || rc=1
                        [ -z "$kickflip" ] || _bro_run_one "$kickflip" deck "$1" || rc=$((rc + 1))
                        exit "$rc"
                    } {lock}>&- {line}>&- {said}<&- &
                    kickflip=""
                fi ;;
            dropin) _bro_run_one "$d" deck "$1" --fragment {lock}>&- {line}>&- {said}<&- & ;;
            *) _bro_run_one "$d" deck "$1" {lock}>&- {line}>&- {said}<&- & ;;
        esac
        painters+=("$!:$c")
    done
    [ -z "$lead" ] || IFS= read -r -t 30 -u "$line" word || true   # "listed"
    if [ -n "$kickflip" ]; then
        _bro_run_one "$kickflip" deck "$1" {lock}>&- {line}>&- {said}<&- &
        painters+=("$!:kickflip")
    fi
    if bro_live_ok; then sig=$(bro_hypr_sig 2>/dev/null) || true; fi   # now, because it takes a moment to find out
    _bro_ride_wait "${painters[@]}"
    if [ -n "$fit" ]; then
        while IFS= read -r -u "$said" word; do
            case "$word" in
                ready) break ;;
                "pointer "*) pointer=${word#pointer } ;;
                "stamp "*) stamp=${word#stamp } ;;
            esac
        done
    fi
    painters=(${fit:+"$fit:fit"})
    exec {said}<&-      # Fit goes on when nobody listens any more
    # Halfpipe: in one frame, without a reload; a reload everywhere else
    HYPRBRO_HYPR_SIG="${sig:-${HYPRBRO_HYPR_SIG:-}}" bro_ride_commit "$pointer" "${lead:+$line}" "$stamp"
    exec {line}>&-
    for d in "${after[@]}"; do
        _bro_run_one "$d" deck "$1" {lock}>&- &
        painters+=("$!:${d##*/}")
    done
    _bro_ride_wait "${painters[@]}"
    bro_ride_commit                      # nothing, unless one of these wrote a fragment too
    printf '%s\n' "$id" >"$HYPRBRO_STATE/ride.unfinished"
    exec {lock}>&-
    if bro_live_ok && [ "${HYPRBRO_STAGED_UPDATE:-0}" != 1 ] && [ "${HYPRBRO_RIDE_SYNC:-0}" != 1 ]; then
        # The idle class as well, since process managers such as ananicy raise nice values again.
        # shellcheck disable=SC2016 # expands in the detached shell
        setsid -f chrt --idle 0 ionice -c 3 nice -n 19 bash -c '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; bro_finish_ride "$@"' \
            bro "$1" "$id" "${unpainted[@]}" </dev/null >"$HYPRBRO_STATE/ride-finish.log" 2>&1
    else
        d=0
        bro_finish_ride "$1" "$id" "${unpainted[@]}" || d=$?
        fails=$((fails + d))
    fi
    [ "$fails" -gt 124 ] && fails=124
    return "$fails"
}

# _bro_ride_say FD WORD [TEXT]: to LongBoard's end of the ride, which may be gone (a pipe signal ends this shell).
_bro_ride_say() { ({ printf '%s\n' "$2"; [ $# -lt 3 ] || printf '%s\0' "$3"; } >&"$1") 2>/dev/null || true; }
# _bro_ride_wait PID:COMPONENT...: wait for these painters; what failed goes into the ride's fails and unpainted
_bro_ride_wait() {
    local one rc
    for one; do
        rc=0
        wait "${one%:*}" || rc=$?
        [ "$rc" = 0 ] && continue
        [ "${one#*:}" = longboard ] || rc=1
        fails=$((fails + rc))
        unpainted+=("${one#*:}")
    done
}

# bro_finish_ride FILE ID [FAILED...]: the part of ride ID nobody is waiting to see. One runs at a time. A newer
# ride takes over between hooks, since its own finish covers all of them. ride.unfinished stays until this is done,
# so the next sign-in completes a ride that a restart cut short: these leftovers, or all of it while it says "paint".
bro_finish_ride() {
    local d c lock paint_lock id="$2" file="$1" note="$HYPRBRO_STATE/ride.unfinished" fails=0 args
    shift 2
    exec {lock}>"$HYPRBRO_STATE/ride-finish.lock"
    flock "$lock"
    while IFS= read -r d; do
        c=${d##*/}
        case "$_BRO_RIDE_LATER" in *" $c "*) ;; *) continue ;; esac
        case " $* " in *" $c "*) continue ;; esac
        [ "$(cat "$note" 2>/dev/null)" = "$id" ] || { exec {lock}>&-; return "$fails"; }
        args=()
        case "$c" in longboard | fit | dropin) args=(--finish) ;; esac
        _bro_run_one "$d" deck "$file" "${args[@]}" {lock}>&- || fails=$((fails + 1))
    done < <(bro_hook_targets deck)
    exec {paint_lock}>"$HYPRBRO_STATE/ride.lock"
    flock -w 60 "$paint_lock" || true
    # this runs when the machine is idle and holds up the next ride meanwhile: no program that is not needed
    d=""; { read -r d <"$note"; } 2>/dev/null || true
    if [ "$fails" = 0 ] && [ "$d" = "$id" ]; then rm -f -- "$note"; fi
    exec {paint_lock}>&- {lock}>&-
    return "$fails"
}

# ---------------------------------------------------------------------------------------- reload batching
# Hyprland 0.57.2 reloads its config once per inotify event in a watched directory (CREATE, DELETE, MOVED_*,
# CLOSE_WRITE), with no debounce. So the loader watches $HYPRBRO_STATE/reload/, which holds exactly ONE file,
# `stamp`: created before Hyprland arms the watch (core's install hook / the loader), afterwards only ever
# rewritten IN PLACE (truncate + write = a single CLOSE_WRITE = exactly one reload). Nothing else may be created,
# renamed or deleted in there — the batch marker lives outside: $HYPRBRO_STATE/reload.pending.
# bro_fragment / bro_remove_fragment call bro_reload_request when a fragment really changed: inside a hook batch
# (HYPRBRO_BATCH=1) that only marks pending and the batch ends with ONE reload (bro_reload_commit, which the
# runner calls); standalone it reloads at once. Components that write fragments themselves: bro_reload_request
# (bash), or `bro hooks reload` / `bro hooks commit`, or — inside a batch — append your component name as a
# line to $HYPRBRO_STATE/reload.pending (any content works; the name shows up in reload.log).
# Live evals (`hyprctl eval dofile(fragment)`, cheaper than a reload for a pure hl.config fragment): inside a
# batch don't eval, QUEUE — append the fragment's absolute path to $HYPRBRO_STATE/reload.evals (bash:
# bro_reload_eval FILE). At the batch end a pending reload wins (it re-runs every fragment, so the queue is
# dropped); with no reload pending the queued fragments are evaluated once each, in fragment order.
# Either way one batch = at most one reload OR one round of evals, never both.
_bro_stamp() {
    local s="$HYPRBRO_STATE/reload/stamp"
    mkdir -p "${s%/*}" 2>/dev/null || return 0
    date +%s.%N >"$s" 2>/dev/null || true   # in place: never tmp + mv (that would be two events)
}
# $HYPRBRO_STATE/fragments.list: the fragment file names, so the loader needn't run `ls` on every parse.
# Rewritten whenever core's helpers change a fragment, at every batch end and at install/uninstall.
_bro_fragment_index() {
    local d="$HYPRBRO_HYPR/hyprbro" f="$HYPRBRO_STATE/fragments.list"
    [ -d "$HYPRBRO_STATE" ] || mkdir -p "$HYPRBRO_STATE" 2>/dev/null || return 0
    local x n
    {
        for x in "$d"/[0-9]*-*.lua; do
            n="${x##*/}"
            if [[ -f "$x" && "$n" =~ ^[0-9]+-[A-Za-z0-9_.-]+\.lua$ ]]; then echo "$n"; fi
        done
    } >"$f.tmp.$BASHPID" 2>/dev/null && mv -f "$f.tmp.$BASHPID" "$f"   # a ride's hooks write side by side
    return 0
}
bro_reload_request() {
    _bro_fragment_index
    if [ -n "${HYPRBRO_BATCH:-}" ]; then
        echo "${HYPRBRO_COMPONENT:-?}" >>"$HYPRBRO_STATE/reload.pending"
    else
        _bro_stamp
        _bro_reload_log "reload <- ${HYPRBRO_COMPONENT:-?} (standalone)"
    fi
}
bro_reload_commit() { # end of a batch: one reload if anything asked for it, else the queued live evals
    local p="$HYPRBRO_STATE/reload.pending" ev="$HYPRBRO_STATE/reload.evals" f who queued="" n=0
    if [ -e "$ev" ]; then queued=$(sort -u "$ev" 2>/dev/null || true); n=$(grep -c . <<<"$queued" || true); fi
    if [ -e "$p" ]; then
        who=$(awk 'NF && !seen[$0]++' "$p" 2>/dev/null | xargs)
        rm -f "$p" "$ev"
        _bro_fragment_index
        _bro_stamp
        if [ "$n" -gt 0 ]; then who="$who (+$n queued evals dropped: the reload covers them)"; fi
        _bro_reload_log "reload <- ${who:-?}"
        return 0
    fi
    [ -e "$ev" ] || return 0
    rm -f "$ev"
    _bro_fragment_index   # a queued fragment may be a new file: the next parse must see it
    _bro_reload_log "eval $n: $(while IFS= read -r f; do printf '%s ' "${f##*/}"; done <<<"$queued")"
    while IFS= read -r f; do
        if [ -n "$f" ] && [ -f "$f" ]; then _bro_eval "$f"; fi
    done <<<"$queued"
    return 0
}
# bro_ride_commit ["THEME SIZE"] [FD] [STAMP]: the moment of a ride. On Halfpipe the fragments the ride wrote and the pointer
# are taken up in one frame with no reload: core/lib/deck-switch.lua says how, and when the compositor declines.
# With FD, LongBoard's end of the ride asks the compositor, has it wait for the shell's next picture and then tells
# the shell, so all of it reaches the screen together. Stock Hyprland, a compositor that declines, or no session to
# talk to: bro_reload_commit, as before.
bro_ride_commit() {
    local p="$HYPRBRO_STATE/reload.pending" ev="$HYPRBRO_STATE/reload.evals" lua="$HYPRBRO_ROOT/core/lib/deck-switch.lua"
    local sig="${HYPRBRO_HYPR_SIG:-}" exe="${HYPRBRO_HYPRCTL:-hyprctl}" reply="" who f text="" plain=""
    local shown="$HYPRBRO_STATE/fit/ride-pointer" remember="" pointer="${1:-}"
    # Only a successful Halfpipe switch is evidence of what this instance has loaded. Other paths through
    # Fit (including trying on, Bail and Send) discard that evidence before touching the live cursor.
    if [ -n "$pointer" ]; then
        if [[ -n $sig && ${3:-} =~ ^[0-9a-f]{16}$ && $pointer =~ ^HyprBro-[A-Za-z-]+\ [0-9]+$ ]]; then
            remember="$sig $pointer $3"
        fi
        if [[ -n $remember && -f $shown && $(<"$shown") == "$remember" ]]; then
            pointer="" remember=""
        elif [ -e "$shown" ]; then
            rm -f -- "$shown"
        fi
    fi
    if { [ -e "$p" ] || [ -e "$ev" ] || [ -n "$pointer" ]; } && [ -s "$lua" ] && bro_live_ok && ! bro_bailed; then
        [ -n "$sig" ] || sig=$(bro_hypr_sig 2>/dev/null) || true
        # every queued file must be a fragment: those are the files the switch looks at
        [ ! -r "$ev" ] || while IFS= read -r f; do
            case "$f" in "" | "$HYPRBRO_HYPR/hyprbro/"*) ;; *) plain=1 ;; esac
        done <"$ev"
        if [ -n "$sig" ] && [ -z "$plain" ] && [ -e "${HYPRBRO_HALFPIPE_DIR:-/usr/lib/bros-halfpipe}/${sig%%_*}/manifest" ] && command -v "$exe" >/dev/null 2>&1; then
            _bro_fragment_index
            text="local ride = {"
            if [[ $pointer =~ ^([A-Za-z0-9_.-]+)\ ([0-9]+)$ ]]; then
                text+=" cursor = { theme = \"${BASH_REMATCH[1]}\", size = ${BASH_REMATCH[2]} }"
            fi
            text+=" }"$'\n'"$(<"$lua")"
        fi
    fi
    if [ -n "${2:-}" ]; then
        _bro_ride_say "$2" "go $sig" "$text"
        IFS= read -r -t 10 -u "$2" reply || true
    elif [ -n "$text" ]; then
        # (inside do ... end: hyprctl reads an argument that begins with "--" as one of its own flags)
        reply=$(bro_timeout 5 "$exe" -i "$sig" eval "do local shell = {}"$'\n'"$text"$'\n'"end" 2>/dev/null) || true
    fi
    if [ -n "$text" ]; then
        if [ "$reply" = ok ]; then
            if [ -n "$remember" ]; then printf '%s\n' "$remember" >"$shown" || true; fi
            who=$(awk 'NF && !seen[$0]++' "$p" 2>/dev/null | xargs) || who=""
            rm -f "$p" "$ev"
            _bro_reload_log "switch <- ${who:-queued fragments}"
            return 0
        fi
        _bro_reload_log "no switch (${reply:0:200})"
    fi
    if [ -n "$pointer" ] && [ -n "$sig" ] && bro_live_ok && command -v "$exe" >/dev/null 2>&1; then
        _bro_ride_pointer "$exe" "$sig" "${pointer% *}" "${pointer##* }" &
    fi
    bro_reload_commit
}
_bro_ride_pointer() { # HYPRCTL SIG THEME SIZE, beside the reload, which can leave a request unanswered
    local _
    for _ in 1 2 3; do
        [ "$(bro_timeout 5 "$1" -i "$2" setcursor "$3" "$4" 2>/dev/null)" != ok ] || return 0
        sleep .12
    done
    bro_warn "Hyprland could not switch to the pointer $3 @ $4"
}
# $HYPRBRO_STATE/reload.log: one line per batch end / standalone reload (what it cost, who asked) — for the
# perf thread and `bro hooks log`. Trimmed to the last 100 lines past 16 KiB.
_bro_reload_log() {
    local l="$HYPRBRO_STATE/reload.log"
    echo "$(date '+%F %T.%3N') $*" >>"$l" 2>/dev/null || return 0
    if [ "$(stat -c %s -- "$l" 2>/dev/null || echo 0)" -gt 16384 ]; then
        tail -n 100 -- "$l" >"$l.tmp" 2>/dev/null && mv -f -- "$l.tmp" "$l"
    fi
    return 0
}
# bro_reload_eval FILE: apply a fragment live — queued while in a batch (see above), at once otherwise.
bro_reload_eval() {
    if [ -n "${HYPRBRO_BATCH:-}" ]; then echo "$1" >>"$HYPRBRO_STATE/reload.evals"; return 0; fi
    _bro_eval "$1"
}
# bro_live_ok: may we talk to a running Hyprland? Same rule as send/longboard's env.live_allowed(): never with
# HYPRBRO_NO_LIVE=1; in a sandbox HOME only when HYPRBRO_HYPR_SIG names the (nested) instance to target.
bro_live_ok() {
    [ "${HYPRBRO_NO_LIVE:-0}" = 1 ] && return 1
    [ -n "${HYPRBRO_HYPR_SIG:-}" ] && return 0
    local real
    real=$(getent passwd "$(id -u)" 2>/dev/null | cut -d: -f6)
    [ -n "$real" ] && [ "$(realpath -m "$HOME")" = "$(realpath -m "$real")" ]
}
# bro_test_fence PATH: test fence. With HYPRBRO_NO_LIVE=1 or a non-empty HYPRBRO_TEST_SANDBOX, refuse to write
# any PATH whose realpath lies under the invoking user's real home, unless it also lies under HYPRBRO_TEST_SANDBOX.
bro_test_fence() {
    [ "${HYPRBRO_NO_LIVE:-0}" = 1 ] || [ -n "${HYPRBRO_TEST_SANDBOX:-}" ] || return 0
    local real target
    real=$(getent passwd "$(id -u)" 2>/dev/null | cut -d: -f6)
    real=$(realpath -m -- "${real:-$HOME}")
    target=$(realpath -m -- "$1")
    case "$target/" in "$real/"*) ;; *) return 0 ;; esac
    if [ -n "${HYPRBRO_TEST_SANDBOX:-}" ]; then
        local box
        box=$(realpath -m -- "$HYPRBRO_TEST_SANDBOX")
        case "$target/" in "$box/"*) return 0 ;; esac
    fi
    echo "hyprbro: test fence refused write to $1" >&2
    return 1
}
_bro_eval() {
    bro_live_ok || return 0
    bro_bailed && return 0
    local sig="${HYPRBRO_HYPR_SIG:-}" exe="${HYPRBRO_HYPRCTL:-hyprctl}"
    [ -n "$sig" ] || sig=$(bro_hypr_sig 2>/dev/null) || true
    [ -n "$sig" ] && command -v "$exe" >/dev/null 2>&1 || return 0
    bro_timeout 5 "$exe" -i "$sig" eval "dofile([==[$1]==])" >/dev/null 2>&1 || true
}

# bro_timeout SECONDS CMD...: coreutils timeout when available, plain exec otherwise.
bro_timeout() {
    local t="$1"
    shift
    if command -v timeout >/dev/null 2>&1; then timeout --kill-after=5 "$t" "$@"; else "$@"; fi
}

bro_bailed() { [ -e "$HYPRBRO_STATE/bailed" ]; }

# ---------------------------------------------------------------------------------------- sudo
# bro_sudo CMD...: sudo that also works without a terminal, in this order:
#   1. _BRO_SUDO_PW (shell variable, never exported; set by `bro install --sudo-stdin`) → sudo -S
#   2. a terminal on stdin → plain sudo (asks)
#   3. SUDO_ASKPASS set → sudo -A (a GUI/askpass program asks)
#   4. otherwise sudo -n (works with NOPASSWD or a cached ticket, fails at once instead of hanging)
bro_sudo() {
    if [ -n "${HYPRBRO_UPDATE_SUDO:-}" ]; then sudo -n "$@"
    elif [ -n "${_BRO_SUDO_PW:-}" ]; then sudo -S -p '' "$@" <<<"$_BRO_SUDO_PW"
    elif [ -t 0 ]; then sudo "$@"
    elif [ -n "${SUDO_ASKPASS:-}" ]; then sudo -A "$@"
    else sudo -n "$@"
    fi
}

# bro_sudo_possible: 0 if bro_sudo can get root here (without actually doing anything as root)
bro_sudo_possible() {
    [ -n "${HYPRBRO_UPDATE_SUDO:-}" ] && { sudo -n true; return; }
    [ -n "${_BRO_SUDO_PW:-}" ] && { sudo -S -p '' -v <<<"$_BRO_SUDO_PW" 2>/dev/null; return; }
    [ -t 0 ] && return 0
    [ -n "${SUDO_ASKPASS:-}" ] && [ -x "${SUDO_ASKPASS%% *}" ] && return 0
    sudo -n true 2>/dev/null
}

# ---------------------------------------------------------------------------------------- voice
# Bro voice for humans, precise for logs. All go to stderr except bro_say.
if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then
    _bro_b=$'\033[1m' _bro_r=$'\033[0m' _bro_red=$'\033[31m' _bro_yel=$'\033[33m' _bro_grn=$'\033[32m' _bro_dim=$'\033[2m'
else
    _bro_b='' _bro_r='' _bro_red='' _bro_yel='' _bro_grn='' _bro_dim=''
fi
bro_say()  { printf '%s\n' "$*"; }
bro_step() { printf '%s==> %s%s\n' "$_bro_b" "$*" "$_bro_r"; }
bro_ok()   { printf '%s  ✓ %s%s\n' "$_bro_grn" "$*" "$_bro_r"; }
bro_warn() { printf '%sbro: heads up: %s%s\n' "$_bro_yel" "$*" "$_bro_r" >&2; }
bro_err()  { printf '%sbro: %s%s\n' "$_bro_red" "$*" "$_bro_r" >&2; }
bro_die()  {
    bro_err "$*"
    if [ "${HYPRBRO_DESKTOP_NOTICE:-0}" = 1 ]; then bro_notice bro error "$*" || true; fi
    exit 1
}

# Run the transaction with the home locked. Only the waiting parent owns the
# descriptor, so a hook's background process cannot hold it after completion.
bro_run_install_locked() {
    local lock_fd
    exec {lock_fd}<"$HOME"
    flock -n "$lock_fd" || bro_die "another BrOS install, update, or release is running"
    if (
        exec {lock_fd}<&-
        exec env HYPRBRO_INSTALL_LOCKED=1 "$@"
    ); then exit 0; else exit $?; fi
}

# ---------------------------------------------------------------------------------------- dry-run aware fs
# HYPRBRO_DRY_RUN=1 is set by `bro install --dry-run`. Hooks run inside an overlay of $HOME then, so
# plain file writes are safe and get shown as a diff; bro_run is for commands with outside effects.
bro_dry_run() { [ "${HYPRBRO_DRY_RUN:-0}" = 1 ]; }

# bro_run CMD...: run a command, or just print it in dry-run mode. Inside the dry-run jail it runs:
# commands with outside effects are shims there that record "would run" for the plan.
bro_run() {
    if bro_dry_run && [ -z "${HYPRBRO_IN_JAIL:-}" ]; then
        printf 'would run: %s\n' "$*" >&2
        return 0
    fi
    "$@"
}

# bro_backup FILE: copy FILE to FILE.bak-hyprbro-<time> once per install run (only if it exists).
bro_backup() {
    local f="$1" stamp="${HYPRBRO_RUN_STAMP:-$(date +%Y%m%d-%H%M%S)}"
    [ -e "$f" ] || [ -L "$f" ] || return 0
    [ -e "$f.bak-hyprbro-$stamp" ] && return 0
    cp -a -- "$f" "$f.bak-hyprbro-$stamp"
}

# bro_install_file SRC DST [MODE]: install SRC at DST atomically (write next to it, rename over it).
# A different existing DST is backed up first. Unchanged files are left alone (no mtime churn).
bro_install_file() {
    local src="$1" dst="$2" mode="${3:-0644}"
    bro_test_fence "$dst" || return 1
    _bro_mkdirs "$(dirname -- "$dst")"
    if [ -f "$dst" ] && cmp -s -- "$src" "$dst"; then
        chmod "$mode" -- "$dst"
        return 0
    fi
    [ -e "$dst" ] && bro_backup "$dst"
    install -m "$mode" -- "$src" "$dst.hyprbro-new.$$" && mv -f -- "$dst.hyprbro-new.$$" "$dst"
}

# bro_write DST [MODE] < content: like bro_install_file, content from stdin.
bro_write() {
    local dst="$1" mode="${2:-0644}" tmp
    bro_test_fence "$dst" || return 1
    _bro_mkdirs "$(dirname -- "$dst")"
    tmp="$dst.hyprbro-new.$$"
    cat >"$tmp" || { rm -f -- "$tmp"; return 1; }
    if [ -f "$dst" ] && cmp -s -- "$tmp" "$dst"; then
        rm -f -- "$tmp"
        chmod "$mode" -- "$dst"
        return 0
    fi
    [ -e "$dst" ] && bro_backup "$dst"
    chmod "$mode" -- "$tmp" && mv -f -- "$tmp" "$dst"
}

# ---------------------------------------------------------------------------------------- manifest
# Files a component puts into $HOME are recorded in $HYPRBRO_STATE/manifest/<comp>.tsv
# ("<sha256>\t<kind>\t<absolute path>", kind = file | dir | fragment | link | restore). Update then never clobbers your
# edits, and `bro uninstall` removes exactly what was put there (edited files are kept and reported).
_bro_manifest() { echo "$HYPRBRO_STATE/manifest/${HYPRBRO_COMPONENT:-core}.tsv"; }
_bro_sha() { local sum; sum=$(sha256sum <"$1" 2>/dev/null) || true; echo "${sum%% *}"; }
# _bro_manifest_rows PATH: the records of PATH in _bro_rows, all others in _bro_other. Every fragment and every file
# asks this, so no program is started for it.
_bro_manifest_rows() {
    local m="$HYPRBRO_STATE/manifest/${HYPRBRO_COMPONENT:-core}.tsv" all=() row
    _bro_rows=() _bro_other=()
    [ -f "$m" ] || return 0   # a factory-seeded file can predate the component’s first manifest
    mapfile -t all <"$m"
    for row in "${all[@]}"; do
        if [[ $row == *$'\t'"$1" && ${row#*$'\t'*$'\t'} == "$1" ]]; then _bro_rows+=("$row"); else _bro_other+=("$row"); fi
    done
}
_bro_manifest_get() { # PATH -> recorded sha (empty if none)
    local _bro_rows _bro_other
    _bro_manifest_rows "$1"
    [ "${#_bro_rows[@]}" = 0 ] || echo "${_bro_rows[-1]%%$'\t'*}"
}
# During an update, tell the updater about a file that was already in place, identical and unrecorded:
# the release before left it there, so going back to that release must not take it away.
_bro_found() { [ -z "${BROS_UPDATE_FOUND:-}" ] || printf '%s\n' "$1" >>"$BROS_UPDATE_FOUND"; }
_bro_manifest_set() { # SHA KIND PATH
    local m="$HYPRBRO_STATE/manifest/${HYPRBRO_COMPONENT:-core}.tsv" tmp _bro_rows _bro_other
    # An identical record already occupies its correct place in uninstall order.
    _bro_manifest_rows "$3"
    if [ "${#_bro_rows[@]}" = 1 ] && [ "${_bro_rows[0]}" = "$1"$'\t'"$2"$'\t'"$3" ]; then return 0; fi
    [ -d "${m%/*}" ] || mkdir -p -- "${m%/*}"
    tmp="$m.tmp.$$"
    printf '%s\n' "${_bro_other[@]}" "$1"$'\t'"$2"$'\t'"$3" >"$tmp" && mv -f -- "$tmp" "$m"
}
_bro_mkdirs() { # DIR: mkdir -p, recording every directory we create
    local d="$1" todo=()
    while [ -n "$d" ] && [ "$d" != / ] && [ ! -d "$d" ]; do todo=("$d" "${todo[@]}"); d=$(dirname -- "$d"); done
    for d in "${todo[@]}"; do mkdir -- "$d" && _bro_manifest_set - dir "$d"; done
    return 0
}
# bro_mkdir DIR...: mkdir -p that remembers which directories it created; bro_unput_all (uninstall) removes
# them again once they are empty. Use it for dirs your own code (python, a daemon) fills later.
bro_mkdir() {
    local d
    for d in "$@"; do _bro_mkdirs "$d"; done
    return 0
}

# a file that wasn't ours gets backed up, and uninstall puts it back ("restore" record: sha field = original path)
_bro_backup_for_restore() {
    local f="$1" bak="$1.bak-hyprbro-${HYPRBRO_RUN_STAMP:-$(date +%Y%m%d-%H%M%S)}"
    [ -e "$bak" ] || cp -a -- "$f" "$bak" || return 1
    _bro_manifest_set "$f" restore "$bak"
}

# bro_put SRC DST [MODE]: install a file the component owns.
#   missing → installed · identical → nothing · unchanged since we put it → replaced ·
#   edited by you → kept; the new version goes next to it as DST.hyprbro-new (and a warning)
#   not ours (never recorded) → backed up (DST.bak-hyprbro-<time>) and replaced; uninstall restores it
bro_put() {
    local src="$1" dst="$2" mode="${3:-0644}" new cur old
    bro_test_fence "$dst" || return 1
    new=$(_bro_sha "$src")
    _bro_mkdirs "$(dirname -- "$dst")"
    if [ -e "$dst" ] || [ -L "$dst" ]; then
        cur=$(_bro_sha "$dst")
        old=$(_bro_manifest_get "$dst")
        if [ "$cur" = "$new" ] && [ ! -L "$dst" ]; then
            chmod "$mode" -- "$dst"
            [ -n "$old" ] || _bro_found "$dst"
            _bro_manifest_set "$new" file "$dst"
            return 0
        fi
        if [ -n "$old" ] && [ "$old" != - ] && [ "$cur" != "$old" ]; then
            install -m "$mode" -- "$src" "$dst.hyprbro-new"
            bro_warn "kept your edited ${dst/#$HOME/\~}; HyprBro's new version is next to it: ${dst/#$HOME/\~}.hyprbro-new"
            return 0
        fi
        [ -z "$old" ] && _bro_backup_for_restore "$dst"
    fi
    install -m "$mode" -- "$src" "$dst.hyprbro-new.$$" || return 1
    mv -f -- "$dst.hyprbro-new.$$" "$dst" || return 1
    _bro_manifest_set "$new" file "$dst"
}

# Render a generated text file from a staged snapshot without pinning its
# activation-time paths. Preserve bytes, including an absent final newline.
_bro_generated_text() {
    if [[ ${HYPRBRO_ROOT%/} == "$_bro_output_root" ]]; then
        cat
    else
        python3 -I -c 'import os, re, sys
src, dst = map(os.fsencode, sys.argv[1:])
pattern = re.compile(re.escape(src) + rb"(?=/|$|[\s\x22\x27])")
for line in sys.stdin.buffer:
    sys.stdout.buffer.write(pattern.sub(lambda _: dst, line))' "${HYPRBRO_ROOT%/}" "$_bro_output_root"
    fi
}

# bro_put_text DST [MODE] < content: bro_put with the content from stdin.
bro_put_text() {
    local tmp rc=0
    tmp=$(mktemp "${TMPDIR:-/tmp}/bro-put.XXXXXX")
    _bro_generated_text >"$tmp" || { rm -f -- "$tmp"; return 1; }
    bro_put "$tmp" "$@" || rc=$?
    rm -f -- "$tmp"
    return "$rc"
}

# bro_put_link TARGET LINK: a symlink the component owns (recorded; an existing non-link is backed up).
bro_put_link() {
    local target="$1" lnk="$2"
    if [[ $target == "${HYPRBRO_ROOT%/}/"* ]]; then
        target="$_bro_output_root/${target#"${HYPRBRO_ROOT%/}/"}"
    fi
    _bro_mkdirs "$(dirname -- "$lnk")"
    if [ -L "$lnk" ] && [ "$(readlink -- "$lnk")" = "$target" ]; then
        [ -n "$(_bro_manifest_get "$lnk")" ] || _bro_found "$lnk"
        _bro_manifest_set "$target" link "$lnk"
        return 0
    fi
    if [ -e "$lnk" ] || [ -L "$lnk" ]; then _bro_backup_for_restore "$lnk" && rm -f -- "$lnk"; fi
    ln -s -- "$target" "$lnk" && _bro_manifest_set "$target" link "$lnk"
}

# bro_unput_all: remove everything the component recorded (newest first). Files you edited are kept
# and listed; directories are removed only when empty. Prints one line per kept file.
bro_unput_all() {
    local m sha kind path
    m=$(_bro_manifest)
    [ -f "$m" ] || return 0
    while IFS=$'\t' read -r sha kind path; do
        case "$kind" in
            file | fragment)
                [ -e "$path" ] || continue
                if [ "$(_bro_sha "$path")" = "$sha" ]; then
                    rm -f -- "$path"
                    if [ "$kind" = fragment ]; then bro_reload_request; fi   # (never `a && b` here: set -e callers)
                else echo "kept (you edited it): $path"; fi ;;
            link) if [ -L "$path" ]; then rm -f -- "$path"; fi ;;
            restore) # put back what was there before HyprBro (sha field = original path)
                if [ -e "$path" ] && [ ! -e "$sha" ] && [ ! -L "$sha" ]; then mv -- "$path" "$sha"; fi ;;
        esac
    done < <(tac -- "$m")
    # (callers run under set -e: every command here must succeed or be explicitly allowed to fail)
    local left="" ol="$HYPRBRO_STATE/manifest/.dirs-left" all
    while IFS=$'\t' read -r sha kind path; do
        if [ "$kind" = dir ] && [ -d "$path" ]; then rmdir -- "$path" 2>/dev/null || left+="$path"$'\n'; fi
    done < <(awk -F'\t' '$2 == "dir"' "$m" | sort -t$'\t' -k3,3 -r)
    # a dir we created that still holds another component's files: every later unput retries it, so the last
    # one out removes it (any uninstall order leaves the home as it was; a dir with YOUR files in it stays)
    if [ -n "$left" ] || [ -f "$ol" ]; then
        all=$({ cat -- "$ol" 2>/dev/null || true; printf '%s' "$left"; } | sort -u -r)
        : >"$ol.new"
        while IFS= read -r path; do
            if [ -n "$path" ] && [ -d "$path" ]; then rmdir -- "$path" 2>/dev/null || echo "$path" >>"$ol.new"; fi
        done <<<"$all"
        if [ -s "$ol.new" ]; then mv -f -- "$ol.new" "$ol"; else rm -f -- "$ol.new" "$ol"; fi
    fi
    rm -f -- "$m"
    rmdir -- "$(dirname -- "$m")" 2>/dev/null || true   # only empty once the last component is gone
    return 0
}

# ---------------------------------------------------------------------------------------- hyprland fragments
# bro_fragment ORDER COMP < lua: write ~/.config/hypr/hyprbro/<ORDER>-<COMP>.lua (syntax-checked with
# luac when available; a fragment that does not compile is refused, the old one is kept).
bro_fragment() {
    local order="$1" comp="$2" dst tmp luac="" sums=()
    dst="$HYPRBRO_HYPR/hyprbro/$order-$comp.lua"
    bro_test_fence "$dst" || return 1
    _bro_mkdirs "$HYPRBRO_HYPR/hyprbro"
    tmp="$dst.hyprbro-new.$$"
    _bro_generated_text >"$tmp" || { rm -f -- "$tmp"; return 1; }
    # Most Decks and levels change few fragments. The one that is there passed the check below when it came.
    mapfile -t sums < <(sha256sum -- "$tmp" "$dst" 2>/dev/null) || true
    sums=("${sums[@]%% *}")
    sums=("${sums[@]#\\}")   # sha256sum puts a \ before a name it had to quote
    if [ -f "$dst" ] && [ "${#sums[@]}" = 2 ] && [ "${sums[0]}" = "${sums[1]}" ]; then
        rm -f -- "$tmp"
        _bro_manifest_set "${sums[0]}" fragment "$dst"
        return
    fi
    for luac in luac5.5 luac; do command -v "$luac" >/dev/null 2>&1 && break; luac=""; done
    if [ -n "$luac" ] && ! "$luac" -p -- "$tmp" 2>/dev/null; then
        bro_err "$comp: fragment does not compile, kept the old one: $("$luac" -p -- "$tmp" 2>&1 | head -n1)"
        rm -f -- "$tmp"
        return 1
    fi
    mv -f -- "$tmp" "$dst" || return 1
    bro_reload_request
    _bro_manifest_set "${sums[0]:-}" fragment "$dst"
}

# bro_remove_fragment COMP: remove every fragment of COMP (any order prefix).
bro_remove_fragment() {
    local f
    for f in "$HYPRBRO_HYPR/hyprbro/"[0-9]*"-$1.lua"; do [ -e "$f" ] && rm -f -- "$f" && bro_reload_request; done
    return 0
}

# ---------------------------------------------------------------------------------------- rig / deck
# bro_rig JQ_FILTER [DEFAULT]: read the rig (Spotter's rig.json). Prints DEFAULT when the rig, the key
# or jq is missing. Example: bro_rig '.caps.pacer_needed' false
bro_rig() {
    local v=""
    if [ -f "$HYPRBRO_RIG" ] && command -v jq >/dev/null 2>&1; then
        v=$(jq -r "($1) | if . == null then empty else . end" "$HYPRBRO_RIG" 2>/dev/null)   # (not //: it drops false)
    fi
    [ -n "$v" ] && echo "$v" || echo "${2:-}"
}

# bro_deck JQ_FILTER [DEFAULT]: same for the resolved deck.
bro_deck() {
    local v=""
    if [ "${_BRO_DECK_READ:-none}" = "$HYPRBRO_DECK" ] && [[ $1 =~ ^(\.[A-Za-z_][A-Za-z0-9_]*)+$ ]] && [ "${_BRO_DECK[$1]-}" != "[]" ]; then
        v=${_BRO_DECK[$1]-}
    elif [ -f "$HYPRBRO_DECK" ] && command -v jq >/dev/null 2>&1; then
        v=$(jq -r "($1) | if . == null then empty else . end" "$HYPRBRO_DECK" 2>/dev/null)  # (not //: it drops false)
    fi
    [ -n "$v" ] && echo "$v" || echo "${2:-}"
}

# bro_deck_into VARIABLE JQ_FILTER [DEFAULT]: bro_deck's answer in a variable, without a second shell for a plain key
# after bro_deck_read.
bro_deck_into() {
    if [ "${_BRO_DECK_READ:-none}" = "$HYPRBRO_DECK" ] && [ -n "${_BRO_DECK[$2]-}" ] && [ "${_BRO_DECK[$2]}" != "[]" ]; then
        printf -v "$1" %s "${_BRO_DECK[$2]}"
    else
        printf -v "$1" %s "$(bro_deck "${@:2}")"
    fi
}

# bro_deck_read: read the whole deck once, so bro_deck answers plain keys (.a.b) without starting jq for each.
# For hooks that ask for many. Call it from the hook's own shell, not inside $( ).
declare -gA _BRO_DECK=()
bro_deck_read() {
    local row
    _BRO_DECK=() _BRO_DECK_READ=""
    [ -f "$HYPRBRO_DECK" ] && command -v jq >/dev/null 2>&1 || return 0
    while IFS= read -r -d '' row; do _BRO_DECK["${row%%=*}"]=${row#*=}; done < <(jq --raw-output0 '
        paths as $p | select($p | all(type == "string" and test("^[A-Za-z_][A-Za-z0-9_]*$"))) | getpath($p)
        | select(. != null) | (if type == "object" or type == "array" then "[]" else tostring end) as $v
        | "." + ($p | join(".")) + "=" + $v' "$HYPRBRO_DECK" 2>/dev/null)
    [ "${#_BRO_DECK[@]}" = 0 ] || _BRO_DECK_READ=$HYPRBRO_DECK
}

# bro_py FILE ARGS...: `python3 -I FILE ARGS...`, but taking the compiled copy a release carries. Python compiles
# the file it is started on every time, which for a large one costs more than the work.
bro_py() {
    python3 -I -B -c 'import sys; from importlib.machinery import SourceFileLoader as F; del sys.argv[0]
__file__ = sys.argv[0]; exec(F("__main__", __file__).get_code("__main__"))' "$@"
}

# ---------------------------------------------------------------------------------------- hyprland
# bro_hypr_sig: signature of the running Hyprland instance for this user ("" if none). Works from a TTY
# or SSH too (picks the newest instance whose lock file names a live Hyprland process).
bro_hypr_sig() {
    if [ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]; then echo "$HYPRLAND_INSTANCE_SIGNATURE"; return 0; fi
    local rt="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}" d pid best="" bestt=0 t
    for d in "$rt"/hypr/*/; do
        [ -f "$d/hyprland.lock" ] || continue
        pid=$(head -n1 "$d/hyprland.lock" 2>/dev/null)
        case "$pid" in '' | *[!0-9]*) continue ;; esac
        [ "$(cat "/proc/$pid/comm" 2>/dev/null)" = Hyprland ] || continue
        t=$(stat -c %Y "$d/hyprland.lock" 2>/dev/null || echo 0)
        [ "$t" -ge "$bestt" ] && { best="$(basename "$d")"; bestt="$t"; }
    done
    echo "$best"
}

# bro_hyprctl ARGS...: hyprctl against the running instance (no-op + status 1 when there is none).
bro_hyprctl() {
    local sig
    sig=$(bro_hypr_sig)
    [ -n "$sig" ] && command -v hyprctl >/dev/null 2>&1 || return 1
    hyprctl --instance "$sig" "$@"
}

# bro_notice SOURCE SEVERITY TEXT: send to this desktop, returning nonzero if it kept the stock path.
bro_notice() {
    local runtime="${XDG_RUNTIME_DIR:-}" sig="${HYPRBRO_HYPR_SIG:-${HYPRLAND_INSTANCE_SIGNATURE:-}}"
    [ -n "$runtime" ] && [ -n "$sig" ] && [ -S "$runtime/bros-notices-$sig.sock" ] || return 1
    [ -x "$HYPRBRO_ROOT/core/libexec/bros-notice-send" ] || return 1
    bro_dry_run && return 1
    bro_live_ok || return 1
    HYPRLAND_INSTANCE_SIGNATURE="$sig" "$HYPRBRO_ROOT/core/libexec/bros-notice-send" -- "$@" >/dev/null 2>&1
}

# bro_notify TEXT [MS]: on-screen note (BrOS, with the existing Hyprland/notify-send fallback).
bro_notify() {
    local text="$1" ms="${2:-6000}"
    if bro_dry_run; then echo "would notify: $text" >&2; return 0; fi
    bro_notice bro info "$text" && return 0
    bro_hyprctl notify 1 "$ms" "rgb(38d9de)" "$text" >/dev/null 2>&1 && return 0
    command -v notify-send >/dev/null 2>&1 && notify-send -a HyprBro -t "$ms" "HyprBro" "$text" 2>/dev/null && return 0
    echo "$text" >&2
}
