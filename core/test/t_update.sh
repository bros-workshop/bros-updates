#!/usr/bin/env bash
T_NAME=update
. "$(dirname "$0")/lib.sh"
set -euo pipefail
t_world update
lib="$HOME/.local/lib/hyprbro"
status="$XDG_STATE_HOME/hyprbro/updates/status.json"
host="$W/host.git"
publisher="$W/publisher"
mkdir -p "$HOME/.ssh"
ssh-keygen -q -t ed25519 -N '' -f "$HOME/.ssh/release"
ssh-keygen -q -t ed25519 -N '' -f "$HOME/.ssh/forged"

cat >"$W/stubs/sudo" <<'STUB'
#!/usr/bin/env bash
printf 'sudo %s\n' "$*" >>"$CALLS"
if [[ "$*" == *"snapper --no-dbus"* ]]; then
    [[ ! -e "$HOME/snapshot-fails" ]] || exit 1
    echo 42
fi
STUB
cat >"$W/stubs/pacman" <<'STUB'
#!/usr/bin/env bash
case "$1 $2" in
    '-Q hyprland') echo 'hyprland 0.57.2-2' ;;
esac
STUB
cat >"$W/stubs/nmcli" <<'STUB'
#!/usr/bin/env bash
cat "$HOME/metered"
STUB
chmod +x "$W/stubs"/{sudo,pacman,nmcli}
check 'unconfigured check succeeds with setup help' bash -c '"$1" update check >"$2" && grep -q "bro update set-source" "$2"' _ "$R/bin/bro" "$W/unconfigured.log"
t_fake_component alpha 10 noreg
cat >"$R/alpha/hooks/install" <<'HOOK'
#!/usr/bin/env bash
set -euo pipefail
. "$HYPRBRO_ROOT/core/lib/hooks.sh"
bro_put_text "$HYPRBRO_CONFIG/alpha" <<<baseline
HOOK

g() { git -C "$R" -c user.name=Tester -c user.email=release@example.invalid "$@"; }
p() { git -C "$publisher" -c user.name=Tester -c user.email=release@example.invalid "$@"; }
# The isolated publisher is the baseline's trusted signer for this fixture.
read -r _type fixture_pub _comment <"$HOME/.ssh/release.pub"
printf 'bros namespaces="git" ssh-ed25519 %s\n' "$fixture_pub" >"$R/core/update/allowed_signers"
# The releases cut below must stay ahead of this fixture, independent of the source VERSION.
printf '2026.11.0 Fixture\n' >"$R/VERSION"
g init -q -b main
g add bin core hypr pacer fluid alpha VERSION
g commit -qm baseline
base=$(g rev-parse HEAD)
g clone --quiet --bare "$R" "$host"
g clone --quiet "$host" "$publisher"
"$R/bin/bro" install --only alpha --no-packages --no-root --update-source "$host" >"$W/install.log" 2>&1
b() { env -u HYPRBRO_ROOT "$HOME/.local/bin/bro" "$@"; }
u() { b update "$@"; }

check 'installer persisted the update source' contains "$XDG_CONFIG_HOME/hyprbro/updates/config.json" "$host"
u set-source "$host"
check 'stable is the default' test "$(u channel)" = stable
check 'source appears in about JSON' bash -c 'echo "$1" | jq -e --arg src "$2" ".updates.source == \$src"' _ "$(b about --json)" "$host"
u trust "$HOME/.ssh/release.pub"
fingerprint=$(ssh-keygen -lf "$HOME/.ssh/release.pub" | awk '{print $2}')
check 'status reports the trusted signer fingerprint and installed version' jq -e \
    --arg fp "$fingerprint" --arg ver "v$(awk 'NR == 1 {print $1}' "$R/VERSION")" \
    '.update.trust == $fp and .update.version == $ver' < <(u status --json)
check_not 'a different trust key cannot overwrite the anchor' u trust "$HOME/.ssh/forged.pub"
check_not 'HTTPS credentials in the source are refused' u set-source https://token@example.invalid/repo
check 'source is still unchanged after rejection' contains "$XDG_CONFIG_HOME/hyprbro/updates/config.json" "$host"

check 'empty stable channel is a successful check' u check
check 'Studio explains the empty channel with no error or update badge' jq -e \
    '.error == null and .available == false and .checked_at != null and (.update.result | contains("published yet"))' < <(u status --json)
check_not 'an explicit missing release still fails' u --to v2026.11.1

