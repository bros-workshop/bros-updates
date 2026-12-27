# shellcheck shell=bash
# Fit shared shell helpers (source me from bash after core/lib/hooks.sh).
# Live actions (hyprctl setcursor, gsettings, kitty reload) only happen when fit_live_ok: never in a
# sandbox HOME (unless HYPRBRO_HYPR_SIG names a nested test compositor), never with HYPRBRO_NO_LIVE=1,
# never in dry-run.

FIT_DIR="${FIT_DIR:-$HYPRBRO_ROOT/fit}"
FIT_ICONS="${XDG_DATA_HOME:-$HOME/.local/share}/icons"
FIT_STATE="$HYPRBRO_STATE/fit"
export PYTHONDONTWRITEBYTECODE=1
export HYPRBRO_FIT_THEME_CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/hyprbro/tmp/fit/themes"
: "${TMPDIR:=${XDG_CACHE_HOME:-$HOME/.cache}/hyprbro/tmp/fit}"
export TMPDIR
FIT_DIRS_LOG="$FIT_STATE/dirs-created"

# fit_mkdirs DIR...: mkdir -p, remembering every directory that did not exist yet, so --uninstall can take
# exactly those away again when they are empty (core's system test found empty leftovers otherwise).
fit_mkdirs() {
    local d p new=()
    for d in "$@"; do
        [ ! -d "$d" ] || continue
        p="$d"
        while [ -n "$p" ] && [ "$p" != / ] && [ ! -d "$p" ]; do new+=("$p"); p=$(dirname "$p"); done
        mkdir -p "$d" 2>/dev/null || return 1
    done
    [ "${#new[@]}" -gt 0 ] || return 0
    [ -d "$FIT_STATE" ] || mkdir -p "$FIT_STATE" 2>/dev/null || return 0
    for p in "${new[@]}"; do printf '%s\n' "$p" >>"$FIT_DIRS_LOG"; done
}

# fit_rmdirs_created < LIST: remove the listed (recorded) directories that are empty now, deepest first
fit_rmdirs_created() {
    local d
    # unique paths, then deepest first (a numeric -u would drop different paths of equal depth)
    sort -u | awk 'NF { print gsub("/", "/") "\t" $0 }' | sort -t "$(printf '\t')" -k1,1nr | cut -f2- |
        while IFS= read -r d; do
            if [ -d "$d" ]; then rmdir -- "$d" 2>/dev/null || true; fi
        done || true
    return 0
}

if [ "${HYPRBRO_DOCTOR_READ_ONLY:-0}" != 1 ]; then fit_mkdirs "$TMPDIR" "$FIT_STATE" || true; fi

fit_py() { # a program of Fit's from its release's bytecode (core/lib/run.py), or plain python3 arguments
    if [[ $1 == *.py && -r $FIT_DIR/../core/lib/run.py ]]; then python3 -B "$FIT_DIR/../core/lib/run.py" "$@"; else python3 "$@"; fi
}

