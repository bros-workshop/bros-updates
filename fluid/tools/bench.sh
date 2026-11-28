#!/bin/bash
# Live A/B benchmark of two cursor-fluid binaries with a synthetic cursor (the real pointer is never
# moved; the effect does show on that monitor while it runs). Stops the service meanwhile.
# usage: tools/bench.sh OLD_BINARY NEW_BINARY [MONITOR] [sweep|bursts|taps] [SECONDS] [REPEATS]
# Pause the rotating border first, it saturates the GPU and drowns everything else:
#   hyprctl eval 'hl.animation({ leaf = "borderangle", enabled = false })'
unset LD_LIBRARY_PATH
T=$(dirname "$0"); A=$1; B=$2; MON=${3:-DVI-I-2}; PAT=${4:-bursts}; SECS=${5:-14}; REP=${6:-2}
systemctl --user stop cursor-fluid.service
trap 'systemctl --user start cursor-fluid.service' EXIT
one() {
  "$1" --bench $((SECS + 2)) "$MON" "$PAT" > /tmp/cf-bench.$$ 2>&1 & P=$!
  sleep 1.5
  python3 -I "$T/gpusample.py" "$SECS" "$2" | grep -E '==|Hyprland|cursor-fluid|DisplayLink'
  wait $P; grep bench: /tmp/cf-bench.$$; rm -f /tmp/cf-bench.$$
}
python3 -I "$T/gpusample.py" 5 "idle" | grep -E '==|Hyprland|DisplayLink'
for r in $(seq "$REP"); do one "$A" "A $MON $PAT"; one "$B" "B $MON $PAT"; done
