#!/usr/bin/env bash
# shellcheck disable=SC2054  # (whole file) commas in the QEMU arguments are QEMU syntax, not array separators
# usb/qemu-test.sh — test-boot the BrOS stick in a VM before trusting it with real hardware.
#
#   usb/qemu-test.sh --device /dev/sdX           boot the PHYSICAL stick (UEFI, KVM) — the stick is never written:
#                                                 QEMU opens it read-only, guest writes go to a throwaway overlay
#   usb/qemu-test.sh --image stick.img            the same with an image file
#   usb/qemu-test.sh --boot disk                  boot the VM's own disk (after installing CachyOS on it), stick
#                                                 still attached, so `bash /run/media/$USER/BrOS/bros/first-boot.sh`
#                                                 works inside the VM
#   options: --disk FILE (default ~/.cache/hyprbro/qemu/BrOS-test.qcow2, 64 GiB sparse, created on first use;
#            keep it to test updates, delete it for a fresh install)  --mem 4G  --cpus 4  --secure-boot (OVMF with
#            Secure Boot; set BROS_OVMF_MS_VARS to a matching Microsoft-enrolled template)  --no-gl (no virgl: plain virtio-vga)
#            --headless (monitor and serial Unix sockets alongside disk) --offline (no NIC)
#            --smoke SECONDS (headless: just prove QEMU/OVMF/KVM/the drives come up, then stop)  --dry-run
# Physical stick access: one `sudo setfacl -m u:$USER:r /dev/sdX` (read-only, gone at exit or replug) — QEMU itself
# runs as you, never as root. Refuses a device that isn't a removable/USB disk or that has system mounts.
# Inside the VM: Hyprland needs GL → virtio-vga-gl + gtk,gl=on (default). Network: user-mode NAT (downloads work).
set -euo pipefail
DEV="" IMG="" BOOT=stick DISK="${XDG_CACHE_HOME:-$HOME/.cache}/hyprbro/qemu/BrOS-test.qcow2" MEM=4G CPUS=4 SB=0 GL=1 SMOKE="" DRY=0 HEADLESS=0 OFFLINE=0
while [ $# -gt 0 ]; do
    case "$1" in
        --device) DEV="${2:?}"; shift ;;
        --image) IMG="${2:?}"; shift ;;
        --boot) BOOT="${2:?}"; shift ;;
        --disk) DISK="${2:?}"; shift ;;
        --mem) MEM="${2:?}"; shift ;;
        --cpus) CPUS="${2:?}"; shift ;;
        --secure-boot) SB=1 ;;
        --no-gl) GL=0 ;;
        --smoke) SMOKE="${2:?}"; shift ;;
        --headless) HEADLESS=1 ;;
        --offline) OFFLINE=1 ;;
        --dry-run) DRY=1 ;;
        -h | --help) sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "qemu-test: unknown option '$1' (try --help)" >&2; exit 64 ;;
    esac
    shift
done
if [ "$HEADLESS" = 1 ]; then umask 077; fi
die() { echo "qemu-test: $*" >&2; exit 1; }
# The release runner clears login variables. Use the caller's account for
# both the legacy notice and the free-space check, even in that environment.
workspace_user=$(id -un) || die "Couldn't identify the account running this test."
workspace=/srv/agent-workspace/$workspace_user/scratch
if [[ $DRY == 0 && ( -e /etc/bros-workspace.active || -L /etc/bros-workspace.active ) ]]; then
    [[ $HEADLESS == 1 && $OFFLINE == 1 && -z $DEV ]] ||
        die "Agent rehearsals use a regular image with --headless --offline."
    /usr/local/libexec/bros-workspace check "$DISK"
elif [[ -d $workspace && -z ${BROS_WORKSPACE_LEGACY_NOTICE:-} ]]; then
    printf '%s\n' 'BrOS workspace manager is not active on this host; using legacy scratch and VM lock.' >&2
