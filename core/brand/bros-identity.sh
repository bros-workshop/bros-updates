#!/usr/bin/env bash
# bros-identity.sh apply | remove | status | boot-entry apply|remove  — BrOS's system identity on a CachyOS (or
# plain Arch) base. BrOS is the OS, HyprBro its desktop layer (HOUSE-STYLE.md). Installed root-owned to
# /usr/local/lib/hyprbro/ by core's install-root and re-run after every update of the packages that rewrite these
# files, by /etc/pacman.d/hooks/zz-hyprbro-bros-identity.hook. alpm runs hooks in file-name order, so it comes after
# CachyOS's own cachyos-branding.hook / lsb-release.hook / os-release.hook, which put "CachyOS" back.
#
#   /etc/os-release      PRETTY_NAME="BrOS (<base>)", VARIANT="HyprBro", VARIANT_ID=hyprbro, BROS_VERSION, BROS_CODENAME.
#                        ID, ID_LIKE, NAME, LOGO, URLs stay the base's (pacman, dkms, mkinitcpio, chwd, mirrors and
#                        fastfetch's logo go by ID / ID_LIKE). The file stays shell-sourceable (dkms sources it).
#   /etc/lsb-release     DISTRIB_DESCRIPTION="BrOS (<base>)" (DISTRIB_ID stays).
#   /etc/default/limine  TARGET_OS_NAME="<the OS entry's name>" in a marked block, unless you set one yourself:
#                        limine-entry-tool and limine-snapper-sync fall back to PRETTY_NAME to find the OS entry, so
#                        without the pin a PRETTY_NAME change could make the next kernel update add a second entry.
#   boot-entry (opt-in, install-root only): rename the Limine OS entry (/+CachyOS → /+BrOS) under Limine's own lock,
#                        re-enroll the config checksum if enrolled, and pin TARGET_OS_NAME to the new name.
# Config: /etc/hyprbro/bros-identity.conf. Originals + records: /var/lib/hyprbro/backup/core/identity/.
# remove: byte-identical restore when nothing else changed a file since; otherwise only our keys go back.
# BROS_ROOTFS=DIR runs every path under DIR (tests). Writes are read + rename (never in place).
set -euo pipefail
R="${BROS_ROOTFS:-}"
CONF="$R/etc/hyprbro/bros-identity.conf"
B="$R/var/lib/hyprbro/backup/core/identity"
OSR="$R/etc/os-release" LSB="$R/etc/lsb-release" LIM="$R/etc/default/limine"
QUIET=0
say() { [ "$QUIET" = 1 ] || echo "BrOS identity: $*"; }
die() { echo "BrOS identity: $*" >&2; exit 1; }

BROS_VERSION="" BROS_CODENAME="" BROS_VARIANT="HyprBro" BROS_VARIANT_ID="hyprbro" BROS_BOOT_ENTRY=""
# shellcheck disable=SC1090
[ -f "$CONF" ] && . "$CONF"

