#!/bin/bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Test-only stand-in for /usr/bin/cp inside t_root_sandbox.sh's user namespace: uid 0 there cannot chown
# to the host's (unmapped) root, so drop ownership preservation and keep everything else.
# @CPREAL@ is replaced with the path of a copy of the real cp.
args=() done_=0
for a in "$@"; do
    if [ "$done_" = 0 ]; then
        case "$a" in
            --) args+=(--no-preserve=ownership); done_=1 ;;
            --preserve=*)
                list=${a#--preserve=} keep=()
                IFS=, read -ra parts <<< "$list"
                for p in "${parts[@]}"; do [ "$p" = ownership ] || keep+=("$p"); done
                a="--preserve=$(IFS=,; echo "${keep[*]:-mode}")" ;;
        esac
    fi
    args+=("$a")
done
[ "$done_" = 0 ] && args=(--no-preserve=ownership "${args[@]}")
exec @CPREAL@ "${args[@]}"