fi
case "$BOOT" in stick | disk) ;; *) die "--boot stick|disk" ;; esac
[ -n "$DEV$IMG" ] || [ "$BOOT" = disk ] || die "which stick? --device /dev/sdX or --image FILE"
[ -z "$DEV" ] || [ -z "$IMG" ] || die "--device or --image, not both"
[ "$DRY" = 1 ] || command -v qemu-system-x86_64 >/dev/null || die "qemu isn't installed: sudo pacman -S qemu-desktop edk2-ovmf"
[ -w /dev/kvm ] || [ "$DRY" = 1 ] || die "no access to /dev/kvm (is KVM enabled in the firmware? are you in the kvm group?)"
OV=/usr/share/edk2/x64
code="$OV/OVMF_CODE.4m.fd"; [ "$SB" = 1 ] && code="$OV/OVMF_CODE.secboot.4m.fd"
[ -f "$code" ] && [ -f "$OV/OVMF_VARS.4m.fd" ] || [ "$DRY" = 1 ] || die "OVMF firmware missing ($code): sudo pacman -S edk2-ovmf"

# the stick: same checks as make-stick (a removable/USB whole disk, nothing of this machine mounted from it)
acl_set=0
if [ -n "$DEV" ]; then
    info=$(if [ -n "${HYPRBRO_LSBLK_JSON:-}" ]; then cat "$HYPRBRO_LSBLK_JSON"; else lsblk -J -b -o NAME,PATH,TYPE,SIZE,RM,TRAN,MODEL,MOUNTPOINTS "$DEV"; fi) || die "$DEV: lsblk can't see it"
    verdict=$(python3 -I -c '
import json, sys
dev, d = sys.argv[1], json.load(sys.stdin)["blockdevices"]
disk = d[0] if d else {}
if disk.get("path") != dev or disk.get("type") != "disk": print("ERR %s is not a whole disk" % dev); sys.exit()
if not (disk.get("rm") in (True, "1", 1) or disk.get("tran") == "usb"): print("ERR %s is not removable/USB: not a stick" % dev); sys.exit()
def walk(n):
    yield n
    for c in n.get("children") or []: yield from walk(c)
mnt = [mp for n in walk(disk) for mp in (n.get("mountpoints") or []) if mp]
if any(mp in ("/", "/boot", "/home", "/efi", "/boot/efi", "/var", "[SWAP]") for mp in mnt): print("ERR %s holds this computer'"'"'s system" % dev); sys.exit()
print("OK %s|%s" % ((disk.get("model") or "?").strip(), ",".join(mnt)))' "$DEV" <<<"$info")
    case "$verdict" in OK*) ;; *) die "${verdict#ERR }" ;; esac
    IFS='|' read -r model mnt <<<"${verdict#OK }"
    [ -z "$mnt" ] || die "$DEV is mounted ($mnt): unmount it first (udisksctl unmount -b ${DEV}1)"
    echo "stick: $DEV ($model), read-only for the VM"
    if [ ! -r "$DEV" ]; then
        [ "$HEADLESS" = 0 ] || die "--headless requires existing read access to $DEV"
        if [ "$DRY" = 1 ]; then echo "would run: sudo setfacl -m u:$(id -un):r $DEV   (read-only, removed at exit)"
        else sudo setfacl -m "u:$(id -un):r" "$DEV"; acl_set=1; fi
    fi
    src="$DEV"
else
    src="$IMG"
    [ -z "$IMG" ] || [ -r "$IMG" ] || [ "$DRY" = 1 ] || die "can't read $IMG"
fi
cleanup() { if [ "$acl_set" = 1 ]; then sudo setfacl -x "u:$(id -un)" "$DEV" 2>/dev/null || true; fi; }
trap cleanup EXIT

# the VM's disk (+ its own UEFI variable store next to it, so boot entries survive between runs)
state="$(dirname "$DISK")"
template=$OV/OVMF_VARS.4m.fd
vars="$DISK.OVMF_VARS.fd"
if [[ $SB == 1 ]]; then
    template=${BROS_OVMF_MS_VARS:-$OV/OVMF_VARS_4M.ms.fd}
    vars="$DISK.OVMF_VARS.ms.fd"
    [[ $DRY == 1 || -f $vars || -f $template ]] || die "Set BROS_OVMF_MS_VARS to a matching Microsoft-enrolled OVMF VARS template."
fi
if [ "$DRY" = 1 ]; then echo "would create (if missing): $DISK (qcow2, 64G sparse) and $vars"
else
    mkdir -p "$state"
    [ -f "$DISK" ] || qemu-img create -q -f qcow2 "$DISK" 64G
    [ -f "$vars" ] || cp "$template" "$vars"
fi

