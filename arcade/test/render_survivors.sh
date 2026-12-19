#!/usr/bin/env bash
# Reproduce the Hellfire tour through the production demo path, with SDL offscreen.
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
out=${1:?pass a fresh directory inside the guard}
mkdir -p "$out"
export HYPRBRO_DECK="$here/../longboard/decks/hellfire/deck.json" HYPRBRO_MOTION=full
export ARCADE_FONTS="$here/fonts"
capture() {
    "$here/build/hyprbro-arcade" --render "$out/$1" --seed 7 --size 1600x900 \
        --scene "${3:-survivors}" --warm "$2" --frames 1
}
# Times include the pilot's decisions and the short searches after clears.
capture start 2.125
capture lucky 3.65
capture dash 35.37
capture crossroads 12.34
capture upgrade 15.93
capture miniboss 49.32
capture volley 50.50
capture guardian 84.55
capture slam 86.1
capture hellfire 86.500
capture search 108.25
capture doors 108.86
capture gamergirl 204.870
capture hackerman 310.485
capture hyperborea 425.020
capture note 433.670
capture golden-era 524.625
capture business 630.635
capture vaporwave 739.345
capture last-door 758.13
capture zalgo 857.245
capture clear 865.45
capture end 867.940 over:survivors
capture credits 871.130 over:survivors
capture home 883.465 over:survivors
