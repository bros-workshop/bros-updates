#!/usr/bin/env bash
# core/test/quiet/tour.sh OUT_DIR ENV_FILE SHELL_BIN — open every panel of a running quiet-proof shell, one at a time.
# Called by core/test/quiet/session.sh (inside its network jail) through the lanes' nested-session wrapper, so the
# short tour holds the nested lock and the long idle before it does not. ENV_FILE: the session's environment, one
# NAME=value per line. Appends "<epoch> open:<panel>" lines to OUT_DIR/phases.txt. About three minutes.
{
set -uo pipefail
OUT=${1:?} ENVF=${2:?} BIN=${3:?}
mapfile -t SESS_ENV < "$ENVF"
PHASES=$OUT/phases.txt
phase() { printf '%s %s\n' "$(date +%s.%N | cut -c1-14)" "$1" >> "$PHASES"; echo "[$(date +%T)] phase: $1" >> "$OUT/summary.txt"; }
msg() { env -i "${SESS_ENV[@]}" timeout 10 "$BIN" msg "$@" > /dev/null 2>&1; }
visit() { # LABEL ARGS... : open, look for 6 s, close
    phase "open:$1"
    msg "${@:2}" || echo "  (could not open $1)" >> "$OUT/summary.txt"
    sleep 6
    msg panel-close
    sleep 1
}
for p in launcher clipboard session tray-drawer; do visit "$p" panel-open "$p"; done
visit control-center panel-open control-center
for t in home audio bluetooth calendar media monitor network notifications power screen-time system weather; do
    visit "control-center/$t" panel-open control-center "$t"
done
for p in send audio wifi shelf notifications calendar media customize; do visit "topshelf:$p" panel-open "hyprbro/topshelf:$p"; done
phase "open:settings"; msg settings-open; sleep 8; msg settings-toggle; sleep 1
phase tour-done
exit 0
}
