#!/usr/bin/env bash
. "$(dirname "$0")/../../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# core/test/quiet/session.sh OUT_DIR — the quiet-session proof: a fresh BrOS desktop sends nothing it was not asked to.
#
# Run from the worktree, through the lanes' nested-session wrapper (it needs a parent Wayland display, like every
# nested-Hyprland bed on Hyprland 0.57.2):
#   nice -n 15 ionice -c3 tools/testguard run bash core/test/quiet/session.sh OUT_DIR
# It starts and idles without the lanes' nested lock (manager ruling, 2026-12-13) and takes the lock through
# nested-run only for the three-minute panel tour (core/test/quiet/tour.sh).
# Environment: QUIET_IDLE (seconds idle after the bar is up, default 600), QUIET_NOCTALIA_BIN (default: noctalia on PATH),
# QUIET_OFFLINE=1 (turn on the shell's offline mode: then nothing at all may be attempted, git included).
#
# What it starts, all inside core/test/quiet/netjail.sh (no route to any network; every attempt recorded):
#   a private, empty system bus and a private session bus; a nested Hyprland whose window output is disabled; the
#   shell with exactly the configuration a fresh BrOS install leaves (core/base/noctalia/config.toml, the Top Shelf
#   install, the erase installer's bros-welcome.toml layer). Nothing from the real home is read.
# Then: idle QUIET_IDLE seconds (nothing clicks, nothing is captured), then open every shell panel, every
# control-center tab, Settings, and every Top Shelf panel.
# Then core/test/quiet/judge.py compares what was attempted with core/test/quiet/allowed.json. Exit 0 only if the
# record holds nothing else.
{
set -uo pipefail
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)
HERE=$REPO/core/test/quiet
OUT=${1:?usage: session.sh OUT_DIR}
mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
[ -n "${HYPRBRO_TEST_SANDBOX:-}" ] && [ -n "${HYPRBRO_TEST_RUNTIME:-}" ] || { echo "quiet: not under tools/testguard run" >&2; exit 3; }
RT=${XDG_RUNTIME_DIR:?}
[ "$(realpath -m "$RT")" = "$(realpath -m "$HYPRBRO_TEST_RUNTIME")" ] || { echo "quiet: XDG_RUNTIME_DIR is not the guarded runtime dir" >&2; exit 3; }
case $(realpath -m "$RT") in /run/user/*|/run/dbus*) echo "quiet: runtime dir must not be under /run/user" >&2; exit 3 ;; esac

if [ -z "${QUIET_SESSION_INNER:-}" ]; then
    PARENT=${WAYLAND_DISPLAY:-}
    case $PARENT in /*) ;; ?*) PARENT=/run/user/$(id -u)/$PARENT ;; esac
    [ -S "$PARENT" ] || { echo "quiet: no parent Wayland socket ($PARENT)" >&2; exit 64; }
    rm -f -- "$OUT/net.jsonl" "$OUT/selftest.jsonl" "$OUT/nft-seen.txt" "$OUT/phases.txt" "$OUT/summary.txt" "$OUT/verdict.txt"
    : > "$RT/parent-wayland"
    QUIET_BIND="$PARENT:$RT/parent-wayland" QUIET_MASK_DEVICES=1 \
        bash "$HERE/netjail.sh" "$OUT" env QUIET_SESSION_INNER=1 bash "${BASH_SOURCE[0]}" "$OUT"
    rc=$?
    [ "$rc" = 0 ] || { echo "quiet: the session did not complete (rc=$rc); see $OUT/summary.txt" >&2; exit "$rc"; }
    python3 -I "$HERE/judge.py" --record "$OUT/net.jsonl" --nft "$OUT/nft-seen.txt" --phases "$OUT/phases.txt" \
        --allowed "$HERE/allowed.json" --scope session | tee "$OUT/verdict.txt"
    exit "${PIPESTATUS[0]}"
fi

# ================================================================ inside the jail, as our own uid
for f in wayland-0 wayland-1 pipewire-0 bus; do [ ! -e "/run/user/$(id -u)/$f" ] || { echo "quiet: host /run/user/$f visible" >&2; exit 3; }; done
[ ! -e /run/dbus/system_bus_socket ] || { echo "quiet: host system bus visible" >&2; exit 3; }
for tool in dbus-daemon dbus-run-session Hyprland hyprctl jq python3; do command -v "$tool" >/dev/null || { echo "quiet: missing $tool" >&2; exit 64; }; done

WORK=$HYPRBRO_TEST_SANDBOX/quiet
SB=$WORK/home
LOGS=$OUT/logs
rm -rf -- "${WORK:?}" "${LOGS:?}"
mkdir -p "$SB"/.config/noctalia "$SB"/.local/share/noctalia/plugins "$SB"/.local/state/noctalia "$SB"/.local/state/hyprbro "$SB"/.cache "$LOGS"
chmod 700 "$WORK"
SUMMARY=$OUT/summary.txt; : > "$SUMMARY"
PHASES=$OUT/phases.txt; : > "$PHASES"
S() { printf '%s\n' "$*" | tee -a "$SUMMARY" >&2; }
phase() { printf '%s %s\n' "$(date +%s.%N | cut -c1-14)" "$1" >> "$PHASES"; S "[$(date +%T)] phase: $1"; }
fail() { S "FAIL: $*"; exit 1; }
waitfor() { local n=$(( $1 * 10 )) i; shift; for ((i = 0; i < n; i++)); do "$@" && return 0; sleep 0.1; done; return 1; }
PIDS=() NPID="" HPID="" SIG="" WL=""
cleanup() {
    trap - EXIT INT TERM
    set +e
    [ -f "$SB/.cache/noctalia/noctalia.log" ] && cp -f "$SB/.cache/noctalia/noctalia.log" "$LOGS/noctalia.log"
    [ -n "$NPID" ] && kill -TERM -- "-$NPID" 2>/dev/null
    sleep 1
    [ -n "$HPID" ] && [ -n "$SIG" ] && XDG_RUNTIME_DIR="$RT" timeout 3 hyprctl -i "$SIG" dispatch 'hl.dsp.exit()' >/dev/null 2>&1
    local i; for ((i = ${#PIDS[@]} - 1; i >= 0; i--)); do kill -TERM -- "-${PIDS[i]}" 2>/dev/null || kill -TERM "${PIDS[i]}" 2>/dev/null; done
    sleep 1
    for ((i = ${#PIDS[@]} - 1; i >= 0; i--)); do kill -KILL -- "-${PIDS[i]}" 2>/dev/null; done
    return 0
}
trap cleanup EXIT INT TERM
launch() { local name=$1; local -n envref=$2; shift 2
    setsid env -i "${envref[@]}" nice -n 10 "$@" > "$LOGS/$name.log" 2>&1 < /dev/null &
    PIDS+=("$!"); LAST_PID=$!; }

NOCT_BIN=${QUIET_NOCTALIA_BIN:-$(PATH=/usr/local/bin:/usr/bin:/bin command -v noctalia)}
S "== quiet session $(date '+%F %T') repo=$(git -C "$REPO" rev-parse --short HEAD 2>/dev/null || echo '?') shell=$NOCT_BIN sha256=$(sha256sum "$(readlink -f "$NOCT_BIN")" | cut -c1-16)"
S "jail: $(tr '\n' ' ' < "$OUT/jail.txt")"

# ---------------------------------------------------------------- fresh-install configuration (no test-only switches)
CFG=$SB/.config/noctalia
install -m 0644 "$REPO/core/base/noctalia/config.toml" "$CFG/config.toml"                        # core/hooks/install
printf '[shell]\nsetup_wizard_enabled = false\ntelemetry_enabled = false\n' > "$CFG/bros-welcome.toml"  # installer/erase/apply.py
: > "$SB/.local/state/noctalia/.setup-complete"
TSP=$SB/.local/share/noctalia/plugins/topshelf
while IFS= read -r -d '' src; do install -D -m 0644 "$src" "$TSP/${src#"$REPO/topshelf/plugin/"}"; done \
    < <(find "$REPO/topshelf/plugin" -type f \( -name '*.luau' -o -name '*.toml' -o -name '*.json' -o -name '*.md' -o -name '*.png' -o -name '*.jpg' -o -name '*.py' \) -not -path '*/__pycache__/*' -print0 | sort -z)
printf '[plugins]\nenabled = [ "hyprbro/topshelf" ]\n' > "$SB/.local/state/noctalia/settings.toml"   # topshelf ts_enable_offline
python3 -I "$REPO/topshelf/tools/gen-noctalia.py" --deck "$REPO/longboard/decks/golden-era/deck.json" --send full-send \
    --rig "$REPO/topshelf/test/fixtures/rig-testbed.json" --base "$CFG" --state-dir "$SB/.local/state/hyprbro" \
    > "$CFG/topshelf.toml" || fail "gen-noctalia.py failed"
# bed-only: the polkit agent would register on the (empty, private) system bus; keys in a file, not a keyring daemon
printf '[shell]\npolkit_agent = false\n\n[storage]\nkey_source = "file"\nkey_file = "%s"\n' "$SB/.local/state/noctalia/storage.key" > "$CFG/zz-bed.toml"
if [ "${QUIET_OFFLINE:-0}" = 1 ]; then   # the shell's own offline switch must stop everything, git included
    printf '[shell]\noffline_mode = true\n' > "$CFG/zz-offline.toml"
    S "config: as a fresh install + zz-bed.toml (polkit off, file keys) + zz-offline.toml (offline_mode = true)"
else
    S "config: core/base/noctalia/config.toml + bros-welcome.toml + topshelf.toml (golden-era, full-send) + zz-bed.toml (polkit off, file keys); NOT offline mode"
fi

# ---------------------------------------------------------------- private buses
BASE_ENV=(PATH=/usr/local/bin:/usr/bin:/bin LANG="${LANG:-C.UTF-8}" HOME="$SB" USER="${USER:-bro}"
    XDG_CONFIG_HOME="$SB/.config" XDG_DATA_HOME="$SB/.local/share" XDG_STATE_HOME="$SB/.local/state"
    XDG_CACHE_HOME="$SB/.cache" XDG_RUNTIME_DIR="$RT" XDG_DATA_DIRS=/usr/local/share:/usr/share)
busfile=$WORK/bus.addr
setsid dbus-run-session -- sh -c 'printf %s "$DBUS_SESSION_BUS_ADDRESS" > "$1"; exec sleep infinity' _ "$busfile" > "$LOGS/dbus.log" 2>&1 < /dev/null &
PIDS+=("$!")
waitfor 20 test -s "$busfile" || fail "private session bus did not come up"
BUS=$(cat "$busfile")
SYSBUS_SOCK=$RT/system_bus_socket
cat > "$WORK/system-bus.conf" <<CONF
<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN" "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig><type>system</type><listen>unix:path=$SYSBUS_SOCK</listen><auth>EXTERNAL</auth>
<policy context="default"><allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/><allow user="*"/></policy></busconfig>
CONF
setsid env -i PATH=/usr/bin:/bin dbus-daemon --config-file="$WORK/system-bus.conf" --nofork --nopidfile > "$LOGS/system-bus.log" 2>&1 < /dev/null &
PIDS+=("$!")
waitfor 15 test -S "$SYSBUS_SOCK" || fail "private system bus did not come up"
BASE_ENV+=(DBUS_SYSTEM_BUS_ADDRESS="unix:path=$SYSBUS_SOCK")

# ---------------------------------------------------------------- nested Hyprland (window output disabled before it draws)
sed -E 's|^hl\.monitor\(\{ output = "WAYLAND-1".*$|hl.monitor({ output = "WAYLAND-1", disabled = true })|' \
    "$REPO/topshelf/test/nested.lua" > "$WORK/nested-hidden.lua"
grep -q 'output = "WAYLAND-1", disabled = true' "$WORK/nested-hidden.lua" || fail "could not disable WAYLAND-1 in the nested config"
HYP_ENV=("${BASE_ENV[@]}" DBUS_SESSION_BUS_ADDRESS="$BUS" HYPRLAND_NO_SD_VARS=1 HYPRLAND_NO_SD_TARGET=1 WAYLAND_DISPLAY="$RT/parent-wayland")
phase compositor-start
launch hyprland HYP_ENV Hyprland -c "$WORK/nested-hidden.lua"
HPID=$LAST_PID
for _ in $(seq 300); do
    for d in "$RT"/hypr/*/; do
        [ -r "$d/hyprland.lock" ] || continue
        { read -r lpid; read -r lwl; } < "$d/hyprland.lock" 2>/dev/null || continue
        [ "${lpid:-}" = "$HPID" ] && [ -n "${lwl:-}" ] && { SIG=$(basename "$d"); WL=$lwl; }
    done
    [ -n "$SIG" ] && break
    kill -0 "$HPID" 2>/dev/null || fail "nested Hyprland died: $(tail -5 "$LOGS/hyprland.log")"
    sleep 0.1
