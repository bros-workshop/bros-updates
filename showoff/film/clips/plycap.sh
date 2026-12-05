#!/usr/bin/env bash
# plycap.sh FCMEMO_SO THEME OUT ACT SIZE SECONDS FPS EVENT...
# The same jail as dropin/tools/plyshot/render.sh (bwrap: read-only /, no network, no /dev/dri, only OUT
# writable, act pinned the same way), with two film-only changes:
#  1. frames.rgba is a FIFO drained by ffmpeg (lossless ffvhuff into OUT/frames.mkv), so the wall-clock
#     capture never stalls on disk writeback (8 MB per 1080p frame).
#  2. fcmemo.so is preloaded: Plymouth's label-freetype plugin popen()s /usr/bin/fc-match for every
#     Image.Text, which held the Terminal act to a few refreshes a second; the shim runs each distinct
#     fc-match command once and replays its exact answer (same fonts, no forks).
set -euo pipefail
so=$(readlink -f "$1") theme=$(readlink -f "$2") out=$3 act=$4 size=$5 secs=$6 fps=$7; shift 7
root=${HYPRBRO_ROOT:?}
here=$root/dropin/tools/plyshot
mkdir -p "$out"; out=$(readlink -f "$out")
rm -rf "$out/theme"; rm -f "$out/frames.rgba" "$out/frames.mkv" "$out/frames.txt"
work="$out/theme"; mkdir -p "$work"; cp -a "$theme"/. "$work"/
if [ "$act" != "-" ]; then sed -i "s/^cfg.fixed_act = .*/cfg.fixed_act = \"$act\";/" "$work/hyprbro.script"; fi
sed -i "s#^ImageDir=.*#ImageDir=$work#; s#^ScriptFile=.*#ScriptFile=$work/hyprbro.script#" "$work/hyprbro.plymouth"
mkfifo "$out/frames.rgba"
ffmpeg -nostdin -v error -y -f rawvideo -pixel_format bgra -video_size "$size" -framerate "$fps" -i "$out/frames.rgba" -vf "${PLYCAP_VF:-null}" \
    -c:v ffvhuff -pix_fmt bgra "$out/frames.mkv" &
ff=$!
LD_PRELOAD=$so bwrap --ro-bind / / --dev /dev --proc /proc --bind "$out" "$out" \
  --unshare-all --die-with-parent --new-session \
  nice -n 10 "$here/plyshot" "$work/hyprbro.plymouth" "$out" -s "$size" -m boot -f "$fps" -t "$secs" "$@" > "$out/log" 2>&1 || true
kill -0 $ff 2>/dev/null && timeout 2 sh -c ': > "$1"' _ "$out/frames.rgba" || true   # plyshot never opened it
wait $ff || true
rm -f "$out/frames.rgba"
grep -v '^plyshot: [0-9.]* ' "$out/log" | tail -3 || true
