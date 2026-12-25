# shellcheck shell=bash
# testguard: not-an-entry-point (sourced helper)
# outline/test/pointer.sh: real pointer input for the nested tests, sourced by front.sh and distort.sh.
# The mouse effects sleep until the compositor reports input, and hl.dsp.cursor.move is not input. So these tests
# move a virtual pointer with Zone's test tool.
build_pointer() {  # DIR: DIR/vinput
    local repo p
    repo=$(realpath "$(dirname "${BASH_SOURCE[0]}")/../..")
    for p in virtual-keyboard-unstable-v1 wlr-virtual-pointer-unstable-v1; do
        wayland-scanner client-header "$repo/zone/test/proto/$p.xml" "$1/$p-client-protocol.h"
        wayland-scanner private-code "$repo/zone/test/proto/$p.xml" "$1/$p-protocol.c"
    done
    # shellcheck disable=SC2046
    nice -n 10 cc -O1 -o "$1/vinput" "$repo/zone/test/vinput.c" "$1"/{virtual-keyboard,wlr-virtual-pointer}-unstable-v1-protocol.c \
        -I"$1" $(pkg-config --cflags --libs wayland-client xkbcommon)
}
glide() {  # VINPUT "X,Y"...: 30 ms apart, in pixels of the 1280x720 test output
    local tool=$1 actions
    shift
    mapfile -t actions < <(printf '%s\n' "$@" | awk -F, '{ printf "move:%.5f,%.5f\nsleep:30\n", ($1 + 0.2) / 1280, ($2 + 0.2) / 720 }')
    BOUNCER_TEST_ALLOW=1 "$tool" --output WLC "${actions[@]}"
}