getv() { # FILE KEY -> value (quotes stripped), empty if absent
    [ -f "$1" ] || return 0
    sed -n "s/^$2=//p" "$1" | tail -n1 | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/"
}
q() { printf '"%s"' "$(printf '%s' "$1" | sed 's/[\\"$`]/\\&/g')"; }   # shell-safe double-quoted value
sha() { if [ -e "$1" ]; then sha256sum <"$1" | cut -c1-64; fi; }
put() { # FILE < content: replace FILE by read + rename, keeping its mode/owner (a symlink becomes a regular file)
    local f="$1" tmp="$1.hyprbro-new.$$"
    cat >"$tmp"
    if [ -e "$f" ]; then chmod --reference="$f" "$tmp"; chown --reference="$f" "$tmp" 2>/dev/null || true; else chmod 0644 "$tmp"; fi
    mv -f "$tmp" "$f"
}
setkeys() { # FILE KEY=VALUE... : set (replace or append) keys, values given raw; prints the new content
    local f="$1"
    shift
    awk -v kv="$(printf '%s\n' "$@")" '
        BEGIN { n = split(kv, a, "\n"); for (i = 1; i <= n; i++) if (a[i] != "") { k = substr(a[i], 1, index(a[i], "=") - 1); v[k] = a[i]; order[++m] = k } }
        { k = $0; sub(/=.*/, "", k); if (k in v) { if (!(k in done)) print v[k]; done[k] = 1; next } print }
        END { for (i = 1; i <= m; i++) if (!(order[i] in done)) print v[order[i]] }' "$f"
}
delkeys() { # FILE KEY... : drop keys (and our marker comment); prints the new content
    local f="$1"
    shift
    awk -v ks="$*" 'BEGIN { n = split(ks, a, " "); for (i = 1; i <= n; i++) d[a[i]] = 1 }
        /^# BrOS identity/ { next }
        { k = $0; sub(/=.*/, "", k); if (k in d) next; print }' "$f"
}
MARK='# BrOS identity (HyprBro): PRETTY_NAME, VARIANT, VARIANT_ID, BROS_* set by /usr/local/lib/hyprbro/bros-identity.sh; ID/ID_LIKE stay the base'"'"'s'

base_name() { # FILE -> the base OS's pretty name, whatever BrOS wrote there before
    local p
    p=$(getv "$1" PRETTY_NAME)
    case "$p" in "BrOS ("*")" | "brOS ("*")") p="${p#?rOS (}"; p="${p%)}" ;; BrOS | brOS) p=$(getv "$B/os-release.orig" PRETTY_NAME) ;; esac   # (brOS: the pre-2026-11-25 spelling)
    [ -n "$p" ] || p=$(getv "$1" NAME)
    echo "${p:-Linux}"
}

first_backup() { # FILE NAME: keep the original once (a symlink stays a symlink)
    mkdir -p "$B"
    if [ -e "$1" ] || [ -L "$1" ]; then [ -e "$B/$2.orig" ] || [ -L "$B/$2.orig" ] || cp -P --preserve=mode,timestamps "$1" "$B/$2.orig"
    else [ -e "$B/$2.absent" ] || : >"$B/$2.absent"; fi
}
restore() { # FILE NAME: put the original back exactly
    if [ -L "$B/$2.orig" ]; then rm -f "$1"; cp -P "$B/$2.orig" "$1"
    elif [ -f "$B/$2.orig" ]; then put "$1" <"$B/$2.orig"
    elif [ -e "$B/$2.absent" ]; then rm -f "$1"; fi
}

apply_os_release() {
    [ -e "$OSR" ] || [ -e "$R/usr/lib/os-release" ] || { say "no os-release at all: skipped"; return 0; }
    first_backup "$OSR" os-release
    [ -e "$OSR" ] || cp "$R/usr/lib/os-release" "$OSR.hyprbro-seed.$$"   # (no /etc copy: start from /usr/lib's)
    local src="$OSR" base pretty new
    [ -e "$OSR" ] || src="$OSR.hyprbro-seed.$$"
    base=$(base_name "$src")
    pretty="BrOS ($base)"
    new=$(setkeys "$src" "PRETTY_NAME=$(q "$pretty")" "VARIANT=$(q "$BROS_VARIANT")" "VARIANT_ID=$BROS_VARIANT_ID" \
        ${BROS_VERSION:+"BROS_VERSION=$(q "$BROS_VERSION")"} ${BROS_CODENAME:+"BROS_CODENAME=$(q "$BROS_CODENAME")"} | grep -v '^# BrOS identity')
    rm -f "$OSR.hyprbro-seed.$$"
    if [ "$(sha "$OSR")" != "$(printf '%s\n%s\n' "$MARK" "$new" | sha256sum | cut -c1-64)" ]; then
        printf '%s\n%s\n' "$MARK" "$new" | put "$OSR"
        say "os-release: PRETTY_NAME=\"$pretty\" (ID $(getv "$OSR" ID), ID_LIKE $(getv "$OSR" ID_LIKE) unchanged)"
    fi
    sha "$OSR" | put "$B/os-release.ours.sha256"
    echo "$base" | put "$B/base-name"
}
remove_os_release() {
    [ -e "$B/os-release.orig" ] || [ -L "$B/os-release.orig" ] || [ -e "$B/os-release.absent" ] || return 0
    if [ "$(sha "$OSR")" = "$(cat "$B/os-release.ours.sha256" 2>/dev/null)" ]; then
        restore "$OSR" os-release
    elif [ -f "$OSR" ]; then # changed since (e.g. CachyOS's hook ran after us): only our keys go back
        local t="$OSR.hyprbro-tmp.$$" k o keep=()
        delkeys "$OSR" VARIANT VARIANT_ID BROS_VERSION BROS_CODENAME >"$t"
        case "$(getv "$OSR" PRETTY_NAME)" in "BrOS ("* | "brOS ("*) o=$(getv "$B/os-release.orig" PRETTY_NAME); [ -n "$o" ] && keep+=("PRETTY_NAME=$(q "$o")") ;; esac
        for k in VARIANT VARIANT_ID BROS_VERSION BROS_CODENAME; do  # keys the original had go back too
            o=$(getv "$B/os-release.orig" "$k")
            [ -n "$o" ] && keep+=("$k=$(q "$o")")
        done
        if [ ${#keep[@]} -gt 0 ]; then setkeys "$t" "${keep[@]}" | put "$OSR"; else put "$OSR" <"$t"; fi
        rm -f "$t"
    fi
    say "os-release: restored"
}

apply_lsb() {
    [ -f "$LSB" ] || return 0
    first_backup "$LSB" lsb-release
    local base new
    base=$(cat "$B/base-name" 2>/dev/null || getv "$LSB" DISTRIB_DESCRIPTION)
    new=$(setkeys "$LSB" "DISTRIB_DESCRIPTION=$(q "BrOS ($base)")")
    [ "$(sha "$LSB")" = "$(printf '%s\n' "$new" | sha256sum | cut -c1-64)" ] || printf '%s\n' "$new" | put "$LSB"
    sha "$LSB" | put "$B/lsb-release.ours.sha256"
}
remove_lsb() {
    [ -e "$B/lsb-release.orig" ] || return 0
    if [ "$(sha "$LSB")" = "$(cat "$B/lsb-release.ours.sha256" 2>/dev/null)" ]; then restore "$LSB" lsb-release
    elif [ -f "$LSB" ]; then
        local o; o=$(getv "$B/lsb-release.orig" DISTRIB_DESCRIPTION)
        case "$(getv "$LSB" DISTRIB_DESCRIPTION)" in "BrOS ("* | "brOS ("*) setkeys "$LSB" "DISTRIB_DESCRIPTION=$(q "$o")" | put "$LSB" ;; esac
    fi
}

LIM_BEGIN='# >>> BrOS (HyprBro core): the Limine OS entry by name, so limine-entry-tool and limine-snapper-sync never'
LIM_END='# <<< BrOS'
lim_block() { printf '%s\n#     go by PRETTY_NAME (it says BrOS now). bro uninstall removes this block.\nTARGET_OS_NAME=%s\n%s\n' "$LIM_BEGIN" "$(q "$1")" "$LIM_END"; }
lim_strip() { awk -v b="$LIM_BEGIN" -v e="$LIM_END" '$0 == b { skip = 1; next } skip && $0 == e { skip = 0; next } !skip' "$LIM"; }
lim_user_target() { lim_strip | grep -E '^[[:space:]]*TARGET_OS_NAME=' | tail -n1 || true; }
apply_limine_pin() { # NAME
    [ -f "$LIM" ] || return 0   # not a Limine system (GRUB/systemd-boot name entries their own way)
    if [ -n "$(lim_user_target)" ]; then say "limine: TARGET_OS_NAME set by you — left alone"; return 0; fi
    first_backup "$LIM" default-limine
    local new
    new=$({ lim_strip; lim_block "$1"; })
    [ "$(sha "$LIM")" = "$(printf '%s\n' "$new" | sha256sum | cut -c1-64)" ] || { printf '%s\n' "$new" | put "$LIM"; say "limine: TARGET_OS_NAME=\"$1\" pinned in /etc/default/limine"; }
    sha "$LIM" | put "$B/default-limine.ours.sha256"
}
remove_limine_pin() {
    [ -e "$B/default-limine.orig" ] || return 0
    if [ "$(sha "$LIM")" = "$(cat "$B/default-limine.ours.sha256" 2>/dev/null)" ]; then restore "$LIM" default-limine
    elif [ -f "$LIM" ]; then lim_strip | put "$LIM"; fi
}

# ---- Limine OS entry name (opt-in) ----------------------------------------------------------------------------
esp() {
    local e
    e=$(bash -c 'for f in "$1/etc/limine-entry-tool.conf" "$1/etc/default/limine"; do [ -f "$f" ] && . "$f" 2>/dev/null; done; echo "${ESP_PATH:-}"' _ "$R" 2>/dev/null || true)
    if [ -n "$e" ]; then echo "$R$e"; return 0; fi
    for e in /efi /boot /boot/efi /limine; do [ -f "$R$e/limine.conf" ] && { echo "$R$e"; return 0; }; done
    return 1
}
entry_name() { # CONF -> the name of OUR OS entry (machine-id comment right above it, or the only /+<base> entry)
    local mid
    mid=$(cat "$R/etc/machine-id" 2>/dev/null || true)
    if [ -n "$mid" ]; then
        awk -v m="comment: machine-id=$mid" 'prev == m && /^\/\+/ { print substr($0, 3); exit } { prev = $0 }' "$1"
    fi
}
current_entry() { # the OS entry's real name when we can read limine.conf, else the name the tools went by so far
    local e n=""
    if e=$(esp) && [ -r "$e/limine.conf" ]; then n=$(entry_name "$e/limine.conf"); fi
    echo "${n:-$(cat "$B/base-name" 2>/dev/null || true)}"
}
boot_entry() { # apply NEW | remove
    local e conf old new mode="$1" want="${2:-}" p
    # (not renamed → non-zero, so the caller never pins TARGET_OS_NAME to a name the menu doesn't have)
    e=$(esp) || { say "boot entry: no Limine ESP found — skipped"; return 2; }
    conf="$e/limine.conf"
    [ -r "$conf" ] || { say "boot entry: can't read $conf (needs root) — would rename the OS entry to \"${want:-its old name}\" there"; return 2; }
    for p in EFI/limine/limine.conf EFI/BOOT/limine.conf boot/limine/limine.conf boot/limine.conf limine/limine.conf; do
        [ -e "$e/$p" ] && { say "boot entry: $e/$p exists (Limine reads it first) — not renaming"; return 1; }
    done
    if [ "$mode" = remove ]; then
        [ -f "$B/boot-entry.orig" ] || return 0
        old=$(entry_name "$conf"); new=$(cat "$B/boot-entry.orig")
        [ -n "$old" ] && [ "$old" != "$new" ] || { rm -f "$B/boot-entry.orig"; return 0; }
    else
        old=$(entry_name "$conf"); new="$want"
        [ -n "$old" ] || { say "boot entry: no OS entry with this machine's 'comment: machine-id=' right above it — not renaming"; return 1; }
        [ "$old" != "$new" ] || return 0
        [ "$(grep -cxF "/+$old" "$conf")" = 1 ] || { say "boot entry: \"/+$old\" isn't unique in $conf — not renaming"; return 1; }
        [ -f "$B/boot-entry.orig" ] || { mkdir -p "$B"; echo "$old" >"$B/boot-entry.orig"; }
    fi
    (
        [ -z "$R" ] && command -v flock >/dev/null && { mkdir -p /run/lock; exec 200>/run/lock/boot-partition.lock; flock -w 60 200 || exit 3; }
        awk -v o="/+$old" -v n="/+$new" '$0 == o && !d { print n; d = 1; next } { print }' "$conf" | put "$conf"
        [ "$(grep -cxF "/+$new" "$conf")" = 1 ] || exit 4
    ) || { say "boot entry: couldn't rewrite $conf safely — left as it was"; return 1; }
    if [ "$(bash -c 'for f in "$1/etc/limine-entry-tool.conf" "$1/etc/default/limine"; do [ -f "$f" ] && . "$f" 2>/dev/null; done; echo "${ENABLE_ENROLL_LIMINE_CONFIG:-no}"' _ "$R")" = yes ]; then
        if ! limine-enroll-config; then  # without the new checksum Limine refuses to boot: undo
            awk -v o="/+$new" -v n="/+$old" '$0 == o && !d { print n; d = 1; next } { print }' "$conf" | put "$conf"
            say "boot entry: limine-enroll-config failed — rename undone"; return 1
        fi
    fi
    [ "$mode" = remove ] && rm -f "$B/boot-entry.orig"
    say "boot entry: \"$old\" -> \"$new\" in $conf"
}

status() {
    echo "os-release   PRETTY_NAME=\"$(getv "$OSR" PRETTY_NAME)\" ID=$(getv "$OSR" ID) ID_LIKE=$(getv "$OSR" ID_LIKE) VARIANT=\"$(getv "$OSR" VARIANT)\" BROS_VERSION=$(getv "$OSR" BROS_VERSION)"
    [ -f "$LSB" ] && echo "lsb-release  DISTRIB_DESCRIPTION=\"$(getv "$LSB" DISTRIB_DESCRIPTION)\""
    if [ -f "$LIM" ]; then
        local t; t=$(grep -E '^[[:space:]]*TARGET_OS_NAME=' "$LIM" | tail -n1 | cut -d= -f2- || true)
        echo "limine       TARGET_OS_NAME=${t:-(unset)}$(grep -qxF "$LIM_BEGIN" "$LIM" && echo ' (pinned by BrOS)')"
    fi
    return 0
}

for a in "$@"; do [ "$a" = --quiet ] && QUIET=1; done
case "${1:-status}" in
    apply)
        apply_os_release
        apply_lsb
        # the pin names the entry as it is now: renamed (boot-entry) or the base's own name
        if [ -f "$B/boot-entry.orig" ] && [ -n "$BROS_BOOT_ENTRY" ]; then apply_limine_pin "$BROS_BOOT_ENTRY"
        elif n=$(current_entry) && [ -n "$n" ]; then apply_limine_pin "$n"; fi ;;
    remove)
        boot_entry remove || true
        remove_limine_pin
        remove_lsb
        remove_os_release
        rm -f "$B"/*.orig "$B"/*.absent "$B"/*.sha256 "$B/base-name"
        rmdir "$B" 2>/dev/null || true ;;
    boot-entry)
        case "${2:-}" in
            apply) [ -n "$BROS_BOOT_ENTRY" ] || die "boot-entry apply: BROS_BOOT_ENTRY isn't set in $CONF"
                   boot_entry apply "$BROS_BOOT_ENTRY" && apply_limine_pin "$BROS_BOOT_ENTRY" ;;
            remove) boot_entry remove && apply_limine_pin "$(cat "$B/base-name" 2>/dev/null || echo CachyOS)" ;;
            *) die "boot-entry apply|remove" ;;
        esac ;;
    status) status ;;
    *) die "apply | remove | status | boot-entry apply|remove" ;;
esac
