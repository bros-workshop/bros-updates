#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# t_limine_menu.sh [WORKDIR]: the neon boot menu in the REAL Limine (QEMU + OVMF, user only, throwaway ESP).
# For each panel size the generated ESP is booted and the menu's framebuffer is compared with limlayout's
# prediction (the wallpaper was drawn around that prediction): pixel-exact, or it fails. Also: the snapshot list
# expanded (12 snapshots, scrolling window), a font whose hash fails (Limine's own font: the art must still line
# up), text mode (graphics: no) and the entry editor, as screenshots.
set -uo pipefail
here=$(dirname "$(readlink -f "$0")")
dropin=$(dirname "$here")
W=${1:-${TMPDIR:-/var/tmp}/dropin-t-limine-menu}
mkdir -p "$W"; W=$(readlink -f "$W")
fails=0
ok() { echo "ok   $*"; }
bad() { echo "FAIL $*"; fails=$((fails + 1)); }
command -v qemu-system-x86_64 >/dev/null && [ -f /usr/share/edk2/x64/OVMF_CODE.4m.fd ] || { echo "skip: qemu/ovmf missing"; exit 0; }
# Only the qemu-lock opt-out provides both KVM and the shared VM lock.
if [[ ! -c /dev/kvm ]] || ! exec {vm_lock}<"$HOME/.cache/hyprbro/qemu/vm.lock"; then
    echo "Run with HYPRBRO_TEST_ALLOW=qemu-lock tools/testguard run bash dropin/test/t_limine_menu.sh on a KVM host." >&2
    exit 3
fi
flock -n "$vm_lock" || { echo "Another guest has the VM lock. Try again later." >&2; exit 3; }
deck=${DECK:-}
boot() { # SIZE SCENARIO TAG [ENV...]: build WORK/qSIZE (once), boot in WORK/qSIZE-TAG, echo the last full-res dump
    local size=$1 scen=$2 tag=$3; shift 3
    local base="$W/q$size" q="$W/q$size-$tag"
    [ -f "$base/limine-block.conf" ] || python3 "$dropin/limine/gen_limine.py" "$base" ${deck:+--deck "$deck"} --size "$size" >/dev/null
    mkdir -p "$q"; printf x > "$q/initramfs.img"; rm -rf "${q:?}/limine"; cp -a "$base" "$q/limine"
    rm -rf "$q/shots-$scen"
    env "$@" RES="$size" FULL=1 TMPDIR="$W" timeout 120 bash "$dropin/tools/qemu/boottest.sh" "$q" "$scen" 8 >"$q/boot.log" 2>&1 || {
        cat "$q/boot.log" >&2
        return 1
    }
    ls "$q/shots-$scen/full/"*.png 2>/dev/null | grep -v -e '-sim' -e '-diff' | tail -1
}
match() { python3 "$dropin/tools/qemu/menu_match.py" "$@" | sed 's/^/     /'; return "${PIPESTATUS[0]}"; }
for size in 1920x1080 2560x1440 1366x768; do
    d=$(boot "$size" menu menu TIMEOUT=30)
    [ -n "$d" ] && match "$d" "$W/q$size" menu 1 && ok "$size: the real Limine screen is the predicted one, pixel for pixel" ||
        bad "$size: menu differs from the prediction (see ${d%.png}-diff.png)"
done
d=$(boot 1920x1080 menu-expanded expanded SNAPS=12)
[ -n "$d" ] && SNAPS=12 match "$d" "$W/q1920x1080" expanded 3 && ok "1920x1080: 12 snapshots expanded (scroll window, ↓↓↓ in its notch), pixel-exact" ||
    bad "expanded menu differs"
d=$(boot 1920x1080 menu badfont TIMEOUT=30 BADFONT=1)
[ -n "$d" ] && ALLOW_TEXT=1 match "$d" "$W/q1920x1080" menu 1 && ok "font skipped (hash mismatch): Limine's own font, the scene still lines up (art identical outside the text cells)" ||
    bad "fallback font: art misaligned"
d=$(boot 1920x1080 menu text GRAPHICS=no)
if [ -n "$d" ] && python3 -I -c 'import sys; from PIL import Image; import numpy as np; a = np.asarray(Image.open(sys.argv[1]).convert("L")); sys.exit(0 if (a > 100).mean() > 0.002 else 1)' "$d"; then
    ok "graphics: no -> text-mode menu shows (no scene, still usable): $d"
else
    bad "text mode"
fi
d=$(boot 1920x1080 menu-editor editor)
[ -n "$d" ] && ok "entry editor screenshot: $d" || bad "editor"
echo "$fails failure(s)"
exit $fails
