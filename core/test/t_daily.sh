#!/usr/bin/env bash
# shellcheck disable=SC2016,SC2034 # The fixture shell and test helper consume these values.
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
T_NAME=daily
. "$(dirname "$0")/lib.sh"
set -euo pipefail
t_world daily
python3 -IB - "$R/core/lib" <<'PYTEST'
import sys
sys.path.insert(0, sys.argv[1])
from root_guard import persistent_root
def allowed(fs, subvol, mode="rw"):
    return persistent_root(f"1 0 0:1 {subvol} / {mode} - {fs} root rw", "0 0 4294967295")
assert allowed("btrfs", "/@")
assert allowed("ext4", "/")
assert not allowed("overlay", "/")
assert not allowed("btrfs", "/@/.snapshots/61/snapshot")
assert not allowed("btrfs", "/@", "ro")
PYTEST
lib="$HOME/.local/lib/hyprbro"
state="$XDG_STATE_HOME/hyprbro/workbench"
receipt="$state/verified.json"
t_fake_component alpha 10 noreg
cat >"$W/stubs/pacman" <<'STUB'
#!/usr/bin/env bash
if [[ $1 == -T && " $* " == *" ipp-usb "* ]]; then
    echo ipp-usb
    if [[ ${MISSING_DESKTOP:-0} == 1 ]]; then echo gtk4; fi
    exit 127
fi
if [[ "$*" == '-Q hyprland' ]]; then echo 'hyprland 0.57.2-1'; fi
STUB
# The compositor is read through core/lib/roles.py from a fixture pacman database, not through pacman.
mkdir -p "$W/pacman-root/var/lib/pacman/local/hyprland-0.57.2-1"
printf '%%NAME%%\nhyprland\n\n%%VERSION%%\n0.57.2-1\n' >"$W/pacman-root/var/lib/pacman/local/hyprland-0.57.2-1/desc"
mkdir -p "$W/pacman-house/var/lib/pacman/local/bros-halfpipe-0.57.2-1"
printf '%%NAME%%\nbros-halfpipe\n\n%%VERSION%%\n0.57.2-1\n\n%%PROVIDES%%\nhyprland=0.57.2-2\n' >"$W/pacman-house/var/lib/pacman/local/bros-halfpipe-0.57.2-1/desc"
export HYPRBRO_PACMAN_ROOT="$W/pacman-root"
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
checks="$W/task/checks"
d setup --scratch "$checks"
check 'managed checkout starts at the original release' test "$(git -C "$state/checkout" rev-parse HEAD)" = "$base"
ident() { # compositor field of daily's identity, under a given fixture pacman root
    HYPRBRO_PACMAN_ROOT="$1" python3 -I -B - "$R/core/lib" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import daily
print(daily.identify(daily.checkout_config())["hyprland"])
PY
}
check 'stable source configuration is absent' test ! -e "$XDG_CONFIG_HOME/hyprbro/updates/config.json"

sed -i 's/<<<baseline/<<<verified/' "$R/alpha/hooks/install"
# Tiny versions of the three real selectors. The candidate's launcher is
# deliberately unusable. The running controller must supply the trusted one.
mkdir -p "$R/tools" "$R/alpha/bin" "$R/studio/test"
cp "$REPO/tools/testguard.sh" "$REPO/tools/testguard_check.py" "$R/tools/"
printf '#!/usr/bin/env bash\nexit 97\n' >"$R/tools/testguard"
cat >"$R/core/test/run.sh" <<'DAILY_CORE'
#!/usr/bin/env bash
. tools/testguard.sh
set -euo pipefail
test -z "$(git status --porcelain)"
test ! -e .git/objects/info/alternates
test ! -e dirty-workbench
git archive HEAD^ alpha/hooks/install | tar -xO | grep -q baseline
grep -q verified alpha/hooks/install
python3 -IB -c 'import os; assert os.statvfs(".git").f_flag & os.ST_RDONLY'
printf 'checked %s after %s in %s\n' "$(git rev-parse HEAD)" "$(git rev-parse HEAD^)" "$HYPRBRO_TEST_SANDBOX"
touch disposable-build
DAILY_CORE
cat >"$R/alpha/bin/bro-lingo" <<'DAILY_LINGO'
#!/usr/bin/env bash
. tools/testguard.sh
test "$1" = check && test ! -e disposable-build
DAILY_LINGO
cat >"$R/studio/test/test_model.py" <<'DAILY_STUDIO'
import sys
sys.path.insert(0, "tools")
import testguard_check
testguard_check.guard()
print("guarded studio")
DAILY_STUDIO
chmod +x "$R/tools/testguard" "$R/alpha/bin/bro-lingo"
for component in bigbro pad; do
    t_fake_component "$component" 60 noreg
    rm "$R/$component/hooks/install-root"
done
mkdir -p "$XDG_STATE_HOME/hyprbro/removed"
touch "$XDG_STATE_HOME/hyprbro/removed/pad"
g add bigbro pad alpha/hooks/install alpha/bin/bro-lingo core/test/run.sh studio/test/test_model.py tools
g commit -qm candidate
candidate=$(g rev-parse HEAD)
check_not 'an unchecked commit cannot be applied' d promote
check 'unchecked promotion leaves the active release intact' test "$(readlink "$lib/release/current")" = "${base:0:12}"

