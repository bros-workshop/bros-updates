#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Run the REAL limine-entry-tool (the code path of every kernel install/update) against a scratch ESP that
# a bwrap sandbox bind-mounts over /boot (the real ESP is never visible), and check that our managed block
# and the lines it commented out survive while the tool rewrites a kernel entry. No root needed.
set -euo pipefail
here=$(dirname "$(readlink -f "$0")")
lib="$here/../lib/limineconf.py"
tool=/usr/lib/limine/limine-entry-tool
[ -x "$tool" ] || { echo "skip: limine-entry-tool not installed"; exit 0; }
T=${TMPDIR:-/tmp}/dropin-t-entry.$$; mkdir -p "$T/esp" "$T/in"; trap 'rm -rf "$T"' EXIT
printf '%s\n' 0123456789abcdef0123456789abcdef > "$T/in/machine-id"
cp -- "${FIXTURE:-$here/fixtures/real-cachyos-limine.conf}" "$T/in/orig.conf"
block=${1:-$T/in/block.conf}
if [ ! -f "$block" ]; then
    # the real generated block (neon style: house font, transparent terminal, the lot), hashes filled in
    python3 "$here/../limine/gen_limine.py" "$T/in/gen" --size 1920x1080 >/dev/null
    sed -e "s/@WALLPAPER_HASH@/$(b2sum "$T/in/gen/dropin-wallpaper.png" | cut -d' ' -f1)/" \
        -e "s/@FONT_HASH@/$(b2sum "$T/in/gen/dropin-font.bin" | cut -d' ' -f1)/" "$T/in/gen/limine-block.conf" > "$block"
fi
python3 "$lib" apply "$T/in/orig.conf" "$block" "$T/esp/limine.conf" >/dev/null
cp "$T/esp/limine.conf" "$T/in/managed.conf"
head -c 4096 /dev/urandom > "$T/in/initramfs-test"
kver=$(ls /usr/lib/modules | head -1)
bwrap --ro-bind / / --dev /dev --proc /proc --tmpfs /run --ro-bind "$T/in/machine-id" /etc/machine-id --bind "$T/esp" /boot --bind "$T/in" "$T/in" \
    --unshare-all --die-with-parent "$tool" --add-kernel linux-cachyos "/usr/lib/modules/$kver/vmlinuz" \
    "$T/in/initramfs-test" --comment test >/dev/null
hdr() { awk '/^[ \t]*\//{exit} {print}' "$1"; }
if diff <(hdr "$T/in/managed.conf") <(hdr "$T/esp/limine.conf") >/dev/null; then
    echo "ok   header (managed block + commented originals) unchanged by limine-entry-tool --add-kernel"
else
    echo "FAIL header changed:"; diff <(hdr "$T/in/managed.conf") <(hdr "$T/esp/limine.conf"); exit 1
fi
python3 "$lib" check "$T/esp/limine.conf" >/dev/null && echo "ok   result still parses, entries present"
grep -q '^term_font: boot():/hyprbro/dropin-font.bin#' "$T/esp/limine.conf" && grep -c '^ *//*linux-cachyos$' "$T/esp/limine.conf" >/dev/null &&
    echo "ok   the house font line and the kernel entries are both there after the kernel install"
