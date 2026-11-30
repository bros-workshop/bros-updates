#!/usr/bin/env bash
# Run in a disposable generic Arch environment with the candidate installed.
set -euo pipefail
qemu=$(realpath -- "${1:?Path to static qemu-x86_64 required}")
cpu=qemu64,-pni,-cx16,-lahf-lm,-popcnt,-ssse3,-sse4.1,-sse4.2
loader=$("$qemu" -cpu "$cpu" /usr/lib/ld-linux-x86-64.so.2 --help)
printf '%s\n' "$loader" | grep -F 'x86-64-v2'
if grep -E 'x86-64-v[234].*\(supported' <<< "$loader"; then
  printf 'The emulated processor reports a higher ISA tier\n' >&2
  exit 1
fi
"$qemu" -cpu "$cpu" /usr/bin/noctalia --version | grep -F '5.6.0'
"$qemu" -cpu "$cpu" /usr/bin/noctalia completions bash >/dev/null
helper=/usr/lib/noctalia/noctalia-pam-helper
result=0
"$qemu" -cpu "$cpu" "$helper" </dev/null || result=$?
[[ $result == 2 ]]
printf 'Shell and PAM helper ran with x86-64-v2, v3, and v4 disabled\n'
