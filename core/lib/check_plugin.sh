#!/usr/bin/env bash
# check_plugin.sh PLUGIN.so [HYPRLAND_BIN] [HEADERS_DIR] — is this .so safe to dlopen into the INSTALLED
# Hyprland? Read-only (never loads the .so). Generic version of hypr-burn's tools/check_so.sh for every
# HyprBro plugin component (`make test` calls it). Checks:
#   1. ELF shared object exporting pluginAPIVersion + pluginInit
#   2. the Hyprland headers it compiled against match the installed Hyprland binary (same commit)
#   3. every undefined dynamic symbol is provided by Hyprland or a library it / the plugin links
#      (plugins are dlopen()ed RTLD_LAZY: a missing function would kill the compositor on first call)
# Exit 0 = all checks passed; problems on stderr.
set -uo pipefail
so=${1:?usage: check_plugin.sh <plugin.so> [hyprland-binary] [headers-dir]}
bin=${2:-/usr/bin/Hyprland}
hdr=${3:-/usr/include/hyprland}
fail=0
say() { printf 'check_plugin: %s\n' "$*" >&2; }
bad() { say "FAIL: $*"; fail=1; }
[ -f "$so" ] || { bad "$so does not exist"; exit 1; }
[ -x "$bin" ] || { bad "Hyprland binary $bin not found"; exit 1; }
readelf -h "$so" 2>/dev/null | grep -q 'Type:[[:space:]]*DYN' || bad "$so is not an ELF shared object"
exports=$(nm -D --defined-only "$so" 2>/dev/null | awk '{print $NF}')
for sym in pluginAPIVersion pluginInit; do grep -qx "$sym" <<<"$exports" || bad "$so does not export $sym"; done
hc=$("$bin" --version-json 2>/dev/null | sed -n 's/.*"commit": *"\([0-9a-f]*\)".*/\1/p' | head -n1)
headers=$(sed -n 's/^#define GIT_COMMIT_HASH *"\(.*\)"/\1/p' "$hdr/src/version.h" 2>/dev/null)
[ -n "$hc" ] || bad "could not read '$bin --version-json'"
[ -z "$headers" ] || [ -z "$hc" ] || [ "$headers" = "$hc" ] || bad "headers in $hdr are for ${headers:0:12}, $bin is ${hc:0:12} (out of sync)"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/check-plugin.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
nm -D --undefined-only "$so" | awk '$1=="U"{print $2}' | sed 's/@.*//' | sort -u >"$tmp/undef"
libs() { ldd "$1" 2>/dev/null | awk '{for (i = 1; i <= NF; i++) if ($i ~ /^\//) print $i}'; }
{
    nm -D --defined-only "$bin"
    for l in $( (libs "$bin"; libs "$so") | sort -u); do nm -D --defined-only "$l" 2>/dev/null; done
} | awk 'NF>=3{print $3}' | sed 's/@.*//' | sort -u >"$tmp/defined"
comm -23 "$tmp/undef" "$tmp/defined" >"$tmp/missing"
if [ -s "$tmp/missing" ]; then
    bad "$(wc -l <"$tmp/missing") undefined symbol(s) not provided by $bin or its libraries:"
    head -n 20 "$tmp/missing" | c++filt | sed 's/^/check_plugin:     /' >&2
fi
[ "$fail" = 0 ] && say "OK: ${so##*/} fits Hyprland ${hc:0:12} ($(wc -l <"$tmp/undef") symbols resolve)"
exit "$fail"
