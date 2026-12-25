#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# The release services run (core/libexec/bro-release, docs/COMPONENTS.md §10): a snapshot of committed HEAD behind a
# stable release/current symlink, previous kept for rollback, older pruned, uncommitted work never in it; the
# installer makes one before the components' hooks and removes it with a full uninstall.
T_NAME=release
. "$(dirname "$0")/lib.sh"
set -u
t_world release
rel="$HOME/.local/lib/hyprbro/release"
check "before any release: services get the repo as root" test "$("$R/bin/bro" release root)" = "$R"
# A published tree carries its system release, which has its own tests. These cover the services' copy of the app.
rm -f "$R/core/update/fixed-release.json"
g() { git -C "$R" -c user.name=t -c user.email=t@example.invalid "$@" >/dev/null 2>&1; }
g init -q && g add -A && g commit -qm one
c1=$(git -C "$R" rev-parse --short=12 HEAD)
mkdir -p "$R/alpha/shots"; echo img >"$R/alpha/shots/x.webp"; g add -A; g commit -qm shots
c1=$(git -C "$R" rev-parse --short=12 HEAD)
"$R/bin/bro" release >"$W/r1.out" 2>&1
check "release = committed HEAD ($c1)" test "$(readlink "$rel/current")" = "$c1"
check "  …services get the stable path release/current" test "$("$R/bin/bro" release root)" = "$rel/current"
check "  …it has the code (core helpers, the dispatcher)" test -f "$rel/current/core/lib/hooks.sh" -a -x "$rel/current/bin/bro"
check "  …but no screenshots" test ! -e "$rel/current/alpha/shots/x.webp"
echo "# uncommitted" >>"$R/core/lib/hooks.sh"
"$R/bin/bro" release >"$W/r2.out" 2>&1
check "uncommitted work: not in the release, and it says so" bash -c "! grep -q '# uncommitted' '$rel/current/core/lib/hooks.sh' && grep -q 'uncommitted changes' '$W/r2.out'"
g add -A; g commit -qm two; c2=$(git -C "$R" rev-parse --short=12 HEAD)
"$R/bin/bro" release >/dev/null 2>&1
check "next commit → next release, previous remembered" bash -c "[ \"\$(readlink '$rel/current')\" = '$c2' ] && [ \"\$(cat '$rel/previous')\" = '$c1' ] && [ -d '$rel/$c1' ]"
echo x >"$R/core/x"; g add -A; g commit -qm three; c3=$(git -C "$R" rev-parse --short=12 HEAD)
"$R/bin/bro" release >/dev/null 2>&1
check "only current + previous are kept ($c1 pruned)" bash -c "[ ! -e '$rel/$c1' ] && [ -d '$rel/$c2' ] && [ -d '$rel/$c3' ]"
"$R/bin/bro" release rollback >/dev/null 2>&1
check "rollback: previous is current again" test "$(readlink "$rel/current")" = "$c2"
"$R/bin/bro" release >/dev/null 2>&1
check "  …and bro release goes forward to HEAD" test "$(readlink "$rel/current")" = "$c3"
# Generated files can outlive two release switches. Keep real references,
# including symlinks and XDG paths, while still pruning near-miss filenames.
symlink_id=0123456789ab
state_id=123456789abc
config_id=23456789abcd
data_id=3456789abcde
manifest_id=tree-56789abcdef0
short_id=456789abcdef
backup_id=6789abcdef01
media_id=789abcdef012
for old in "$symlink_id" "$state_id" "$config_id" "$data_id" "$manifest_id" "$short_id" "$backup_id" "$media_id"; do
    mkdir -p "$rel/$old/assets"
    printf '%s\n' "$old" >"$rel/$old/assets/preview"