baseline_tag="v$(awk 'NR == 1 {print $1}' "$R/VERSION")"
p -c gpg.format=ssh -c "user.signingkey=$HOME/.ssh/release" tag -s -m Baseline "$baseline_tag"
p push -q origin "refs/tags/$baseline_tag"
g fetch -q "$host" "refs/tags/$baseline_tag:refs/tags/$baseline_tag"
mkdir "$W/check-git"
cat >"$W/check-git/git" <<'STUB'
#!/usr/bin/env bash
if [[ " $* " == *" http.sslVerify=true "* ]]; then
    [[ ! -v GIT_SSL_NO_VERIFY && ! -v GIT_CONFIG_COUNT ]] || exit 78
    printf 'transport settings isolated\n' >>"$CALLS"
fi
exec /usr/bin/git "$@"
STUB
chmod +x "$W/check-git/git"
PATH="$W/check-git:$PATH" GIT_SSL_NO_VERIFY=false GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.sslVerify \
    GIT_CONFIG_VALUE_0=false GIT_TRACE_PACKET="$W/baseline-packets.log" u check >"$W/baseline-check.log"
check 'Git transport does not inherit overrides that disable HTTPS verification' contains "$CALLS" 'transport settings isolated'
check 'the advertised local tag verifies without requesting release objects' contains "$W/baseline-check.log" 'up to date'
check_not 'the current tag check does not download a pack' contains "$W/baseline-packets.log" 'fetch> want '
check 'applying the current tag does not import a candidate into the checkout' bash -c \
    '"$1" update && ! git -C "$2" show-ref --verify --quiet refs/hyprbro/candidate' _ "$HOME/.local/bin/bro" "$R"

cut_release() {
    local version="$1" key="$2" behavior="$3"
    printf '%s Full Send\n' "$version" >"$publisher/VERSION"
    sed -i "s/<<<.*/<<<$behavior/" "$publisher/alpha/hooks/install"
    if [ "$behavior" = broken ]; then
        cat >>"$publisher/alpha/hooks/install" <<'HOOK'
bro_put_text "$HYPRBRO_CONFIG/new-in-failed-update" <<<temporary
exit 19
HOOK
    fi
    p add VERSION alpha/hooks/install
    p commit -qm "BrOS $version"
    if [ "$key" = unsigned ]; then
        p tag -a -m "Unsigned release" "v$version"
    elif [ "$key" = lightweight ]; then
        p tag "v$version"
    else
        p -c gpg.format=ssh -c "user.signingkey=$HOME/.ssh/$key" tag -s -m "A fix for Oz in $version" "v$version"
    fi
    p push -q --atomic origin main "refs/tags/v$version"
}

cut_release 2026.11.1 release fixed
good=$(p rev-parse HEAD)
private=$(g commit-tree 'HEAD^{tree}' -m 'Private, unrelated work')
g update-ref refs/heads/private "$private"
GIT_TRACE_PACKET="$W/update-packets.log" u check >"$W/check.log"
check 'the fetch advertises the signed, public installed base' contains "$W/update-packets.log" "fetch> have $base"
check_not 'the fetch does not advertise private branches' contains "$W/update-packets.log" "fetch> have $private"
check 'notes are displayed from the verified tag' contains "$W/check.log" 'A fix for Oz'
check 'availability cache is ready for a badge' jq -e '.available and .tag == "v2026.11.1"' "$status"
check 'Updates page shows the checked tag and its release summary' jq -e \
    '.update.result == "Update available (v2026.11.1)" and .update.summary == "A fix for Oz in 2026.11.1"' < <(u status --json)
check 'check does not change HEAD' test "$(g rev-parse HEAD)" = "$base"
touch "$HOME/snapshot-fails"
check_not 'snapshot failure prevents install' u
check 'snapshot failure retains checkout and link' test "$(g rev-parse HEAD):$(readlink "$lib/release/current")" = "$base:${base:0:12}"
rm "$HOME/snapshot-fails"
u >"$W/apply.log" 2>&1 || { cat "$W/apply.log"; exit 1; }
check 'apply selects signed commit and flips stable link' test "$(g rev-parse HEAD):$(readlink "$lib/release/current")" = "$good:$good"
check 'installed files came from the new release' contains "$XDG_CONFIG_HOME/hyprbro/alpha" '^fixed$'
check 'record contains old commit and new release' jq -e --arg old "$base" '.current.tag == "v2026.11.1" and .previous.commit == $old' "${status%/*}/releases.json"
check 'snapshot used Snapper root' contains "$CALLS" 'snapper --no-dbus -c root create'
u >"$W/repeat.log"
check 'repeat is idempotent' contains "$W/repeat.log" 'up to date'

