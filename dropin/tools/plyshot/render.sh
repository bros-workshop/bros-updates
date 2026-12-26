#!/usr/bin/env bash
# render.sh THEME_DIR OUT [ACT|-] [MODE] [SIZE] [SECONDS] [FPS] [EVENT...]
# Runs plyshot inside a bwrap sandbox (no /dev/tty*, no /dev/dri, no network) against a copy of the theme
# with the act pinned (ACT=- keeps the shuffle). SIZE is WxH, or WxH+WxH for two displays.
# PLYSHOT_EXACT=1 keeps every frame on time on a busy computer (for films). Writes OUT/frames.rgba, OUT/frames.txt, OUT/log.
set -euo pipefail
here=$(dirname "$(readlink -f "$0")")
theme=$(readlink -f "$1") out=$2 act=${3:--} mode=${4:-boot} size=${5:-960x540} secs=${6:-6} fps=${7:-10}
shift $(( $# < 7 ? $# : 7 ))
mkdir -p "$out"; out=$(readlink -f "$out")
work="$out/theme"; mkdir -p "$work"; cp -a "$theme"/. "$work"/
if [ "$act" != "-" ]; then sed -i "s/^cfg.fixed_act = .*/cfg.fixed_act = \"$act\";/" "$work/hyprbro.script"; fi
sed -i "s#^ImageDir=.*#ImageDir=$work#; s#^ScriptFile=.*#ScriptFile=$work/hyprbro.script#" "$work/hyprbro.plymouth"
heads=(${PLYSHOT_EXACT:+-x} -s "${size%%+*}"); if [[ $size == *+* ]]; then heads+=(-d "${size#*+}"); fi
bwrap --ro-bind / / --dev /dev --proc /proc --bind "$out" "$out" --unshare-all --die-with-parent --new-session \
  nice -n 10 "${PLYSHOT:-$here/plyshot}" "$work/hyprbro.plymouth" "$out" "${heads[@]}" -m "$mode" -f "$fps" -t "$secs" "$@" > "$out/log" 2>&1 || true
grep -v '^plyshot: [0-9.]* ' "$out/log" | tail -5 || true
