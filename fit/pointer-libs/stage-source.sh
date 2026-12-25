#!/usr/bin/env bash
# stage-source.sh libxcursor|wayland UPSTREAM_ARCHIVE EMPTY_OUTPUT_DIRECTORY: everything makepkg needs, without a download
set -euo pipefail
if (( $# != 3 )) || [[ $1 != libxcursor && $1 != wayland ]]; then
  printf 'Usage: %s libxcursor|wayland UPSTREAM_ARCHIVE EMPTY_OUTPUT_DIRECTORY\n' "$0" >&2
  exit 2
fi
here=$(cd "$(dirname -- "$0")" && pwd)
mkdir -p -- "$3"
if [[ -n $(ls -A -- "$3") ]]; then
  printf 'Output directory must be empty\n' >&2
  exit 2
fi
cp -- "$here/$1/PKGBUILD" "$here/$1/hyprcursor.patch" "$here"/hyprcursor-file.[ch] "$2" "$3/"
