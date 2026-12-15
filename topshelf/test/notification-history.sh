#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Exercise the real Noctalia manager and Top Shelf panel in the private testbed.
# Usage: notification-history.sh NOCTALIA_BINARY ABSOLUTE_SCRATCH_DIR
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
TS_NOCTALIA_BIN=$(realpath -- "${1:?candidate Noctalia binary}")
export TS_NOCTALIA_BIN
scratch=${2:?new per-task scratch directory}
[[ $scratch == /* && -x $TS_NOCTALIA_BIN && ! -e $scratch/home ]]
mkdir -p "$scratch/home/.config/noctalia" "$scratch/home/.local/state/noctalia"
(umask 077; python3 -c 'import secrets; print(secrets.token_hex(32))' > "$scratch/home/.local/state/noctalia/storage.key")
cat > "$scratch/home/.config/noctalia/zzz-history-test.toml" <<'TOML'
[notification]
filter_order = ["history_private"]
history_retention_hours = 24

[notification.filter.history_private]
match = "Private App"
save_history = false
show_toast = false
play_sound = false

[plugin_settings."hyprbro/topshelf"]
island = false
TOML
export TS_SANDBOX="$scratch/home" TS_OUT="$scratch/out" SHOTS="$scratch/shots"
TS_PLUGIN="$scratch/plugin"
cp -a --reflink=auto -- "$(dirname "$here")/plugin" "$TS_PLUGIN"
export TS_PLUGIN
bed="$here/testbed.sh"
panel=hyprbro/topshelf:notifications
log="$TS_SANDBOX/.cache/noctalia/noctalia.log"
fixture_pid=
started=0
cleanup() {
    if [[ -n $fixture_pid ]]; then kill "$fixture_pid" 2>/dev/null || true; fi
    if (( started )); then "$bed" stop; fi
}
trap cleanup EXIT

"$bed" start
started=1
"$bed" hc dismissnotify >/dev/null
for _ in {1..40}; do
    if "$bed" msg status | jq -e '.bros_notification_history == 1' >/dev/null; then break; fi
    sleep 0.1
done
"$bed" msg status | jq -e '.bros_notification_history == 1' >/dev/null
"$bed" msg notification-dnd-set on >/dev/null
"$bed" run /usr/bin/python3 - "$scratch" <<'PY' &
import sys
from pathlib import Path
from gi.repository import Gio, GLib

scratch = Path(sys.argv[1])
bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
name = 'org.freedesktop.Notifications'
path = '/org/freedesktop/Notifications'


def post(app, title, body, actions=(), hints=None, timeout=0, replaces=0):
    reply = bus.call_sync(
        name, path, name, 'Notify',
        GLib.Variant('(susssasa{sv}i)', (app, replaces, '', title, body, actions, hints or {}, timeout)),
        None, Gio.DBusCallFlags.NONE, 3000, None
    )
    return reply.unpack()[0]


def action(*args):
    notification, key = args[5].unpack()
    with (scratch / 'actions').open('a') as f:
        print(notification, key, file=f)


bus.signal_subscribe(name, name, 'ActionInvoked', path, None, Gio.DBusSignalFlags.NONE, action)
trail = post('Trail Desk', 'Trail map', 'Café route\nFollow the ridge past the shelter.',
             ('default', '', 'open-map', 'Open map'))
for i in range(1, 15):
    post('Workshop', f'Delivery {i:02}', f'Fictional bench number {i}')
note = post('Workshop', 'Draft status', 'Working copy')
post('Workshop', 'Pack ready', 'Workshop replacement', replaces=note)
post('Quiet App', 'Low urgency', 'SKIP-LOW', hints={'urgency': GLib.Variant('y', 0)})
post('Quiet App', 'Private transient', 'SKIP-TRANSIENT', hints={'transient': GLib.Variant('b', True)})
post('Private App', 'Private filtered', 'SKIP-FILTER')
(scratch / 'fixture-ready').write_text(f'{trail}\n{note}\n')
GLib.MainLoop().run()
PY
fixture_pid=$!
for _ in {1..50}; do
    [[ -s $scratch/fixture-ready ]] && break
    sleep 0.1
done
mapfile -t ids < "$scratch/fixture-ready"
trail=${ids[0]}
replacement=${ids[1]}
"$bed" msg notification-dnd-set off >/dev/null

event() { "$bed" msg plugin "$panel" all "$@"; }
press() { event press "$1"; }
search() { event search "$1"; }
open_panel() { "$bed" msg panel-toggle "$panel"; }
assert_status() {
    local expected=$1 actual
    for _ in {1..40}; do
        event history-status >/dev/null 2>&1 || true
        sleep 0.1
        actual=$(rg 'topshelf history:' "$log" | tail -1 || true)
        [[ $actual == *"$expected"* ]] && return 0
    done
    printf 'expected %s; got %s\n' "$expected" "$actual" >&2
    return 1
}

assert_healthy() {
    if rg -a 'topshelf caught|hyprbro/topshelf:notifications.*(CPU budget|failed|disabled)' "$log"; then
        return 1
    fi
}

open_panel
assert_status 'total=16 matches=16 unread=16 view=list page=1'
sleep 1
"$bed" shot history
press 'Older page'
assert_status 'total=16 matches=16 unread=16 view=list page=2'
search 'draft status'
assert_status 'total=16 matches=0 unread=16 view=list page=1'
search 'CAFE ROUTE'
assert_status 'total=16 matches=1 unread=16 view=list page=1'
"$bed" shot history-search
press "Details for notification $trail"
assert_status 'total=16 matches=1 unread=15 view=detail page=1'
"$bed" shot history-detail
press 'Open map'
for _ in {1..40}; do
    [[ -s $scratch/actions ]] && break
    sleep 0.1
done
[[ $(cat "$scratch/actions") == "$trail open-map" ]]
press 'Mark unread'
assert_status 'total=16 matches=1 unread=16 view=detail page=1'
press 'Mark read'
assert_status 'total=16 matches=1 unread=15 view=detail page=1'
press 'Back to history'
search 'pack ready'
assert_status 'total=16 matches=1 unread=15 view=list page=1'
press "Details for notification $replacement"
assert_status 'total=16 matches=1 unread=14 view=detail page=1'
press 'Remove notification'
assert_status 'total=15 matches=0 unread=14 view=list page=1'
press 'History settings'
assert_status 'total=15 matches=0 unread=14 view=settings page=1 retention=24'
"$bed" shot history-settings
press 'Back to history'
press 'Do not disturb'
for _ in {1..40}; do
    [[ $("$bed" msg notification-dnd-status) == on ]] && break
    sleep 0.1
done
[[ $("$bed" msg notification-dnd-status) == on ]]
press 'Do not disturb'

history="$TS_SANDBOX/.local/state/noctalia/notification_history.enc"
[[ $(stat -c %a "$history") == 600 ]]
if rg -a -q 'Trail map|Follow the ridge|Fictional bench' "$history"; then
    echo 'Notification text was visible in the history store.' >&2
    exit 1
fi
[[ ! -e ${history%.enc}.json ]]
open_panel
sleep 0.5
open_panel
assert_status 'total=15 matches=15 unread=14 view=list page=1'
assert_healthy

kill "$fixture_pid"
wait "$fixture_pid" 2>/dev/null || true
fixture_pid=
"$bed" stop
started=0
"$bed" start
started=1
"$bed" hc dismissnotify >/dev/null
open_panel
assert_status 'total=15 matches=15 unread=14 view=list page=1'
press 'Active'
assert_status 'total=15 matches=0 unread=14 view=list page=1'
press 'Unread'
assert_status 'total=15 matches=14 unread=14 view=list page=1'
press 'Mark all read'
assert_status 'total=15 matches=0 unread=0 view=list page=1'
press 'Clear history'
assert_status 'total=15 matches=0 unread=0 view=clear page=1'
"$bed" shot history-clear
press 'Cancel'
assert_status 'total=15 matches=0 unread=0 view=list page=1'
press 'Clear history'
assert_status 'total=15 matches=0 unread=0 view=clear page=1'
"$bed" msg notification-dnd-set on >/dev/null
"$bed" run notify-send -t 0 'New after confirmation' 'Fictional arrival'
assert_status 'total=16 matches=1 unread=1 view=clear page=1'
press 'Clear 15 notifications'
assert_status 'total=16 matches=1 unread=1 view=list page=1'
press 'Clear history'
assert_status 'total=16 matches=1 unread=1 view=clear page=1'
press 'Clear 16 notifications'
assert_status 'total=0 matches=0 unread=0 view=list page=1'
assert_healthy
printf 'Notification history passed. Screenshots are in %s\n' "$SHOTS"
