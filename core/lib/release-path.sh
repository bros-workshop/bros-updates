# shellcheck shell=bash

# Keep checkout and standalone fixture paths. A managed snapshot must follow its
# sibling current pointer, even when the old snapshot has been pruned.
# Callers read BRO_STABLE_ROOT after sourcing this helper.
# shellcheck disable=SC2034
bro_stable_root() {
    local root=${1%/} parent
    BRO_STABLE_ROOT=$1
    parent=${root%/*}
    if [[ "$parent" != "$root" && ${parent##*/} == release &&
          ${root##*/} =~ ^(tree-)?[0-9a-f]{12,64}$ && -d "$parent/current" ]]; then
        BRO_STABLE_ROOT="$parent/current"
    fi
}
