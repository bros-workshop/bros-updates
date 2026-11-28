#!/usr/bin/env bash
# sheet.sh OUTDIR WxH EVERY COLS [SCALE_W] -> OUTDIR/sheet.png (every Nth captured frame, tiled)
set -euo pipefail
out=$1 size=$2 every=$3 cols=$4 sw=${5:-480}
n=$(wc -l < "$out/frames.txt")
rows=$(( (n / every + cols - 1) / cols ))
ffmpeg -loglevel error -y -f rawvideo -pixel_format bgra -video_size "$size" -i "$out/frames.rgba" \
  -vf "select='not(mod(n\,$every))',scale=$sw:-1,drawtext=text='%{n}':x=6:y=6:fontcolor=white@0.6:fontsize=14,tile=${cols}x${rows}" \
  -frames:v 1 "$out/sheet.png"
echo "$out/sheet.png"
