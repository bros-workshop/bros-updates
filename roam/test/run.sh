#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
set -euo pipefail
comp=$(dirname "$(dirname "$(realpath "$0")")")
if [[ ${1:-} != --sandbox ]]; then
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    env -i HYPRBRO_TEST_SANDBOX=${HYPRBRO_TEST_SANDBOX-} HYPRBRO_TEST_RUNTIME=${HYPRBRO_TEST_RUNTIME-} XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR-} HOME="$tmp" PATH=/usr/bin:/bin TMPDIR="$tmp" HYPRBRO_ROOT="$(dirname "$comp")" HYPRBRO_NO_LIVE=1 \
        HYPRBRO_CONFIG="$tmp/.config/hyprbro" HYPRBRO_STATE="$tmp/.local/state/hyprbro" \
        XDG_CONFIG_HOME="$tmp/.config" XDG_DATA_HOME="$tmp/.local/share" XDG_CACHE_HOME="$tmp/.cache" XDG_STATE_HOME="$tmp/.local/state" "$0" --sandbox
    exit
fi
mkdir -p "$HYPRBRO_STATE/installed"
touch "$HYPRBRO_STATE/installed/roam"
python -B "$comp/test/check.py" idle > "$HOME/idle" &
pid=$!
trap 'kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true' EXIT
for ((i=0;i<100;i++)); do [[ -s $HOME/idle ]] && break; sleep .1; done
grep -qx quiet "$HOME/idle"
switches() { awk '/^voluntary_ctxt_switches:/ {print $2}' "/proc/$pid/status"; }
before=$(switches)
start=$SECONDS
python -B "$comp/test/check.py"
"$comp/test/root-sandbox.sh"
"$comp/hooks/install"
"$comp/hooks/send" locked-in
"$comp/hooks/deck"
"$comp/hooks/bail"
"$comp/hooks/unbail"
"$comp/hooks/doctor"
"$comp/bin/bro-roam" set cooldown 120
"$comp/bin/bro-roam" off
"$comp/bin/bro-roam" on
"$comp/hooks/install-root" --dry-run
"$comp/hooks/install" --uninstall
test ! -e "$XDG_CONFIG_HOME/systemd/user/hyprbro-roam.service"
remaining=$((61-SECONDS+start))
if ((remaining > 0)); then sleep "$remaining"; fi
[[ $(switches) == "$before" ]]
echo 'Quiet stub bus: zero voluntary wakes over 60 seconds.'
