#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# usb/make-stick.sh refuses anything that isn't an explicitly named, confirmed, removable stick; --dry-run
# prints the plan and runs nothing. lsblk output is canned (HYPRBRO_LSBLK_JSON); no real device is opened.
T_NAME=usb
. "$(dirname "$0")/lib.sh"
t_world usb
MS="$REPO/usb/make-stick.sh"
touch "$W/fake.iso"
lj() { # NAME TYPE SIZE_GIB RM TRAN MOUNTPOINT
    printf '{"blockdevices":[{"name":"x","path":"%s","type":"%s","size":%s,"rm":%s,"tran":"%s","model":"SanDisk Ultra ","mountpoints":[null],"children":[{"name":"x1","path":"%s1","type":"part","size":1,"rm":%s,"tran":null,"mountpoints":["%s"]}]}]}' \
        "$1" "$2" "$(($3 * 1073741824))" "$4" "$5" "$1" "$4" "$6" >"$W/lsblk.json"
}
refuse() { # DESC WANT_TEXT ARGS...
    local d="$1" want="$2" out
    shift 2
    out=$(HYPRBRO_LSBLK_JSON="$W/lsblk.json" "$MS" "$@" </dev/null 2>&1)
    if [ $? -ne 0 ] && grep -q -- "$want" <<<"$out"; then ok; else no "$d: $out"; fi
}
refuse "no device named" "name the stick explicitly" --iso "$W/fake.iso" --dry-run
lj /dev/sdb disk 32 true usb ""
refuse "no ISO" "give the CachyOS ISO" --device /dev/sdb
lj /dev/nvme0n1 disk 238 false nvme /home
refuse "system disk" "neither removable nor on USB" --device /dev/nvme0n1 --iso "$W/fake.iso" --dry-run
lj /dev/sdc disk 64 true usb /
refuse "a USB disk with / mounted" "system disk" --device /dev/sdc --iso "$W/fake.iso" --dry-run
lj /dev/sdb1 part 32 true usb ""
refuse "a partition" "not a whole disk" --device /dev/sdb1 --iso "$W/fake.iso" --dry-run
lj /dev/sdd disk 2000 false usb ""
refuse "a 2 TB USB drive" "a stick should be 4-512 GiB" --device /dev/sdd --iso "$W/fake.iso" --dry-run
lj /dev/sdb disk 32 true usb ""
refuse "no confirmation without a terminal" "pass --yes-erase=/dev/sdb" --device /dev/sdb --iso "$W/fake.iso"
refuse "wrong --yes-erase" "pass --yes-erase=/dev/sdb" --device /dev/sdb --iso "$W/fake.iso" --yes-erase=/dev/sda
out=$(HYPRBRO_LSBLK_JSON="$W/lsblk.json" "$MS" --device /dev/sdb --iso "$W/fake.iso" --offline --dry-run 2>&1)
check "dry run succeeds" test $? -eq 0
check "dry run names the stick" grep -q "SanDisk Ultra, 32.0 GiB" <<<"$out"
check "dry run shows ventoy, labeled BrOS" grep -q "would run: (answer y twice) | sudo .*Ventoy2Disk.sh -I -g -L BrOS /dev/sdb" <<<"$out"
check "dry run shows the bundle in bros/" grep -q "bundle create .*/BrOS/bros/hyprbro.bundle" <<<"$out"
check "dry run shows the offline cache (generic repos)" grep -q "pacman -Syw" <<<"$out"
check "offline cache goes into ONE tar (exFAT can't hold ':' names)" grep -q "tar -C .* -cf .*/bros/offline-packages.tar" <<<"$out"
check "Ventoy menu gets a BrOS name for the ISO" grep -q "ventoy/ventoy.json (menu alias for fake.iso)" <<<"$out"
check "it checks what it wrote, then unmounts" grep -q "would check: sha256 .*git bundle verify .*udisksctl unmount" <<<"$out"
check "the quickstart on the stick is BrOS-README.md" grep -q "install -m 0644 .*docs/OZ.md .*/BrOS-README.md" <<<"$out"
check "nothing ran for real (no sudo call)" bash -c "! grep -q '^sudo' '$CALLS'"
out=$(HYPRBRO_LSBLK_JSON="$W/lsblk.json" "$MS" --device /dev/sdb --iso "$W/fake.iso" --skip-ventoy --dry-run 2>&1)
check "--skip-ventoy: no Ventoy run, no erase warning, files still written" bash -c "! grep -q 'Ventoy2Disk' <<<\"\$0\" && ! grep -q 'WILL BE ERASED' <<<\"\$0\" && grep -q 'bundle create' <<<\"\$0\"" "$out"
lj /dev/sdb disk 4 true usb ""
truncate -s 3G "$W/big.iso"   # sparse: the size of a real CachyOS ISO, no disk used
refuse "too small for ISO + repo + offline cache" "this stick needs about" --device /dev/sdb --iso "$W/big.iso" --offline --dry-run

# --- usb/qemu-test.sh: boots the stick read-only; refuses what isn't a stick; never runs QEMU as root
QT="$REPO/usb/qemu-test.sh"
qrefuse() { # DESC WANT ARGS...
    local d="$1" want="$2" out
    shift 2
    out=$(HYPRBRO_LSBLK_JSON="$W/lsblk.json" "$QT" "$@" </dev/null 2>&1)
    if [ $? -ne 0 ] && grep -q -- "$want" <<<"$out"; then ok; else no "qemu-test $d: $out"; fi
}
qrefuse "no stick given" "which stick" --dry-run
lj /dev/nvme0n1 disk 238 false nvme /home
qrefuse "an internal disk" "not removable/USB" --device /dev/nvme0n1 --dry-run
lj /dev/sdb disk 64 true usb /run/media/u/BrOS
qrefuse "a mounted stick" "unmount it first" --device /dev/sdb --dry-run
lj /dev/sdb disk 64 true usb ""
# Ship's clean environment has no login variables. The plan still has to work.
out=$(env -u USER -u LOGNAME HYPRBRO_LSBLK_JSON="$W/lsblk.json" "$QT" --device /dev/sdb --disk "$W/vm.qcow2" --dry-run 2>&1)
check "qemu-test dry run succeeds ($(tail -n1 <<<"$out" | cut -c1-80))" grep -q "^would run: qemu-system-x86_64" <<<"$out"
check "  …the stick is attached with snapshot=on (never written)" grep -q "snapshot=on,file=/dev/sdb" <<<"$out"
check "  …as USB storage, booting first" grep -q "usb-storage,bus=xhci.0,drive=stick,bootindex=0" <<<"$out"
printf '%s\n' "$out" >"$W/q1.out"
check "  …UEFI (OVMF) + KVM + GL for Hyprland" bash -c "grep -q 'OVMF_CODE.4m.fd' '$W/q1.out' && grep -q -- '-accel kvm' '$W/q1.out' && grep -q 'virtio-vga-gl' '$W/q1.out'"
check "  …QEMU not as root (no sudo qemu)" bash -c "! grep -q 'sudo qemu' '$W/q1.out'"
out=$(HYPRBRO_LSBLK_JSON="$W/lsblk.json" "$QT" --device /dev/sdb --disk "$W/vm.qcow2" --boot disk --secure-boot --dry-run 2>&1)
printf '%s\n' "$out" >"$W/q2.out"
check "qemu-test --boot disk --secure-boot: disk first, Secure Boot firmware" bash -c "grep -q 'vmdisk,bootindex=0' '$W/q2.out' && grep -q 'OVMF_CODE.secboot.4m.fd' '$W/q2.out' && grep -q 'smm=on' '$W/q2.out'"
t_done
