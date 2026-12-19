#!/usr/bin/bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Rebuild the loader and every HID-BPF program from source into a fresh folder and compare bytes with the committed objects. Only compiles.
# Also checks the "one .bpf.c plus one test case" rule: each program has a name in the right shape, a GPL license,
# a committed object, and an entry in vpad.py's MODELS (the guest proof's test case).
set -euo pipefail
comp=$(dirname "$(dirname "$(realpath "$0")")")
bpf=$comp/controller/bpf
out=$(mktemp -d)
trap 'rm -rf -- "$out"' EXIT
make -s -C "$bpf" OUT="$out" >/dev/null
count=0
for src in "$bpf"/*.bpf.c; do
    base=$(basename "$src" .bpf.c)
    [[ $base =~ ^[0-9a-f]{4}-[0-9a-f]{4}-(usb|bt)$ ]] || { echo "bad program name: $base" >&2; exit 1; }
    llvm-objdump -s -j license "$bpf/prebuilt/$base.bpf.o" | grep -q 'GPL' || { echo "$base: object has no GPL license" >&2; exit 1; }
    cmp "$out/$base.bpf.o" "$bpf/prebuilt/$base.bpf.o" || { echo "$base: the committed object is not what the source builds; run make -C controller/bpf" >&2; exit 1; }
    grep -q "\"${base%-*}\"" "$comp/test/vpad.py" || { echo "$base: no MODELS entry in test/vpad.py (every program needs its test case)" >&2; exit 1; }
    count=$((count + 1))
done
for obj in "$bpf"/prebuilt/*.bpf.o; do
    [[ -f $bpf/$(basename "$obj" .bpf.o).bpf.c ]] || { echo "$(basename "$obj"): no source beside it" >&2; exit 1; }
done
[[ $count -ge 1 ]]
# the objects carry BTF and the struct_ops map libbpf needs (static look, nothing is loaded)
for obj in "$bpf"/prebuilt/*.bpf.o; do
    llvm-objdump -h "$obj" | grep -q '\.BTF ' && llvm-objdump -h "$obj" | grep -q '\.struct_ops\.link'
done
# the committed loader: rebuilt in a different folder, same bytes; dynamic against libbpf.so.1; no build id
mkdir "$out/loader-src"; cp "$comp/controller/hid-layout.c" "$comp/controller/Makefile" "$out/loader-src/"
make -s -C "$out/loader-src" OUT="$out/loader-out" >/dev/null
cmp "$out/loader-out/hid-layout" "$comp/controller/prebuilt/hid-layout" || { echo "controller/prebuilt/hid-layout is not what hid-layout.c builds; run make -C controller" >&2; exit 1; }
readelf -d "$comp/controller/prebuilt/hid-layout" | grep -q 'NEEDED.*libbpf.so.1'
! readelf -n "$comp/controller/prebuilt/hid-layout" | grep -q 'Build ID'
echo "controller-programs-test: ok ($count programs and the loader rebuilt byte for byte)"
