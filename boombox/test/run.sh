#!/usr/bin/env bash
# Unit and hook tests, with no connection to a live desktop.
set -euo pipefail
repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
cd "$repo"
sandbox=$(mktemp -d /tmp/boombox-tests.XXXXXX)
trap 'rm -rf -- "$sandbox"' EXIT
real=$(getent passwd "$(id -u)" | cut -d: -f6)
canary() {
    for file in "$real/.config/hyprbro/boombox.toml" "$real/.config/hypr/hyprbro/76-boombox.lua" \
                "$real/.config/systemd/user/hyprbro-fx-boombox.service" \
                "$real/.local/share/hyprbro/customize/boombox.json" "$real/.local/share/hyprbro/boombox/first-welcome" \
                "$real/.local/state/hyprbro/manifest/boombox.tsv" "$real/.local/lib/hyprbro/boombox/default-pack"; do
        if [ -f "$file" ]; then sha256sum "$file"; else printf 'Absent %s\n' "$file"; fi
    done
}
canary > "$sandbox/live.before"
jail() {
    env -i HOME="$home" PATH=/usr/bin:/bin XDG_CONFIG_HOME="$home/config" XDG_DATA_HOME="$home/data" \
        XDG_CACHE_HOME="$home/cache" XDG_STATE_HOME="$home/state" XDG_RUNTIME_DIR="$home/run" \
        HYPRBRO_NO_LIVE=1 HYPRBRO_ROOT="$repo" nice -n 10 "$@"
}
snapshot() {
    (cd "$home" && find . -type f -print0 | sort -z | xargs -0 -r sha256sum && find . -printf '%y %p %l\n' | sort) >"$1"
}
for adopt in 0 1; do
    home="$sandbox/install-$adopt"
    mkdir -p "$home/state/hyprbro/installed" "$home/config/hypr"
    printf 'existing\n' > "$home/config/hypr/user.lua"
    snapshot "$sandbox/before"
    jail env HYPRBRO_ADOPT="$adopt" boombox/hooks/install
    jail env HYPRBRO_ADOPT="$adopt" boombox/hooks/install
    expected=glass
    ticket="$home/.local/lib/hyprbro/boombox/first-welcome"
    if [ "$adopt" = 1 ]; then expected=off; [ ! -e "$ticket" ]; else [ -f "$ticket" ]; fi
    [ "$(jail bin/bro sound get pack)" = "$expected" ]
    [ "$(jail bin/bro sound get volume)" = 20 ]
    [ ! -e "$home/config/hyprbro/boombox.toml" ]
    [ ! -e "$home/run" ]
    jail luac -p "$home/config/hypr/hyprbro/76-boombox.lua"
    touch "$home/state/hyprbro/installed/boombox"
    jail boombox/hooks/deck /dev/null
    jail boombox/hooks/send locked-in
    jail boombox/hooks/doctor
    jail boombox/hooks/bail
    jail boombox/hooks/unbail
    jail boombox/hooks/install --uninstall
    jail boombox/hooks/install --uninstall
    rm "$home/state/hyprbro/installed/boombox"
    # These artifacts are owned by core and persist across component operations.
    rm -rf -- "$home/state/hyprbro/"{fragments.list,reload,reload.log}
    snapshot "$sandbox/after"
    diff -u "$sandbox/before" "$sandbox/after"
done
# A receipt survives removal and blocks rearming even when the component is installed fresh again.
home="$sandbox/receipt"
mkdir -p "$home/data/hyprbro/boombox"
receipt="$home/data/hyprbro/boombox/first-welcome"
printf 'consumed\n' > "$receipt"
jail env HYPRBRO_ADOPT=0 boombox/hooks/install
[ ! -e "$home/.local/lib/hyprbro/boombox/first-welcome" ]
jail boombox/hooks/install --uninstall
[ "$(cat "$receipt")" = consumed ]
# A guarded fake user manager records restart requests for changed code or the actual merged unit.
home="$sandbox/upgrade"
mkdir -p "$home"/{bin,run}
cat > "$home/bin/systemctl" <<'EOF_SHIM'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$HOME/systemctl.log"
EOF_SHIM
chmod +x "$home/bin/systemctl"
upgrade() {
    env -i HOME="$home" PATH="$home/bin:/usr/bin:/bin" XDG_CONFIG_HOME="$home/config" XDG_DATA_HOME="$home/data" \
        XDG_CACHE_HOME="$home/cache" XDG_STATE_HOME="$home/state" XDG_RUNTIME_DIR="$home/run" \
        HYPRBRO_HYPR_SIG=private-fixture HYPRBRO_ROOT="$repo" HYPRBRO_ADOPT=1 nice -n 10 "$@"
}
lib="$home/.local/lib/hyprbro"
for variant in 1 2; do
    mkdir -p "$lib/release/$variant/boombox/bin"
    touch "$lib/release/$variant/.hyprbro-release"
    cp boombox/*.py "$lib/release/$variant/boombox/"
    cp boombox/bin/bro-boombox "$lib/release/$variant/boombox/bin/"
done
printf '\n# fixture release change\n' >> "$lib/release/2/boombox/daemon.py"
ln -s 1 "$lib/release/current"
upgrade boombox/hooks/install
upgrade boombox/hooks/install
[ "$(grep -c 'try-restart.*hyprbro-fx-boombox' "$home/systemctl.log")" = 1 ]
ln -sfn 2 "$lib/release/current"
upgrade boombox/hooks/install
[ "$(grep -c 'try-restart.*hyprbro-fx-boombox' "$home/systemctl.log")" = 2 ]
printf '\n# fixture local unit change\n' >> "$home/config/systemd/user/hyprbro-fx-boombox.service"
upgrade boombox/hooks/install
[ "$(grep -c 'try-restart.*hyprbro-fx-boombox' "$home/systemctl.log")" = 3 ]
! grep -Eq -- '--user (start|restart) ' "$home/systemctl.log"
mkdir -p "$home/state/hyprbro/installed"
touch "$home/state/hyprbro/installed/boombox"
printf 'future_flag = true\n' > "$home/config/hyprbro/boombox.toml"
jail bin/bro boombox status | grep 'ignoring unknown keys: future_flag'
doctor_rc=0
jail boombox/hooks/doctor > "$home/doctor.log" || doctor_rc=$?
[ "$doctor_rc" = 1 ]
grep 'ignoring unknown keys: future_flag' "$home/doctor.log"
home="$sandbox/unit"
mkdir "$home"
jail python3 -IB boombox/test/unit.py
home="$sandbox/customize"
mkdir "$home"
jail env HYPRBRO_ADOPT=1 boombox/hooks/install
jail python3 -IB boombox/test/customize.py
canary > "$sandbox/live.after"
cmp "$sandbox/live.before" "$sandbox/live.after"
printf 'Boombox unit tests, adopted and fresh hook round trips, and live-home canary passed.\n'