check 'daily records the stock compositor package and version' test "$(ident "$W/pacman-root")" = 'hyprland 0.57.2-1'
check 'daily records a house compositor package and version' test "$(ident "$W/pacman-house")" = 'bros-halfpipe 0.57.2-1'
mkdir -p "$W/pacman-none/var/lib/pacman/local"
check_not 'daily refuses an identity when nothing provides the compositor' ident "$W/pacman-none"

cp "$REPO/tools/testguard" "$R/tools/testguard"
touch "$R/dirty-workbench"
chmod 0777 "$checks"
check_not 'daily refuses a shared scratch directory' d check --force "$candidate"
check 'unsafe checks create no log' test ! -e "$checks/check.log"
rmdir "$checks"
ln -s "$W/missing" "$checks"
check_not 'daily refuses a dangling scratch link' d check --force "$candidate"
check 'daily leaves the link destination missing' test ! -e "$W/missing"
unlink "$checks"
mkdir -m 700 "$checks"
ln -s "$W/missing-log" "$checks/check.log"
check_not 'daily refuses a redirected check log' d check --force "$candidate"
check 'daily leaves the redirected log untouched' test ! -e "$W/missing-log"
check 'unsafe checks leave no running receipt' test ! -e "$receipt"
unlink "$checks/check.log"
rmdir "$checks" "$W/task"
d check --force "$candidate" >"$W/check.log" 2>&1 || { cat "$W/check.log" "$checks/check.log"; exit 1; }
check 'daily reports a missing feature package' contains "$W/check.log" 'ipp-usb'
check 'daily offers the new component' contains "$W/check.log" 'New desktop components: bigbro$'
check 'daily recreates the task and scratch privately' test "$(stat -c %a "$W/task" "$checks" | paste -sd,)" = 700,700
check 'fresh guarded check sees the exact candidate and parent' contains "$checks/check.log" "checked $candidate after $base"
check_not 'daily never reuses the outer sandbox as its test home' contains "$checks/check.log" " in $HYPRBRO_TEST_SANDBOX$"
check 'the Studio fixture also ran inside its guard' contains "$checks/check.log" 'guarded studio'
check 'fresh checks record the tested commit' jq -e --arg commit "$candidate" '.result == "passed" and .commit == $commit' "$receipt"
check 'daily checks leave the managed desktop alone' test "$(git -C "$state/checkout" rev-parse HEAD)" = "$base"
check 'the workbench retains its uncommitted files' test -f "$R/dirty-workbench"
check 'no test file reaches the workbench' test ! -e "$R/disposable-build"

# Seed a receipt for the later fixture that intentionally breaks installation.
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
MISSING_DESKTOP=1 check_not 'a missing desktop dependency still blocks promotion' d promote
d promote >"$W/promote.log" 2>&1 || { cat "$W/promote.log"; exit 1; }
check 'the new component is installed' test -f "$XDG_STATE_HOME/hyprbro/installed/bigbro"
check 'a removed component stays off' test ! -e "$XDG_STATE_HOME/hyprbro/installed/pad"
check 'a previously skipped component stays off' test ! -e "$XDG_STATE_HOME/hyprbro/installed/fluid"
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
# The fixture expects the baseline as its parent. Only the earlier candidate fits.
check_not 'a failed selector cannot pass the new head' d check --force
check 'a failed selector records failure' jq -e '.result == "failed"' "$receipt"
d check --force "$candidate" >"$W/recheck.log" 2>&1 || { cat "$W/recheck.log" "$checks/check.log"; exit 1; }
check 'an explicit earlier commit keeps its own ancestry' contains "$checks/check.log" "checked $candidate after $base"
check_not 'verifying another commit does not authorize the new head' d promote
verified
check_not 'an install hook failure is reported' d promote
check 'failed install restores previous owner settings' contains "$XDG_CONFIG_HOME/hyprbro/alpha" '^verified$'
check 'failed install removes newly introduced managed files' test ! -e "$XDG_CONFIG_HOME/hyprbro/from-failed-promotion"
check 'failed install restores the managed checkout' test "$(git -C "$state/checkout" rev-parse HEAD)" = "$candidate"

cp "$updates" "$W/after-failure"
if d undo >"$W/refusal.log" 2>&1; then no 'plain undo consumed another desktop after a failed promotion'; else ok; fi
check 'plain undo explains how to select the retained commit' contains "$W/refusal.log" "bro dev daily undo --to $base"
check_not 'a shortened commit cannot select the prior desktop' d undo --to "${base:0:12}"
check_not 'the current commit cannot select the prior desktop' d undo --to "$candidate"
check_not 'the failed promotion cannot be selected' d undo --to "$(g rev-parse HEAD)"
check 'refused undo leaves the recorded desktop intact' cmp "$updates" "$W/after-failure"
check 'refused undo leaves the running desktop intact' contains "$XDG_CONFIG_HOME/hyprbro/alpha" '^verified$'
d undo --to "$base" >"$W/undo.log" 2>&1 || { cat "$W/undo.log"; exit 1; }
check_not 'undo cannot consume another desktop after the explicit return' d undo --to "$base"
check 'undo removes the new component' test ! -e "$XDG_STATE_HOME/hyprbro/installed/bigbro"
check 'undo reinstalls the baseline settings' contains "$XDG_CONFIG_HOME/hyprbro/alpha" '^baseline$'
check 'undo returns the managed checkout to the baseline' test "$(git -C "$state/checkout" rev-parse HEAD)" = "$base"
check_not 'private promotions and undo never call sudo' contains "$CALLS" 'unexpected sudo'
t_done