done
mkdir -p "$XDG_CONFIG_HOME/hypr" "$XDG_STATE_HOME/hyprbro/backup" "$XDG_DATA_HOME/hyprbro/customize"
printf '%s/%s/assets/preview\n' "$rel" "$backup_id" >"$XDG_STATE_HOME/hyprbro/backup/old.json"
printf '%s/%s/assets/preview\n' "$rel" "$media_id" >"$XDG_STATE_HOME/hyprbro/old.webp"
chmod 000 "$XDG_STATE_HOME/hyprbro/old.webp"
ln -s "../../.local/lib/hyprbro/release/$symlink_id/assets/preview" "$XDG_CONFIG_HOME/hypr/legacy-preview"
printf 'artifact=%s/%s/assets/preview\n' "$rel" "$state_id" >"$XDG_STATE_HOME/hyprbro/legacy.state"
printf 'source = "$HOME/.local/lib/hyprbro/release/%s/assets/preview"\n' "$config_id" >"$XDG_CONFIG_HOME/hypr/legacy.conf"
printf '{"preview":"file://%s/%s/assets/preview","similar":"%s/%s-extra"}\n' "$rel" "$data_id" "$rel" "$short_id" \
    >"$XDG_DATA_HOME/hyprbro/customize/legacy.json"
mkdir -p "$XDG_DATA_HOME/noctalia/plugins/topshelf" "$XDG_STATE_HOME/hyprbro/manifest"
managed="$XDG_DATA_HOME/noctalia/plugins/topshelf/legacy.lua"
printf 'local asset = "%s/%s/assets/preview"\n' "$rel" "$manifest_id" >"$managed"
printf 'fixture\tfile\t%s\n' "$managed" >"$XDG_STATE_HOME/hyprbro/manifest/topshelf.tsv"
check "release activates with pinned generated assets" "$R/bin/bro" release
check "release keeps a relative config symlink working" test -f "$XDG_CONFIG_HOME/hypr/legacy-preview"
check "release keeps generated state and config assets" test -r "$rel/$state_id/assets/preview" -a -r "$rel/$config_id/assets/preview"
check "release keeps Customize's preview asset" test -r "$rel/$data_id/assets/preview"
check "release keeps a generated file outside the scanned roots" test -r "$rel/$manifest_id/assets/preview"
check "a longer release-like directory name does not pin the shorter ID" test ! -e "$rel/$short_id"
check "inactive backups do not pin releases" test ! -e "$rel/$backup_id"
check "unreadable media is skipped and does not prevent pruning" test ! -e "$rel/$media_id"
if [[ $EUID != 0 ]]; then
    mkdir -p "$rel/$short_id"
    unreadable="$XDG_STATE_HOME/hyprbro/unreadable.json"
    touch "$unreadable"
    chmod 000 "$unreadable"
    check "an unreadable managed file leaves activation successful" "$R/bin/bro" release
    check "pruning fails closed if a managed file cannot be read" test -d "$rel/$short_id"
    chmod 600 "$unreadable"
    rm "$unreadable"
fi
rm "$XDG_CONFIG_HOME/hypr/legacy-preview" "$XDG_CONFIG_HOME/hypr/legacy.conf" "$XDG_STATE_HOME/hyprbro/legacy.state" \
    "$XDG_DATA_HOME/hyprbro/customize/legacy.json" "$managed" "$XDG_STATE_HOME/hyprbro/old.webp"
check "prune retries once generated references are removed" "$R/bin/bro" release
for old in "$symlink_id" "$state_id" "$config_id" "$data_id" "$manifest_id" "$short_id"; do
    check "old release $old was pruned after its reference was removed" test ! -e "$rel/$old"
done
# An explicit XDG data home can be outside HOME. Check older generated files
# that predate manifests and managed files elsewhere in that data tree.
outside="$W/xdg-data"
mkdir -p "$outside"/{applications,noctalia/plugins/topshelf,bash-completion/completions,zsh/site-functions}
for old in "$data_id" "$manifest_id" "$short_id" "$backup_id"; do mkdir -p "$rel/$old"; done
printf 'Exec=%s/%s/bin/bro\n' "$rel" "$data_id" >"$outside/applications/hyprbro-old.desktop"
printf 'local asset = "%s/%s/assets/preview"\n' "$rel" "$manifest_id" >"$outside/noctalia/plugins/topshelf/legacy.lua"
printf 'fixture\tfile\t%s\n' "$outside/noctalia/plugins/topshelf/legacy.lua" >"$XDG_STATE_HOME/hyprbro/manifest/topshelf.tsv"
printf 'source %s/%s/lingo/completion\n' "$rel" "$short_id" >"$outside/bash-completion/completions/bro"
printf 'source %s/%s/lingo/completion\n' "$rel" "$backup_id" >"$outside/zsh/site-functions/_bro"
check "release prunes safely using a configured XDG data home" \
    env XDG_DATA_HOME="$outside" HYPRBRO_ALLOW_SPLIT_HOME=1 "$R/bin/bro" release
