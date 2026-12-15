#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# fluid/test/cursor-feed.sh — the slot reads Outline's cursor-shape records (outline/FORMAT.md). Offscreen: fxbook
# renders the probe effect with CF_CURSOR_SHAPE pointing at hand-written records; nothing live.
#   fluid/test/cursor-feed.sh [FXBOOK]
set -u
here=$(cd "$(dirname "$0")" && pwd)
fluid=$(dirname "$here")
FXB=${1:-$fluid/tools/fxbook}
if [ -z "${1:-}" ]; then nice -n 10 make -s -C "$fluid" fxbook >/dev/null || { echo "cursor-feed: fxbook build failed"; exit 2; }; fi
W=$(mktemp -d "${TMPDIR:-/tmp}/cursor-feed.XXXXXX")
trap 'rm -rf "$W"' EXIT
pass=0 fail=0
check() { local what=$1; shift; if "$@" >/dev/null 2>&1; then pass=$((pass + 1)); echo "  ok   $what"; else fail=$((fail + 1)); echo "  FAIL $what"; fi; }
record() {  # record FILE SERIAL FLAGS W H [PAYLOAD_BYTES]
    python3 -I -c 'import struct, sys
f, serial, flags, w, h = sys.argv[1], *map(int, sys.argv[2:6])
n = int(sys.argv[6]) if len(sys.argv) > 6 else w * h * 4
open(f, "wb").write(struct.pack("<8sIIII5f", b"BROSCUR1", serial, flags, w, h, 3, 1, 1.5, w / 1.5, h / 1.5) + bytes(n))' "$@"
}
run() {  # run FILE -> the slot's debug lines
    env -i PATH=/usr/bin:/bin HOME="$W" TMPDIR="$W" CF_DEBUG=1 CF_CURSOR_SHAPE="$1" \
        "$FXB" probe "$W/out" --size 320x200 --frames 3 2>&1 | grep "cursor shape" || true
}
record "$W/image" 7 3 36 36
check "an image record is read" grep -q "serial 7: image, 36x36 px, hotspot 3.0,1.0, scale 1.50" <(run "$W/image")
check "an unchanged record is read once" test "$(run "$W/image" | wc -l)" = 1
record "$W/hidden" 8 0 0 0
check "a hidden cursor is reported" grep -q "serial 8: hidden" <(run "$W/hidden")
record "$W/sizeonly" 9 1 0 0
check "a cursor without readable pixels is size only" grep -q "serial 9: size only" <(run "$W/sizeonly")
record "$W/short" 10 3 36 36 100
check "a truncated record is ignored" test -z "$(run "$W/short")"
record "$W/huge" 11 3 4096 4096 16
check "an oversized record is ignored" test -z "$(run "$W/huge")"
printf 'not a record' >"$W/junk"
check "junk is ignored" test -z "$(run "$W/junk")"
check "a missing feed is fine" test -z "$(run "$W/none")"
echo "cursor-feed: $pass passed, $fail failed"
[ "$fail" = 0 ]
