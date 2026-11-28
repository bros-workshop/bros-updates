#!/usr/bin/env bash
# Build the HyprBro folder-preview KIO thumbnailer without ECM: moc + g++ against the system Qt6/KF6.
#   build.sh OUTDIR      -> OUTDIR/kf6/thumbcreator/hyprbrofolderthumbnail.so
# Needs: gcc, qt6-base (headers + moc), kio + kcoreaddons (headers ship in the main Arch packages).
set -euo pipefail
src="$(cd "$(dirname "$0")" && pwd)"
out="${1:?usage: build.sh OUTDIR}"
work="${TMPDIR:-/tmp}/fit-folderthumb.$$"
mkdir -p "$work" "$out/kf6/thumbcreator"
trap 'rm -rf "$work"' EXIT
moc=/usr/lib/qt6/moc; [ -x "$moc" ] || moc=$(command -v moc-qt6 || command -v moc)
cp "$src/hyprbrofolderthumbnail.cpp" "$src/hyprbrofolderthumbnail.json" "$work/"
KF=/usr/include/KF6
# moc must see the KF6 headers, or K_PLUGIN_CLASS_WITH_JSON stays unexpanded and the .so has no plugin metadata
"$moc" -I"$work" -I"$KF/KCoreAddons" -I"$KF/KIO" -I"$KF/KIOGui" -I"$KF/KIOCore" $(pkg-config --cflags-only-I Qt6Core) \
    "$work/hyprbrofolderthumbnail.cpp" -o "$work/hyprbrofolderthumbnail.moc"
# shellcheck disable=SC2046
g++ -std=c++20 -O2 -fPIC -shared -fvisibility=hidden -fvisibility-inlines-hidden -Wall -Wno-deprecated-declarations \
    -I"$work" -I"$KF/KIO" -I"$KF/KIOGui" -I"$KF/KIOCore" -I"$KF/KCoreAddons" -I"$KF/KService" \
    $(pkg-config --cflags Qt6Gui Qt6Core) \
    "$work/hyprbrofolderthumbnail.cpp" -o "$work/hyprbrofolderthumbnail.so" \
    -lKF6KIOGui -lKF6KIOCore -lKF6CoreAddons $(pkg-config --libs Qt6Gui Qt6Core)
install -m 0755 "$work/hyprbrofolderthumbnail.so" "$out/kf6/thumbcreator/hyprbrofolderthumbnail.so.new"
mv -f "$out/kf6/thumbcreator/hyprbrofolderthumbnail.so.new" "$out/kf6/thumbcreator/hyprbrofolderthumbnail.so"
echo "$out/kf6/thumbcreator/hyprbrofolderthumbnail.so"
