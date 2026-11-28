#!/usr/bin/env bash
# usb/make-stick.sh — make the BrOS stick: Ventoy (label "BrOS") + a stock CachyOS ISO + the HyprBro repo
# (+ optional offline package cache) + the first-boot script. BrOS = CachyOS underneath + the HyprBro desktop.
# ERASES THE STICK.
#
#   usb/make-stick.sh --device /dev/sdX --iso ~/Downloads/cachyos-desktop-linux-*.iso [--offline | --offline-apps] [--dry-run]
#   --offline-apps  also cache the optional Welcome catalog in a separate tar for later selection
#   --skip-ventoy   the stick already has Ventoy (a retry, or Ventoy2Disk.sh run by hand): don't erase, just
#                   (re)write the BrOS files onto its data partition
#
# Safety (it refuses unless ALL hold):
#   * --device is given explicitly (no guessing, no default) and is a whole disk, not a partition
#   * lsblk says it is removable or attached over USB, 4 GiB – 512 GiB, and NOTHING on it is mounted as
#     /, /boot, /home, /efi, /var or swap (i.e. it is not this computer's disk)
#   * it is big enough for the ISO + repo (+ offline cache)
#   * you type the device path AND its model back when asked (or pass --yes-erase=/dev/sdX, exact match)
# After writing it checks what it wrote (ISO checksum on the stick, git bundle verify, the file list), syncs
# and unmounts: safe to pull, or to test-boot with usb/qemu-test.sh --device /dev/sdX.
# --dry-run prints every command and changes nothing (no sudo, no writes).
# Needs: ventoy (AUR: ventoy-bin -> /opt/ventoy/Ventoy2Disk.sh), udisksctl, git, sha256sum, tar.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/.." && pwd)
DEV="" ISO="" DRY=0 OFFLINE=0 EXTRA_APPS=0 YES="" LABEL=BrOS SKIPV=0
while [ $# -gt 0 ]; do
    case "$1" in
        --device) DEV="${2:-}"; shift ;;
        --iso) ISO="${2:-}"; shift ;;
        --dry-run) DRY=1 ;;
        --offline) OFFLINE=1 ;;
        --offline-apps) OFFLINE=1; EXTRA_APPS=1 ;;
        --skip-ventoy) SKIPV=1 ;;
        --yes-erase=*) YES="${1#*=}" ;;
        -h | --help) sed -n '2,21p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "make-stick: unknown option '$1' (try --help)" >&2; exit 64 ;;
    esac
    shift
done
die() { echo "make-stick: $*" >&2; exit 1; }
run() { if [ "$DRY" = 1 ]; then printf 'would run: %s\n' "$*"; else "$@"; fi; }
step() { printf '==> %s\n' "$*"; }

[ -n "$DEV" ] || die "name the stick explicitly: --device /dev/sdX (see: lsblk -o NAME,SIZE,TRAN,RM,MODEL)"
[ -n "$ISO" ] || die "give the CachyOS ISO: --iso PATH (download it from cachyos.org; the .sha256 next to it is checked)"
[ -f "$ISO" ] || [ "$DRY" = 1 ] || die "ISO not found: $ISO"
isoname=$(basename "$ISO")

# --- the device checks (HYPRBRO_LSBLK_JSON: test hook with canned lsblk output)
lsblk_json() { if [ -n "${HYPRBRO_LSBLK_JSON:-}" ]; then cat "$HYPRBRO_LSBLK_JSON"; else lsblk -J -b -o NAME,PATH,TYPE,SIZE,RM,TRAN,MODEL,MOUNTPOINTS "$DEV"; fi; }
info=$(lsblk_json 2>/dev/null) || die "$DEV: lsblk can't see it"
read -r -d '' check_py <<'PY' || true
import json, sys
dev = sys.argv[1]
d = json.load(sys.stdin)["blockdevices"]
if not d:
    print("ERR no such block device"); sys.exit()
disk = d[0]
if disk.get("path") != dev:
    print("ERR %s is not the device lsblk reports (%s)" % (dev, disk.get("path"))); sys.exit()
