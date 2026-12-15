#!/usr/bin/env bash
# tools/check_so.sh - verify a built hypr-drip .so is safe to dlopen into the INSTALLED Hyprland.
# (owner: build & safety). Read-only: never loads the .so, only inspects files and runs `Hyprland --version-json`.
#
#   tools/check_so.sh <plugin.so> [/usr/bin/Hyprland] [/usr/include/hyprland]
#
# Checks:
#   1. ELF shared object exporting the plugin API, hiding internals and resolving symbols on load.
#   2. Its embedded HYPRDRIP_BUILDINFO commit == the installed Hyprland binary's commit (and == the headers'),
#      i.e. it was compiled against exactly this Hyprland build.
#   3. Every undefined dynamic symbol is provided by the Hyprland binary or a library it/the plugin links.
#      Hyprland dlopen()s plugins with RTLD_LAZY: a missing *function* would not fail the load but kill the
#      compositor ("symbol lookup error") the first time it is called. This catches that at build time.
# Output: human-readable lines on stderr, `key=value` facts on stdout (so_commit, so_tag, so_allow,
# hypr_version, hypr_commit, hypr_abi, headers_commit). Exit 0 = all checks passed.
set -uo pipefail

so=${1:?usage: check_so.sh <plugin.so> [hyprland-binary] [hyprland-headers-dir]}
bin=${2:-/usr/bin/Hyprland}
hdr=${3:-/usr/include/hyprland}
fail=0
say()  { printf 'check_so: %s\n' "$*" >&2; }
bad()  { say "FAIL: $*"; fail=1; }

[[ -f $so ]] || { bad "$so does not exist"; exit 1; }
[[ -x $bin ]] || { bad "Hyprland binary $bin not found"; exit 1; }

# --- 1. ELF type + required exports
if ! readelf -h "$so" 2>/dev/null | grep -q 'Type:[[:space:]]*DYN'; then
    bad "$so is not an ELF shared object"
fi
exports=$(nm -D --defined-only "$so" 2>/dev/null | awk '{print $NF}')
for sym in pluginAPIVersion pluginInit pluginExit; do
    grep -qx "$sym" <<<"$exports" || bad "$so does not export $sym (is the plugin adapter source missing?)"
done

# A missing symbol must fail dlopen, never a later call inside the compositor.
dynamic=$(readelf -d "$so") || bad "cannot read dynamic section"
grep -qE 'BIND_NOW|FLAGS.*NOW' <<<"$dynamic" || bad "missing BIND_NOW"
demangled=$(c++filt <<<"$exports") || bad "cannot inspect exported symbols"
if grep -qE 'hyprdrip::|drip::|burn::|hbsafety' <<<"$demangled"; then
    bad "plugin internals are exported"
fi

# --- 2. build identity
info=$(strings -a "$so" | grep -m1 '^HYPRDRIP_BUILDINFO ' || true)
so_commit=$(sed -n 's/.* commit=\([^ ]*\).*/\1/p' <<<"$info")
so_tag=$(sed -n 's/.* tag=\([^ ]*\).*/\1/p' <<<"$info")
so_allow=$(sed -n 's/.* allow=\(.*\) ;.*/\1/p' <<<"$info")
[[ -n $so_commit ]] || bad "no HYPRDRIP_BUILDINFO in $so (plugin/safety.cpp not linked in?)"
[[ $so_tag =~ ^v?[0-9] ]] || bad "invalid Hyprland tag in HYPRDRIP_BUILDINFO"

# HYPRBRO_DRIP_VERSION_JSON=<file>: test hook to pretend a different installed Hyprland (tools/run_tests.sh)
if [[ -n ${HYPRBRO_DRIP_VERSION_JSON:-} ]]; then json=$(cat "$HYPRBRO_DRIP_VERSION_JSON"); else json=$("$bin" --version-json 2>/dev/null || true); fi
jget() { python3 -I -c 'import json,sys; d=json.loads(sys.argv[1]); print(d.get(sys.argv[2],""))' "$json" "$1" 2>/dev/null; }
hypr_version=$(jget version); hypr_commit=$(jget commit); hypr_abi=$(jget abiHash)
[[ -n $hypr_commit ]] || bad "could not read '$bin --version-json'"
headers_commit=$(sed -n 's/^#define GIT_COMMIT_HASH *"\(.*\)"/\1/p' "$hdr/src/version.h" 2>/dev/null)

if [[ -n $so_commit && -n $hypr_commit && $so_commit != "$hypr_commit" ]]; then
    bad "built for Hyprland commit ${so_commit:0:12}, installed Hyprland is ${hypr_commit:0:12} ($hypr_version): rebuild needed"
fi
if [[ -n $headers_commit && -n $hypr_commit && $headers_commit != "$hypr_commit" ]]; then
    bad "headers in $hdr are for commit ${headers_commit:0:12} but $bin is ${hypr_commit:0:12} (headers/binary out of sync)"
fi

# --- 3. undefined symbols must all resolve inside the Hyprland process
tmp=$(mktemp -d "${TMPDIR:-/tmp}/hb-check.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
nm -D --undefined-only "$so" | awk '$1=="U"{print $2}' | sed 's/@.*//' | sort -u >"$tmp/undef"
libs() { ldd "$1" 2>/dev/null | awk '{for (i = 1; i <= NF; i++) if ($i ~ /^\//) print $i}'; }
{
    nm -D --defined-only "$bin"
    for l in $( (libs "$bin"; libs "$so") | sort -u); do nm -D --defined-only "$l" 2>/dev/null; done
} | awk 'NF>=3{print $3}' | sed 's/@.*//' | sort -u >"$tmp/defined"
comm -23 "$tmp/undef" "$tmp/defined" >"$tmp/missing"
nmiss=$(wc -l <"$tmp/missing")
if ((nmiss > 0)); then
    bad "$nmiss undefined symbol(s) not provided by $bin or its libraries (loading would crash Hyprland):"
    head -n 20 "$tmp/missing" | c++filt | sed 's/^/check_so:     /' >&2
else
    say "symbols: all $(wc -l <"$tmp/undef") undefined symbols resolve against $bin + libs"
fi

printf 'so_commit=%s\nso_tag=%s\nso_allow=%s\nhypr_version=%s\nhypr_commit=%s\nhypr_abi=%s\nheaders_commit=%s\n' \
    "$so_commit" "$so_tag" "$so_allow" "$hypr_version" "$hypr_commit" "$hypr_abi" "$headers_commit"
if ((fail)); then say "RESULT: FAIL ($so)"; exit 1; fi
say "RESULT: OK ($so: commit ${so_commit:0:12} $so_tag, allowlist '$so_allow', Hyprland $hypr_version)"
exit 0
