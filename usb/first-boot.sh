#!/usr/bin/env bash
# first-boot.sh — turns a freshly installed CachyOS into BrOS. Run ONCE, as yourself (not root), from the stick:
#     bash /run/media/$USER/BrOS/bros/first-boot.sh
# It copies HyprBro (BrOS's desktop layer) off the stick to ~/.local/share/hyprbro, installs it (one password
# prompt for the packages, one for the system bits — BrOS's name in /etc/os-release among them), checks the result,
# and tells you what to do next. Options: --dry-run (show the whole plan, change nothing), --dest DIR, and any
# `bro install` option after -- (e.g. -- --no-brand).
set -euo pipefail
script=$(readlink -f "${BASH_SOURCE[0]}")
stick=${script%/*}
original=("$@")
dest="$HOME/.local/share/hyprbro"
dry=() extra=()
report=
sandbox=
release=0
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) dry=(--dry-run) ;;
        --release) release=1 ;;
        --dest) dest="$2"; shift ;;
        --)
            shift
            while (($#)); do
                case "$1" in
                    --dry-run) dry=(--dry-run) ;;
                    --report) report=${2:?--report needs a file}; shift ;;
                    --home) sandbox=${2:?--home needs a directory}; extra+=("$1" "$2"); shift ;;
                    --home=*) sandbox=${1#*=}; extra+=("$1") ;;
                    *) extra+=("$1") ;;
                esac
                shift
            done
            break ;;
        -h | --help) sed -n '2,7p' "$0"; exit 0 ;;
        *) echo "first-boot: unknown option $1" >&2; exit 64 ;;
    esac
    shift
done
say() { printf '\033[1m%s\033[0m\n' "$*"; }
[ "$(id -u)" != 0 ] || { echo "Run this as yourself, not root (it asks for your password when it needs it)." >&2; exit 1; }
grep -Eq '^(ID|ID_LIKE)=.*(arch|cachyos)' /etc/os-release || { echo "BrOS needs an Arch base. Install the base system from the stick first (Ventoy menu: \"BrOS, step 1\")." >&2; exit 1; }
[ -f "$stick/hyprbro.bundle" ] || { echo "Can't find hyprbro.bundle next to this script ($stick)." >&2; exit 1; }

bundle="$stick/hyprbro.bundle"
repo_git() {
    # A preview must finish its Git work before the temporary overlay is removed.
    if (( ${#dry[@]} )); then git -c maintenance.auto=false -c gc.auto=0 -C "$dest" "$@"; else git -C "$dest" "$@"; fi
}
# A power cut can stop a copy halfway, and Git then calls the missing files deleted. Only a whole copy gets the name.
copy_checkout() {
    rm -rf -- "$dest.copying"
    git clone "$bundle" "$dest.copying"
    sync -f "$dest.copying"
    mv -T -- "$dest.copying" "$dest"
}
prepare_checkout() {
    if [ -d "$dest/.git" ]; then
        repo_git pull --ff-only "$bundle" HEAD
    else
        copy_checkout
    fi
}

prepare_packages() {
    # Offline package cache on the stick: only used when there's no internet (online is always fresher). One tar,
    # because the stick's exFAT can't hold package file names with ':' (epochs).
    if [ -f "$stick/offline-packages.tar" ] && ! curl -fsI --max-time 5 https://cachyos.org >/dev/null 2>&1; then
        say "No internet — checking packages on the stick."
        off="${XDG_CACHE_HOME:-$HOME/.cache}/hyprbro/offline-packages"
        if (( ${#dry[@]} )); then
            tar -tf "$stick/offline-packages.tar" > /var/tmp/bros-package-list
            mapfile -t archives < <(grep -E '^([.]/)?[^/]+[.]pkg[.]tar[.]zst$' /var/tmp/bros-package-list)
            (( ${#archives[@]} )) || { echo "Offline archive contains no packages." >&2; return 1; }
        else
            mkdir -p "$off" && tar -C "$off" -xf "$stick/offline-packages.tar"
            archives=("$off"/*.pkg.tar.zst)
            [ -f "${archives[0]}" ] || { echo "Offline archive contains no packages." >&2; return 1; }
        fi
        # A generic archive may have a lower pkgrel than the installed optimized
        # CachyOS build. pacman -U --needed still downgrades those explicit targets.
        declare -A by_name=()
        for archive in "${archives[@]}"; do
            name=${archive##*/}
            # Arch filenames end in -pkgver-pkgrel-arch.pkg.tar.zst.
            name=${name%-*}; name=${name%-*}; name=${name%-*}
            by_name[$name]=$archive
        done
        rc=0
        missing=$(pacman -T "${!by_name[@]}") || rc=$?
        case "$rc" in
            0) ;;
            127)
                targets=()
                while IFS= read -r name; do targets+=("${by_name[$name]}"); done <<<"$missing"
                if (( ${#dry[@]} )); then
                    printf 'Would install offline package %s\n' "${targets[@]##*/}"
                else
                    sudo pacman -U --needed --noconfirm "${targets[@]}"
                fi
                ;;
            *) exit "$rc" ;;
        esac
        (( ${#dry[@]} )) || rm -rf "$off"
    fi
}

prepare_source() {
    unset HYPRBRO_ROOT HYPRBRO_REPO
    say "Yo. Turning this machine into BrOS."
    if ! command -v git >/dev/null; then
        if (( ${#dry[@]} )); then
            echo "first-boot: would install git with pacman. Git is required to preview the bundled checkout." >&2
            return 1
        fi
        sudo pacman -S --needed --noconfirm git
    fi
    prepare_checkout
}

first_boot() {
    unset HYPRBRO_ROOT HYPRBRO_REPO
    if [[ ${BROS_FACTORY_FIXED_PACKAGES:-0} != 1 || $release != 1 ||
          ! -x /usr/lib/bros/fixed-release/bro-fixed-release.py ]]; then
        prepare_packages
    fi
    launcher="$dest/bin/bro"
    if [ "$release" = 1 ]; then
        if [[ ${BROS_FACTORY_FIXED_PACKAGES:-} == 1 ]]; then echo bros-step:release; fi
        "$launcher" release make --quiet
        launcher="$("$launcher" release root)/bin/bro"
    fi
    fresh=--fresh
    [ -f "$HOME/.config/hypr/hyprland.lua" ] || fresh=""
    if (( ${#dry[@]} )); then
        echo "Planning install from $(repo_git rev-parse HEAD)"
        extra+=(--report /var/tmp/bros-install-plan)
    elif [[ -n $report ]]; then
        extra+=(--report "$report")
    fi
    local config_dir=${HYPRBRO_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/hyprbro}
    if [[ -n $sandbox ]]; then config_dir=$sandbox/.config/hyprbro; fi
    local update_config=$config_dir/updates/config.json
    local source_args=()
    if [[ ! -e $update_config ]] || jq -e 'type == "object" and (.source // "") == ""' "$update_config" >/dev/null; then
        source_args=(--update-source https://github.com/bros-workshop/bros-updates.git)
    fi
    # An explicit --update-source in the install arguments takes precedence.
    "$launcher" install ${fresh:+"$fresh"} --yes "${dry[@]}" "${source_args[@]}" "${extra[@]}"
    [ ${#dry[@]} -eq 0 ] || exit 0
    if [[ ${BROS_FACTORY_FIXED_PACKAGES:-} == 1 ]]; then echo bros-step:doctor; fi
    "$launcher" doctor || true
    if [ "$release" = 1 ]; then
        say "HyprBro is ready for first login."
        exit 0
    fi
    cat <<EOF

You're in, bro — this is BrOS now ($("$dest/bin/bro" --version)). Next:
  1. Log out (or reboot) and pick the "Hyprland (uwsm-managed)" session on the login screen.
  2. Panic key if anything looks wrong: SUPER + CTRL + ALT + B   (from a text console: bro bail)
  3. Health check any time: bro doctor      What is this machine: bro about      Change the look: bro deck pick
EOF
}

preview_first_boot() {
    # Git and install share this one private overlay. Both run with private PIDs and /proc.
    local isolated=(bwrap --unshare-pid --bind / / --dev /dev --proc /proc --)
    # shellcheck disable=SC2016
    "${isolated[@]}" bash -c 'source "$1" "${@:2}"; prepare_source' bros-first-boot "$script" "${original[@]}"
    if [[ -z $sandbox && ${HYPRBRO_NO_LIVE:-0} != 1 && -x $dest/core/lib/dryrun-observe.sh ]]; then
        # Only this read-only probe sees the caller's PIDs, so systemd and Send can identify their peers.
        export HYPRBRO_DRY_OBSERVATIONS=/var/tmp/bros-observations
        mkdir "$HYPRBRO_DRY_OBSERVATIONS"
        bwrap --ro-bind / / --dev /dev --proc /proc --bind "$HYPRBRO_DRY_OBSERVATIONS" "$HYPRBRO_DRY_OBSERVATIONS" -- \
            "$dest/core/lib/dryrun-observe.sh" "$HYPRBRO_DRY_OBSERVATIONS"
    fi
    # shellcheck disable=SC2016
    "${isolated[@]}" bash -c 'source "$1" "${@:2}"; first_boot' bros-first-boot "$script" "${original[@]}"
}

# Sourcing this script defines first_boot with the same parsed arguments inside the preview namespace.
[[ ${BASH_SOURCE[0]} == "$0" ]] || return 0

if (( ! ${#dry[@]} )); then
    prepare_source
    first_boot
    exit
fi

# The public media includes bubblewrap. The checkout, Git metadata, and release/current
# must have their real paths so the installer sees the exact revision and paths it would install.
command -v bwrap >/dev/null || { echo "first-boot: dry-run needs bubblewrap" >&2; exit 1; }
work=$(mktemp -d "${TMPDIR:-/var/tmp}/bros-first-boot.XXXXXX")
trap 'chmod -R u+rwX -- "$work" 2>/dev/null || :; rm -rf -- "$work"' EXIT
mkdir "$work/tmp"
mounts=(--unshare-ipc --ro-bind / / --dev /dev --proc /proc --bind "$work/tmp" /var/tmp --ro-bind "$stick" "$stick")
roots=()
overlay() {
    local path covered slot
    path=$(realpath -m -- "$1")
    while [[ ! -d $path ]]; do path=$(dirname -- "$path"); done
    [[ $path != /var/tmp ]] || return 0   # already private and writable
    for covered in "${roots[@]}"; do
        [[ $path == "$covered" || $path == "$covered/"* ]] && return 0
    done
    slot=${#roots[@]}
    roots+=("$path")
    mkdir "$work/upper-$slot" "$work/work-$slot"
    mounts+=(--overlay-src "$path" --overlay "$work/upper-$slot" "$work/work-$slot" "$path")
}
overlay "$HOME"
overlay "$dest"
if [[ -n $sandbox ]]; then overlay "$sandbox"; fi
if [[ -d $dest/.git ]] && command -v git >/dev/null; then
    overlay "$(git -C "$dest" rev-parse --path-format=absolute --git-common-dir)"
fi
say "Previewing first boot from the media bundle. Checkout target: $dest"
rc=0
# shellcheck disable=SC2016
bwrap "${mounts[@]}" --setenv TMPDIR /var/tmp --unsetenv HYPRBRO_IN_JAIL --unsetenv HYPRBRO_DRY_OBSERVATIONS -- \
    bash -c 'source "$1" "${@:2}"; preview_first_boot' bros-first-boot "$script" "${original[@]}" || rc=$?
if [[ -f $work/tmp/bros-install-plan ]]; then
    if [[ -n $report ]]; then
        mkdir -p -- "$(dirname -- "$report")"
        cp -- "$work/tmp/bros-install-plan" "$report"
        echo "First-boot install report: $report"
    else
        cat "$work/tmp/bros-install-plan"
    fi
fi
exit "$rc"