# fit_guard_home: refuse to write config when any XDG home or HyprBro dir lies outside the HOME being
# written. That is the signature of a test harness that sandboxed HOME but inherited XDG_CONFIG_HOME & co.
# from an agent shell (they point at the real home) - the 2026-11-25 01:59 incident - or redirected the
# state dir (the restore ledger would be lost). core's dry-run jail (HYPRBRO_IN_JAIL=1) is fine.
fit_guard_home() {
    [ -n "${HYPRBRO_IN_JAIL:-}" ] && return 0
    local v bad="" names=() places=("$HOME") real=()
    for v in XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XDG_CACHE_HOME HYPRBRO_STATE HYPRBRO_CONFIG HYPRBRO_HYPR HYPRBRO_LIB; do
        [ -z "${!v:-}" ] || { names+=("$v"); places+=("${!v}"); }
    done
    mapfile -d '' -t real < <(readlink -zm -- "${places[@]}")   # one process for all of them: a ride waits for this
    [ -n "${real[0]:-}" ] || bad=" (no answer about $HOME)"
    for v in "${!names[@]}"; do
        case "${real[v + 1]:-}/" in "${real[0]}"/*) ;; *) bad="$bad ${names[v]}=${places[v + 1]}" ;; esac
    done
    [ -z "$bad" ] && return 0
    bro_err "fit: refusing to touch config for HOME=$HOME, outside it:$bad (sandbox HOME without sandboxed XDG dirs?)"
    exit 3
}

fit_sandboxed() {
    local real
    if [ "${_FIT_SANDBOXED%%:*}" != "$HOME" ]; then   # (asked several times in one hook)
        real=$(getent passwd "$(id -u)" 2>/dev/null | cut -d: -f6)
        _FIT_SANDBOXED="$HOME:1"
        [ -z "$real" ] || [ "$(readlink -f "$HOME")" != "$(readlink -f "$real")" ] || _FIT_SANDBOXED="$HOME:0"
    fi
    [ "${_FIT_SANDBOXED##*:}" = 1 ]
}
_FIT_SANDBOXED=""

fit_live_ok() {
    [ "${HYPRBRO_NO_LIVE:-0}" = 1 ] && return 1
    bro_dry_run && return 1
    if fit_sandboxed && [ -z "${HYPRBRO_HYPR_SIG:-}" ]; then return 1; fi
    return 0
}

# fit_launcher_watch on|off: the launcher watcher (hyprbro-fit-launchers.path) on the live user manager only.
# Never from tests or sandboxes (they would reach the real session's systemd).
fit_launcher_watch() {
    fit_live_ok || return 0
    fit_sandboxed && return 0
    command -v systemctl >/dev/null 2>&1 || return 0
    if [ "$1" = on ]; then
        systemctl --user daemon-reload >/dev/null 2>&1 || true
        systemctl --user enable --now hyprbro-fit-launchers.path >/dev/null 2>&1 || true
    else
        systemctl --user disable --now hyprbro-fit-launchers.path >/dev/null 2>&1 || true
        systemctl --user stop hyprbro-fit-launchers.service hyprbro-fit-ready.service >/dev/null 2>&1 || true
    fi
}

# hyprctl against the nested test instance when HYPRBRO_HYPR_SIG is set, else the session's instance
fit_hyprctl() {
    if [ -n "${HYPRBRO_HYPR_SIG:-}" ]; then
        hyprctl --instance "$HYPRBRO_HYPR_SIG" "$@"
    else
        bro_hyprctl "$@"
    fi
}

# gsettings only on the real session; in a sandbox it would still reach the live dconf
fit_gsettings_ok() {
    command -v gsettings >/dev/null 2>&1 || return 1
    case "${GSETTINGS_BACKEND:-}" in memory | keyfile) return 0 ;; esac   # test backends, never the live dconf
    fit_live_ok || return 1
    fit_sandboxed && return 1
    return 0
}

# fit_cursor_live THEME SIZE: switch the running session's cursor (Hyprland + GTK + X11 fallback)
fit_cursor_live() {
    local theme="$1" size="$2" sig reply
    fit_live_ok || { echo "fit: live cursor switch skipped (sandbox/dry-run): $theme $size" >&2; return 0; }
    sig="${HYPRBRO_HYPR_SIG:-$(bro_hypr_sig)}"
    if [ "${FIT_CURSOR_SHOWN:-}" != "$theme $size" ] && [ -n "$sig" ] && command -v hyprctl >/dev/null; then
        # A direct selection, Send change or worker supersedes the last one-frame switch.
        rm -f -- "$FIT_STATE/ride-pointer"
        # A fragment reload can briefly leave the IPC request unanswered. Report
        # failure after retrying rather than claiming a saved choice is on screen.
        for _ in 1 2 3; do
            reply=$(fit_hyprctl setcursor "$theme" "$size" 2>&1) && [ "$reply" = ok ] && break
            sleep .12
        done
        if [ "$reply" != ok ]; then
            bro_err "fit: Hyprland could not switch to $theme @ $size: $reply"
            return 1
        fi
    fi
    if fit_gsettings_ok; then
        [ "$(gsettings get org.gnome.desktop.interface cursor-theme 2>/dev/null)" = "'$theme'" ] ||
            gsettings set org.gnome.desktop.interface cursor-theme "$theme" 2>/dev/null || true
        [ "$(gsettings get org.gnome.desktop.interface cursor-size 2>/dev/null)" = "$size" ] ||
            gsettings set org.gnome.desktop.interface cursor-size "$size" 2>/dev/null || true
    fi
}

# fit_cursor_target [LEVEL] -> "THEME SIZE ANIM STANCE" for the current deck and send level
fit_cursor_target() {
    fit_py "$FIT_DIR/toolkit/fitapply.py" cursor-theme --level "${1:-$HYPRBRO_SEND}"
}

# fit_cursor_target6 [LEVEL] [READY_THEME] -> "THEME SIZE ANIM STANCE STYLE LOOK" (LOOK "-" = a non-HyprBro theme the deck names)
fit_cursor_target6() {
    fit_py "$FIT_DIR/toolkit/fitapply.py" cursor-target --level "${1:-$HYPRBRO_SEND}" ${2:+--theme "$2"}
}

# fit_build_cursors [--force] [LEVEL]: full, chill, and still for the deck's look and stance,
# with the selected variant first. Stamped: unchanged inputs are a no-op.
fit_build_cursors() {
    local force="" level
    [ "${1:-}" = --force ] && { force=--force; shift; }
    level="${1:-$HYPRBRO_SEND}"
    fit_mkdirs "$FIT_ICONS"
    OPENBLAS_NUM_THREADS=1 fit_py "$FIT_DIR/cursors/make.py" ensure --mode "${FIT_CURSOR_MODE:-sync}" --level "$level" --deck "${HYPRBRO_DECK:-}" \
        --icons "$FIT_ICONS" $force >/dev/null || return 1
}

# fit_tidy [--all]: keep all drawn pointers together under 100 MB (cursors/tidy.py)
# In a session it also gets every other Deck ready, if something changed for them.
fit_tidy() {
    if fit_cursor_managed; then
        bro_py "$FIT_DIR/cursors/tidy.py" "$FIT_ICONS" "$@" --check
        fit_ready
    else
        bro_py "$FIT_DIR/cursors/tidy.py" "$FIT_ICONS" "$@"
    fi
}

# fit_ready [--check]: draw what the Decks you are not riding still need, out of sight (lib/ready.py). It does
# nothing without the note that says so. --check: look whether there is a reason for the note first.
fit_ready() {
    if [ "${1:-}" = --check ]; then bro_py "$FIT_DIR/lib/ready.py" --check || return 0; fi
    [ -e "$FIT_STATE/unready" ] && [ "$HYPRBRO_SEND" != locked-in ] && [ "${HYPRBRO_STAGED_UPDATE:-0}" != 1 ] || return 0
    if ! fit_sandboxed && systemctl --user start --no-block hyprbro-fit-ready.service 2>/dev/null; then return 0; fi
    env -u HYPRBRO_BATCH setsid -f chrt --idle 0 ionice -c 3 nice -n 19 "$FIT_DIR/bin/bro-fit" ready \
        >>"$FIT_STATE/cursor-build.log" 2>&1 </dev/null || true
}

# fit_tidy_later: tidy after the caller, when nothing else needs the processor
fit_tidy_later() {
    if ! fit_cursor_managed; then fit_tidy; return; fi
    # shellcheck disable=SC2016 # expands in the detached shell
    env -u HYPRBRO_BATCH setsid -f chrt --idle 0 ionice -c 3 nice -n 19 bash -c \
        '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; . "$HYPRBRO_ROOT/fit/lib/fit.sh"; fit_tidy' \
        >>"$FIT_STATE/cursor-build.log" 2>&1 </dev/null || true
}

# fit_cursor_managed: true when a cursor theme that still has to be drawn goes to the detached worker
# (lib/cursor-finish). Drawing takes seconds to minutes, and whatever ran us may be on a short kill timer
# (Customize's runner stops a command after 5 s by default), so a session never draws in the caller's process.
# Sandboxes and HYPRBRO_FIT_SYNC=1 draw everything before returning; HYPRBRO_FIT_SYNC=0 forces the worker.
fit_cursor_managed() {
    case "${HYPRBRO_FIT_SYNC:-}" in 1) return 1 ;; 0) return 0 ;; esac
    fit_live_ok
}

# fit_cursor_prepare [LEVEL]: call before writing files that name the cursor. When we draw in this process,
# do it first, so the files are written once, naming themes that exist.
fit_cursor_prepare() {
    local level="${1:-$HYPRBRO_SEND}"
    fit_mkdirs "$FIT_ICONS"
    if fit_cursor_managed; then
        # Restore before the toolkit chooses the theme to write. A cache miss
        # leaves the actual drawing to the worker, as on a first visit.
        FIT_CURSOR_HAVE=$(fit_py "$FIT_DIR/cursors/make.py" ensure --mode have --level "$level" \
            --deck "${HYPRBRO_DECK:-}" --icons "$FIT_ICONS") || return 1
    else
        fit_build_cursors "$level" || return 1
    fi
    FIT_CURSOR_PREPARED="$level ${HYPRBRO_DECK:-}"
}

# fit_ride [LEVEL]: icons, pointer, toolkit files and fragment for a Deck ride, in one process (lib/ride.py).
# Leaves what fit_cursor_follow needs, and FIT_KITTY_CHANGED non-empty when kitty has to read its files again.
# shellcheck disable=SC2034 # FIT_KITTY_CHANGED is for the caller
fit_ride() {
    local level="${1:-$HYPRBRO_SEND}" cursors=have gs=--no-gsettings said fragment work
    if bro_bailed; then cursors=none; elif ! fit_cursor_managed; then cursors="${FIT_CURSOR_MODE:-sync}"; fi
    fit_gsettings_ok && gs=""
    fit_mkdirs "$FIT_ICONS" "$FIT_STATE"
    fit_mkdirs "$HYPRBRO_FIT_THEME_CACHE" || HYPRBRO_FIT_THEME_CACHE=""
    # Three processes already render in parallel. A full Rayon pool per
    # process makes each tiny SVG filter compete with the other tiles.
    exec {said}< <(RAYON_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 HYPRBRO_FIT_SETTLE_LATER="${FIT_CURSOR_MODE:-}" \
        fit_py "$FIT_DIR/lib/ride.py" --level "$level" --cursors "$cursors" $gs)
    work=$!
    if IFS= read -r -d '' -u "$said" FIT_CURSOR_HAVE && IFS= read -r -d '' -u "$said" FIT_CURSOR_TARGET &&
            IFS= read -r -d '' -u "$said" fragment; then
        FIT_CURSOR_PREPARED="$level ${HYPRBRO_DECK:-}"
        FIT_RIDE_HAVE="$cursors"
        printf '%s' "$fragment" | bro_fragment 30 fit
        fit_ride_ready
    fi
    IFS= read -r -d '' -u "$said" FIT_KITTY_CHANGED || true
    exec {said}<&-
    wait "$work"
}

# fit_ride_ready: this Deck's pointer and fragment are on disk. A ride (bro_run_ride, core/lib/hooks.sh) hears it on
# HYPRBRO_RIDE_CUE with the pointer to show, and switches to that at the moment everything else changes.
# FIT_CURSOR_SHOWN then says that the compositor's pointer is taken care of.
fit_ride_ready() {
    local cue="${HYPRBRO_RIDE_CUE:-}" show size stamp
    case "$cue" in '' | *[!0-9]*) return 0 ;; esac
    unset HYPRBRO_RIDE_CUE
    if ! bro_bailed && fit_cursor_managed && fit_live_ok; then
        show=$(fit_cursor_on_disk)
        read -r _ size _ <<<"$FIT_CURSOR_TARGET"
        if [ -n "$show" ] && printf 'pointer %s %s\n' "$show" "$size" >&"$cue"; then
            # (a worker that is drawing for an earlier ride may be about to switch: then follow it up)
            if ! compgen -G "$FIT_STATE/cursor-job.*" >/dev/null; then
                FIT_CURSOR_SHOWN="$show $size"
                # A name can mean another palette on the next Deck. Only vouch for a complete, fresh set.
                if [[ $FIT_CURSOR_HAVE == "target $show" && $show == HyprBro-* ]] &&
                        read -r stamp <"$FIT_ICONS/$show/.hyprbro-fit-stamp"; then
                    printf 'stamp %s\n' "$stamp" >&"$cue" || true
                fi
            fi
        fi
    fi
    printf 'ready\n' >&"$cue" || true
    exec {cue}>&-
}

# fit_cursor_on_disk: which of the themes make.py named (FIT_CURSOR_HAVE) can be shown now; nothing if none can
fit_cursor_on_disk() {
    local kind name
    read -r kind name <<<"$FIT_CURSOR_HAVE"
    case "$kind" in target|standin|stale) printf '%s\n' "$name" ;; esac
}

# fit_publish_files [LEVEL]: toolkit files + Hyprland fragment for the riding deck
fit_publish_files() {
    local result
    result=$(fit_apply_toolkit "${1:-$HYPRBRO_SEND}") || return 1
    fit_record_apply "$result"
    fit_fragment "${1:-$HYPRBRO_SEND}"
}

# fit_cursor_follow [LEVEL]: put the deck's cursor (look, stance, size) on screen now, everywhere: Hyprland
# (hyprctl setcursor), GTK (gsettings). Config files (env drop-in, X11 fallback, Hyprland fragment) are written by
# fit_apply_toolkit / fit_fragment, which callers run first (after fit_cursor_prepare).
# A theme that has to be drawn on a session: whatever complete set exists is shown at once (the still variant, or
# an earlier build); the worker draws the rest, then switches the screen and the files. Sets FIT_CURSOR_STATE to
# shown (final), standin (something of this look is on screen, more follows) or drawing (nothing of it yet), and
# FIT_CURSOR_JOB to the worker's job file.
# shellcheck disable=SC2034 # FIT_CURSOR_STATE and FIT_CURSOR_JOB are for the caller
fit_cursor_follow() {
    local level="${1:-$HYPRBRO_SEND}" theme size look out show later=0
    FIT_CURSOR_STATE=shown FIT_CURSOR_JOB=""
    if [ "${FIT_CURSOR_PREPARED:-}" = "$level ${HYPRBRO_DECK:-}" ] && [ -n "${FIT_CURSOR_TARGET:-}" ]; then
        read -r theme size _ _ _ look <<<"$FIT_CURSOR_TARGET"
    else
        read -r theme size _ _ _ look < <(fit_cursor_target6 "$level")
    fi
    # The ride already sent the final pointer to the compositor and fitapply applied the GTK settings.
    if [[ ${FIT_CURSOR_SHOWN:-} == "$theme $size" && ${FIT_CURSOR_HAVE:-} == "target $theme" ]]; then return 0; fi
    if [ "${look:--}" = - ]; then
        bro_bailed || fit_cursor_live "$theme" "$size" || return 1
        return 0
    fi
    fit_mkdirs "$FIT_ICONS" "$FIT_STATE"
    if ! fit_cursor_managed; then
        if [ "${FIT_CURSOR_PREPARED:-}" != "$level ${HYPRBRO_DECK:-}" ]; then fit_build_cursors "$level" || return 1; fi
        bro_bailed || fit_cursor_live "$theme" "$size" || return 1
        return 0
    fi
    if [[ ${FIT_CURSOR_PREPARED:-} == "$level ${HYPRBRO_DECK:-}" &&
            ( ${FIT_RIDE_HAVE:-} == have || ${FIT_CURSOR_HAVE:-} == "target $theme" ) ]]; then
        out="$FIT_CURSOR_HAVE"
    else
        out=$(fit_py "$FIT_DIR/cursors/make.py" ensure --mode have --level "$level" --deck "${HYPRBRO_DECK:-}" \
            --icons "$FIT_ICONS") || return 1
    fi
    show=$(awk '$1 == "target" || $1 == "standin" || $1 == "stale" { print $2; exit }' <<<"$out")
    grep -qx later <<<"$out" && later=1
    if [ -n "$show" ] && ! bro_bailed; then
        # (after any switch an older worker is in the middle of, so ours is the one that stays)
        ( flock -w 10 8; fit_cursor_live "$show" "$size" ) 8>"$FIT_STATE/publish.lock" || return 1
    fi
    [ "$later" = 1 ] || return 0
    if [ -n "$show" ]; then FIT_CURSOR_STATE=standin; else FIT_CURSOR_STATE=drawing; fi
    fit_cursor_spawn "$level" "$theme" "$look" "${out%%$'\n'*}"
}

# fit_cursor_spawn LEVEL THEME LOOK FIRST_LINE: start the worker in its own session. The job file is its progress note
# (empty, then shown or failed; gone when finished) and its permission to write: removing Fit's state stops it.
fit_cursor_spawn() {
    fit_mkdirs "$FIT_STATE" || return 1
    find "$FIT_STATE" -maxdepth 1 -name 'cursor-job.*' -mmin +60 -delete 2>/dev/null || true
    FIT_CURSOR_JOB=$(mktemp "$FIT_STATE/cursor-job.XXXXXX") || return 1
    if [ "$FIT_CURSOR_STATE" = standin ]; then printf 'shown\n' >"$FIT_CURSOR_JOB"; fi
    # a hook batch collects reload requests and commits them when it ends; the worker outlives it
    # Send's helper may use little memory; what it starts to draw a pointer gets a scope of its own.
    local -a own=()
    if grep -qs hyprbro-sendd /proc/self/cgroup; then own=(systemd-run --user --scope --collect --quiet); fi
    env -u HYPRBRO_BATCH setsid -f "${own[@]}" "$FIT_DIR/lib/cursor-finish" "$1" "$2" "$FIT_CURSOR_JOB" "$4" \
        >>"$FIT_STATE/cursor-build.log" 2>&1 </dev/null || { rm -f -- "$FIT_CURSOR_JOB"; return 1; }
    if [ "${FIT_CURSOR_TRACK:-0}" = 1 ]; then
        local progress title
        progress=$(mktemp "$FIT_STATE/.cursor-progress.XXXXXX") || { return 1; }
        title=$(fit_py "$FIT_DIR/cursors/looks.py" title "$3")
        if ! printf '%s\n%s\n' "${FIT_CURSOR_JOB##*/}" "$title" >"$progress" ||
           ! mv -f -- "$progress" "$FIT_STATE/cursor-progress"; then
            rm -f -- "$progress"
            return 1
        fi
    fi
}

