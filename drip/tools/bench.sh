#!/usr/bin/env bash
# tools/bench.sh [RUNS] [EFFECT...] - GPU ms per frame of the drop-ins (content + blur-matte transforms, GL timer
# queries, offscreen harness) for a 1.44 MP window (1600x900 @1, round 1's budget size) and a 1080p window
# (1920x1080 @1), plus quality 0.5 (chill). Prints load average and GPU clock with each run, because other
# agents share this GPU. Default: 3 runs of stardust liquid portal glitch.
set -uo pipefail
cd "$(dirname "$0")/.."
RUNS=${1:-3}; shift || true
EFFECTS=("$@"); [ ${#EFFECTS[@]} -eq 0 ] && EFFECTS=(stardust liquid portal glitch)
export TMPDIR="${TMPDIR:-$HOME/.cache/hyprbro/tmp/drip}"
make -s harness >&2 || exit 1
mkdir -p build/assets
WPNG=assets/window-terminal.png
WSIZE=$(magick "$WPNG" -format '%wx%h' info:)
WRAW=build/assets/window-terminal.rgba
[ "$WRAW" -nt "$WPNG" ] || magick "$WPNG" -depth 8 "rgba:$WRAW"
BGRAW=build/assets/bg.rgba
[ "$BGRAW" -nt assets/bg.png ] || magick assets/bg.png -depth 8 "rgba:$BGRAW"
gpu() { cat /sys/class/drm/card*/gt_act_freq_mhz 2>/dev/null | head -n1; }
echo "# $(date -Is) $(uname -r) | GPU max $(cat /sys/class/drm/card*/gt_max_freq_mhz 2>/dev/null | head -n1) MHz"
for e in "${EFFECTS[@]}"; do
    for spec in "160,90,1600,900 1 1.0" "0,0,1920,1080 1 1.0" "0,0,1920,1080 1 0.5"; do
        read -r box scale q <<<"$spec"
        for r in $(seq 1 "$RUNS"); do
            out=$(nice -n 5 build/harness --window "$WRAW" --wsize "$WSIZE" --bg "$BGRAW" --fb 1920x1080 --box "$box" --seed 0.37 \
                  --scale "$scale" --effect "$e" --quality "$q" --bench 2>&1 | grep '^bench')
            printf '%s | load %s | GPU %s MHz\n' "$out" "$(cut -d' ' -f1 /proc/loadavg)" "$(gpu)"
        done
    done
done
