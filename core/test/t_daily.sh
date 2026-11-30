#!/usr/bin/env bash
# shellcheck disable=SC2016,SC2034 # The fixture shell and test helper consume these values.
T_NAME=daily
. "$(dirname "$0")/lib.sh"
set -euo pipefail
t_world daily
lib="$HOME/.local/lib/hyprbro"
state="$XDG_STATE_HOME/hyprbro/workbench"
receipt="$state/verified.json"
t_fake_component alpha 10 noreg
cat >"$W/stubs/pacman" <<'STUB'
#!/usr/bin/env bash
if [[ "$*" == '-Q hyprland' ]]; then echo 'hyprland 0.57.2-1'; fi
STUB
cat >"$W/stubs/sudo" <<'STUB'
#!/usr/bin/env bash
echo 'unexpected sudo' >>"$CALLS"
exit 88
STUB
cat >"$R/alpha/hooks/install" <<'HOOK'
#!/usr/bin/env bash
set -euo pipefail
. "$HYPRBRO_ROOT/core/lib/hooks.sh"
bro_put_text "$HYPRBRO_CONFIG/alpha" <<<baseline
HOOK
g() { git -C "$R" -c user.name=Tester -c user.email=fixture@example.invalid "$@"; }
b() { env -u HYPRBRO_ROOT "$HOME/.local/bin/bro" "$@"; }
d() { "$R/bin/bro" daily "$@"; }
g init --quiet -b master
g add --all
g commit -qm baseline
base=$(g rev-parse HEAD)
"$R/bin/bro" install --only alpha --no-root --no-packages >"$W/install.log" 2>&1
d setup --scratch "$W/checks"
check 'managed checkout starts at the original release' test "$(git -C "$state/checkout" rev-parse HEAD)" = "$base"
check 'stable source configuration is absent' test ! -e "$XDG_CONFIG_HOME/hyprbro/updates/config.json"

sed -i 's/<<<baseline/<<<verified/' "$R/alpha/hooks/install"
g add alpha/hooks/install
g commit -qm candidate
candidate=$(g rev-parse HEAD)
check_not 'an unchecked commit cannot be applied' d promote
check 'unchecked promotion leaves the active release intact' test "$(readlink "$lib/release/current")" = "${base:0:12}"

# The outer run qualifies the real verifier. Seed an exact receipt here so the
# install regression does not recursively launch the entire suite.
verified() {
    python3 -I -B - "$R/core/lib" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import daily
config = daily.checkout_config()
identity = daily.identify(config)
daily.update.save(daily.VERIFIED, {**identity, "result": "passed"})
PY
}
verified
jq '.tree = "wrong"' "$receipt" >"$W/stale"
cp "$W/stale" "$receipt"
check_not 'a receipt for a different tree is refused' d promote
verified
verify_offer() {
    python3 -I -B - "$R/core/lib" <<'PY'
import os
import sys
from unittest.mock import patch

sys.path.insert(0, sys.argv[1])
import daily

config = daily.checkout_config()
identity = daily.identify(config)
commit = identity["commit"]
with patch.object(daily, "notify_promotion") as toast, patch.object(daily, "promote") as promote:
    with patch.dict(os.environ, {"HYPRBRO_NO_LIVE": "1"}):
        daily.offer_promotion(config, identity)
    toast.assert_not_called()
    with patch.dict(os.environ, {"HYPRBRO_NO_LIVE": "0"}):
        daily.offer_promotion(config, {**identity, "tree": "unchecked"})
        toast.assert_not_called()
        toast.return_value = None
        daily.offer_promotion(config, identity)
        assert not daily.OFFERED.exists()
        toast.return_value = False
        daily.offer_promotion(config, identity)
        assert daily.update.read(daily.OFFERED, {}) == identity
        daily.offer_promotion(config, identity)
        assert toast.call_count == 2
        promote.assert_not_called()
        daily.OFFERED.unlink()
        toast.return_value = True
        daily.offer_promotion(config, identity)
        promote.assert_called_once_with(config, commit)
    daily.OFFERED.unlink()
PY
}
check 'desktop offer is silent without an action, and approval selects only the verified commit' verify_offer
printf 'uncommitted user work\n' >"$R/notes.txt"
cp "$R/notes.txt" "$W/expected"
d promote >"$W/promote.log" 2>&1 || { cat "$W/promote.log"; exit 1; }
check 'published candidate owner hook applied' contains "$XDG_CONFIG_HOME/hyprbro/alpha" '^verified$'
check 'managed checkout advances to the verified commit' test "$(git -C "$state/checkout" rev-parse HEAD)" = "$candidate"
check 'workbench branch stays on master' test "$(g symbolic-ref --short HEAD)" = master
check 'workbench dirty file remains byte-identical' cmp "$R/notes.txt" "$W/expected"
check 'bro dev still reports the real workbench' bash -c 'env -u HYPRBRO_ROOT "$1" dev | grep -F "$2"' _ "$HOME/.local/bin/bro" "$R"
check_not 'the public updater refuses a workbench desktop' b update undo

updates="$XDG_STATE_HOME/hyprbro/updates/releases.json"
cp "$updates" "$W/previous-update-record"
jq '.pending = {"user_only": true}' "$updates" >"$W/interrupted"
cp "$W/interrupted" "$updates"
check_not 'the public updater refuses to recover a private transaction' b update undo
check 'public undo cannot detach the workbench during private recovery' test "$(g symbolic-ref --short HEAD)" = master
cp "$W/previous-update-record" "$updates"

printf 'bro_put_text "$HYPRBRO_CONFIG/from-failed-promotion" <<<extra\nexit 19\n' >>"$R/alpha/hooks/install"
g add alpha/hooks/install
g commit -qm broken
check_not 'new head needs a fresh check' d promote
verified
check_not 'an install hook failure is reported' d promote
check 'failed install restores previous owner settings' contains "$XDG_CONFIG_HOME/hyprbro/alpha" '^verified$'
check 'failed install removes newly introduced managed files' test ! -e "$XDG_CONFIG_HOME/hyprbro/from-failed-promotion"
check 'failed install restores the managed checkout' test "$(git -C "$state/checkout" rev-parse HEAD)" = "$candidate"

d undo >"$W/undo.log" 2>&1 || { cat "$W/undo.log"; exit 1; }
check 'undo reinstalls the baseline settings' contains "$XDG_CONFIG_HOME/hyprbro/alpha" '^baseline$'
check 'undo returns the managed checkout to the baseline' test "$(git -C "$state/checkout" rev-parse HEAD)" = "$base"
check_not 'private promotions and undo never call sudo' contains "$CALLS" 'unexpected sudo'
t_done
