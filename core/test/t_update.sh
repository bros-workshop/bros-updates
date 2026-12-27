#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
T_NAME=update
. "$(dirname "$0")/lib.sh"
set -euo pipefail
python3 -IB "$(dirname "$0")/test_update_snapshots.py"
python3 -IB "$(dirname "$0")/test_service_readiness.py"
python3 -IB "$(dirname "$0")/test_update_edge.py"
python3 -IB "$(dirname "$0")/test_fixed_release_update.py"
python3 -IB "$(dirname "$0")/test_update_undo.py"
python3 -IB "$(dirname "$0")/test_fixed_generation_protocol.py"
python3 -IB "$(dirname "$0")/test_promotion_recovery.py"
python3 -IB "$(dirname "$0")/test_follow_system.py"
python3 -IB "$(dirname "$0")/test_finish_update.py"
python3 -IB "$(dirname "$0")/test_update_notes.py"
python3 -IB "$(dirname "$0")/test_release_numbers.py"
python3 -IB "$(dirname "$0")/test_bounded_update_record.py"
python3 -IB "$(dirname "$0")/test_update_record_headroom.py"
python3 -IB "$(dirname "$0")/t_fixed_release_desktop.py"
python3 -IB "$(dirname "$0")/test_update_transport.py"
python3 -IB "$(dirname "$0")/test_update_media.py"
python3 -IB "$(dirname "$0")/t_whats_new.py"
python3 -IB "$(dirname "$0")/test_ship_release.py"
t_world update
# The synthetic publisher below cuts ordinary Stable releases, even when its
# source checkout already contains the first-freeze overlay.
rm -f -- "$R/core/update/fixed-release.json" "$R/core/update/fixed-release-predecessors.json" "$R/core/update/route.json"
rm -rf -- "$R/core/update/fixed-release-data"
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
    case "$6" in
        create)
            [[ ! -e "$HOME/snapshot-fails" ]] || exit 1
            printf pending >"$HOME/snapshot-state"
            echo 42 ;;
        modify) printf managed >"$HOME/snapshot-state" ;;
        --jsonout)
            if [[ -r "$HOME/snapshot-state" ]]; then
                printf '{"root":[{"number":42,"active":false,"default":false,"type":"single","user":"root","cleanup":"","description":"BrOS before update (v2026.11.1)","userdata":{"bros-update":"%s"},"read-only":true}]}\n'                     "$(cat "$HOME/snapshot-state")"
            else
                printf '{"root":[]}\n'
            fi ;;
    esac
fi
if [[ "$*" == *"core/lib/update_packages.py "* ]]; then
    [[ -s "${@: -3:1}/manifest.json" && -s "${@: -3:1}/bros-test-package.pkg.tar.zst.sig" && "${@: -1}" = 42 ]] || exit 1
    [[ ! -e "$HOME/package-fails" ]] || exit 1
    if [[ -e "$HOME/package-pause" ]]; then
        printf '%s\n' "$PPID" >"$HOME/package-updater-pid"
        while [[ -e "$HOME/package-pause" ]]; do sleep .05; done
    fi
    printf '1.0-1\n' >"$HOME/package-version"
fi
STUB
cat >"$W/stubs/pacman" <<'STUB'
#!/usr/bin/env bash
case "$1 $2" in
    '-Q hyprland') echo 'hyprland 0.57.2-2' ;;
    '-Q --') if [[ "$3" == bros-test-package && -s "$HOME/package-version" ]]; then
                 printf '%s %s\n' "$3" "$(cat "$HOME/package-version")"
             else exit 1; fi ;;
