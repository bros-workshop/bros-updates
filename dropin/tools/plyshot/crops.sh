#!/usr/bin/env bash
# crops.sh OUTDIR WxH "i j k ..." CROP(WxH+X+Y) COLS -> OUTDIR/crops.png : chosen frames, cropped, tiled
set -euo pipefail
out=$1 size=$2 frames=$3 crop=$4 cols=$5
sel=$(for f in $frames; do printf 'eq(n\\,%s)+' "$f"; done); sel=${sel%+}
n=$(wc -w <<< "$frames"); rows=$(( (n + cols - 1) / cols ))
cw=${crop%%x*}; rest=${crop#*x}; ch=${rest%%+*}; xy=${rest#*+}; cx=${xy%%+*}; cy=${xy#*+}
ffmpeg -loglevel error -y -f rawvideo -pixel_format bgra -video_size "$size" -i "$out/frames.rgba" \
  -vf "select='$sel',crop=$cw:$ch:$cx:$cy,drawtext=text='%{n}':x=6:y=6:fontcolor=white@0.5:fontsize=16,tile=${cols}x${rows}:padding=4:color=0x303030" \
  -frames:v 1 "$out/crops.png"
echo "$out/crops.png"