if [ "$BOOT" = disk ]; then db=0 sb=1; else db=1 sb=0; fi   # bootindex: lower boots first
args=(qemu-system-x86_64 -name "BrOS stick test" -accel kvm -cpu host -smp "$CPUS" -m "$MEM")
if [ "$SB" = 1 ]; then args+=(-machine q35,smm=on -global driver=cfi.pflash01,property=secure,value=on); else args+=(-machine q35); fi
args+=(
    -drive "if=pflash,format=raw,unit=0,readonly=on,file=$code" -drive "if=pflash,format=raw,unit=1,file=$vars"
    -drive "if=none,id=vmdisk,format=qcow2,file=$DISK" -device "virtio-blk-pci,drive=vmdisk,bootindex=$db"
    -device qemu-xhci,id=xhci -device usb-tablet,bus=xhci.0)
if [ "$OFFLINE" = 1 ]; then args+=(-nic none); else args+=(-nic user,model=virtio-net-pci); fi
if [ -n "${src:-}" ]; then
    # snapshot=on: QEMU opens the stick read-only; whatever the guest writes lands in a temp file, dropped at exit
    args+=(-drive "if=none,id=stick,format=raw,snapshot=on,file=$src" -device "usb-storage,bus=xhci.0,drive=stick,bootindex=$sb")
fi
if [ -n "$SMOKE" ]; then args+=(-display none -serial none -monitor none)
elif [ "$HEADLESS" = 1 ]; then
    args+=(-monitor "unix:$DISK.monitor,server=on,wait=off" -serial "unix:$DISK.serial,server=on,wait=off" -audiodev none,id=silent)
    if [ "$GL" = 1 ]; then args+=(-device virtio-vga-gl -display egl-headless -vnc "unix:$DISK.vnc"); else args+=(-vga virtio -display none); fi
elif [ "$GL" = 1 ]; then args+=(-device virtio-vga-gl -display gtk,gl=on)
else args+=(-vga virtio -display gtk); fi

if [ "$DRY" = 1 ]; then  # readable: only arguments with spaces get quotes
    printf 'would run:'; for a in "${args[@]}"; do case "$a" in *[[:space:]]*) printf " '%s'" "$a" ;; *) printf ' %s' "$a" ;; esac; done; echo
    exit 0
fi
# Coordinate the shared laptop's memory budget with the other VM users.
if [[ -e /etc/bros-workspace.active || -L /etc/bros-workspace.active ]]; then
    # bros-workspace run --kvm already owns this lease.
    if [[ ${BROS_WORKSPACE_VM_LOCK_HELD:-} != 1 ]]; then
        exec {vm_lock}<"${BROS_QA_VM_LOCK:-$HOME/.cache/hyprbro/qemu/vm.lock}"
        flock "$vm_lock"
    fi
else
    if [[ -d $workspace ]] &&
        (( $(df -B1 --output=avail /srv/agent-workspace | tail -1) < 12000000000 )); then
        echo 'Legacy VM launch requires at least 12 GB free on the workspace disk.' >&2
        exit 1
    fi
    if [[ -n ${BROS_QA_VM_LOCK:-} ]]; then
        exec {vm_lock}<"$BROS_QA_VM_LOCK"
    else
        mkdir -p "$HOME/.cache/hyprbro/qemu"
        exec {vm_lock}>"$HOME/.cache/hyprbro/qemu/vm.lock"
    fi
    flock "$vm_lock"
fi
if [ -n "$SMOKE" ]; then
    rc=0; timeout "$SMOKE" nice -n 10 "${args[@]}" || rc=$?
    [ "$rc" = 124 ] && { echo "smoke: QEMU + OVMF + KVM + drives came up and ran ${SMOKE}s (stopped)"; exit 0; }
    die "smoke: QEMU exited with $rc before ${SMOKE}s (output above)"
fi
cat <<EOF
VM: boot from the $BOOT. In the VM —
  stick: Ventoy menu → "BrOS, step 1: install the base (CachyOS)" → install CachyOS (Hyprland) onto the 64 GiB
         virtio disk → shut down → run me again with --boot disk.
  disk:  log in → open a terminal → bash /run/media/\$USER/BrOS/bros/first-boot.sh → log out/in → bro doctor, bro about
Power off in the guest to stop the VM.
EOF
nice -n 10 "${args[@]}"