done
[ -n "$SIG" ] || fail "nested Hyprland instance never appeared"
nested_ctl() { XDG_RUNTIME_DIR="$RT" hyprctl -i "$SIG" "$@"; }
for _ in $(seq 100); do nested_ctl monitors 2>/dev/null | grep -q '^Monitor' && break; sleep 0.1; done
nested_ctl output create headless QUIET-1 >/dev/null
SESS_ENV=("${BASE_ENV[@]}" DBUS_SESSION_BUS_ADDRESS="$BUS" XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=Hyprland
    WAYLAND_DISPLAY="$WL" HYPRLAND_INSTANCE_SIGNATURE="$SIG")
senv() { env -i "${SESS_ENV[@]}" "$@"; }

# ---------------------------------------------------------------- the shell
phase shell-start
launch noctalia SESS_ENV "$NOCT_BIN"
NPID=$LAST_PID
bar_layer() { nested_ctl -j layers 2>/dev/null | jq -e '[.. | objects | select(has("namespace")) | select(.namespace | startswith("noctalia-bar"))] | length > 0' >/dev/null 2>&1; }
waitfor 180 bar_layer || fail "no bar on the nested compositor after 180 s (see logs/noctalia.log)"
phase bar-up
IDLE=${QUIET_IDLE:-600}
S "idling $IDLE s"
sleep "$IDLE"
kill -0 "$NPID" 2>/dev/null || fail "the shell exited during the idle period"

# ---------------------------------------------------------------- the tour: every panel, one at a time
# The idle above holds no lock (manager, 2026-12-13: a mostly idle session must not hold the lanes' nested lock);
# the short tour does, through the lanes' wrapper when it exists (QUIET_TOUR_WRAPPER= runs it directly).
ENVF=$WORK/session.env
printf '%s\n' "${SESS_ENV[@]}" > "$ENVF"
WRAP=${QUIET_TOUR_WRAPPER-}
if [ -n "$WRAP" ] && [ -x "$WRAP" ]; then
    S "tour: taking the nested lock through $WRAP"
    "$WRAP" --limit 300 -- bash "$HERE/tour.sh" "$OUT" "$ENVF" "$NOCT_BIN" >> "$LOGS/tour.log" 2>&1
    rc=$?
    [ "$rc" = 0 ] || fail "the panel tour did not run (wrapper exit $rc; see logs/tour.log)"
else
    bash "$HERE/tour.sh" "$OUT" "$ENVF" "$NOCT_BIN" || fail "the panel tour failed"
fi
sleep 20
phase end
kill -0 "$NPID" 2>/dev/null && S "shell still running at the end" || S "warning: the shell exited before the end"
exit 0
}
