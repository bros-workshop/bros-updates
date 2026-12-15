#!/usr/bin/env bash
# boottest.sh WORKDIR SCENARIO [SECONDS]
# Boot a throwaway disk image in QEMU/OVMF (no root needed): Limine with the generated dropin block +
# wallpaper, the host kernel, and a test initramfs carrying the generated Plymouth theme. Screendumps every
# 0.5 s land in WORKDIR/shots-SCENARIO/. Nothing on the host's /boot, /etc or ESP is read or written.
#
# SCENARIO: menu   – Limine menu held open (timeout no; TIMEOUT=N shows the countdown), screenshot it
#           menu-expanded – the menu with the Snapshots directory opened (SNAPS=N snapshots, default 12)
#           menu-editor   – the entry editor (E on the default entry)
#           (GRAPHICS=no forces Limine's text mode; BADFONT=1 puts a font on the ESP whose hash does not match)
#           boot   – boot with an unreachable root so Plymouth keeps running (systemd waits for the device)
#           luks   – a LUKS2 volume is the root: Plymouth asks for the passphrase, we type it via the monitor
# WORKDIR must contain: theme/ (gen_plymouth.py --install-dir /usr/share/plymouth/themes/hyprbro),
#                       limine/ (gen_limine.py output), initramfs.img (mkinitcpio with hyprbro-plymouth-test)
set -euo pipefail
work=$(readlink -f "$1") scen=$2 secs=${3:-20}
if [[ -e /etc/bros-workspace.active || -L /etc/bros-workspace.active ]]; then
    /usr/local/libexec/bros-workspace check "$work"
elif [[ -d /srv/agent-workspace/${USER:?}/scratch && -z ${BROS_WORKSPACE_LEGACY_NOTICE:-} ]]; then
    printf '%s\n' 'BrOS workspace manager is not active on this host; using legacy scratch and VM lock.' >&2
fi
kver=${KVER:-$(uname -r)}
kernel=/usr/lib/modules/$kver/vmlinuz
shots="$work/shots-$scen"; mkdir -p "$shots"
disk="$work/disk-$scen.img"
esp="$work/esp-$scen"; mkdir -p "$esp"
ovmf_code=/usr/share/edk2/x64/OVMF_CODE.4m.fd
cp /usr/share/edk2/x64/OVMF_VARS.4m.fd "$work/vars-$scen.fd"

# ---------------------------------------------------------------- limine.conf (shape of CachyOS's)
cmdline="quiet splash rd.udev.log_level=3 vt.global_cursor_default=0"
luks_uuid=""
if [ "$scen" = luks ]; then
    luks="$work/luks.img"
    if [ ! -s "$luks" ]; then
        truncate -s 32M "$luks"
        printf 'bro' | cryptsetup luksFormat --batch-mode --type luks2 --pbkdf pbkdf2 --pbkdf-force-iterations 1000 \
            --key-file - "$luks" >/dev/null
    fi
    luks_uuid=$(cryptsetup luksUUID "$luks")
    cmdline="$cmdline rd.luks.name=$luks_uuid=cryptroot root=/dev/mapper/cryptroot rd.luks.options=timeout=0"
else
    cmdline="$cmdline root=PARTLABEL=hyprbro-test-missing-root"
fi
timeout_line="timeout: 3"
case "$scen" in menu*) timeout_line="timeout: ${TIMEOUT:-no}" ;; esac
snaps=${SNAPS:-3}; [ "$scen" = menu-expanded ] && snaps=${SNAPS:-12}
font_hash=""; [ -f "$work/limine/dropin-font.bin" ] && font_hash=$(b2sum "$work/limine/dropin-font.bin" | cut -d' ' -f1)
{
    sed -e "s/@WALLPAPER_HASH@/$(b2sum "$work/limine/dropin-wallpaper.png" | cut -d' ' -f1)/" \
        -e "s/@FONT_HASH@/$font_hash/" "$work/limine/limine-block.conf" | grep -v '^timeout:'
    # The example menu matches limlayout.example_tree: a distribution with two kernels and a
    # Snapshots directory of per-snapshot directories, then other systems and the EFI fallback
    [ -n "${GRAPHICS:-}" ] && echo "graphics: $GRAPHICS"
    cat <<EOF
$timeout_line
default_entry: 2
hash_mismatch_panic: no

/+CachyOS
    comment: machine-id=00000000000000000000000000000000
    comment: order-priority=50

  //linux-cachyos
  comment: Kernel version: $kver
  comment: kernel-id=linux-cachyos
    protocol: linux
    path: boot():/vmlinuz
    cmdline: $cmdline
    module_path: boot():/initramfs.img

  //linux-cachyos-lts
  comment: Example long-term kernel
  comment: kernel-id=linux-cachyos-lts
    protocol: linux
    path: boot():/vmlinuz
    cmdline: $cmdline
    module_path: boot():/initramfs.img

     //Snapshots
     comment: $snaps snapshots
EOF
    for ((i = 0; i < snaps; i++)); do
        printf '     ///Example recovery point %02d\n     comment: Example package update\n' "$((i + 1))"
        for k in linux-cachyos linux-cachyos-lts; do
            printf '     ////%s\n     comment: Kernel version: %s\n     protocol: linux\n     path: boot():/vmlinuz\n     cmdline: %s\n     module_path: boot():/initramfs.img\n' \
                "$k" "$kver" "$cmdline"
        done
    done
    cat <<EOF
/+Other systems and bootloaders
//Windows Boot Manager
	protocol: efi_chainload
	image_path: guid(00000000-0000-0000-0000-00000000B007):/efi/Microsoft/Boot/bootmgfw.efi
/EFI fallback
comment: Default EFI loader
comment: order-priority=10
protocol: efi
path: boot():/EFI/BOOT/BOOTX64.EFI
EOF
} > "$esp/limine.conf"

