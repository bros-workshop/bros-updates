#!/usr/bin/env bash
# core/privacy/system.sh [--uninstall] — BrOS's system-wide privacy defaults (docs/PRIVACY.md).
# Run as root by core/hooks/install-root (fresh installs, `bro install`, and every update's root step).
# Owner, 2026-12-13: "Anything we built on purpose is exempt, anything that's a holdover gets scrutiny for necessity."
# The first three are holdovers from the base distribution that contact servers by themselves and that BrOS does not need:
#   1. NetworkManager's connectivity check (Arch's package asks ping.archlinux.org on every connection and every 5 min)
#      -> /etc/NetworkManager/conf.d/90-bros-privacy.conf turns it off. The Wi-Fi panel checks once, on request.
#   2. cachyos-rate-mirrors.timer (tests every Arch and CachyOS mirror three times a month; BrOS's fixed release does
#      not read the vendor mirror lists) -> disabled (its timers.target.wants link removed) and stopped.
#   3. Firefox's stock telemetry, studies, sponsored content, new-tab weather and online suggestions
#      -> /etc/firefox/policies/policies.json. A policies file somebody else put there is left alone.
#   4. systemd-timesyncd's servers: the vendor file adds Google and Arch as fallbacks. Whoever sets the clock from the
#      internet asks time.cloudflare.com alone. The service itself is left as it is, on or off.
#      -> /etc/systemd/timesyncd.conf.d/20-bros-clock.conf
# --uninstall removes only unmodified managed files and restores the stock timer link if still absent.
# PRIVACY_ROOT=DIR applies to a root tree other than / (tests); then nothing live is touched.
# HYPRBRO_DRY_RUN=1 prints what would change and changes nothing.
{
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ROOT=${PRIVACY_ROOT:-/}
ROOT=${ROOT%/}
LIVE=0
[ -z "$ROOT" ] && [ "$(id -u)" = 0 ] && [ -d /run/systemd/system ] && LIVE=1
if [ -z "$ROOT" ] && [ "$(id -u)" != 0 ] && [ "${HYPRBRO_DRY_RUN:-0}" != 1 ]; then
    echo "core privacy: must run as root" >&2; exit 1
fi
DRY=${HYPRBRO_DRY_RUN:-0}
STATE=$ROOT/var/lib/hyprbro/backup/core/privacy
NM_CONF=$ROOT/etc/NetworkManager/conf.d/90-bros-privacy.conf
FF_POL=$ROOT/etc/firefox/policies/policies.json
TIME_CONF=$ROOT/etc/systemd/timesyncd.conf.d/20-bros-clock.conf
TIMER=cachyos-rate-mirrors.timer
TIMER_LINK=$ROOT/etc/systemd/system/timers.target.wants/$TIMER
say() { echo "core privacy: $*"; }
act() { if [ "$DRY" = 1 ]; then say "would: $*"; else "$@"; fi; }
sha() { sha256sum "$1" | cut -d' ' -f1; }

NM_HASH=$STATE/networkmanager.sha256
FF_HASH=$STATE/firefox-policies.sha256
TIME_HASH=$STATE/clock.sha256
SAVED_TIMER=$STATE/$TIMER.was-enabled
VENDOR_TIMER=/usr/lib/systemd/system/$TIMER
# The first version shipped the exact file below without a checksum record.
# A comment alone never proves ownership of an administrator's configuration.
OLD_NM=330201e58838de131731be2ad5fc60494a485c356e4cb71b183686ac051e8dd8

# Never follow a link in either configuration tree, even a dangling link.
plain_path() {
    local part=$1
    while [ "$part" != "$ROOT" ] && [ -n "$part" ]; do
        [ ! -L "$part" ] || return 1
        part=${part%/*}
    done
}
managed() {
    local file=$1 record=$2
    plain_path "$file" && [ -f "$file" ] || return 1
    if [ -f "$record" ]; then
        [ "$(sha "$file")" = "$(cat "$record")" ]
    else
        [ "$file" = "$NM_CONF" ] && [ "$(sha "$file")" = "$OLD_NM" ]
    fi
}
may_install() {
    # A missing file with a record indicates the owner removed it.
    { plain_path "$1" && [ ! -e "$1" ] && [ ! -e "$2" ]; } || managed "$1" "$2"
}
vendor_link() {
    [ "$1" = "$VENDOR_TIMER" ] || [ "$1" = "../../../..$VENDOR_TIMER" ]
}

for record in "$NM_HASH" "$FF_HASH" "$TIME_HASH" "$SAVED_TIMER" "$STATE/created-firefox" "$STATE/created-firefox-policies"; do
    plain_path "$record" || { say "skipping privacy defaults because $record uses a symbolic link"; exit 0; }
done

if [ "${1:-}" = --uninstall ]; then
    if managed "$NM_CONF" "$NM_HASH"; then
        act rm -f -- "$NM_CONF"; say "removed BrOS's NetworkManager configuration"
        [ "$LIVE" = 1 ] && [ "$DRY" != 1 ] && { nmcli general reload conf >/dev/null 2>&1 || true; }
    fi
    if managed "$FF_POL" "$FF_HASH"; then
        act rm -f -- "$FF_POL"
        say "removed BrOS's Firefox policies"
    fi
    if managed "$TIME_CONF" "$TIME_HASH"; then
        act rm -f -- "$TIME_CONF"
        [ "$DRY" = 1 ] || rmdir "${TIME_CONF%/*}" 2>/dev/null || true
        say "removed BrOS's time server choice"
        [ "$LIVE" = 1 ] && [ "$DRY" != 1 ] && { systemctl try-restart systemd-timesyncd.service >/dev/null 2>&1 || true; }
    fi
    for dir in firefox/policies firefox; do
        marker=$STATE/created-${dir//\//-}
        if [ -f "$marker" ]; then
            if [ "$DRY" != 1 ] && plain_path "$ROOT/etc/$dir"; then
                rmdir "$ROOT/etc/$dir" 2>/dev/null || true
            fi
            act rm -f -- "$marker"
        fi
    done
    if [ -f "$SAVED_TIMER" ]; then
        target=$(cat "$SAVED_TIMER")
        # Older installs wrote an empty marker for the absolute vendor link.
        target=${target:-$VENDOR_TIMER}
        if plain_path "$TIMER_LINK" && [ ! -e "$TIMER_LINK" ] && vendor_link "$target"; then
            act mkdir -p "$(dirname "$TIMER_LINK")"
            act ln -s "$target" "$TIMER_LINK"
            [ "$LIVE" = 1 ] && [ "$DRY" != 1 ] && { systemctl daemon-reload && systemctl start "$TIMER" || true; }
            say "re-enabled automatic package mirror checks"
        fi
        act rm -f -- "$SAVED_TIMER"
    fi
    act rm -f -- "$NM_HASH" "$FF_HASH" "$TIME_HASH"
    if [ "$DRY" != 1 ]; then rmdir "$STATE" 2>/dev/null || true; fi
    exit 0
fi

[ "$DRY" = 1 ] || install -d -m 0755 "$STATE"

# 1. NetworkManager connectivity check
if plain_path "$NM_CONF" && [ ! -e "$NM_CONF" ] && [ -f "$NM_HASH" ]; then
    say "did not reinstall $NM_CONF because it was removed locally"
elif ! may_install "$NM_CONF" "$NM_HASH"; then
    say "left $NM_CONF alone to preserve local settings"
elif ! cmp -s "$HERE/90-bros-privacy.conf" "$NM_CONF"; then
    act install -D -m 0644 "$HERE/90-bros-privacy.conf" "$NM_CONF"
    [ "$DRY" = 1 ] || sha "$NM_CONF" > "$NM_HASH"
    say "NetworkManager no longer asks ping.archlinux.org whether you are online ($NM_CONF)"
    [ "$LIVE" = 1 ] && [ "$DRY" != 1 ] && { nmcli general reload conf >/dev/null 2>&1 || say "NetworkManager reads it at the next restart"; }
fi

# 2. Only the original vendor link. A later local re-enable wins.
if [ ! -e "$SAVED_TIMER" ] && plain_path "${TIMER_LINK%/*}" && [ -L "$TIMER_LINK" ] &&
    target=$(readlink "$TIMER_LINK") && vendor_link "$target"; then
    [ "$DRY" = 1 ] || printf '%s\n' "$target" > "$SAVED_TIMER"
    act rm -f -- "$TIMER_LINK"
    [ "$LIVE" = 1 ] && [ "$DRY" != 1 ] && { systemctl stop "$TIMER" >/dev/null 2>&1 || true; systemctl daemon-reload || true; }
    say "turned off automatic mirror checks because BrOS uses a fixed package list"
fi

# 3. Firefox policies
if plain_path "$FF_POL" && [ ! -e "$FF_POL" ] && [ -f "$FF_HASH" ]; then
    say "did not reinstall $FF_POL because it was removed locally"
elif ! may_install "$FF_POL" "$FF_HASH"; then
    say "left $FF_POL as it is to preserve somebody else's Firefox policies"
elif ! cmp -s "$HERE/firefox-policies.json" "$FF_POL"; then
    for dir in firefox firefox/policies; do
        if [ "$DRY" != 1 ] && [ ! -d "$ROOT/etc/$dir" ]; then
            : > "$STATE/created-${dir//\//-}"
        fi
    done
    act install -D -m 0644 "$HERE/firefox-policies.json" "$FF_POL"
    [ "$DRY" = 1 ] || sha "$FF_POL" > "$FF_HASH"
    say "Firefox: telemetry, studies, sponsored content, new-tab weather and online suggestions off ($FF_POL)"
fi

# 4. Time servers. Setup writes the same file, so the first start only records it.
if [ ! -e "$TIME_HASH" ] && plain_path "$TIME_CONF" && cmp -s "$HERE/20-bros-clock.conf" "$TIME_CONF"; then
    [ "$DRY" = 1 ] || sha "$TIME_CONF" > "$TIME_HASH"
elif plain_path "$TIME_CONF" && [ ! -e "$TIME_CONF" ] && [ -f "$TIME_HASH" ]; then
    say "did not reinstall $TIME_CONF because it was removed locally"
elif ! may_install "$TIME_CONF" "$TIME_HASH"; then
    say "left $TIME_CONF alone to preserve local settings"
elif ! cmp -s "$HERE/20-bros-clock.conf" "$TIME_CONF"; then
    act install -D -m 0644 "$HERE/20-bros-clock.conf" "$TIME_CONF"
    [ "$DRY" = 1 ] || sha "$TIME_CONF" > "$TIME_HASH"
    say "a clock set from the internet asks time.cloudflare.com alone ($TIME_CONF)"
    # Only where it already runs. Nothing here turns it on.
    [ "$LIVE" = 1 ] && [ "$DRY" != 1 ] && { systemctl try-restart systemd-timesyncd.service >/dev/null 2>&1 || true; }
fi
exit 0
}