if disk.get("type") != "disk":
    print("ERR %s is a %s, not a whole disk (give /dev/sdX, not /dev/sdX1)" % (dev, disk.get("type"))); sys.exit()
size = int(disk.get("size") or 0)
if not (4 << 30) <= size <= (512 << 30):
    print("ERR %s is %.1f GiB; a stick should be 4-512 GiB" % (dev, size / (1 << 30))); sys.exit()
if not (disk.get("rm") in (True, "1", 1) or disk.get("tran") == "usb"):
    print("ERR %s is neither removable nor on USB (tran=%s): refusing, it looks like an internal disk" % (dev, disk.get("tran"))); sys.exit()
system = {"/", "/boot", "/home", "/efi", "/boot/efi", "/var", "[SWAP]"}
def walk(n):
    yield n
    for c in n.get("children") or []:
        yield from walk(c)
for n in walk(disk):
    for mp in n.get("mountpoints") or []:
        if mp in system:
            print("ERR %s has %s mounted on %s: that's this computer's system disk" % (dev, n.get("path"), mp)); sys.exit()
mounted = [mp for n in walk(disk) for mp in (n.get("mountpoints") or []) if mp]
print("OK %s|%.1f|%s|%d" % ((disk.get("model") or "unknown model").strip(), size / (1 << 30), ",".join(mounted), size))
PY
verdict=$(python3 -I -c "$check_py" "$DEV" <<<"$info" 2>&1)
case "$verdict" in OK*) ;; *) die "${verdict#ERR }" ;; esac
IFS='|' read -r model gib mounted bytes <<<"${verdict#OK }"

# --- room: ISO + repo bundle (+ offline cache: measured below as an upper bound) + 1 GiB slack
isobytes=$((3 << 30)); [ -f "$ISO" ] && isobytes=$(stat -c %s "$ISO")
gitbytes=$(du -sb "$repo/.git" 2>/dev/null | cut -f1 || echo 0)
need=$((isobytes + ${gitbytes:-0} + (1 << 30)))
[ "$OFFLINE" = 1 ] && need=$((need + (2 << 30)))   # the full package closure from an empty system was 0.9 GiB (2026-11)
[ "$EXTRA_APPS" = 0 ] || need=$((need + (8 << 30)))
[ "$bytes" -ge "$need" ] || die "$DEV holds $gib GiB; this stick needs about $((need >> 30)) GiB"

echo "Stick: $DEV — $model, $gib GiB${mounted:+ (mounted now: $mounted — will be unmounted)}"
if [ "$SKIPV" = 1 ]; then echo "Keeping its Ventoy (--skip-ventoy): the BrOS files on it get (re)written."; else echo "EVERYTHING ON IT WILL BE ERASED."; fi
if [ "$YES" != "$DEV" ] && [ "$DRY" = 0 ]; then
    [ -t 0 ] || die "not a terminal: pass --yes-erase=$DEV to confirm non-interactively"
    read -r -p "Type the device path ($DEV) to confirm: " a
    [ "$a" = "$DEV" ] || die "didn't match; nothing was touched"
    read -r -p "And its model ($model): " b
    [ "$b" = "$model" ] || die "didn't match; nothing was touched"
fi

# --- tools + the ISO's checksum (before anything is erased)
V2D=$(command -v Ventoy2Disk.sh || ls /opt/ventoy/Ventoy2Disk.sh 2>/dev/null || true)
[ -n "$V2D" ] || [ "$DRY" = 1 ] || die "Ventoy isn't installed: paru -S ventoy-bin (then run this again)"
V2D="${V2D:-/opt/ventoy/Ventoy2Disk.sh}"
isosum=""
if [ -f "$ISO.sha256" ] || [ -f "${ISO%.iso}.sha256" ]; then
    sumf=$( [ -f "$ISO.sha256" ] && echo "$ISO.sha256" || echo "${ISO%.iso}.sha256")
    want=$(awk '{print $1}' "$sumf")
    if [ "$DRY" = 0 ]; then isosum=$(sha256sum "$ISO" | cut -c1-64); [ "$isosum" = "$want" ] || die "ISO checksum mismatch ($sumf)"; echo "ISO checksum ok (CachyOS's .sha256)"; fi