# ---------------------------------------------------------------- disk image (GPT + FAT32 ESP) via mtools
size_mb=$(( ( $(stat -c %s "$work/initramfs.img") + $(stat -c %s "$kernel") ) / 1048576 + 64 ))
truncate -s 0 "$disk"; truncate -s "$((size_mb + 2))M" "$disk"
printf 'label: gpt\nstart=2048, type=C12A7328-F81F-11D2-BA4B-00A0C93EC93B, name="ESP"\n' | sfdisk -q "$disk"
off=$((2048 * 512))
mformat -i "$disk@@$off" -F -v ESP ::
mmd -i "$disk@@$off" ::/EFI ::/EFI/BOOT ::/hyprbro
mcopy -i "$disk@@$off" /usr/share/limine/BOOTX64.EFI ::/EFI/BOOT/BOOTX64.EFI
mcopy -i "$disk@@$off" "$esp/limine.conf" ::/limine.conf
mcopy -i "$disk@@$off" "$work/limine/dropin-wallpaper.png" ::/hyprbro/dropin-wallpaper.png
for f in dropin-font.bin dropin-font-OFL.txt; do
    [ -f "$work/limine/$f" ] && mcopy -i "$disk@@$off" "$work/limine/$f" ::/hyprbro/$f
done
# BADFONT=1: a font whose hash no longer matches limine.conf (Limine must skip it and use its own 8x16 font)
if [ "${BADFONT:-0}" = 1 ] && [ -f "$work/limine/dropin-font.bin" ]; then
    head -c 4096 /dev/zero | mcopy -o -i "$disk@@$off" - ::/hyprbro/dropin-font.bin
fi
mcopy -i "$disk@@$off" "$kernel" ::/vmlinuz
mcopy -i "$disk@@$off" "$work/initramfs.img" ::/initramfs.img

# ---------------------------------------------------------------- run
# Long workspace and scenario names can exceed AF_UNIX's 107-byte limit.
mon_dir=$(mktemp -d "${HYPRBRO_TEST_RUNTIME:-/tmp}/dropin.XXXXXXXX")
mon="$mon_dir/monitor.sock"
qpid=
cleanup() {
    if [ -n "$qpid" ]; then
        kill "$qpid" 2>/dev/null || true
        wait "$qpid" 2>/dev/null || true
    fi
    rm -f "$mon"
    rmdir "$mon_dir"
}
trap cleanup EXIT
extra=()
[ "$scen" = luks ] && extra+=(-drive "file=$work/luks.img,format=raw,if=virtio")
res=${RES:-1920x1080}
nice -n 10 qemu-system-x86_64 -machine q35,accel=kvm -cpu host -m 1536 -smp 2 \
    -drive if=pflash,format=raw,readonly=on,file="$ovmf_code" \
    -drive if=pflash,format=raw,file="$work/vars-$scen.fd" \
    -drive file="$disk",format=raw,if=virtio "${extra[@]}" \
    -device VGA,edid=on,xres=${res%x*},yres=${res#*x} -display none -nic none -no-reboot \
    -monitor unix:"$mon",server,nowait -serial file:"$work/serial-$scen.log" &
qpid=$!
mcmd() { printf '%s\n' "$1" | socat - UNIX-CONNECT:"$mon" >/dev/null 2>&1 || true; }
type_text() { local s=$1 i c; for ((i = 0; i < ${#s}; i++)); do c=${s:i:1}; mcmd "sendkey $c"; sleep 0.15; done; }
for _ in $(seq 50); do [ -S "$mon" ] && break; sleep 0.1; done
[ -S "$mon" ] || { echo "QEMU monitor did not start" >&2; exit 1; }
start=$(date +%s%3N)
n=0
while :; do
    (( $(date +%s%3N) - start > secs * 1000 )) && break
    mcmd "screendump $shots/$(printf '%03d' $n).ppm"
    if [ "$scen" = menu-expanded ]; then
        case $n in
            8) mcmd "sendkey down" ;;
            9) mcmd "sendkey down" ;;
            10) mcmd "sendkey ret" ;;
        esac
    elif [ "$scen" = menu-editor ]; then
        [ $n = 8 ] && mcmd "sendkey e"
    fi
    if [ "$scen" = luks ]; then
        case $n in
            30) type_text "br" ;;
            34) mcmd "sendkey o"; mcmd "sendkey ret" ;;
        esac
    fi
    n=$((n + 1))
    sleep 0.5
done
mcmd quit
wait "$qpid"
qpid=
# FULL=1 keeps a full-resolution PNG of every dump in shots-SCENARIO/full/ (pixel comparisons)
[ "${FULL:-0}" = 1 ] && mkdir -p "$shots/full"
for f in "$shots"/*.ppm; do
    [ "${FULL:-0}" = 1 ] && magick "$f" "$shots/full/$(basename "${f%.ppm}").png"
    magick "$f" -resize 960x "${f%.ppm}.png" && truncate -s 0 "$f"
done
ls "$shots"/*.png | wc -l