# fit_cursor_wait SECONDS: give the worker that long to get the picked look on screen. Updates
# FIT_CURSOR_STATE; fails if the drawing failed. Running out of time is fine: the worker carries on.
# shellcheck disable=SC2034 # FIT_CURSOR_STATE is for the caller
fit_cursor_wait() {
    local ticks i note
    [ -n "${FIT_CURSOR_JOB:-}" ] || return 0
    ticks=$(awk -v s="$1" 'BEGIN { printf "%d", (s > 0 ? s * 10 : 0) }')
    for ((i = 0; i < ticks; i++)); do
        [ -e "$FIT_CURSOR_JOB" ] || { FIT_CURSOR_STATE=shown; return 0; }
        note=$(cat "$FIT_CURSOR_JOB" 2>/dev/null || true)
        case "$note" in
        shown) FIT_CURSOR_STATE=standin; return 0 ;;
        failed) return 1 ;;
        esac
        sleep .1
    done
    return 0
}

# fit_pairing_upgrade: once per install that predates deck pairings (round 8), keep the cursor look it had
# (rainbow) as an explicit pick, so an update never changes anyone's cursor by itself; then the riding deck is
# re-resolved (no hooks) so this run already sees it. Fresh installs skip it (pairings apply from the start).
fit_pairing_upgrade() {
    [ ! -e "$FIT_STATE/pairings-v1" ] && [ -e "$FIT_STATE/ledger.json" ] || return 0
    local out
    out=$(fit_py "$FIT_DIR/lib/pairing.py" upgrade 2>/dev/null) || return 0
    if [ "$out" = pinned ] && [ -x "$HYPRBRO_ROOT/longboard/bin/bro-longboard" ]; then
        "$HYPRBRO_ROOT/longboard/bin/bro-longboard" ride current --no-hooks >/dev/null 2>&1 || true
        bro_say "fit: kept your rainbow cursor; let each deck pick its own with: bro cursor set deck-default" >&2
    fi
    return 0
}