else
    echo "heads up: no .sha256 next to the ISO; it isn't verified against CachyOS's checksum"
fi

release_tag="v$(cut -d' ' -f1 "$repo/VERSION")"
if [ "$DRY" != 1 ]; then
    git -C "$repo" -c gpg.format=ssh -c gpg.ssh.allowedSignersFile="$repo/core/update/allowed_signers" verify-tag "$release_tag" || die "release signature check failed"
    [ "$(git -C "$repo" rev-parse "$release_tag^{commit}")" = "$(git -C "$repo" rev-parse HEAD)" ] &&
        [ "$(git -C "$repo" symbolic-ref HEAD)" = refs/heads/main ] &&
        [ -z "$(git -C "$repo" status --porcelain)" ] || die "use the clean signed public main checkout"
fi
# --- 1. Ventoy (erases the stick). GPT, exFAT data partition labeled BrOS (→ /run/media/$USER/BrOS)
if [ "$SKIPV" = 0 ]; then
    step "Ventoy onto $DEV (label $LABEL)"
    for p in ${mounted//,/ }; do run udisksctl unmount -p "$p" >/dev/null 2>&1 || true; done
    # Ventoy2Disk.sh asks "Continue? (y/n)" twice; both answered here because we confirmed above
    if [ "$DRY" = 1 ]; then printf 'would run: (answer y twice) | sudo %s -I -g -L %s %s\n' "$V2D" "$LABEL" "$DEV"
    else printf 'y\ny\n' | sudo "$V2D" -I -g -L "$LABEL" "$DEV"; fi
fi
# --- 2. the data partition (exFAT, partition 1), mounted as the user (or where the automounter put it)
part="${DEV}1"; case "$DEV" in *nvme* | *mmcblk*) part="${DEV}p1" ;; esac
if [ "$DRY" = 1 ]; then mnt="/run/media/$(id -un)/$LABEL"; echo "would run: udisksctl mount -b $part"; else
    if command -v udevadm >/dev/null; then udevadm settle 2>/dev/null || sleep 2; else sleep 2; fi
    mnt=$(lsblk -no MOUNTPOINTS "$part" 2>/dev/null | head -n1)
    [ -n "$mnt" ] || mnt=$(udisksctl mount -b "$part" | sed -n 's/.* at \(.*\)$/\1/p')
    [ -d "$mnt" ] || die "couldn't mount $part"
