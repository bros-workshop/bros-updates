#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# core/privacy/system.sh against a fake root tree: the base system's by-itself requests are turned off, a re-run
# changes nothing, somebody else's Firefox policies are kept, --uninstall puts everything back exactly, and the dry run
# writes nothing. Never touches the real /etc or systemd (PRIVACY_ROOT points at the fake tree).
T_NAME=privacy
. "$(dirname "$0")/lib.sh"
set -u
REPO=$(cd "$(dirname "$0")/../.." && pwd)
SYS=$REPO/core/privacy/system.sh
t_world privacy
F=$W/root
mkdir -p "$F/usr/lib/systemd/system" "$F/etc/systemd/system/timers.target.wants" "$F/etc/NetworkManager/conf.d"
printf '[Timer]\nOnCalendar=*-*-01,11,21\n' > "$F/usr/lib/systemd/system/cachyos-rate-mirrors.timer"
ln -s /usr/lib/systemd/system/cachyos-rate-mirrors.timer "$F/etc/systemd/system/timers.target.wants/cachyos-rate-mirrors.timer"
snap() { (cd "$F" && find . -print0 | sort -z | xargs -0 -r stat -c '%n %F %a' && find . -type f -print0 | sort -z | xargs -0 -r sha256sum && find . -type l -printf '%p -> %l\n' | sort); }
snap > "$W/before"

# dry run: says what it would do, writes nothing
out=$(PATH="$W/stubs:$PATH" HYPRBRO_DRY_RUN=1 PRIVACY_ROOT="$F" bash "$SYS" 2>&1)
check "dry run exits 0" test $? -eq 0
check "dry run names the connectivity check" grep -q 'ping.archlinux.org' <<<"$out"
snap > "$W/after-dry"
check "dry run writes nothing" cmp -s "$W/before" "$W/after-dry"

# apply
out=$(PATH="$W/stubs:$PATH" PRIVACY_ROOT="$F" bash "$SYS" 2>&1)
check "apply exits 0" test $? -eq 0
check "NetworkManager connectivity check off" grep -qx 'enabled=false' "$F/etc/NetworkManager/conf.d/90-bros-privacy.conf"
check "mirror timer no longer enabled" test ! -e "$F/etc/systemd/system/timers.target.wants/cachyos-rate-mirrors.timer" -a ! -L "$F/etc/systemd/system/timers.target.wants/cachyos-rate-mirrors.timer"
check "mirror timer unit itself untouched" test -f "$F/usr/lib/systemd/system/cachyos-rate-mirrors.timer"
check "Firefox policies installed" cmp -s "$REPO/core/privacy/firefox-policies.json" "$F/etc/firefox/policies/policies.json"
check "Firefox telemetry off in the policies" python3 -I -c 'import json,sys; p=json.load(open(sys.argv[1]))["policies"]; sys.exit(not (p["DisableTelemetry"] and p["DisableFirefoxStudies"]))' "$F/etc/firefox/policies/policies.json"
check "a clock set from the internet asks Cloudflare alone" test "$(grep -v '^#' "$F/etc/systemd/timesyncd.conf.d/20-bros-clock.conf" | LC_ALL=C sort -u | tr '\n' ' ')" = "FallbackNTP= FallbackNTP=time.cloudflare.com NTP= NTP=time.cloudflare.com [Time] "
check "and nothing turns that on" test ! -e "$F/etc/systemd/system/sysinit.target.wants"
check "nothing live was called (no systemctl or nmcli)" test ! -s "$CALLS"

# re-run: no change
snap > "$W/after-1"
out=$(PATH="$W/stubs:$PATH" PRIVACY_ROOT="$F" bash "$SYS" 2>&1)
snap > "$W/after-2"
check "a second run changes nothing" cmp -s "$W/after-1" "$W/after-2"
check "a second run says nothing" test -z "$out"

# uninstall: exactly back
PATH="$W/stubs:$PATH" PRIVACY_ROOT="$F" bash "$SYS" --uninstall >/dev/null 2>&1
snap > "$W/after-un"
if diff -u <(grep -v '^\./var' "$W/before") <(grep -v '^\./var' "$W/after-un") > "$W/diff"; then ok; else no "uninstall did not restore the tree: $(head -20 "$W/diff")"; fi
check "uninstall leaves no BrOS state behind" test ! -e "$F/var/lib/hyprbro/backup/core/privacy"

# a Firefox policies file somebody else wrote is kept, on install and on uninstall
mkdir -p "$F/etc/firefox/policies"
printf '{"policies":{"BlockAboutConfig":true}}\n' > "$F/etc/firefox/policies/policies.json"
out=$(PATH="$W/stubs:$PATH" PRIVACY_ROOT="$F" bash "$SYS" 2>&1)
check "somebody else's Firefox policies are kept" grep -q BlockAboutConfig "$F/etc/firefox/policies/policies.json"
check "and the person is told" grep -q "somebody else's Firefox policies" <<<"$out"
PATH="$W/stubs:$PATH" PRIVACY_ROOT="$F" bash "$SYS" --uninstall >/dev/null 2>&1
check "uninstall keeps somebody else's Firefox policies" grep -q BlockAboutConfig "$F/etc/firefox/policies/policies.json"

