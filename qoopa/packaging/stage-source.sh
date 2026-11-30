#!/usr/bin/env bash
set -euo pipefail

if (( $# != 2 )); then
  printf 'Usage: %s REVISION EMPTY_OUTPUT_DIRECTORY\n' "$0" >&2
  exit 2
fi
repo=$(git -C "$(dirname -- "$0")" rev-parse --show-toplevel)
revision=$(git -C "$repo" rev-parse --verify "$1^{commit}")
output=$(realpath -- "$2")
mkdir -p -- "$output"
if [[ -n $(ls -A -- "$output") ]]; then
  printf 'Output directory must be empty\n' >&2
  exit 2
fi

git -C "$repo" show "$revision:qoopa/packaging/PKGBUILD" > "$output/PKGBUILD"
version=$(sed -n 's/^pkgver=\([0-9.]*\)$/\1/p' "$output/PKGBUILD")
test -n "$version"
prefix="bros-qoopa-$version"
tree=$(git -C "$repo" rev-parse "$revision:qoopa")
mapfile -d '' -t entries < <(git -C "$repo" ls-tree -z --name-only "$tree")
source_entries=()
for entry in "${entries[@]}"; do
  case "$entry" in
    packaging|NOTES.md|REPORT.md) ;;
    *) source_entries+=("$entry") ;;
  esac
done
git -C "$repo" -c tar.umask=0022 archive --format=tar --mtime='@1795184512' --prefix="$prefix/" "$tree" -- "${source_entries[@]}" |
  gzip -n -6 > "$output/$prefix.tar.gz"
(cd "$output" && sha256sum "$prefix.tar.gz")