cut_release 2026.11.2 release broken
check_not 'failed install is reported' u
check 'failed install flips back and restores checkout' test "$(g rev-parse HEAD):$(readlink "$lib/release/current")" = "$good:$good"
check 'failed install removes newly managed files' test ! -e "$XDG_CONFIG_HOME/hyprbro/new-in-failed-update"
check 'failed install reinstalled previous files' contains "$XDG_CONFIG_HOME/hyprbro/alpha" '^fixed$'
check 'rollback cleared recovery journal' jq -e 'has("pending") | not' "${status%/*}/releases.json"
sed -i '/new-in-failed-update/d; /exit 19/d' "$publisher/alpha/hooks/install"
cut_release 2026.11.3 unsigned unsigned
check_not 'unsigned annotated tag refuses update' u
cut_release 2026.11.4 forged forged
check_not 'forged signature refuses update' u
cut_release 2026.11.5 lightweight lightweight
check_not 'lightweight tag refuses update' u
p push -q origin refs/tags/v2026.11.1:refs/tags/v2026.11.6
check_not 'a valid signature under a different tag name is refused' u
check 'rejected releases leave checkout and active snapshot alone' test "$(g rev-parse HEAD):$(readlink "$lib/release/current")" = "$good:$good"

u undo >"$W/undo.log" 2>&1 || { cat "$W/undo.log"; exit 1; }
check 'undo reinstalls the previous checkout' test "$(g rev-parse HEAD)" = "$base"
check 'undo reapplies the previous installed files' contains "$XDG_CONFIG_HOME/hyprbro/alpha" '^baseline$'
u --to v2026.11.1 >"$W/explicit.log" 2>&1 || { cat "$W/explicit.log"; exit 1; }
check 'explicit signed target bypasses newer unusable tags' test "$(g rev-parse HEAD)" = "$good"

sed -i 's/^hyprland .*hold/hyprland 0.58.1 hold/' "$publisher/core/pin/versions.lock"
p add core/pin/versions.lock
p commit -qm 'Require a different Hyprland'
cut_release 2026.11.7 release incompatible
u >"$W/guard.log" 2>&1 && no 'Hyprland guard should fail'
check 'guard explains supported Hyprland' contains "$W/guard.log" 'supports Hyprland 0.58.1'
check 'guard protects release and checkout' test "$(g rev-parse HEAD)" = "$good"

sed -i 's/^hyprland .*hold/hyprland 0.57.2 hold/' "$publisher/core/pin/versions.lock"
read -r _type forged_pub _comment <"$HOME/.ssh/forged.pub"
printf 'bros namespaces="git" ssh-ed25519 %s\n' "$forged_pub" >"$publisher/core/update/allowed_signers"
p add core/pin/versions.lock core/update/allowed_signers
p commit -qm 'Prepare an edge-only fix'
p push -q origin main
edge=$(p rev-parse HEAD)
u channel edge
u >"$W/edge.log" 2>&1 || { cat "$W/edge.log"; exit 1; }
check 'edge follows the default branch, including untagged commits' test "$(g rev-parse HEAD)" = "$edge"
u channel stable
trust_file="$XDG_CONFIG_HOME/hyprbro/updates/allowed_signers"
mv "$trust_file" "$trust_file.saved"
check_not 'stable cannot check after the pinned key is lost' u check
check 'an edge release cannot silently seed a replacement key' test ! -e "$trust_file"
mv "$trust_file.saved" "$trust_file"
u --to v2026.11.1 >"$W/stable.log" 2>&1 || { cat "$W/stable.log"; exit 1; }
check 'return to a signed stable release explicitly' test "$(g rev-parse HEAD)" = "$good"
check_not 'stable undo refuses an unsigned edge commit' u undo

cat >"$publisher/core/libexec/bro-release" <<'HOOK'
#!/usr/bin/env bash
echo 'Simulated post-switch restart failure' >&2
exit 42
HOOK
p add core/libexec/bro-release
p commit -qm 'Make the post-switch service restart fail'
cut_release 2026.11.8 release post-switch-failure
"$R/bin/bro" update >"$W/post-switch.log" 2>&1 && no 'post-switch failure should be reported'
check 'failure occurred after the first release switch' contains "$W/post-switch.log" 'Simulated post-switch restart failure'
check 'post-switch failure restored link and checkout from a repo invocation' test "$(g rev-parse HEAD):$(readlink "$lib/release/current")" = "$good:$good"
check 'post-switch failure restored previous files' contains "$XDG_CONFIG_HOME/hyprbro/alpha" '^fixed$'

u auto on
echo yes >"$HOME/metered"
u daily
check 'metered daily check skips network' test ! -e "${status%/*}/last-attempt.json"
echo no >"$HOME/metered"
u daily
check 'daily check records its attempt' test -f "${status%/*}/last-attempt.json"
mv "$host" "$host.offline"
u daily
check 'second daily attempt is skipped' jq -e '.error == null' "$status"
u check >"$W/offline.log" 2>&1 && no 'offline check should fail'
check 'offline check identifies release list discovery' contains "$W/offline.log" 'Checking the release list failed'
check 'offline retains checkout' test "$(g rev-parse HEAD)" = "$good"
u auto off
t_done
