#!/usr/bin/env bash
# Own only the shell we launch. Block in wait while it runs, including on a
# healthy desktop. Session shutdown and deliberate clean exits stay final.
set -u
[[ -n ${XDG_RUNTIME_DIR:-} && -n ${WAYLAND_DISPLAY:-} ]] || exec noctalia
display=$WAYLAND_DISPLAY
socket=$display
[[ $socket == /* ]] || socket=${XDG_RUNTIME_DIR:?}/$display
identity=$(stat -Lc '%d:%i' -- "$socket") || exec noctalia
same_session() {
    [[ -S $socket && $(stat -Lc '%d:%i' -- "$socket" 2>/dev/null) == "$identity" ]]
}
retries=0
while same_session; do
    started=$SECONDS
    noctalia
    result=$?
    case $result in 0|129|130|143) exit 0 ;; esac
    same_session || exit 0
    # Another launcher may already have replaced our instance.
    lock=$XDG_RUNTIME_DIR/noctalia-$display.lock
    if [[ -f $lock ]] && ! flock -n "$lock" true; then exit 0; fi
    if (( SECONDS - started >= 15 )); then retries=0; fi
    # Keep the last incident even if the notification service is gone.
    # Logging is best effort, including when storage is full.
    state=${HYPRBRO_STATE:-${XDG_STATE_HOME:-$HOME/.local/state}/hyprbro}
    if mkdir -p -- "$state" 2>/dev/null; then
        printf '%(%FT%T%z)T Top Shelf exited (%d), retry count %d\n' -1 "$result" "$retries" \
            >"$state/shell-recovery.log" || :
    fi
    if (( retries < 2 )); then
        (( retries += 1 ))
        if (( retries == 1 )); then sleep 0.2; else sleep 0.7; fi
        continue
    fi
    # No retry on a broken renderer, a lost display or a dismissed card.
    status=0
    qs -p "$HYPRBRO_ROOT/core/session/recovery.qml" || status=$?
    [[ $status == 42 ]] || exit 0
    retries=0
done
