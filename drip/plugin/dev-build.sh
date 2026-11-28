#!/bin/bash
# plugin/dev-build.sh --variant broken-shader|bad-symbol - failure-injection builds for the nested inert
# tests (plugin/test/nested-test.sh inert-shader / inert-symbol). Never install these.
#   broken-shader: the burn's surface shader has a syntax error -> the effect library cannot be built ->
#                  the plugin stays inert (hooks pass-through, no transformers) and notifies once
#   bad-symbol:    the close hook looks for a symbol that doesn't exist -> close effects off, drop-ins work
set -euo pipefail
cd "$(dirname "$0")/.."
VARIANT=""
while [ $# -gt 0 ]; do case "$1" in --variant) VARIANT=$2; shift 2 ;; *) echo "unknown option $1" >&2; exit 1 ;; esac; done
OUT=build/dev-$VARIANT
mkdir -p "$OUT"
case "$VARIANT" in
    broken-shader)
        rm -rf "$OUT/glsl"; cp -r effect/glsl "$OUT/glsl"
        printf '\nthis is not GLSL;\n' >>"$OUT/glsl/surface.frag"
        python3 tools/embed_shaders.py "$OUT/glsl" "$OUT/shaders.gen.cpp"
        EXTRA="" ;;
    bad-symbol)
        python3 tools/embed_shaders.py effect/glsl "$OUT/shaders.gen.cpp"
        EXTRA="-DHYPRDRIP_TEST_BAD_SYMBOL" ;;
    *) echo "usage: $0 --variant broken-shader|bad-symbol" >&2; exit 1 ;;
esac
nice -n 10 make -s -j3 -f plugin/plugin.mk BUILD="$OUT" SHADERS_GEN="$OUT/shaders.gen.cpp" EXTRA_CXXFLAGS="$EXTRA"
echo "built $OUT/hypr-drip.so"