# fit_build_folderthumb: the Dolphin live folder-preview thumbnailer -> $HYPRBRO_LIB/fit/plugins (user-local
# Qt plugin path, no root). Stamped on its sources; skipped (warning only) without gcc/qt6-base/kio headers.
fit_build_folderthumb() {
    local out="$HYPRBRO_LIB/fit/plugins" src="$FIT_DIR/folderthumb" stamp
    if ! command -v g++ >/dev/null 2>&1 || [ ! -x /usr/lib/qt6/moc ] || [ ! -f /usr/include/KF6/KIOGui/KIO/ThumbnailCreator ]; then
        bro_warn "fit: Dolphin folder previews skipped (needs gcc, qt6-base, kio)"
        return 0
    fi
    stamp=$(cat "$src/hyprbrofolderthumbnail.cpp" "$src/hyprbrofolderthumbnail.json" "$src/build.sh" | sha1sum | cut -c1-16)
    if [ "$(cat "$out/.stamp" 2>/dev/null)" = "$stamp" ] && [ -f "$out/kf6/thumbcreator/hyprbrofolderthumbnail.so" ]; then
        return 0
    fi
    fit_mkdirs "$out"
    if nice -n 10 bash "$src/build.sh" "$out" >/dev/null 2>"$FIT_STATE/folderthumb-build.log"; then
        echo "$stamp" >"$out/.stamp"
    else
        bro_warn "fit: folder preview plugin did not build (log: $FIT_STATE/folderthumb-build.log); stock previews stay"
    fi
    return 0
}

