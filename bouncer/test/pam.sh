#!/usr/bin/env bash
# Exercise the privileged hook on a private PAM directory with no host writes.
set -euo pipefail
comp=$(realpath "$(dirname "$0")/..")
if [[ ${1:-} != --inside ]]; then
    work=$(mktemp -d)
    trap 'rm -rf -- "$work"' EXIT
    mkdir -p "$work"/{pam,state,shims}
    touch "$work/pam/login"
    bwrap --unshare-user --uid 0 --gid 0 --ro-bind / / --dev /dev --proc /proc \
        --bind "$work/pam" /etc/pam.d --bind "$work/state" /var/lib \
        --bind "$work" "$work" -- "$0" --inside "$work"
    exit
fi
work=$2
hook=$comp/hooks/install-root
dst=/etc/pam.d/hyprbro-bouncer
orig=/var/lib/hyprbro/backup/bouncer/hyprbro-bouncer.orig
printf 'test console-login stack\n' > /etc/pam.d/site-lock
ln -s site-lock "$dst"
# A copy that started writing and then failed must not publish a partial backup.
cat > "$work/shims/cp" <<'FAIL'
#!/usr/bin/env bash
echo partial > "${!#}"
exit 23
FAIL
chmod +x "$work/shims/cp"
if PATH="$work/shims:$PATH" "$hook" >"$work/result" 2>&1; then exit 1; fi
[[ ! -e $orig && $(readlink "$dst") == site-lock ]]
rm "$work/shims/cp"
# A failure while staging the replacement must preserve the original working file.
printf '#!/bin/sh\nexit 23\n' > "$work/shims/install"
chmod +x "$work/shims/install"
if PATH="$work/shims:$PATH" "$hook" >"$work/result" 2>&1; then exit 1; fi
[[ $(readlink "$orig") == site-lock && $(readlink "$dst") == site-lock ]]
if grep -Fq ' installed' "$work/result"; then exit 1; fi
"$hook"
[[ ! -L $dst ]]
cmp "$comp/pam/hyprbro-bouncer" "$dst"
inode=$(stat -c '%i' "$dst")
"$hook"
[[ $(stat -c '%i' "$dst") == "$inode" ]]
"$hook" --uninstall
[[ $(readlink "$dst") == site-lock ]]
rm "$dst" "$orig"
"$hook"
"$hook" --uninstall
[[ ! -e $dst && ! -L $dst ]]
echo 'PAM hook passed backup failure, publish failure, repeat, restore and fresh removal checks.'
