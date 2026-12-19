#!/usr/bin/env bash
# Run inside the disposable builder guest. All input files are read-only.
set -euo pipefail
input=${1:?input directory}; out=${2:?output directory}
base=$input/base.iso
version=261123-preview1
[[ ! -e $input/install-root.sfs ]] || { echo "The preview builder does not accept an installation root image." >&2; exit 1; }
name=BrOS-$version.iso
if [[ ${3:-} == --dry-run ]]; then
    echo "Read base.iso, overlay both live initramfs images, add the BrOS payload, replay EFI/BIOS boot records, write $out/$name. No target disk operations."
    exit 0
fi
[[ $(systemd-detect-virt --vm) == kvm || $(systemd-detect-virt --vm) == qemu ]]
[[ -f $base && ! -e $out/$name ]]
cd "$input"
sha256sum -c payload.sha256
echo 'bb9d4c4091ef6445e78f1a67052d9d3f22bdff2608f3b2e226bac99bb0b708ec  base.iso' | sha256sum -c -
work=$(mktemp -d)
partial=$(mktemp "$out/.$name.XXXXXX")
trap 'rm -rf -- "$work"; rm -f -- "$partial"' EXIT
iso=/run/archiso/bootmnt
# Extract from the verified input, even if the builder was booted from other media.
mkdir "$work/iso"
mount -o loop,ro "$base" "$work/iso"
iso=$work/iso
trap 'umount "$iso"; rm -rf -- "$work"; rm -f -- "$partial"' EXIT
maps=()
for kernel in linux-cachyos linux-cachyos-lts; do
    initramfs=initramfs-$kernel.img
    dir=$work/$kernel
    mkdir -p "$dir/hooks"
    (cd "$dir"; lsinitcpio -x "$iso/arch/boot/x86_64/$initramfs" >/dev/null)
    # Append a small cpio after the original compressed archive. The kernel
    # unpacks it last, preserving the upstream drivers, firmware and hook order.
    # shellcheck disable=SC2016 # Expanded when the guest boots.
    printf '\nHOOKS="$HOOKS bros"\nLATEHOOKS="$LATEHOOKS bros"\n' >> "$dir/config"
    cat > "$dir/hooks/bros" <<'HOOK'
#!/usr/bin/ash
run_hook() { copytoram=n; }
run_latehook() {
    # The live overlay is disposable. Preserve the distribution IDs needed
    # by driver detection without writing through an absolute os-release link.
    release=/sysroot/etc/os-release
    source=$release
    if [ -L "$source" ] || [ ! -f "$source" ]; then source=/sysroot/usr/lib/os-release; fi
    if [ -f "$source" ]; then
        sed -e 's/^NAME=.*/NAME="BrOS"/' -e 's/^PRETTY_NAME=.*/PRETTY_NAME="BrOS installer"/' \
            -e '/^LOGO=/d' -e '/^[A-Z_]*_URL=/d' "$source" >"$release.bros" && mv -f "$release.bros" "$release"
    fi
    for home in /sysroot/etc/skel /sysroot/home/liveuser; do
        mkdir -p "$home/.config/autostart" "$home/.local/share/applications"
        for app in cachyos-hello cachyos-pi org.cachyos.KernelManager; do
            printf '[Desktop Entry]\nType=Application\nHidden=true\n' >"$home/.local/share/applications/$app.desktop"
        done
        cp /run/archiso/bootmnt/bros/bros.desktop "$home/.config/autostart/cachyos-hello.desktop"
    done
}
HOOK
    chmod 755 "$dir/hooks/bros"
    cp "$iso/arch/boot/x86_64/$initramfs" "$work/$initramfs"
    # The next initramfs archive must begin on a four-byte boundary.
    truncate -s %4 "$work/$initramfs"
    python3 "$input/initrd.py" "$dir" >> "$work/$initramfs"
    maps+=(-map "$work/$initramfs" "/arch/boot/x86_64/$initramfs")
    rm -rf "$dir"
done
for file in hyprbro.bundle offline-packages.tar first-boot.sh Preview.qml launch.sh bros.desktop payload.sha256 revision; do
    maps+=(-map "$input/$file" "/bros/$file")
done

for file in grub.cfg loopback.cfg; do
    sed -e 's/Welcome to CachyOS/Welcome to BrOS/g' -e 's/menuentry "CachyOS/menuentry "BrOS/g' "$iso/boot/grub/$file" > "$work/$file"
    maps+=(-map "$work/$file" "/boot/grub/$file")
done
# Give the published payload normal root-owned file and directory modes,
# even when its host staging directory and source files are owner-only.
xorriso -abort_on FAILURE -indev "$base" -outdev "$partial" "${maps[@]}" \
    -find /bros -exec mkisofs_r -- -chmod_r u+w /bros -- \
    -boot_image any replay -boot_image any gpt_disk_guid=ceedceb1accd544fabff01167dd71562 -volume_date all_file_dates 2026112300223400 \
    -volume_date uuid 2026112300223400 -commit -end
mv -T "$partial" "$out/$name"
(cd "$out"; sha256sum "$name" > "$name.sha256")