for old in "$data_id" "$manifest_id" "$short_id" "$backup_id"; do
    check "an installed reference in a separate XDG data home keeps $old" test -d "$rel/$old"
done
rm "$outside/applications/hyprbro-old.desktop" "$outside/noctalia/plugins/topshelf/legacy.lua" \
    "$outside/bash-completion/completions/bro" "$outside/zsh/site-functions/_bro"
mkdir -p "$W/redirected-config"
rmdir "$XDG_CONFIG_HOME/hypr"
ln -s "$W/redirected-config" "$XDG_CONFIG_HOME/hypr"
check "release activation succeeds with a redirected generation tree" "$R/bin/bro" release
check "a redirected generation tree conservatively defers pruning" test -d "$rel/$data_id"
rm "$XDG_CONFIG_HOME/hypr"
check "release can retry after the redirected tree is removed" "$R/bin/bro" release
check "prune can reclaim the now-unreferenced release" test ! -e "$rel/$data_id"

# Older privileged hooks could leave an unwritable __pycache__ in an obsolete release.
if [[ $EUID != 0 ]]; then
    oldcache="$rel/$c1/dropin/limine/__pycache__"
    mkdir -p "$oldcache"
    touch "$oldcache/lim.pyc"
    chmod 555 "$oldcache"
    check "inaccessible stale bytecode does not block release activation" bash -c '"$1" release >"$2" 2>&1' _ "$R/bin/bro" "$W/prune.out"
    check "prune reports the obsolete release" grep -F "could not finish pruning $rel/.gone.$c1" "$W/prune.out"
    chmod 755 "$rel/.gone.$c1/dropin/limine/__pycache__"
    "$R/bin/bro" release >/dev/null 2>&1
    check "later successful prune removes only the obsolete release" bash -c "[ ! -e '$rel/$c1' ] && [ ! -e '$rel/.gone.$c1' ] && [ -d '$rel/$c2' ] && [ -d '$rel/$c3' ]"
fi
t_fake_component svc 40
jq '. + {services: ["hyprbro-svc.service"]}' "$R/svc/component.json" >"$W/c.json" && mv "$W/c.json" "$R/svc/component.json"
check "services of installed components are listed" test "$("$R/bin/bro" release services)" = hyprbro-svc.service
"$R/bin/bro" release --restart >"$W/r3.out" 2>&1
check "--restart in a sandbox only says what it would restart" grep -q "would restart: hyprbro-svc.service" "$W/r3.out"
HYPRBRO_ROOT="$R" bash -c '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; bro_release_root' >"$W/root.out"
check "bro_release_root (for unit templates) = release/current" test "$(cat "$W/root.out")" = "$rel/current"

# A staged install skips the listener refresh until release/current switches.
# The old updater also runs this target hook, even with its own readiness policy.
t_fake_component bigbro 97
cat >"$W/stubs/systemctl" <<'VOICE'
#!/usr/bin/env bash
echo "systemctl $* at $(readlink "$HOME/.local/lib/hyprbro/release/current")" >>"$CALLS"
if [[ $2 == is-active ]]; then [[ $4 == bros-t3-aloud.service ]]; else exit 0; fi
VOICE
printf '#!/usr/bin/env bash\necho "systemd-run $*" >>"$CALLS"\n' >"$W/stubs/systemd-run"
chmod +x "$W/stubs/systemd-run"
voice_switch() {
    HYPRBRO_NO_LIVE=0 HYPRBRO_HYPR_SIG=fakesig HYPRBRO_NO_SYSTEMCTL=0 HYPRBRO_STAGED_UPDATE=1 \
        HYPRBRO_UPDATE_COMPONENT_CONTROLLER=1 HYPRBRO_UPDATE_WAITS_FOR_SERVICES=1 \
        HYPRBRO_ACTIVATE_RELEASE="$1" "$R/bin/bro" release make --quiet "${@:2}"
}
: >"$CALLS"
check "staging the release doesn't change active listeners" voice_switch "$c2"
check "no early restarts" test ! -s "$CALLS"
find "$rel/$c3" -name "*.pyc" -delete  # as BrOS 12.4 and earlier unpacked a release
check "update finishes the listener handoff" voice_switch "$c3" --restart
check "  …with the release compiled first" bash -c "compgen -G '$rel/$c3/core/lib/__pycache__/update.*.pyc'"
check "only the active T3 reader refreshes, on the selected release" test \
    "$(grep -F 'restart' "$CALLS")" = "systemctl --user try-restart bros-t3-aloud.service at $c3"

