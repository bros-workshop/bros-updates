#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Spotter against generated fixture roots (hardware we don't have) + schema sanity on this machine.
T_NAME=spot
. "$(dirname "$0")/lib.sh"
F="$REPO/core/test/fixtures"
out=$(mktemp -d "$TMPDIR/spot-XXXX")
for spec in "$F"/rigs/*.json; do
    n=$(basename "$spec" .json)
    rm -rf "${out:?}/$n" && mkdir -p "$out/$n/root"
    python3 -I "$F/make_rig.py" "$spec" "$out/$n/root" || { no "$n: fixture build failed"; continue; }
    if ! python3 -I "$REPO/core/spotter/spot.py" --root "$out/$n/root" --out "$out/$n/rig.json" 2>"$out/$n/err"; then
        no "$n: spot.py crashed: $(tail -n3 "$out/$n/err")"; continue
    fi
    if msg=$(python3 -I "$F/check_rig.py" "$spec" "$out/$n/rig.json"); then ok; else no "$n:"$'\n'"$msg"; fi
done
# Loaded NVIDIA modules take precedence over an installed package that could be inactive.
nvidia_root="$out/nvidia-open/root"
mkdir -p "$nvidia_root/proc/driver/nvidia"
printf '%s\n' 'NVRM version: NVIDIA UNIX x86_64 Kernel Module  570.86.16' >"$nvidia_root/proc/driver/nvidia/version"
python3 -I "$REPO/core/spotter/spot.py" --root "$nvidia_root" --out "$out/nvidia-running.json"
check "loaded proprietary driver overrides the open package" jq -e '.gpus[] | select(.vendor == "nvidia") | .nvidia.flavor == "proprietary"' "$out/nvidia-running.json"
# house-only compositor: bros-halfpipe provides hyprland, stock absent
house="$out/house/root"
mkdir -p "$house/var/lib/pacman/local/bros-halfpipe-0.57.2-1"
printf '%%NAME%%\nbros-halfpipe\n\n%%VERSION%%\n0.57.2-1\n\n%%PROVIDES%%\nhyprland=0.57.2-2\n' >"$house/var/lib/pacman/local/bros-halfpipe-0.57.2-1/desc"
python3 -I "$REPO/core/spotter/spot.py" --root "$house" --out "$out/house.json"
check "house compositor reported as hyprland version" jq -e '.session.hyprland == "0.57.2" and .session.compositor_package == "bros-halfpipe"' "$out/house.json"
check "stock rig reports compositor_package hyprland" jq -e '.session.compositor_package == "hyprland" and .session.hyprland != null' "$out/amd-desktop-144/rig.json"
# live (read-only) run must produce the documented top-level keys
if python3 -I "$REPO/core/spotter/spot.py" --no-live --out "$out/live.json" 2>"$out/live.err"; then
    for k in schema tier caps machine cpu memory gpus gpu monitors power input rapl os boot session; do
        check "live rig has .$k" jq -e "has(\"$k\")" "$out/live.json"
    done
    for c in pacer_needed gestures rapl hybrid_gpu nvidia battery vrr high_refresh hidpi multi_monitor vm; do
        check "live rig has caps.$c (bool)" jq -e ".caps.$c | type == \"boolean\"" "$out/live.json"
    done
else
    no "live spot crashed: $(tail -n3 "$out/live.err")"
fi
# history: a dock seen once is remembered after it's unplugged, even without DisplayLink packages
python3 -I - "$F/rigs/sample-undocked.json" "$out/bare.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
for k in ("displaylink", "evdi-dkms"):
    d["packages"].pop(k, None)
d["files"] = {}
d["expect"] = {}
json.dump(d, open(sys.argv[2], "w"))
PY
mkdir -p "$out/bare/root" && python3 -I "$F/make_rig.py" "$out/bare.json" "$out/bare/root"
python3 -I "$REPO/core/spotter/spot.py" --root "$out/bare/root" --out "$out/bare0.json"
check "no dock, no driver, no history: pacer not needed" jq -e '.caps.pacer_needed == false and .caps.multi_monitor == false' "$out/bare0.json"
python3 -I "$REPO/core/spotter/spot.py" --root "$out/sample-docked/root" --history "$out/hist.json" --out "$out/h1.json"
check "history written" jq -e '.max_simultaneous == 3 and (.monitors | length) == 3' "$out/hist.json"
python3 -I "$REPO/core/spotter/spot.py" --root "$out/bare/root" --history "$out/hist.json" --out "$out/h2.json"
check "remembered dock: caps say displaylink + multi monitor" jq -e '.caps.displaylink and .caps.pacer_needed and .caps.multi_monitor' "$out/h2.json"
check "remembered dock: now says 1 monitor, no displaylink" jq -e '.now.monitors == 1 and (.now.displaylink | not) and (.now.pacer_needed | not)' "$out/h2.json"
check "remembered monitors listed" jq -e '[.remembered_monitors[] | select(.displaylink)] | length == 2' "$out/h2.json"
# Repeat installs preserve sightings of identical hardware, while ordinary Spot updates last_seen.
jq '(.monitors[] | .last_seen) = 1' "$out/hist.json" >"$out/old-sightings.json"
cp "$out/old-sightings.json" "$out/hist.json"
HYPRBRO_SPOT_INSTALL=1 python3 -I "$REPO/core/spotter/spot.py" --root "$out/bare/root" --history "$out/hist.json" --out "$out/h2.json"
check "same install sightings preserve monitor records" jq -e 'all(.monitors[]; .last_seen == 1)' "$out/hist.json"
python3 -I "$REPO/core/spotter/spot.py" --root "$out/bare/root" --history "$out/hist.json" --out "$out/h2.json"
check "ordinary spot refreshes the connected monitor" jq -e 'any(.monitors[]; .last_seen != 1)' "$out/hist.json"
# overrides merge
echo '{"tier":"beast","caps":{"gestures":false}}' >"$out/ov.json"
python3 -I "$REPO/core/spotter/spot.py" --root "$out/vm-qemu/root" --overrides "$out/ov.json" --out "$out/ov-rig.json"
check "override tier" jq -e '.tier == "beast" and .caps.gestures == false and .overridden == true and .caps.vm == true' "$out/ov-rig.json"
# Two displays arriving together start two looks: each remembers what the other saw.
race=$(mktemp -d "$TMPDIR/race-XXXX")
mkdir -p "$race/bin" "$race/state" "$race/config"
cat >"$race/bin/python3" <<'PY'
#!/usr/bin/env bash
# spot.py's own order: read the history, look, write the history through one .tmp name, then the rig
while [ $# -gt 0 ]; do case "$1" in --history) hist=$2 ;; --out) out=$2 ;; esac; shift; done
seen=$(cat "$hist" 2>/dev/null || echo '[]')
sleep 0.5
jq -c --arg me "$SEES" '. + [$me]' <<<"$seen" >"$hist.tmp" && mv "$hist.tmp" "$hist"
jq -n --slurpfile all "$hist" '{monitors: $all[0]}' >"$out"
PY
chmod +x "$race/bin/python3"
look() { SEES=$1 PATH="$race/bin:$PATH" HYPRBRO_ROOT="$REPO" HYPRBRO_STATE="$race/state" HYPRBRO_CONFIG="$race/config" HYPRBRO_RIG="$race/rig.json" bash "$REPO/core/libexec/bro-spot" --quiet; }
look DP-1 & look DP-2 &
wait
check "two displays at once: both are remembered" jq -e 'sort == ["DP-1", "DP-2"]' "$race/state/rig-history.json"
check "two displays at once: the rig has both" jq -e '(.monitors | sort) == ["DP-1", "DP-2"]' "$race/rig.json"
t_done