fit_build_icons() {
    local force=""
    [ "${1:-}" = --force ] && force=--force
    fit_mkdirs "$FIT_ICONS"
    fit_mkdirs "$HYPRBRO_FIT_THEME_CACHE" || HYPRBRO_FIT_THEME_CACHE=""
    # Three processes already render in parallel. A full Rayon pool per
    # process makes each tiny SVG filter compete with the other tiles.
    RAYON_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
        nice -n 10 python3 "$FIT_DIR/icons/build.py" --out "$FIT_ICONS/HyprBro" \
        --deck "$HYPRBRO_DECK" $force
}

# fit_fragment: Hyprland env for the cursor (deck-level theme; never changes with the send level)
fit_fragment() {
    fit_py "$FIT_DIR/toolkit/fitapply.py" fragment | bro_fragment 30 fit
}

# fit_apply_toolkit: config files (+ gsettings on the live session) -> JSON summary on stdout
# One writer at a time: the cursor worker may finish while a deck hook is applying.
fit_apply_toolkit() {
    local gs=--no-gsettings
    fit_gsettings_ok && gs=""
    fit_mkdirs "$FIT_STATE" || return 1
    OPENBLAS_NUM_THREADS=1 flock "$FIT_STATE/apply.lock" python3 -B "$FIT_DIR/../core/lib/run.py" "$FIT_DIR/toolkit/fitapply.py" apply --level "${1:-$HYPRBRO_SEND}" $gs
}