check "update cleans up afterward, at idle priority" grep -E \
    '^systemd-run .*CPUSchedulingPolicy=idle .*/release/current/core/lib/release_store.py tidy ' "$CALLS"
check "sign-in would finish that cleanup" test -e "$rel/.tidy"
mkdir -p "$rel/$c1"
check "cleanup runs by itself" env -u HYPRBRO_INSTALL_LOCKED python3 -IB "$rel/current/core/lib/release_store.py" tidy "$R"
check "  …and leaves the two releases, and nothing to finish" bash -c \
    "[ ! -e '$rel/$c1' ] && [ ! -e '$rel/.tidy' ] && [ -d '$rel/$c2' ] && [ -d '$rel/$c3' ]"

# the installer makes the release before the component hooks run; a full uninstall takes it away
t_world release2
t_fake_component bravo 30 noreg
printf '#!/usr/bin/env bash\n[ "${1:-}" = --uninstall ] && exit 0\n. "$HYPRBRO_ROOT/core/lib/hooks.sh"\nbro_release_root >"%s/bravo-saw"\n' "$W" >"$R/bravo/hooks/install"
"$R/bin/bro" install --only bravo --no-packages --no-root >"$W/i.out" 2>&1
check "install: a release exists (tree mode: no git here)" bash -c "readlink '$HOME/.local/lib/hyprbro/release/current' | grep -q '^tree-'"
check "  …and component hooks already see it as the service root" test "$(cat "$W/bravo-saw")" = "$HOME/.local/lib/hyprbro/release/current"
"$R/bin/bro" uninstall --only bravo >/dev/null 2>&1
check "partial uninstall keeps the release" test -L "$HOME/.local/lib/hyprbro/release/current"
"$R/bin/bro" uninstall --purge >/dev/null 2>&1
check "full uninstall removes it" test ! -e "$HOME/.local/lib/hyprbro/release"
# the bro on your PATH runs the release; a broken checkout can't touch it; bro dev runs the checkout
t_world release3
g() { git -C "$R" -c user.name=t -c user.email=t@example.invalid "$@" >/dev/null 2>&1; }
g init -q && g add -A && g commit -qm one
"$R/bin/bro" install --only nothing --no-packages --no-root >"$W/i3.out" 2>&1
lb="$HOME/.local/bin/bro"
lbx() { env -u HYPRBRO_ROOT "$lb" "$@"; }   # as on the real machine: nothing exports HYPRBRO_ROOT
check "source install records the checkout revision" test "$(jq -r .commit "$XDG_STATE_HOME/hyprbro/installed.json")" = "$(git -C "$R" rev-parse --short HEAD)"
check "~/.local/bin/bro points into the release" bash -c "readlink '$lb' | grep -q '/release/current/bin/bro$'"
lbx about >"$W/about.out" 2>&1
check "  …and runs as release/current (the stable path, not the commit dir)" grep -q "(${HOME}/.local/lib/hyprbro/release/current)" "$W/about.out"
check "  …env records both: root = release, repo = the checkout" bash -c "grep -qx 'root=$HOME/.local/lib/hyprbro/release/current' '$HOME/.config/hyprbro/env' && grep -qx 'repo=$R' '$HOME/.config/hyprbro/env'"
printf '#!/usr/bin/env bash\nif then\n' >"$R/core/libexec/bro-doctor"   # someone's half-saved edit in the checkout
lbx doctor >"$W/doc1.out" 2>&1; rc1=$?
lbx dev doctor >"$W/doc2.out" 2>&1; rc2=$?
check "a broken file in the checkout: plain bro doctor still works (rc=$rc1)" bash -c "[ $rc1 -le 1 ] && grep -q 'Doctor says' '$W/doc1.out'"
check "  …bro dev doctor runs the checkout (and hits the broken file, rc=$rc2)" bash -c "[ $rc2 -ne 0 ] && grep -q 'syntax error' '$W/doc2.out'"
g checkout -q -- core/libexec/bro-doctor
lbx dev >"$W/dev.out" 2>&1
check "bro dev says which checkout and which release" bash -c "grep -q '^checkout  $R' '$W/dev.out' && grep -q '^release   ' '$W/dev.out'"
echo "# two" >>"$R/core/README.md"; g add -A; g commit -qm two; c2=$(git -C "$R" rev-parse --short=12 HEAD)
lbx dev release >"$W/u.out" 2>&1; rc=$?
check "bro dev release: releases the checkout's HEAD $c2 (rc=$rc)" test "$(readlink "$HOME/.local/lib/hyprbro/release/current")" = "$c2"
check "  …and bro still uses the stable path" test "$(readlink "$lb")" = "$HOME/.local/lib/hyprbro/release/current/bin/bro"
# The archived root hook also consumes templates. A newer checkout can exist while the
# previous release is still active. The sudo stub records exactly which hooks were selected.
t_fake_component theme 20 noreg
echo old >"$R/theme/template"
g add -A && g commit -qm theme
lbx dev release >"$W/theme-release.out" 2>&1
theme_install() {
    : >"$CALLS"
    env HYPRBRO_ROOT="$archive" "$archive/bin/bro" install --only theme --no-packages --yes "$@" </dev/null >"$W/theme-install.out" 2>&1
}
archive=$(readlink -f "$HOME/.local/lib/hyprbro/release/current")
# Legacy tarred installs recorded just the root hook plus an empty options line.
mkdir -p "$XDG_STATE_HOME/hyprbro/installed"
{ cat "$archive/theme/hooks/install-root"; echo; } | sha256sum | cut -c1-16 >"$XDG_STATE_HOME/hyprbro/installed/theme.root"
check "first archive install succeeds" theme_install
check "first archive requests the core and theme root hooks" grep -Eq '^sudo .*root-hooks.sh core theme$' "$CALLS"
installed_summary="$XDG_STATE_HOME/hyprbro/installed.json"
installed_revision=$(sed -n 's/^commit=//p' "$archive/.hyprbro-release")
check "archive install records the release in its summary" test "$(jq -r .commit "$installed_summary")" = "$installed_revision"
check "registered component records that same release" grep -Fx "commit=$installed_revision" "$XDG_STATE_HOME/hyprbro/installed/theme"
# Set a distinguishable time without depending on the clock ticking between installs.
jq '.time = "2020-01-02T03:04:05Z"' "$installed_summary" >"$W/saved-summary"
cp "$W/saved-summary" "$installed_summary"
echo new >"$R/theme/template"
g add -A && g commit -qm template
check "install with a newer checkout succeeds" theme_install
check "a repeat from the same archive preserves the complete summary" cmp "$installed_summary" "$W/saved-summary"
check_not "the old archive uses its own inputs while the checkout advances" grep -q '^sudo ' "$CALLS"
lbx dev release >"$W/theme-release.out" 2>&1
archive=$(readlink -f "$HOME/.local/lib/hyprbro/release/current")
check "changed archive honors --no-root" theme_install --no-root
check "new archive updates the installed revision" test "$(jq -r .commit "$installed_summary")" = "${archive##*/}"
check_not "--no-root never calls sudo or credits the changed hook" grep -q '^sudo ' "$CALLS"
check "install of the changed archive succeeds" theme_install
check "a template-only update selects only the theme root hook" grep -Eq '^sudo .*root-hooks.sh theme$' "$CALLS"
check "repeat install of the same archive succeeds" theme_install
check_not "repeat install needs no sudo" grep -q '^sudo ' "$CALLS"
# An exported tree can also be distributed without its Git repository.
# Keep this invocation fixed to the staged input, as a staged update does.
cp -a "$archive" "$W/export"
archive="$W/export"
sed -i 's@^from=.*@from=/missing-source@' "$archive/.hyprbro-release"
# Exercise an ordinary standalone archive even when the ship checkout has a first-freeze overlay.
rm -f -- "$archive/core/update/fixed-release.json"
export HYPRBRO_STAGED_UPDATE=1
check "standalone archive install succeeds" theme_install
echo standalone >"$archive/theme/template"
check "changed standalone template installs" theme_install
check "standalone template selects only its component" grep -Eq '^sudo .*root-hooks.sh theme$' "$CALLS"
mkdir -p "$archive/theme/build"
echo generated >"$archive/theme/build/output"
touch "$archive/theme/template"
check "repeat standalone install succeeds" theme_install
check_not "build output and mtimes need no sudo" grep -q '^sudo ' "$CALLS"

