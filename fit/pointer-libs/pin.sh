#!/usr/bin/env bash
# Write the checksums of the patches and the reader into both recipes. Run it after changing one of them.
set -euo pipefail
cd "$(dirname -- "$0")"
c=$(sha256sum < hyprcursor-file.c) h=$(sha256sum < hyprcursor-file.h)
for package in libxcursor wayland; do
  patch=$(sha256sum < "$package/hyprcursor.patch")
  sed -i "\$!N;s/^\(sha256sums=('[0-9a-f]*'\n\).*/\1            '${patch%% *}' '${c%% *}' '${h%% *}')/;P;D" "$package/PKGBUILD"
done
