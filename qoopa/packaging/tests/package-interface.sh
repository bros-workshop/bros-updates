#!/usr/bin/env bash
# Compare the package interfaces without executing either package.
set -euo pipefail
stock=$(realpath -- "${1:?Stock Noctalia package required}")
candidate=$(realpath -- "${2:?Qoopa package required}")
scratch=${3:?New disposable output directory required}
mkdir -- "$scratch"
scratch=$(realpath -- "$scratch")

extract() {
  local side=$1 package=$2
  bsdtar -tf "$package" | sed -n 's|^\(usr/.*\)$|\1|p' | LC_ALL=C sort -u > "$scratch/$side.paths"
  mkdir "$scratch/$side"
  bsdtar -xf "$package" -C "$scratch/$side"
}
extract stock "$stock"
extract candidate "$candidate"
LC_ALL=C comm -23 "$scratch/stock.paths" "$scratch/candidate.paths" > "$scratch/missing.paths"
test ! -s "$scratch/missing.paths"
cd "$scratch/candidate"
for entry in 'pkgname = bros-qoopa' 'arch = x86_64' 'conflict = noctalia' 'replaces = noctalia'; do
  grep -Fx "$entry" .PKGINFO
done
version=$(sed -n 's/^pkgver = //p' .PKGINFO)
grep -Fx "provides = noctalia=$version" .PKGINFO
for path in usr/bin/noctalia usr/lib/noctalia/noctalia-pam-helper; do
  [[ $(stat --format='%a' "$path") == "$(stat --format='%a' "../stock/$path")" ]]
  LC_ALL=C readelf -n "$path" | grep -E 'x86 ISA needed:[[:space:]]*x86-64-baseline$'
done
helper=usr/lib/noctalia/noctalia-pam-helper
LC_ALL=C readelf -d "$helper" | grep -F 'Shared library: [libpam.so.0]'
for root in . ../stock; do
  strings "$root/$helper" | grep -Fx login
done
for path in usr/share/applications/dev.noctalia.Noctalia{,.Annotator}.desktop \
  usr/share/noctalia/assets/noctalia.service; do
  diff -u <(grep -E '^(Exec(Start|Stop)?|Icon)=' "../stock/$path") \
    <(grep -E '^(Exec(Start|Stop)?|Icon)=' "$path")
done
grep -Fx 'Name=BrOS Qoopa' usr/share/applications/dev.noctalia.Noctalia.desktop
diff -u <(printf '%s\n' 'prism_toast 1' 'prism_controls 1') usr/share/noctalia/bros-capabilities
printf 'Preserved all %s stock installed paths\n' "$(wc -l < "$scratch/stock.paths")"