# The sudo stub tests hook selection without attempting the signed transition.
mkdir -p "$archive/core/update"
printf '{}\n' >"$archive/core/update/fixed-release.json"
echo freeze >"$archive/theme/template"
check "first-freeze standalone archive selects its root phase" theme_install
check "first-freeze standalone archive selects only the core root hook" grep -Eq '^sudo .*root-hooks.sh core$' "$CALLS"
# Exercise the real installed entry points after an old release is pruned.
t_world release-desktop
for component in lingo longboard dropin send; do
    cp -a "$REPO/$component" "$R/"
done
g init -q && g add -A && g commit -qm one
check "desktop: activate the initial release" "$R/bin/bro" release
rel="$HOME/.local/lib/hyprbro/release"
first="$rel/$(readlink "$rel/current")"
mkdir -p "$HOME/.local/bin"
ln -s "$rel/current/bin/bro" "$HOME/.local/bin/bro"
export PATH="$HOME/.local/bin:$PATH"
g commit --allow-empty -qm two
check "desktop: activate a second release" "$R/bin/bro" release
g commit --allow-empty -qm three
check "desktop: activate a third release" "$R/bin/bro" release
check "desktop: the unreferenced first release is gone" test ! -e "$first"

export DROPIN_TMPDIR="$W" DROPIN_VARLIB="$W/dropin-state" DROPIN_BACKUP="$W/dropin-backup"
# Exercise the installed aliases without relying on the runner's boot or greeter setup.
desktop_fish() {
    env TERM=dumb HYPRBRO_ROOT="$first" fish --no-config --interactive -c '
        source "$argv[1]/lingo/shell/fish/hyprbro-lingo.fish"
        test "$HYPRBRO_ROOT" = "$argv[1]"; or exit 2
        set -l failed 0
        for move in boot dropin
            bro $move apply --dry-run --only handover >"$argv[2]/$move.out" 2>&1; or set failed 1
        end
        bro deck show golden-era >"$argv[2]/deck.out" 2>&1; or set failed 1
        bro what send >"$argv[2]/what.out" 2>&1; or set failed 1
        exit $failed
    ' "$rel/current" "$W" >"$W/fish.out" 2>&1
}
if command -v fish >/dev/null; then
    check "desktop: a new interactive fish sources the shipped setup and repairs its root" desktop_fish
    for move in boot dropin; do
        check "desktop: $move apply produces a dry-run plan" grep -F 'DRY RUN: nothing will be changed' "$W/$move.out"
    done
    check "desktop: deck show reads Golden Era" grep -i 'golden era' "$W/deck.out"
    check "desktop: bro what reads Send help" grep -i 'send' "$W/what.out"
else
    printf '%s\n' "release: fish integration skipped (fish unavailable)"
    for move in boot dropin; do
        check "desktop: $move apply plans from the installed CLI with a stale root" \
            env HYPRBRO_ROOT="$first" bro "$move" apply --dry-run --only handover
    done
    check "desktop: deck show works from the installed CLI with a stale root" env HYPRBRO_ROOT="$first" bro deck show golden-era
fi
if [[ $T_FAIL == 0 ]]; then
    rm -rf -- "$W"
else
    printf 'release: desktop evidence in %s\n' "$W"
fi

t_done
