# shellcheck shell=bash
# Top Shelf hook helpers. Source after core/lib/hooks.sh. Plain bash + coreutils (bail must work without python).

TS_ID="hyprbro/topshelf"
TS_COMP="${TS_COMP:-$HYPRBRO_ROOT/topshelf}"
TS_NOCT_CONFIG="${NOCTALIA_CONFIG_HOME:-${XDG_CONFIG_HOME:-$HOME/.config}}/noctalia"
TS_NOCT_STATE="${NOCTALIA_STATE_HOME:-${XDG_STATE_HOME:-$HOME/.local/state}}/noctalia"
TS_NOCT_DATA="${NOCTALIA_DATA_HOME:-${XDG_DATA_HOME:-$HOME/.local/share}}/noctalia"
TS_PLUGIN_DIR="$TS_NOCT_DATA/plugins/topshelf"
TS_TOML="$TS_NOCT_CONFIG/topshelf.toml"
TS_STATE="$HYPRBRO_STATE/topshelf"
TS_LOCAL="$HYPRBRO_CONFIG/topshelf.json"   # optional local overrides (same keys as deck.topshelf)

# ts_guard: refuse (exit 3) when the places this hook writes are not all under $HOME - a half-sandboxed test
# (HOME=sandbox but XDG_*/NOCTALIA_*/HYPRBRO_* pointing at the real home, or the reverse) once made a Top Shelf
# hook write the live ~/.config/noctalia/topshelf.toml (CHARTER incident 2026-11-25). Exempt in core's dry-run
# jail (HYPRBRO_IN_JAIL) or with HYPRBRO_ALLOW_SPLIT_HOME=1 (core's switch).
ts_guard() {
    [ -n "${HYPRBRO_IN_JAIL:-}" ] && return 0
    [ "${HYPRBRO_ALLOW_SPLIT_HOME:-0}" = 1 ] && return 0
    if declare -F bro_env_sane >/dev/null; then bro_env_sane || exit 3; fi
    local v bad="" names=() places=("$HOME") real=()
    for v in XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XDG_CACHE_HOME NOCTALIA_CONFIG_HOME NOCTALIA_STATE_HOME \
             NOCTALIA_DATA_HOME HYPRBRO_CONFIG HYPRBRO_STATE HYPRBRO_HYPR; do
        [ -z "${!v:-}" ] || { names+=("$v"); places+=("${!v}"); }
    done
    mapfile -d '' -t real < <(readlink -zm -- "${places[@]}")   # one process for all of them: a ride waits for this
    [ -n "${real[0]:-}" ] || bad=" (no answer about $HOME)"
    for v in "${!names[@]}"; do
        case "${real[v + 1]:-}/" in "${real[0]}"/*) ;; *) bad="$bad ${names[v]}=${places[v + 1]}" ;; esac
    done
    [ -z "$bad" ] && return 0
    echo "topshelf: refusing to write: not under HOME=$HOME:$bad" >&2
    exit 3
}

# ts_live: may we talk to the running Noctalia? Not with HYPRBRO_NO_LIVE=1, not from a sandbox HOME (unless
# HYPRBRO_NOCTALIA_OK=1), and only when its IPC socket for this Wayland display exists.
ts_live() {
    [ "${HYPRBRO_NO_LIVE:-0}" = 1 ] && return 1
    bro_dry_run && return 1
    if [ "${HYPRBRO_NOCTALIA_OK:-0}" != 1 ]; then
        local pw
        pw=$(getent passwd "$(id -un)" 2>/dev/null | cut -d: -f6)
        [ -n "$pw" ] && [ "$HOME" != "$pw" ] && return 1
    fi
    command -v noctalia >/dev/null 2>&1 || return 1
    local rt="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}" wl="${WAYLAND_DISPLAY:-}"
    if [ -z "$wl" ]; then
        # from a TTY/SSH: the first live noctalia socket
        local s
        for s in "$rt"/noctalia-wayland-*.sock; do [ -S "$s" ] && { wl=${s#"$rt"/noctalia-}; wl=${wl%.sock}; break; }; done
        [ -n "$wl" ] || return 1
        export WAYLAND_DISPLAY="$wl"
    fi
    [ -S "$rt/noctalia-$wl.sock" ]
}

# ts_msg ARGS...: noctalia msg against the live shell, silently skipped when not live.
ts_msg() {
    ts_live || return 0
    timeout 3 noctalia msg "$@" >/dev/null 2>&1 || true
}

# ts_deck_with_local [DECK]: deck.topshelf merged with $HYPRBRO_CONFIG/topshelf.json (local wins), written to
# deck-effective.json. gen-noctalia.py --local --effective does the same on the way.
ts_deck_with_local() {
    local deck="${1:-$HYPRBRO_DECK}" out="$TS_STATE/deck-effective.json"
    mkdir -p -- "$TS_STATE"
    python3 -I - "$deck" "$TS_LOCAL" "$out" <<'PY'
import json, sys
from pathlib import Path
deck_p, local_p, out_p = sys.argv[1:4]
def load(p):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return {}
d = load(deck_p)
loc = load(local_p)
ts = dict(d.get("topshelf") or {})
ts.update({k: v for k, v in loc.items() if not k.startswith("_")})
d["topshelf"] = ts
Path(out_p).write_text(json.dumps(d))
PY
    echo "$out"
}

# The BrOS Noctalia toast (Prism) advertises itself in a static marker (readable while the shell is down) and in
# `noctalia msg status` ("bros_prism_toast": 1). TS_NOCTALIA_CAPS overrides the marker path (tests).
export TS_NOCTALIA_CAPS="${TS_NOCTALIA_CAPS:-/usr/share/noctalia/bros-capabilities}"

# ts_prism_marker: the installed package says it has the Prism toast.
ts_prism_marker() {
    local feature=${1:-prism_toast}
    [ -r "$TS_NOCTALIA_CAPS" ] && grep -Eq "^[[:space:]]*${feature}[[:space:]]+1([[:space:]]|#|$)" "$TS_NOCTALIA_CAPS"
}

# ts_prism_capable: marker first, then the running shell's status flag, else absent (exit 1).
ts_prism_capable() {
    local feature=${1:-prism_toast}
    ts_prism_marker "$feature" && return 0
    ts_live || return 1
    # Read to the end: with -q grep leaves at the first match, the shell's next write fails, and pipefail makes that a no.
    timeout 2 noctalia msg status 2>/dev/null | grep -E "\"bros_${feature}\":[[:space:]]*1" >/dev/null
}

# ts_prism_tier LEVEL: Send level -> the toast's runtime motion tier (not persisted). Never fails, never blocks
# longer than the timeout; skipped when the shell is not live or has no Prism toast.
ts_prism_tier() {
    local tier
    case "${1:-}" in full-send) tier=full ;; chill) tier=calm ;; locked-in) tier=still ;; config) tier=config ;; *) return 0 ;; esac
    ts_live || return 0
    ts_prism_capable || return 0
    timeout 2 noctalia msg notification-tier "$tier" >/dev/null 2>&1 || true
    return 0
}

# ts_generator_args [DECK] [LEVEL]: fill ts_args with what the generator is told about this machine.
ts_generator_args() {
    local -a flags=()
    if [ -f "$HYPRBRO_LIB/boombox/default-pack" ] && [ ! -e "$HYPRBRO_STATE/hold/boombox" ]; then
        flags+=(--boombox-installed)
    fi
    # no marker: ask the running shell (the generator reads the marker itself, so a down shell is fine)
    if ! ts_prism_marker && ts_prism_capable; then
        flags+=(--prism-status 1)
    fi
    if ! ts_prism_marker prism_controls && ts_prism_capable prism_controls; then
        flags+=(--prism-controls)
    fi
    ts_args=(--deck "${1:-$HYPRBRO_DECK}" --send "${2:-$HYPRBRO_SEND}" --rig "$HYPRBRO_RIG"
        --base "$TS_NOCT_CONFIG" --state-dir "$HYPRBRO_STATE" "${flags[@]}")
}

# ts_generate [DECK] [LEVEL]: print the Noctalia layer for the current deck/rig/send level.
ts_generate() {
    local -a ts_args
    ts_generator_args "$@"
    mkdir -p -- "$TS_STATE"
    bro_py "$TS_COMP/tools/gen-noctalia.py" --local "$TS_LOCAL" --effective "$TS_STATE/deck-effective.json" "${ts_args[@]}"
}

# ts_write_toml [DECK] [LEVEL]: (re)write topshelf.toml only when its content changes (Noctalia hot-reloads it).
ts_write_toml() {
    local tmp try="$TS_NOCT_CONFIG/topshelf.try.toml"
    [ -e "$try" ] || rm -f -- "$try"   # what a power cut in the middle of a try (lib/tryon.py) leaves: a link to nowhere
    tmp=$(mktemp "${TMPDIR:-/tmp}/topshelf.XXXXXX")
    ts_generate "$@" >"$tmp" || { rm -f -- "$tmp"; bro_err "topshelf: config generator failed"; return 1; }
    if [ -f "$TS_TOML" ] && cmp -s -- "$tmp" "$TS_TOML"; then rm -f -- "$tmp"; return 0; fi
    bro_put "$tmp" "$TS_TOML" 0644
    local rc=$?
    rm -f -- "$tmp"
    return "$rc"
}

# ts_enable_offline: add our id to [plugins].enabled in Noctalia's settings.toml while Noctalia is NOT
# running (fresh install). Noctalia owns that file; with the shell running we use `noctalia msg` instead.
ts_enable_offline() {
    local f="$TS_NOCT_STATE/settings.toml"
    bro_mkdir "$TS_NOCT_STATE"   # remembered: uninstall removes it again if we created it and it is empty
    if [ ! -f "$f" ]; then
        printf '[plugins]\nenabled = [ "%s" ]\n' "$TS_ID" >"$f"
        return 0
    fi
    grep -q "\"$TS_ID\"" "$f" && return 0
    bro_backup "$f"
    if grep -q '^\[plugins\]' "$f"; then
        if awk '/^\[plugins\]/{p=1; next} /^\[/{p=0} p && /^enabled[[:space:]]*=[[:space:]]*\[.*\]/{f=1} END{exit !f}' "$f"; then
            # single-line array inside [plugins]
            awk -v id="$TS_ID" '
                /^\[plugins\]/{p=1; print; next}
                /^\[/{p=0}
                p && !done && /^enabled[[:space:]]*=[[:space:]]*\[/ {
                    if ($0 ~ /\[[[:space:]]*\]/) sub(/\[[[:space:]]*\]/, "[ \"" id "\" ]")
                    else sub(/[[:space:]]*\][[:space:]]*$/, ", \"" id "\" ]")
                    done=1
                }
                {print}' "$f" >"$f.hyprbro-new.$$" && mv -f -- "$f.hyprbro-new.$$" "$f"
        elif awk '/^\[plugins\]/{p=1; next} /^\[/{p=0} p && /^enabled[[:space:]]*=/{f=1} END{exit !f}' "$f"; then
            bro_warn "topshelf: can't safely edit the multi-line plugin list in ${f/#$HOME/\~}; after login run: noctalia msg plugins enable $TS_ID"
            return 1
        else
            awk -v id="$TS_ID" '{print} /^\[plugins\]/ && !d {print "enabled = [ \"" id "\" ]"; d=1}' "$f" >"$f.hyprbro-new.$$" &&
                mv -f -- "$f.hyprbro-new.$$" "$f"
        fi
    else
        printf '\n[plugins]\nenabled = [ "%s" ]\n' "$TS_ID" >>"$f"
    fi
    grep -q "\"$TS_ID\"" "$f"
}

# ts_disable_offline: undo ts_enable_offline while Noctalia is NOT running. The file we created ourselves
# (still exactly our one line) is removed; otherwise only our id leaves a single-line enabled = [ ... ].
ts_disable_offline() {
    local f="$TS_NOCT_STATE/settings.toml"
    [ -f "$f" ] || return 0
    if [ "$(cat -- "$f")" = "$(printf '[plugins]\nenabled = [ "%s" ]' "$TS_ID")" ]; then
        rm -f -- "$f"
        return 0
    fi
    grep -q "\"$TS_ID\"" "$f" || return 0
    sed -i -E '/^enabled[[:space:]]*=[[:space:]]*\[.*\]/ { s|"'"$TS_ID"'"[[:space:]]*,[[:space:]]*||; s|,[[:space:]]*"'"$TS_ID"'"||; s|"'"$TS_ID"'"|| }' "$f"
}
