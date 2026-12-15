#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Stage immutable build inputs without mounting any device or installing tools.
set -euo pipefail
umask 022
repo=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
iso=$(realpath "${1:?stock ISO}"); cache=$(realpath "${2:?USB resolver package archive}")
dest=${3:?new staging directory}
mkdir -m 700 "$dest"
dest=$(realpath "$dest")
cd "$dest"
cp --reflink=auto "$iso" base.iso
cp --reflink=auto "$cache" offline-packages.tar
sha256sum -c "$repo/installer/test/source.sha256"
tag="v$(cut -d' ' -f1 "$repo/VERSION")"
git -C "$repo" -c gpg.format=ssh -c gpg.ssh.allowedSignersFile="$repo/core/update/allowed_signers" verify-tag "$tag"
revision=$(git -C "$repo" rev-parse "$tag^{commit}")
[[ $(git -C "$repo" rev-parse HEAD) == "$revision" && $(git -C "$repo" symbolic-ref HEAD) == refs/heads/main && -z $(git -C "$repo" status --porcelain) ]]
git -C "$repo" bundle create "$dest/hyprbro.bundle" HEAD refs/heads/main "refs/tags/$tag"
git -C "$repo" bundle verify "$dest/hyprbro.bundle"
printf '%s\n' "$revision" >revision
cp "$repo"/installer/{initrd.py,build.sh,launch.sh,bros.desktop,branding/Preview.qml} .
git -C "$repo" show "$revision:usb/first-boot.sh" >first-boot.sh
chmod 755 first-boot.sh offline-packages.tar
sha256sum hyprbro.bundle offline-packages.tar first-boot.sh Preview.qml launch.sh bros.desktop revision >payload.sha256
mkdir tools
cd tools
cp "$repo/installer/test/tools.sha256" .
while read -r _ file; do
    if [[ -n ${BROS_BUILD_TOOLS_DIR:-} ]]; then
        cp -- "$BROS_BUILD_TOOLS_DIR/$file" "$file"
    else
        curl -fLsS --retry 2 -o "$file" "https://us.cachyos.org/repo/x86_64_v4/cachyos-extra-v4/$file"
    fi
done <tools.sha256
sha256sum -c tools.sha256
