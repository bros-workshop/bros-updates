#!/usr/bin/env bash
# wait-idle.sh [SECONDS] - block until no live-session measurement (Lift, glass-lab, gpusample) has run for SECONDS
# (default 60). Matches on /proc/*/cmdline of *other* processes only (never this script or its parents).
need=${1:-60}; q=0
busy() {
    local p c
    for p in /proc/[0-9]*; do
        [ "${p#/proc/}" = "$$" ] && continue
        c=$( { tr '\0' ' ' < "$p/cmdline"; } 2>/dev/null ) || continue
        case "$c" in *wait-idle.sh*) continue ;; esac
        case "$c" in *"from lift.cli import"* | *gpusample.py* | *live-ab.sh* | *glass-lab/media*) return 0 ;; esac
    done
    return 1
}
while :; do
    if busy; then q=0; else q=$((q + 10)); fi
    [ "$q" -ge "$need" ] && { echo "measurements idle since $(date +%T)"; exit 0; }
    sleep 10
done
