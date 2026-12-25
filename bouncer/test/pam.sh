#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Exercise the privileged hook on a private PAM directory with no host writes.
set -euo pipefail
comp=$(realpath "$(dirname "$0")/..")
if [[ ${1:-} != --inside && ${1:-} != --bad-visudo ]]; then
    work=$(mktemp -d)
    trap 'rm -rf -- "$work"' EXIT
    mkdir -p "$work"/{etc/pam.d,etc/security,etc/sudoers.d,state,shims,hypr,local}
    touch "$work/etc/pam.d/login"
    for file in lockdead.png lockdead2.png; do echo original > "$work/hypr/$file"; done
    # The jail's /etc is replaced, so the guard (getent passwd) needs the host's account files inside it.
    cp /etc/passwd /etc/group "$work/etc/"
    world=(bwrap --unshare-all --uid 0 --gid 0 --ro-bind / / --overlay-src /usr --tmp-overlay /usr --tmpfs /usr/lib/hyprbro
        --dev /dev --proc /proc
        --bind "$work/etc" /etc --tmpfs /run --bind "$work/hypr" /usr/share/hypr
        --bind "$work/local" /usr/local/share --bind "$work/state" /var/lib --bind "$work" "$work")
    "${world[@]}" -- "$0" --inside "$work"
    printf '#!/bin/sh\nexit 1\n' > "$work/shims/visudo"
    chmod +x "$work/shims/visudo"
    "${world[@]}" --ro-bind "$work/shims/visudo" /usr/bin/visudo -- "$0" --bad-visudo "$work"
    exit
fi
work=$2
[[ $(id -u) == 0 && /etc -ef "$work/etc" && /var/lib -ef "$work/state" ]]
printf 'root:x:0:0:Test root:/root:/bin/sh\n' > /etc/passwd
printf 'root:x:0:\n' > /etc/group
policy=$comp/tools/password-policy.py
conf=/etc/security/faillock.conf
rule=/etc/sudoers.d/90-bros-faillock
printf '# Site configuration\nfail_interval = 123\naudit\nsilent\ndeny 3\n' > "$conf"
cp "$conf" "$work/original"
chmod 0640 "$conf"
hook=$comp/hooks/install-root
if [[ $1 == --bad-visudo ]]; then
    # A failed validation must not publish either file.
    if "$hook" >"$work/result" 2>&1; then exit 1; fi
    grep -q 'visudo.*returned non-zero exit status 1' "$work/result"
    cmp "$conf" "$work/original"
    [[ ! -e $rule && ! -e /usr/lib/hyprbro/bros-password ]]
    echo 'Failed visudo validation left the policy and sudoers untouched.'
    exit
fi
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
for file in lockdead.png lockdead2.png; do
    cmp "$comp/recovery/$file" "/usr/share/hypr/$file"
    echo updated > "/usr/share/hypr/$file"
done
grep -qx 'Exec = /usr/local/share/bros-lock/refresh' /etc/pacman.d/hooks/98-bros-lock.hook
/usr/local/share/bros-lock/refresh
for file in lockdead.png lockdead2.png; do cmp "$comp/recovery/$file" "/usr/share/hypr/$file"; done
inode=$(stat -c '%i' "$dst")
"$hook"
[[ $(stat -c '%i' "$dst") == "$inode" ]]
editor=/usr/lib/hyprbro/bros-password
cmp "$policy" "$editor"
[[ $(stat -c '%a %u %g' "$editor") == '755 0 0' ]]
echo old > "$editor"
"$hook"
cmp "$policy" "$editor"
"$editor" set tries 10
[[ $("$policy" get tries) == 10 ]]
"$editor" set tries 6
"$hook" --uninstall
[[ ! -e $editor ]]
[[ $(readlink "$dst") == site-lock ]]
for file in lockdead.png lockdead2.png; do grep -qx updated "/usr/share/hypr/$file"; done
[[ ! -e /etc/pacman.d/hooks/98-bros-lock.hook ]]
echo "Both lock textures survived replacement and restored the latest originals."
rm "$dst" "$orig"
"$hook"
"$hook" --uninstall
[[ ! -e $dst && ! -L $dst ]]
echo 'PAM hook passed backup failure, publish failure, repeat, restore and fresh removal checks.'