esac
STUB
cat >"$W/stubs/pacman-conf" <<'STUB'
#!/usr/bin/env bash
[[ "$1" == DBPath ]] || exit 1
echo "$HYPRBRO_PACMAN_ROOT/var/lib/pacman"
STUB
cat >"$W/stubs/nmcli" <<'STUB'
#!/usr/bin/env bash
cat "$HOME/metered"
STUB
chmod +x "$W/stubs"/{sudo,pacman,pacman-conf,nmcli}
# The compositor is read through core/lib/roles.py from a fixture pacman database, not through pacman.
pacman_entry() { # root name version [provides...]
    local d="$1/var/lib/pacman/local/$2-$3"; mkdir -p "$d"
    printf '%%NAME%%\n%s\n\n%%VERSION%%\n%s\n\n' "$2" "$3" >"$d/desc"
    if [[ $# -gt 3 ]]; then printf '%%PROVIDES%%\n' >>"$d/desc"; printf '%s\n' "${@:4}" >>"$d/desc"; fi
}
pacman_entry "$W/pacman-stock" hyprland 0.57.2-2
pacman_entry "$W/pacman-house" bros-halfpipe 0.57.2-1 hyprland=0.57.2-2
mkdir -p "$W/pacman-none/var/lib/pacman/local"
export HYPRBRO_PACMAN_ROOT="$W/pacman-stock"
check 'unconfigured check succeeds with setup help' bash -c '"$1" update check >"$2" && grep -q "bro set the update source" "$2"' _ "$R/bin/bro" "$W/unconfigured.log"
t_fake_component alpha 10 noreg
cat >"$R/alpha/hooks/install" <<'HOOK'
#!/usr/bin/env bash
set -euo pipefail
. "$HYPRBRO_ROOT/core/lib/hooks.sh"
bro_put_text "$HYPRBRO_CONFIG/alpha" <<<baseline
printf 'kept\n' >"$HYPRBRO_CONFIG/alpha-found"  # past the manifest, as a module's make install writes
HOOK

g() { git -C "$R" -c user.name=Tester -c user.email=release@example.invalid "$@"; }
p() { git -C "$publisher" -c user.name=Tester -c user.email=release@example.invalid "$@"; }
# The isolated publisher is the baseline's trusted signer for this fixture.
read -r _type fixture_pub _comment <"$HOME/.ssh/release.pub"
printf 'bros namespaces="git" ssh-ed25519 %s\n' "$fixture_pub" >"$R/core/update/allowed_signers"
# The releases cut below must stay ahead of this fixture, independent of the source VERSION.
printf '2026.11.0 Fixture\n' >"$R/VERSION"
g init -q -b main
# The installed updater imports core/lib/roles.py. Give the synthetic
# checkout the release's own ignore rules for Python bytecode.
cp "$REPO/.gitignore" "$R/"
g add .gitignore bin core hypr hardware pacer fluid alpha VERSION
g commit -qm baseline
base=$(g rev-parse HEAD)
g clone --quiet --bare "$R" "$host"
g clone --quiet "$host" "$publisher"
"$R/bin/bro" install --only alpha --no-packages --no-root --update-source "$host" >"$W/install.log" 2>&1
b() { env -u HYPRBRO_ROOT "$HOME/.local/bin/bro" "$@"; }
u() { b update "$@"; }

check 'installer persisted the update source' contains "$XDG_CONFIG_HOME/hyprbro/updates/config.json" "$host"
check 'legacy source spelling still works' u set-source "$host"
check 'source uses a space-separated update command' u source "$host"
check 'stable is the default' test "$(u channel)" = stable
check 'legacy channel spelling still works' u set-channel stable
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
    # Every later release records the file the baseline wrote past the manifest.
    sed -i 's|^printf .*alpha-found.*|bro_put_text "$HYPRBRO_CONFIG/alpha-found" < <(echo kept)|' "$publisher/alpha/hooks/install"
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
        p -c gpg.format=ssh -c "user.signingkey=$HOME/.ssh/$key" tag -s -m "A desktop fix in $version" "v$version"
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
check 'notes are displayed from the verified tag' contains "$W/check.log" 'A desktop fix'
check 'the verified release needs no further pack download' jq -e '.download_bytes == 0 and .checked_oid' "$status"
check 'availability cache is ready for a badge' jq -e '.available and .tag == "v2026.11.1"' "$status"
check 'Updates page shows the checked tag and its release summary' jq -e \
    '.update.result == "Update available (v2026.11.1)" and .update.summary == "A desktop fix in 2026.11.1"' < <(u status --json)
check 'check does not change HEAD' test "$(g rev-parse HEAD)" = "$base"
touch "$HOME/snapshot-fails"
BROS_CHECKED_OID=$private check_not 'a changed metered offer stops before downloading' u
GIT_TRACE_PACKET="$W/reused.log" check_not 'snapshot failure prevents install' u
check_not 'install reuses the verified pack from check' contains "$W/reused.log" 'fetch> want '
check 'snapshot failure retains checkout and link' test "$(g rev-parse HEAD):$(readlink "$lib/release/current")" = "$base:${base:0:12}"
rm "$HOME/snapshot-fails"
u >"$W/apply.log" 2>&1 || { cat "$W/apply.log"; exit 1; }
check 'apply shows the signed tag notes before it installs' awk '
    /^A desktop fix in 2026.11.1$/ { notes = NR } /^BrOS is now on/ { done = NR } END { exit !(notes && notes < done) }' "$W/apply.log"
check 'the notes are shown once' test "$(grep -c 'A desktop fix in 2026.11.1$' "$W/apply.log")" -eq 1
check 'Studio can still read them until the restart' jq -e \
    '.tag == "v2026.11.1" and .notes == [{"tag": "v2026.11.1", "text": "A desktop fix in 2026.11.1"}]' "${status%/*}/reading.json"
# No row knows this fixture's own folder, so it asks for the most.
finish_line='Restart to finish. Say: bro restart'
check 'the offer says how the update finishes' contains "$W/check.log" '^Finishes with a full restart\.$'
check 'the update says it before it starts' contains "$W/apply.log" '^Finishes with a full restart\.$'
check 'the last line says what to do' test "$(tail -n1 "$W/apply.log")" = "$finish_line"
check 'the answer stays until that start' test "$(u finish)" = "$finish_line"
check 'Studio reads the same line and what its button runs' jq -e \
    '.finish.line == "Restart to finish." and .finish.button == "Restart" and .finish.run == ["peace", "reboot"]' < <(u status --json)
jq '.boot = "an earlier start"' "${status%/*}/finish.json" >"$W/finish.json"
cp "$W/finish.json" "${status%/*}/finish.json"
check 'it goes away once that start has happened' test "$(u finish)" = 'Nothing is waiting for a restart.'
check 'and leaves Studio' jq -e '.finish == null' < <(u status --json)
check 'apply selects signed commit and flips stable link' test "$(g rev-parse HEAD):$(readlink "$lib/release/current")" = "$good:$good"
check 'installed files came from the new release' contains "$XDG_CONFIG_HOME/hyprbro/alpha" '^fixed$'
check 'record contains old commit and new release' jq -e --arg old "$base" '.current.tag == "v2026.11.1" and .previous.commit == $old' "${status%/*}/releases.json"
check 'snapshot used Snapper root' contains "$CALLS" 'snapper --no-dbus -c root create'
check 'snapshot is pending while work is in progress' contains "$CALLS" 'create --print-number --read-only --userdata bros-update=pending'
check 'snapshot is released to retention on a completed update' contains "$CALLS" 'modify --userdata bros-update=managed 42'
check 'successful rollback checkpoint is kept in the release record' jq -e '.snapshots.successful == "42"' "${status%/*}/releases.json"
u >"$W/repeat.log"
check 'repeat is idempotent' contains "$W/repeat.log" 'up to date'

# A record written by old code: three nested releases of 1200 managed paths each, which old code also copied into
# its pending entry. Fixed code must heal it on read and keep working.
record="${status%/*}/releases.json"
fatten() {
    python3 -I - "$record" <<'PY'
import json, sys
path = sys.argv[1]
record = json.load(open(path))
def level(seed, **extra):
    managed = [f"/home/qa/.local/share/hyprbro/{seed}/{index:04d}-".ljust(76, "x") for index in range(1200)]
    return {"id": f"{seed:02x}" * 6, "commit": f"{seed:02x}" * 20, "tag": f"v2026.12.{seed}", "managed": managed} | extra
record["previous"]["restore_previous"] = level(3, restore_previous=level(2, restore_previous=level(1)))
json.dump(record, open(path, "w"), separators=(",", ":"))
PY
}
size_of() { stat -c %s "$record"; }
cp "$record" "$W/before-failure.json"
fatten
check 'the fattened record is past what old readers accept once copied into a pending entry' test "$(( $(size_of) * 2 ))" -gt 524288
cut_release 2026.11.2 release broken
u >"$W/broken.log" 2>&1 && no 'failed install must be reported'
check_not 'a failed install never says the release is in' contains "$W/broken.log" 'BrOS is now on'
check 'failed install flips back and restores checkout' test "$(g rev-parse HEAD):$(readlink "$lib/release/current")" = "$good:$good"
check 'failed install removes newly managed files' test ! -e "$XDG_CONFIG_HOME/hyprbro/new-in-failed-update"
check 'failed install reinstalled previous files' contains "$XDG_CONFIG_HOME/hyprbro/alpha" '^fixed$'
check 'rollback cleared recovery journal' jq -e 'has("pending") | not' "${status%/*}/releases.json"
check 'a failed apply on an oversized record restores and leaves it small' test "$(size_of)" -lt 262144
check 'the oversized record kept one release to go back to and dropped the nested chain' jq -e \
    '(.previous.managed | length) > 0 and (.previous | has("restore_previous") | not) and (.previous.history | keys == ["commit", "id", "tag"])' "$record"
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

u undo >"$W/already-restored.log" 2>&1 && no 'undo after a failed apply must not roll back another release'
check 'undo explains that BrOS already restored the desktop' contains "$W/already-restored.log" 'already put back v2026.11.1'
check 'undo preserves the retained release without changing the desktop' jq -e --arg base "$base" --arg good "$good" \
    '.previous.commit == $base and .current.commit == $good and .failed_attempt.from == $good and .failed_attempt.tag == "v2026.11.2"' "$record"
check 'refusal leaves checkout and active snapshot alone' test "$(g rev-parse HEAD):$(readlink "$lib/release/current")" = "$good:$good"
# Independently exercise ordinary undo with the successful fixture from above.
cp "$W/before-failure.json" "$record"
fatten
u undo >"$W/undo.log" 2>&1 || { cat "$W/undo.log"; exit 1; }
check 'undo of an oversized record leaves it small, with no second level' test "$(size_of)" -lt 262144
check 'undo leaves nothing to go back to and says it went back' jq -e '(has("previous") | not) and .undone == .current.commit' "$record"
u undo >"$W/undo-twice.log" 2>&1 && no 'a second undo in a row must refuse'
check 'second undo says BrOS keeps one release and how to move forward' contains "$W/undo-twice.log" \
    "BrOS keeps one release to go back to, and you've already gone back to it. To move forward again, run bro update."
check_not 'undo prints no release notes' contains "$W/undo.log" 'A desktop fix'
check 'undo reinstalls the previous checkout' test "$(g rev-parse HEAD)" = "$base"
check 'undo reapplies the previous installed files' contains "$XDG_CONFIG_HOME/hyprbro/alpha" '^baseline$'
check 'undo keeps a file the newer release was the first to record' contains "$XDG_CONFIG_HOME/hyprbro/alpha-found" '^kept$'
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
hl() { HYPRBRO_PACMAN_ROOT="$1" python3 -IB -c 'import sys; sys.path.insert(0, sys.argv[1] + "/core/lib"); import update; from pathlib import Path
try:
    update.check_hyprland(Path(sys.argv[2]))
except update.UpdateError as e:
    print(e); sys.exit(1)' "$REPO" "$publisher" 2>&1; }
check 'stock compositor passes the Hyprland check' hl "$W/pacman-stock"
check 'house compositor providing hyprland=0.57.2-2 passes the Hyprland check' hl "$W/pacman-house"
check_not 'no compositor provider fails the Hyprland check' hl "$W/pacman-none"
check 'no provider message names the role' contains <(hl "$W/pacman-none" || true) 'no package providing the compositor'
sed -i 's/^hyprland .*hold/hyprland 0.58.1 hold/' "$publisher/core/pin/versions.lock"
check 'house mismatch keeps the supported-version wording and names the package' contains <(hl "$W/pacman-house" || true) 'supports Hyprland 0.58.1. This machine has 0.57.2 (package bros-halfpipe)'
sed -i 's/^hyprland .*hold/hyprland 0.57.2 hold/' "$publisher/core/pin/versions.lock"
read -r _type forged_pub _comment <"$HOME/.ssh/forged.pub"
printf 'bros namespaces="git" ssh-ed25519 %s\n' "$forged_pub" >"$publisher/core/update/allowed_signers"
p add core/pin/versions.lock core/update/allowed_signers
p commit -qm 'Prepare an edge-only fix'
g -c protocol.file.allow=always fetch -q "$publisher" HEAD
g switch -q -c local-edge FETCH_HEAD
edge=$(g rev-parse HEAD)
export HYPRBRO_REPO="$R"
u set-channel edge
u >"$W/edge.log" 2>&1 || { cat "$W/edge.log"; exit 1; }
check 'edge applies the committed checkout' test "$(g rev-parse HEAD):$(readlink "$lib/release/current")" = "$edge:$edge"
check 'edge leaves the checkout branch attached' test "$(g symbolic-ref --short HEAD)" = local-edge
u set-channel stable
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

p checkout "$good" -- core/libexec/bro-release
mkdir -p "$publisher/core/update/packages"
printf 'test certificate\n' >"$publisher/core/update/packages/certificate.asc"
printf 'test archive\n' >"$publisher/core/update/packages/archive"
printf 'test signature\n' >"$publisher/core/update/packages/archive.sig"
(
    cd "$publisher"
    python3 -I - <<'PYFIX'
from pathlib import Path
import hashlib, json
def artifact(name):
    p = Path("core/update/packages") / name
    data = p.read_bytes()
    return {"path": str(p), "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
p = Path("core/update/system-packages.json")
manifest = {"format": 1, "certificate": artifact("certificate.asc"), "fingerprint": "A" * 40,
            "packages": [{"name": "bros-test-package", "version": "1.0-1", "arch": "any",
                          "archive": artifact("archive"), "signature": artifact("archive.sig")}]}
p.write_text(json.dumps(manifest))
PYFIX
)
p add core/update
notes="$publisher/core/whats-new/releases"
# Only the fixture's own notes belong in this synthetic release. The real
# archive can already contain the versions used for the symlink and directory.
p rm -qr --ignore-unmatch -- core/whats-new/releases
mkdir -p "$notes"
printf 'Already installed note\n' >"$notes/2026.11.1.txt"
printf 'Skipped two \033[31mwith \342\200\256controls\n' >"$notes/2026.11.2.txt"
ln -s 2026.11.1.txt "$notes/2026.11.4.txt"
mkdir "$notes/2026.11.5.txt"
printf 'Bad UTF-8 \377\n' >"$notes/2026.11.6.txt"
printf 'Oversized note %32768s\n' '' >"$notes/2026.11.7.txt"
printf 'Skipped ten\n' >"$notes/2026.11.10.txt"
printf 'Unreleased later note\n' >"$notes/2026.11.13.txt"
printf 'Offered tree note loses to its signed tag message\n' >"$notes/2026.11.12.txt"
printf 'Nested note\n' >"$notes/2026.11.5.txt/child.txt"
p add core/whats-new/releases
cut_release 2026.11.12 release packaged
packaged=$(p rev-parse HEAD)
GIT_TRACE_PACKET="$W/packaged-packets.log" u check >"$W/packaged-check.log"
check 'check fetches only the offered release and imports it locally' test "$(sed -n 's/.*fetch> want \([0-9a-f]*\).*/\1/p' "$W/packaged-packets.log" | sort -u)" = "$(p rev-parse v2026.11.12)"
printf 'A desktop fix in 2026.11.12\n\nSkipped ten\n\nSkipped two [31mwith controls\n' >"$W/expected-notes"
sed -n '/^A desktop fix in /,/^System package:/{ /^System package:/!p; }' "$W/packaged-check.log" >"$W/check-notes"
check 'check shows the signed range, newest first, with sanitized text' cmp "$W/expected-notes" "$W/check-notes"
check_not 'check skips invalid, installed, and future notes and the offered tree copy' contains \
    "$W/packaged-check.log" 'Already installed note\|Nested note\|Bad UTF-8\|Oversized note\|Unreleased later note\|Offered tree note'
cache="${status%/*}/verified.json"
check 'verified cache holds only the historical and signed offered notes' jq -e \
    '.candidate.release_notes | keys == ["v2026.11.1", "v2026.11.10", "v2026.11.12", "v2026.11.2"]' "$cache"
check 'a pre-upgrade updater can still display the signed note from this cache' jq -e \
    '.candidate.notes == "A desktop fix in 2026.11.12"' "$cache"
GIT_TRACE_PACKET="$W/cached-packets.log" u check >"$W/packaged-cached.log"
check 'cached check shows the same notes' cmp "$W/packaged-check.log" "$W/packaged-cached.log"
check_not 'cached check fetches no objects' contains "$W/cached-packets.log" 'fetch> want '
check 'signed package appears in the planned release' contains "$W/packaged-check.log" 'System package: bros-test-package 1.0-1'
check 'package info appears in status' jq -e '.packages == ["bros-test-package 1.0-1"]' "$status"
cp "$trust_file" "$W/fixture-signers"
printf 'bros namespaces="git" ssh-ed25519 %s\n' "$forged_pub" >"$trust_file"
u check >"$W/signer-changed.log" 2>&1 && no 'changed signer must invalidate the note cache'
check 'changed signer requires fresh authentication' contains "$W/signer-changed.log" 'has no valid signature'
check_not 'changed signer never serves the cached notes' contains "$W/signer-changed.log" 'Skipped two'
cp "$W/fixture-signers" "$trust_file"
: >"$CALLS"
touch "$HOME/package-fails"
u >"$W/packaged-fail.log" 2>&1 && no 'package failure must stop the release'
check 'package failure keeps desktop revision' test "$(g rev-parse HEAD)" = "$good"
check 'package failure identifies the system snapshot' contains "$W/packaged-fail.log" 'System packages may have changed. Snapper root snapshot #42'
check 'failed package clears the recovered desktop journal' jq -e 'has("pending") | not' "${status%/*}/releases.json"
rm "$HOME/package-fails"
touch "$HOME/package-pause"
u >"$W/packaged-interrupt.log" 2>&1 &
updating=$!
# A busy computer needs far more than a few seconds to get there. An update that ended early stops the wait.
for _ in {1..2400}; do
    [[ ! -s "$HOME/package-updater-pid" ]] && kill -0 "$updating" 2>/dev/null || break
    sleep .05
done
if [[ -s "$HOME/package-updater-pid" ]]; then
    kill -TERM "$(cat "$HOME/package-updater-pid")"
    for _ in {1..1200}; do
        if contains "$W/packaged-interrupt.log" 'Finishing the system package transaction'; then break; fi
        sleep .05
    done
fi
check 'interruption waits for the active package transaction' contains "$W/packaged-interrupt.log" 'Finishing the system package transaction'
rm "$HOME/package-pause"
if wait "$updating"; then no 'interruption must stop the desktop update'; fi
check 'interrupted package update recovers the desktop' test "$(g rev-parse HEAD)" = "$good"
check 'the finishing transaction is recorded for recovery' contains "$W/packaged-interrupt.log" 'Snapper root snapshot #42'
rm -f "$HOME/package-version"
: >"$CALLS"
u >"$W/packaged-apply.log" 2>&1 || { cat "$W/packaged-apply.log"; exit 1; }
sed -n '/^A desktop fix in /,/^Skipped two /p' "$W/packaged-apply.log" >"$W/apply-notes"
check 'the finish line comes last' test "$(tail -n1 "$W/packaged-apply.log")" = "$finish_line"
check 'successful apply shows the same verified range as check' cmp "$W/expected-notes" "$W/apply-notes"
check 'package release promoted after installation' test "$(g rev-parse HEAD)" = "$packaged"
check 'package install follows the root snapshot' awk '
    /snapper --no-dbus/ { snapshot=1 }
    /core\/lib\/update_packages.py/ && snapshot { done=1 }
    END { exit !done }
' "$CALLS"
check 'successful release records package snapshot' jq -e '.current.package_snapshot == "42" and .snapshots.package == "42"' "${status%/*}/releases.json"
check 'the package version is installed' contains "$HOME/package-version" '1.0-1'
u >"$W/packaged-repeat.log"
check 'package update repeat is idempotent' contains "$W/packaged-repeat.log" 'up to date'
rm "$HOME/package-version"
u check >"$W/packaged-same-release-check.log"
check 'package-only check still explains the available package' contains "$W/packaged-same-release-check.log" 'System package:'
check_not 'package-only check does not replay notes' contains "$W/packaged-same-release-check.log" 'Skipped two\|A desktop fix'
u >"$W/packaged-same-release.log" 2>&1 || { cat "$W/packaged-same-release.log"; exit 1; }
check 'an installed desktop tag can complete package delivery later' contains "$HOME/package-version" '1.0-1'
check_not 'package-only apply does not replay notes' contains "$W/packaged-same-release.log" 'Skipped two\|A desktop fix'
check 'package-only retry preserves the previous desktop' jq -e --arg prior "$good" '.previous.commit == $prior' "${status%/*}/releases.json"
u undo >"$W/packaged-undo.log" 2>&1 || { cat "$W/packaged-undo.log"; exit 1; }
check_not 'package release undo does not replay notes' contains "$W/packaged-undo.log" 'Skipped two\|A desktop fix'
check 'undo restores the previous desktop' test "$(g rev-parse HEAD)" = "$good"
check 'desktop undo leaves system packages installed' contains "$HOME/package-version" '1.0-1'
rm "$HOME/package-version"
printf 'test signaturE\n' >"$publisher/core/update/packages/archive.sig"
p add core/update/packages/archive.sig
cut_release 2026.11.13 release corrupt
: >"$CALLS"
u >"$W/packaged-corrupt.log" 2>&1 && no 'corrupt artifacts must not install'
check 'corrupt asset is refused before administrator authorization' contains "$W/packaged-corrupt.log" 'SHA-256 or size mismatch'
check_not 'corrupt asset performs no sudo call' contains "$CALLS" '^sudo '
check 'corrupt asset leaves installed release alone' test "$(g rev-parse HEAD)" = "$good"

p rm -qr core/whats-new/releases
p rm -qr core/update/packages core/update/system-packages.json
printf '2026.11.14 Fixture\n' >"$publisher/VERSION"
p add VERSION
p commit -qm 'Cut a release without notes'
p -c gpg.format=ssh -c "user.signingkey=$HOME/.ssh/release" tag -s -m '' v2026.11.14
p push -q --atomic origin main refs/tags/v2026.11.14
u check >"$W/no-notes.log"
check 'a release without notes is still offered' contains "$W/no-notes.log" '^Update available: v2026.11.14$'
check 'a release without notes prints the check, the offer and how it finishes' test "$(wc -l <"$W/no-notes.log")" -eq 3
check 'an empty verified notes map is cached' jq -e '.candidate.release_notes == {}' "$cache"

u auto on
for meter in yes 'yes (guessed)'; do  # nmcli says "guessed" for a phone hotspot nobody marked
    echo "$meter" >"$HOME/metered"
    u daily
    check "daily check skips the network when metered is $meter" test ! -e "${status%/*}/last-attempt.json"
done
echo 'no (guessed)' >"$HOME/metered"
u daily
check 'daily check records its attempt' test -f "${status%/*}/last-attempt.json"
mv "$host" "$host.offline"
u daily
check 'second daily attempt is skipped' jq -e '.error == null' "$status"
rm "${status%/*}/last-attempt.json"
jq '.available = true | .tag = "v2026.12.99"' "$status" >"$W/offer" && cp "$W/offer" "$status"
check_not 'a daily check without a connection fails' u daily
check 'and the release it knew about stays on offer' jq -e '.available and .tag == "v2026.12.99" and .error == null' "$status"
check 'the daily check waits for the network after sleep' contains "$R/core/update/hyprbro-update.service" '^ExecStartPre=-/usr/bin/nm-online -q -t '
u check >"$W/offline.log" 2>&1 && no 'offline check should fail'
check 'offline check identifies release list discovery' contains "$W/offline.log" 'Checking the release list failed'
check 'offline retains checkout' test "$(g rev-parse HEAD)" = "$good"
u auto off
t_done