# without a mirror timer (a base that never had one), nothing about it is said or recorded
rm -rf "$F"; mkdir -p "$F/etc"
out=$(PATH="$W/stubs:$PATH" PRIVACY_ROOT="$F" bash "$SYS" 2>&1)
check_not "no timer, no timer message" grep -q rate-mirrors <<<"$out"
check "no timer, no re-enable marker" test ! -e "$F/var/lib/hyprbro/backup/core/privacy/cachyos-rate-mirrors.timer.was-enabled"
# Local changes to previously managed files must outlive both an update and removal.
NM=$F/etc/NetworkManager/conf.d/90-bros-privacy.conf
FF=$F/etc/firefox/policies/policies.json
TIMER=$F/etc/systemd/system/timers.target.wants/cachyos-rate-mirrors.timer
privacy_fixture() { PATH="$W/stubs:$PATH" PRIVACY_ROOT="$F" bash "$SYS" "$@" >/dev/null; }
printf '\n# administrator\n' >> "$NM"
printf '{"policies":{"local":true}}\n' > "$FF"
check "repeat install" privacy_fixture
check "local NM edit preserved" grep -q administrator "$NM"
check "local Firefox edit preserved" grep -q local "$FF"
check "remove managed state" privacy_fixture --uninstall
check "local NM edit survives removal" grep -q administrator "$NM"
check "local Firefox edit survives removal" grep -q local "$FF"

# A previously installed NetworkManager file had a comment instead of a checksum.
cat > "$NM" <<'LEGACY'
# installed by HyprBro core (core/privacy/system.sh): BrOS sends nothing unless you ask (docs/PRIVACY.md).
# NetworkManager's stock setting asked Arch Linux's server (http://ping.archlinux.org/nm-check.txt) on every
# connection and every five minutes. With the check off, NetworkManager reports full connectivity whenever a
# network gives a default route. The Wi-Fi panel checks once, when you ask, whether a network needs a sign-in page.
[connectivity]
enabled=false
LEGACY
cp "$NM" "$W/legacy"
printf '\n# administrator\n' >> "$NM"
check "update old edited install" privacy_fixture
check "remove old edited install" privacy_fixture --uninstall
check "old comment alone does not confer ownership" grep -q administrator "$NM"
cp "$W/legacy" "$NM"
check "update old unmodified install" privacy_fixture
check "old managed file upgraded" cmp -s "$REPO/core/privacy/90-bros-privacy.conf" "$NM"
check "remove upgraded install" privacy_fixture --uninstall
check "upgraded managed file removed" test ! -e "$NM"

# Existing administrator symlinks, including a dangling target and a custom timer.
rm -f -- "$FF"
mkdir -p "${TIMER%/*}"
ln -s "$W/no-file" "$NM"
ln -s "$W/legacy" "$FF"
ln -s /etc/systemd/system/custom.timer "$TIMER"
check "install around local links" privacy_fixture
check "uninstall around local links" privacy_fixture --uninstall
check "dangling local NM link preserved" test "$(readlink "$NM")" = "$W/no-file"
check "local Firefox link preserved" test "$(readlink "$FF")" = "$W/legacy"
check "existing custom timer link preserved" test "$(readlink "$TIMER")" = /etc/systemd/system/custom.timer
rm -f -- "$NM" "$FF" "$TIMER"
vendor=../../../../usr/lib/systemd/system/cachyos-rate-mirrors.timer
ln -s "$vendor" "$TIMER"
check "install over stock relative timer link" privacy_fixture
check "relative timer disabled" test ! -L "$TIMER"
snap > "$W/managed"
check "uninstall dry run" env PATH="$W/stubs:$PATH" HYPRBRO_DRY_RUN=1 PRIVACY_ROOT="$F" bash "$SYS" --uninstall >/dev/null
snap > "$W/dry-remove"
check "uninstall dry run changes nothing" cmp -s "$W/managed" "$W/dry-remove"
check "remove over relative timer link" privacy_fixture --uninstall
check "relative timer restored exactly" test "$(readlink "$TIMER")" = "$vendor"
check "existing Firefox directory kept" test -d "${FF%/*}"
check "reapply over stock link" privacy_fixture
rm -f -- "$NM" "$FF"
ln -s /etc/systemd/system/custom.timer "$TIMER"
out=$(PATH="$W/stubs:$PATH" PRIVACY_ROOT="$F" bash "$SYS" 2>&1)
check "reapply after local removal" test $? -eq 0
check "mentions removed NM setting" grep -Fq "did not reinstall $NM because it was removed locally" <<<"$out"
check "mentions removed Firefox policy" grep -Fq "did not reinstall $FF because it was removed locally" <<<"$out"
check_not "missing files are not described as existing policies" grep -q "somebody else's Firefox policies" <<<"$out"
check "deleted NM setting stays deleted" test ! -e "$NM"
check "deleted Firefox policy stays deleted" test ! -e "$FF"
check "remove after local replacements" privacy_fixture --uninstall
check "new local timer wins" test "$(readlink "$TIMER")" = /etc/systemd/system/custom.timer
check "all changes stayed inside fixture" test ! -s "$CALLS"

# the fresh-install bar adds nothing that goes online by itself (weather is something a person adds)
check_not "fresh-install bar has no weather widget" grep -Eq '^(start|center|end) = .*"weather"' "$REPO/core/base/noctalia/config.toml"
t_done