fi
# --- 3. the ISO, the repo, the first-boot script, the quickstart, Ventoy's menu name for the ISO
step "BrOS files onto the stick ($mnt)"
run cp "$ISO" "$mnt/"
run mkdir -p "$mnt/bros" "$mnt/ventoy"
run git -C "$repo" bundle create "$mnt/bros/hyprbro.bundle" HEAD refs/heads/main "refs/tags/$release_tag"
run install -m 0755 "$here/first-boot.sh" "$mnt/bros/first-boot.sh"
run install -m 0644 "$repo/docs/OZ.md" "$mnt/BrOS-README.md"
alias_json=$(python3 -I -c 'import json, sys; print(json.dumps({"menu_alias": [{"image": "/" + sys.argv[1], "alias": "BrOS, step 1: install the base (CachyOS) - then run bros/first-boot.sh"}]}, indent=2))' "$isoname")
if [ "$DRY" = 1 ]; then echo "would write: $mnt/ventoy/ventoy.json (menu alias for $isoname)"; else printf '%s\n' "$alias_json" >"$mnt/ventoy/ventoy.json"; fi
# --- 4. optional offline package cache: generic x86-64 builds (any CPU), packed in ONE tar — exFAT can't hold
#        file names with ':' (every package with an epoch, e.g. zlib-1:1.4-1), and pacman -U doesn't need a repo
if [ "$OFFLINE" = 1 ]; then
    step "offline package cache (every package the components list, with all dependencies, as if nothing were installed)"
    pk=$(cd "$repo" && python3 -I -c '
import json, glob
s = set()
for f in glob.glob("*/component.json"):
    c = json.load(open(f)); s.update(c.get("pacman") or []); s.update(c.get("optional_pacman") or [])
print(" ".join(sorted(s)))')
    work=$(mktemp -d "${TMPDIR:-/var/tmp}/bros-stick.XXXXXX")
    # the plain repos only: cachyos-v3/-v4 builds would crash on a CPU without those instruction sets
    awk 'BEGIN{skip=0} /^\[cachyos-(v3|v4|core-v3|core-v4|extra-v3|extra-v4|znver4)\]/{skip=1; next} /^\[/{skip=0} !skip' /etc/pacman.conf | sed '/^[[:space:]]*DownloadUser/d' >"$work/pacman.conf"   # pacman 7 downloads as user alpm, which cannot write into our private work dir (first real run: "Permission denied"); as root is fine here
    mkdir -p "$work/db" "$work/pkg"
    read -ra pkgs <<<"$pk"
    run sudo pacman -Syw --noconfirm --config "$work/pacman.conf" --dbpath "$work/db" --cachedir "$work/pkg" "${pkgs[@]}"
    run tar -C "$work/pkg" -cf "$mnt/bros/offline-packages.tar" .
    if [ "$EXTRA_APPS" = 1 ]; then
        mapfile -t choices < <(python3 -I -c '
import json, sys
with open(sys.argv[1]) as stream:
    catalog = json.load(stream)
print("\n".join(sorted({p for b in catalog["bundles"] for i in b["items"] for p in i.get("packages", [])})))
' "$repo/welcome/data/apps.json")
        [ "${#choices[@]}" -gt 0 ] || die "no Welcome packages were found"
        mkdir -p "$work/apps"
        run sudo pacman -Sw --noconfirm --config "$work/pacman.conf" --dbpath "$work/db" --cachedir "$work/apps" "${choices[@]}"
        run tar -C "$work/apps" -cf "$mnt/bros/optional-apps.tar" .
    fi
    # pacman (root) owns the db files in the work dir: a plain rm failed on the first real run and stopped the script
    [ "$DRY" = 1 ] || rm -rf "$work" 2>/dev/null || sudo rm -rf "$work"
fi
# --- 5. check what was written, then unmount
step "checking the stick"
if [ "$DRY" = 1 ]; then
    echo "would check: sha256 of $mnt/$isoname, git bundle verify $mnt/bros/hyprbro.bundle, the file list; sync; udisksctl unmount -b $part"
else
    sync
    if [ -n "$isosum" ]; then [ "$(sha256sum "$mnt/$isoname" | cut -c1-64)" = "$isosum" ] || die "the ISO on the stick doesn't match (bad stick?)"; echo "  ISO on the stick: checksum ok"; fi
    git -C "$repo" bundle verify "$mnt/bros/hyprbro.bundle" >/dev/null 2>&1 || die "the repo bundle on the stick doesn't verify"
    echo "  repo bundle: verifies ($(git bundle list-heads "$mnt/bros/hyprbro.bundle" | wc -l) refs)"
    [ "$OFFLINE" = 0 ] || { tar -tf "$mnt/bros/offline-packages.tar" >/dev/null || die "the offline tar on the stick is unreadable"; echo "  offline packages: $(tar -tf "$mnt/bros/offline-packages.tar" | grep -c '\.pkg\.tar\.zst$')"; }
    (cd "$mnt" && find . -maxdepth 2 -type f -printf '  %8k KiB  %p\n' | sort -k3)
    udisksctl unmount -b "$part" >/dev/null && echo "  unmounted: safe to pull, or test-boot it: usb/qemu-test.sh --device $DEV"
fi
echo "The BrOS stick is ready, bro. Hand it over with $repo/docs/OZ.md (also on the stick as BrOS-README.md)."
[ "$DRY" = 1 ] && echo "(dry run: nothing was written)"
exit 0