# Keep the last effective change when reapplying an identical toolkit configuration.
fit_record_apply() {
    local summary="$FIT_STATE/last-apply.json" result="$1"
    if [ -f "$summary" ] && jq -e --argjson next "$result" '
        ($next.changed == [] and $next.gsettings == [] and
         (del(.changed, .gsettings) == ($next | del(.changed, .gsettings))))' "$summary" >/dev/null; then
        return 0
    fi
    printf '%s\n' "$result" >"$summary.new.$$" && mv -f "$summary.new.$$" "$summary"
}

# fit_reload_kitty: ask running kitty instances to re-read their config (only when we changed it)
fit_reload_kitty() {
    fit_live_ok || return 0
    fit_sandboxed && return 0
    fit_signal_kitty
}

# USR1 ends a kitty that is still starting (its first half second), so that one gets it as soon as it holds the signal.
fit_signal_kitty() {
    local pid left=20
    for pid in $(pgrep -x -r D,R,S kitty); do
        until grep -qsE '^Sig(Blk|Cgt):.*[2367abef]..$' "/proc/$pid/status"; do
            [ -d "/proc/$pid" ] && [ "$((left -= 1))" -gt 0 ] || continue 2
            sleep 0.1
        done
        kill -USR1 "$pid" 2>/dev/null || true
    done
}
