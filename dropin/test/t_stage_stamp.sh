#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Exercise the real hook's bookkeeping in a user namespace. This fixture has no
# supported boot loader or display manager and cannot reach the host's boot files.
set -eu
dropin=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d "${TMPDIR:-/var/tmp}/dropin-stamp.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$work/home/.local/state/hyprbro" "$work/home/.config/hyprbro"
deck="$work/home/.local/state/hyprbro/deck.json"
rig="$work/home/.config/hyprbro/rig.json"
state="$work/varlib/installed.json"
echo '{"boot":{"loader":"grub","initramfs":"none"},"session":{"display_manager":"gdm"}}' >"$rig"
echo '{"palette":{"bg":"#001122"}}' >"$deck"
: >"$work/agree.py"  # stands in for the system drive and startup partition checks, which have their own tests
hide=(); [ ! -d /usr/lib/hyprbro ] || hide=(--tmpfs /usr/lib/hyprbro)  # this PC's own sign-in files
apply() {
    bwrap --unshare-all --uid 0 --gid 0 --die-with-parent --clearenv \
        --ro-bind /usr /usr "${hide[@]}" --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib /lib64 \
        --dir /etc --dir /boot --dir /var/tmp --proc /proc --dev /dev \
        --ro-bind "$dropin" /src/dropin --ro-bind "$work/agree.py" /src/core/lib/root_guard.py \
        --ro-bind "$work/agree.py" /src/core/lib/boot_identity.py --bind "$work" /fixture \
        --setenv PATH /usr/bin --setenv HOME /fixture/home --setenv HYPRBRO_USER test \
        --setenv HYPRBRO_USER_HOME /fixture/home --setenv DROPIN_VARLIB /fixture/varlib \
        /src/dropin/hooks/install-root "$@" >"$work/apply.log" 2>&1 || { cat "$work/apply.log" >&2; return 1; }
}
stamp() { jq -r '.boot_hash // empty' "$state"; }
apply
first=$(stamp)
[[ "$first" =~ ^[a-f0-9]{16}$ ]]
apply --only greeter
[[ "$(stamp)" = "$first" ]]
# Existing installation flags are historical facts on a partially managed machine.
jq '.stages = {limine:"installed",plymouth:"installed"}' "$state" >"$work/seed.json"
mv "$work/seed.json" "$state"
echo '{"palette":{"bg":"#112233"}}' >"$deck"
apply --only greeter
[[ -z "$(stamp)" ]] || { echo 'greeter-only apply published a whole-deck stamp' >&2; exit 1; }
jq -e '.stages == {limine:"installed",plymouth:"installed"}' "$state" >/dev/null
apply
second=$(stamp)
[[ -n "$second" && "$second" != "$first" ]]
apply --dry-run --skip plymouth
[[ "$(stamp)" = "$second" ]]
apply --uninstall --only greeter
[[ -z "$(stamp)" ]]
apply
sed -i s/grub/limine/ "$rig"
if apply; then echo 'expected failure with a missing Limine config' >&2; exit 1; fi
[[ -z "$(stamp)" ]]
echo 'stage stamp: full, same-input partial, changed-input partial, dry run, uninstall and failed apply passed'
