#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# What an update says before it starts against what it ends with. Each release here goes through the real updater
# and the real installer it runs. It has its own PC, because one Edge update marks a PC as adopted and quiets the installer.
# shellcheck disable=SC2034 # lib.sh reads it
T_NAME=update-finish
. "$(dirname "$0")/lib.sh"
set -euo pipefail
t_world finish
rm -f -- "$R/core/update/fixed-release.json" "$R/core/update/fixed-release-predecessors.json" "$R/core/update/route.json"
rm -rf -- "$R/core/update/fixed-release-data"
host="$W/host.git" publisher="$W/publisher" key="$HOME/.ssh/release"
finish="$XDG_STATE_HOME/hyprbro/updates/finish.json"
mkdir -p "$HOME/.ssh"
ssh-keygen -q -t ed25519 -N '' -f "$key"

cat >"$W/stubs/sudo" <<'STUB'
#!/usr/bin/env bash
[[ "$*" == *"snapper --no-dbus"* ]] || exit 0
case "$6" in
    create) echo 42 ;;
    --jsonout) echo '{"root":[]}' ;;
esac
STUB
cat >"$W/stubs/systemctl" <<'STUB'
#!/usr/bin/env bash
if [[ "$1 $2" == 'show --timestamp=unix' ]]; then cat "$HOME/started"; fi
STUB
local_packages="$W/pacman/var/lib/pacman/local/hyprland-0.57.2-2"
mkdir -p "$local_packages"
printf '%%NAME%%\nhyprland\n\n%%VERSION%%\n0.57.2-2\n\n' >"$local_packages/desc"
export HYPRBRO_PACMAN_ROOT="$W/pacman"
# This PC can Soft Reset, whatever the PC running the suite can.
mkdir "$W/soft-restart"
printf 'def unsupported():\n    return ""\n' >"$W/soft-restart/soft_restart.py"
sed -i "s|^SOFT_RESET = .*|SOFT_RESET = Path('$W/soft-restart')|" "$R/core/lib/finish_update.py"

started() { # SOFT-RESETS: the PC has started, and everything on it is in use
    python3 - "$1" >"$HOME/started" <<'PY'
import sys, time
print(f"SoftRebootsCount={sys.argv[1]}\nUserspaceTimestamp=@{time.time() + 1:.0f}\n"
      f"UserspaceTimestampMonotonic={time.monotonic_ns() // 1000 + 1_000_000}")
PY
}
in_repo() { git -C "$1" -c user.name=Tester -c user.email=release@example.invalid "${@:2}"; }
cut() { # VERSION FILE: a release that changes one shipped file
    printf '%s Full Send\n' "$1" >"$publisher/VERSION"
    printf '# %s\n' "$1" >>"$publisher/$2"
    in_repo "$publisher" commit -qam "BrOS $1"
    in_repo "$publisher" -c gpg.format=ssh -c "user.signingkey=$key" tag -s -m "A change in $1" "v$1"
    in_repo "$publisher" push -q --atomic origin main "refs/tags/v$1"
}
u() { env -u HYPRBRO_ROOT "$HOME/.local/bin/bro" update "$@"; }
finishes() { # VERSION WHAT OFFER END
    u check >"$W/check.log"
    u >"$W/update.log" 2>&1 || { cat "$W/update.log"; exit 1; }
    check "$2: installed" test "$(cat "$R/VERSION")" = "$1 Full Send"
    check "$2: the check says '$3'" contains "$W/check.log" "^$3\$"
    check "$2: the update says it before it starts" contains "$W/update.log" "^$3\$"
    check "$2: it ends with '$4'" test "$(tail -n1 "$W/update.log")" = "$4"
    check "$2: nothing on the way asks for more" test \
        "$(grep -c '^Restart to finish\|^Soft Reset to finish' "$W/update.log")" -eq "$([ "$4" = "$none" ] && echo 0 || echo 1)"
}
none='No restart needed.'
soft='Finishes with a Soft Reset (about 20 seconds).' reset='Soft Reset to finish (about 20 seconds). Say: bro soft reset'
restart='Restart to finish. Say: bro restart'

read -r _type public _comment <"$key.pub"
printf 'bros namespaces="git" ssh-ed25519 %s\n' "$public" >"$R/core/update/allowed_signers"
printf '2026.11.0 Fixture\n' >"$R/VERSION"
cp "$REPO/.gitignore" "$R/"
in_repo "$R" init -q -b main
in_repo "$R" add .
in_repo "$R" commit -qm baseline
git clone --quiet --bare "$R" "$host"
git clone --quiet "$host" "$publisher"
started 0
"$R/bin/bro" install --only core --no-packages --no-root --update-source "$host" >"$W/install.log" 2>&1
check "a person's own install ends with a restart" test "$(tail -n1 "$W/install.log")" = "$restart"
rm -f "$finish"  # and that restart has happened
u trust "$key.pub" >/dev/null

cut 2026.11.1 core/lib/hooks.sh
finishes 2026.11.1 'a small update' "$none" "$none"
check 'a small update: nothing is owed' test ! -e "$finish"
cut 2026.11.2 core/session/90-hyprbro-path
finishes 2026.11.2 'a session update' "$soft" "$reset"
cut 2026.11.3 core/lib/hooks.sh
finishes 2026.11.3 'a small update before that Soft Reset' "$soft" "$reset"
started 1
cut 2026.11.4 core/lib/hooks.sh
finishes 2026.11.4 'a small update after it' "$none" "$none"
t_done