# First install, reconfiguration, policy preservation, rollback, and validation failure.
[[ $(stat -c '%a' "$conf") == 640 ]]
cmp "$conf" "$work/original"
[[ ! -e $rule ]]
"$hook"
grep -qx 'deny = 6' "$conf"
grep -qx 'unlock_time = 60' "$conf"
grep -qx 'fail_interval = 123' "$conf"
grep -qx audit "$conf"
if grep -qx silent "$conf"; then exit 1; fi
grep -qx 'Defaults !pam_silent' "$rule"
[[ $(stat -c '%a' "$rule") == 440 ]]
/usr/bin/visudo -cf "$rule"
# A review pins both fields. Reject a stale sibling and a stale undo without
# touching either managed file. Turning off the limit must retain the wait.
[[ $("$policy" normalize lockout five minutes --if-current 6 "one minute") == 300 ]]
[[ $("$policy" prepare lockout five minutes) == "300 6 60" ]]
[[ $("$policy" prepare tries 6 --if-current never "five minutes") == "6 0 300" ]]
[[ $("$policy" prepare tries 10 --if-current 7 90) == "10 7 90" ]]
if "$policy" prepare tries 7 --if-current 7 90 >"$work/result" 2>&1; then exit 1; fi
if "$policy" prepare tries 6 --if-current 7 604801 >"$work/result" 2>&1; then exit 1; fi
"$policy" set tries never --if-current 6 "one minute"
[[ $("$policy" get lockout) == "one minute" ]]
cp "$conf" "$work/reviewed"
before=$(stat -c '%i' "$rule")
if "$policy" set lockout 300 --if-current 6 "one minute" >"$work/result" 2>&1; then exit 1; fi
grep -q 'Review both choices again' "$work/result"
cmp "$conf" "$work/reviewed"
"$policy" set lockout 300 --if-current never "one minute"
[[ $("$policy" get tries) == never ]]
cp "$conf" "$work/reviewed"
if "$policy" set tries 6 --if-current never "one minute" >"$work/result" 2>&1; then exit 1; fi
grep -q 'Review both choices again' "$work/result"
if "$policy" set tries 6 --if-current never invalid >"$work/result" 2>&1; then exit 1; fi
cmp "$conf" "$work/reviewed"
[[ $(stat -c '%i' "$rule") == "$before" ]]
"$policy" set lockout 60 --if-current never "five minutes"
"$policy" set tries 6 --if-current never "one minute"
grep -qx 'fail_interval = 123' "$conf"
grep -qx audit "$conf"
echo 'Reviewed policy preserved both settings and refused stale changes.'
"$policy" set tries never
"$policy" set lockout 10 seconds
"$hook"
grep -qx 'deny = 0' "$conf"
grep -qx 'unlock_time = 10' "$conf"
"$hook" --uninstall
cmp "$conf" "$work/original"
[[ $(stat -c '%a' "$conf") == 640 && ! -e $rule ]]
# Preserve an existing root lockout policy by declining to alter its shared threshold.
printf '\neven_deny_root\n' >> "$conf"
cp "$conf" "$work/root-policy"
if "$hook"; then exit 1; fi
cmp "$conf" "$work/root-policy"
[[ ! -e $rule ]]
rm "$conf"
"$hook"
"$hook" --uninstall
[[ ! -e $conf && ! -e $rule ]]

# Exercise the production PAM conversation against private, fixture-only services.
if [[ -n ${BOUNCER_PAM_BIN:-} ]]; then
    printf '%s' 'The account is locked due to 6 failed logins.' > /etc/lockout-message
    printf '%s' '(1 minute left to unlock)' > /etc/lockout-time
    printf 'auth required pam_echo.so file=/etc/lockout-message\nauth required pam_echo.so file=/etc/lockout-time\nauth required pam_deny.so\n' > /etc/pam.d/fixture-deny
    printf 'auth required pam_permit.so\n' > /etc/pam.d/fixture-allow
    if "$BOUNCER_PAM_BIN" auth-helper fixture-deny </dev/null >"$work/reply"; then exit 1; fi
    grep -qx 'INFO The account is locked due to 6 failed logins.' "$work/reply"
    grep -qx 'INFO (1 minute left to unlock)' "$work/reply"
    grep -Eq '^(DENIED|FAIL) ' "$work/reply"
    [[ $("$BOUNCER_PAM_BIN" auth-helper fixture-allow </dev/null) == OK ]]
    echo 'Production PAM conversation passed private permit/deny and lockout-message checks.'
fi
echo 'Password policy passed isolated validation, repeat, reconfigure, and restore checks.'
