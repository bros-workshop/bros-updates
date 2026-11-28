#!/usr/bin/env bash
# /usr/local/lib/hyprbro/pacman-hook.sh — run by pacman (as root) from 90-hyprbro-rebuild.hook.
# Installed root-owned by `bro install` (core/pin/pacman-hook.sh). It does nothing as root except drop to
# each HyprBro user listed in /etc/hyprbro/users ("<user> <repo path>" per line) and run
#   bro pin rebuild --from-hook
# as that user with a clean environment. It refuses to run if it, or the users file, could be modified
# by a non-root user, and it never fails the pacman transaction (always exits 0).
set -u
users=/etc/hyprbro/users
self=$(readlink -f -- "${BASH_SOURCE[0]}")
for f in "$self" "$(dirname -- "$self")" "$users"; do
    [ -e "$f" ] || { echo "hyprbro: $f missing; not rebuilding" >&2; exit 0; }
    if [ "$(stat -c %u -- "$f")" != 0 ] || [ -n "$(find "$f" -maxdepth 0 -perm /022 2>/dev/null)" ]; then
        echo "hyprbro: refusing to run: $f is not root-owned or is group/world-writable (re-run bro install)" >&2
        exit 0
    fi
done
while read -r user repo _; do
    case "$user" in '' | '#'*) continue ;; esac
    uid=$(id -u -- "$user" 2>/dev/null) || { echo "hyprbro: user $user not found" >&2; continue; }
    [ "$uid" != 0 ] || continue
    home=$(getent passwd -- "$user" | cut -d: -f6)
    [ -x "$repo/bin/bro" ] || { echo "hyprbro: $repo/bin/bro missing for $user; not rebuilding" >&2; continue; }
    echo "hyprbro: rebuilding HyprBro plugins as $user (log: $home/.local/state/hyprbro/pin/rebuild.log)"
    timeout --kill-after=30 1800 runuser -u "$user" -- /usr/bin/env -i HOME="$home" USER="$user" LOGNAME="$user" \
        PATH=/usr/local/bin:/usr/bin:/bin LANG=C.UTF-8 HYPRBRO_ROOT="$repo" \
        /usr/bin/bash "$repo/bin/bro" pin rebuild --from-hook || echo "hyprbro: rebuild for $user ended with $? (previous plugins kept)" >&2
done <"$users"
exit 0
