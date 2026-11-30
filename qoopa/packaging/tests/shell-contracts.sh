#!/usr/bin/env bash
# Run as an unprivileged user in an isolated Arch environment with Sway and software EGL.
set -euo pipefail

if [[ ${1:-} != --private ]]; then
  scratch=$(realpath -- "${1:?New disposable directory required}")
  mkdir -- "$scratch"
  mkdir -m 700 "$scratch/run"
  exec env -i PATH=/usr/bin LANG=C.UTF-8 HOME="$scratch" XDG_RUNTIME_DIR="$scratch/run" \
    XDG_CONFIG_HOME="$scratch/config" XDG_STATE_HOME="$scratch/state" \
    XDG_DATA_HOME="$scratch/data" XDG_CACHE_HOME="$scratch/cache" \
    XDG_SESSION_TYPE=wayland XDG_CURRENT_DESKTOP=sway LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2 \
    dbus-run-session -- bash "$(realpath -- "$0")" --private
fi
: "${DBUS_SESSION_BUS_ADDRESS:?Private session bus required}"
export DBUS_SYSTEM_BUS_ADDRESS=$DBUS_SESSION_BUS_ADDRESS
panel=hyprbro/topshelf:notifications
plugin="$XDG_DATA_HOME/noctalia/plugins/history-fixture"
mkdir -p "$plugin" "$XDG_CONFIG_HOME/noctalia" "$XDG_STATE_HOME/noctalia"
: > "$XDG_STATE_HOME/noctalia/.setup-complete"
printf '%064d\n' 1 > "$XDG_STATE_HOME/noctalia/storage.key"
chmod 600 "$XDG_STATE_HOME/noctalia/storage.key"

cat > "$XDG_CONFIG_HOME/noctalia/config.toml" <<'TOML'
[shell]
offline_mode = true

[plugins]
enabled = ["hyprbro/topshelf"]

[notification]
enable_daemon = true
history_retention_hours = 24
bros_style = "prism"
bros_tint = "angelic"
bros_motion = "full"
filter_order = ["private"]

[notification.filter.private]
match = "Private Fixture"
show_toast = false
save_history = false
play_sound = false
TOML
cat > "$plugin/plugin.toml" <<'TOML'
id = "hyprbro/topshelf"
name = "History Fixture"
version = "1.0.0"
plugin_api = 56
author = "BrOS"
license = "MIT"

[[panel]]
id = "notifications"
entry = "history.luau"
width = 360
height = "content"
max_height = 480
placement = "floating"

[[panel]]
id = "ordinary"
entry = "ordinary.luau"
width = 360
height = "content"
max_height = 480
placement = "floating"
TOML
cat > "$plugin/ordinary.luau" <<'LUAU'
function onOpen()
  assert(panel.notificationHistory == nil)
  assert(panel.notificationHistoryCommand == nil)
  panel.render(ui.column({}, {ui.label({text = "Ordinary panel"})}))
  noctalia.log("qoopa-history-scope-ok")
end
LUAU
cat > "$plugin/history.luau" <<'LUAU'
local id, serial

function onOpen()
  local snapshot = assert(panel.notificationHistory())
  assert(snapshot.retentionHours == 24)
  assert(panel.notificationHistory(snapshot.revision) == nil)
  assert(panel.notificationHistorySearchKey("Café") == panel.notificationHistorySearchKey("CAFE"))
  for _, row in snapshot.rows do
    assert(row.title ~= "Fixture excluded")
    if row.title == "Fixture visible" then
      id, serial = row.id, row.serial
    end
  end
  assert(id and serial)
  panel.render(ui.column({}, {ui.label({text = "Fixture visible"})}))
  noctalia.log("qoopa-history-snapshot-ok")
end

function onIpc(event)
  if event == "mark-read" then
    panel.notificationHistoryCommand("read", id, serial)
  end
end

function onHistoryCommand(ok)
  assert(ok)
  for _, row in assert(panel.notificationHistory()).rows do
    if row.id == id then
      assert(row.seen)
      noctalia.log("qoopa-history-command-ok")
      return
    end
  end
  error("Fixture notification missing")
end
LUAU

cat > "$HOME/sway.conf" <<'CONF'
output HEADLESS-1 mode 900x600
seat seat0 fallback true
CONF
sway_pid=
shell_pid=
cleanup() {
  if [[ -n $shell_pid ]]; then kill "$shell_pid" 2>/dev/null || true; wait "$shell_pid" || true; fi
  if [[ -n $sway_pid ]]; then kill "$sway_pid" 2>/dev/null || true; wait "$sway_pid" || true; fi
}
trap cleanup EXIT
WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1 WLR_HEADLESS_OUTPUTS=1 \
  sway -c "$HOME/sway.conf" > "$HOME/sway.log" 2>&1 &
sway_pid=$!

wait_for() {
  local attempts=100
  until "$@"; do
    (( --attempts > 0 )) || return 1
    sleep 0.1
  done
}
display_ready() {
  local socket
  for socket in "$XDG_RUNTIME_DIR"/wayland-*; do
    if [[ -S $socket ]]; then
      export WAYLAND_DISPLAY=${socket##*/}
      return 0
    fi
  done
  return 1
}
msg() { timeout 5 noctalia msg "$@"; }
status_ready() { msg status > "$HOME/status.json" 2>/dev/null; }
check_status() {
  wait_for status_ready
  jq -e '.bros_cue_hooks == 1 and .bros_notification_history == 1 and
    .bros_prism_toast == 1 and .bros_prism_controls == 1' "$HOME/status.json"
}
wait_for display_ready
noctalia > "$HOME/noctalia.log" 2>&1 &
shell_pid=$!
check_status
disabled=$(msg notification-prism-test state 2>&1 || true)
[[ $disabled == *'test clock disabled'* ]]
kill "$shell_pid"
wait "$shell_pid" || true
shell_pid=
NOCTALIA_PRISM_TESTCLOCK=1 noctalia > "$HOME/testclock.log" 2>&1 &
shell_pid=$!
check_status
for tier in full calm still config; do [[ $(msg notification-tier "$tier") == ok ]]; done
[[ $(msg notification-dnd-set off) == ok ]]

notify() {
  gdbus call --session --timeout 2 --dest org.freedesktop.Notifications --object-path /org/freedesktop/Notifications \
    --method org.freedesktop.Notifications.Notify "$1" 0 '' "$2" 'Café route' '[]' '{}' 0
}
wait_for notify 'Private Fixture' 'Fixture excluded'
notify 'Visible Fixture' 'Fixture visible'
prism_ready() {
  [[ $(msg notification-prism-test form 5000) == ok ]] &&
    msg notification-prism-test state > "$HOME/prism.json" &&
    jq -e '.testClock and (.entries | length == 1) and any(.entries[]; .prism and .front >= 1.0)'       "$HOME/prism.json"
}
wait_for prism_ready
[[ $(msg panel-toggle "$panel") == ok ]]
fixture_log="$XDG_CACHE_HOME/noctalia/noctalia.log"
wait_for grep -Fq qoopa-history-snapshot-ok "$fixture_log"
msg plugin "$panel" all mark-read
wait_for grep -Fq qoopa-history-command-ok "$fixture_log"
[[ $(msg panel-toggle "$panel") == ok ]]
[[ $(msg panel-toggle hyprbro/topshelf:ordinary) == ok ]]
wait_for grep -Fq qoopa-history-scope-ok "$fixture_log"
printf 'Verified installed IPC, native Prism state, and the panel history bridge\n'
