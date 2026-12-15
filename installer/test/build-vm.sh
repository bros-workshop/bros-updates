#!/usr/bin/env bash
. "$(dirname "$0")/../../tools/testguard.sh"  # test guard: docs/TEST-GUARD.md
# Host driver for an already staged, pinned input directory. Needs no privileges.
set -euo pipefail
inputs=$(realpath "${1:?staged input directory}")
output=$(realpath "${2:?existing empty output directory}")
# The project host uses a capped run. Standalone public builders have their own disposable root.
if [[ -e /etc/bros-workspace.active || -L /etc/bros-workspace.active ]]; then
    /usr/local/libexec/bros-workspace check "$output"
    /usr/local/libexec/bros-workspace check "${TMPDIR:?Use a capped workspace build run.}"
elif [[ -d /srv/agent-workspace/${USER:?}/scratch && -z ${BROS_WORKSPACE_LEGACY_NOTICE:-} ]]; then
    printf '%s\n' 'BrOS workspace manager is not active on this host; using legacy scratch and VM lock.' >&2
fi
[[ -z $(ls -A "$output") ]] || { echo "Choose an empty output directory." >&2; exit 1; }
work=$(mktemp -d "${TMPDIR:-$HOME/.cache/hyprbro/tmp/installer}/builder.XXXXXX")
pid=
cleanup() {
    if [[ -n $pid ]]; then kill "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    rm -rf -- "$work"
}
trap cleanup EXIT
cd "$work"
echo 'bb9d4c4091ef6445e78f1a67052d9d3f22bdff2608f3b2e226bac99bb0b708ec  base.iso' | (cd "$inputs"; sha256sum -c -)
bsdtar -xf "$inputs/base.iso" arch/boot/x86_64/{vmlinuz-linux-cachyos,initramfs-linux-cachyos.img}
# Coordinate the shared laptop's memory budget with the other VM users.
if [[ -e /etc/bros-workspace.active || -L /etc/bros-workspace.active ]]; then
    # bros-workspace run --kvm already owns this lease.
    if [[ ${BROS_WORKSPACE_VM_LOCK_HELD:-} != 1 ]]; then
        exec {vm_lock}<"${BROS_QA_VM_LOCK:-$HOME/.cache/hyprbro/qemu/vm.lock}"
        flock "$vm_lock"
    fi
else
    if [[ -d /srv/agent-workspace/${USER:?}/scratch ]] &&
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
nice -n 10 qemu-system-x86_64 -machine accel=kvm -cpu host -smp 4 -m 4G \
    -display none -no-reboot -nic none -monitor none \
    -serial "unix:$work/console,server=on,wait=off" -cdrom "$inputs/base.iso" \
    -virtfs "local,path=$inputs,mount_tag=inputs,security_model=none,readonly=on" \
    -virtfs "local,path=$output,mount_tag=export,security_model=none" \
    -kernel arch/boot/x86_64/vmlinuz-linux-cachyos \
    -initrd arch/boot/x86_64/initramfs-linux-cachyos.img \
    -append 'archisobasedir=arch archisosearchuuid=2026-11-23-00-22-34-00 copytoram=n console=ttyS0 systemd.debug_shell=ttyS0 systemd.mask=serial-getty@ttyS0.service systemd.unit=multi-user.target' &
pid=$!
python3 - "$work/console" <<'PY'
import socket, sys, time
s = socket.socket(socket.AF_UNIX)
for attempt in range(120):
    try:
        s.connect(sys.argv[1])
        break
    except (FileNotFoundError, ConnectionRefusedError):
        time.sleep(.5)
else:
    sys.exit("QEMU serial socket unavailable")
s.settimeout(2)
buf = b""
deadline = time.monotonic() + 180
while b"READY-42" not in buf:
    if time.monotonic() >= deadline:
        sys.exit("Builder shell did not start")
    s.sendall(b"\recho READY-$((40+2))\r")
    try:
        buf = (buf + s.recv(65536))[-8192:]
    except TimeoutError:
        pass
    time.sleep(1)
cmd = """mkdir -p /in /out && mount -t 9p -o ro,trans=virtio,version=9p2000.L,msize=1048576 inputs /in && mount -t 9p -o trans=virtio,version=9p2000.L,msize=1048576 export /out && (cd /in/tools && sha256sum -c tools.sha256 && for p in *.zst; do bsdtar -C / -xf "$p" usr || exit 1; done) && bash /in/build.sh /in /out >/out/build.log 2>&1; echo RESULT-$((40+2))=$?"""
s.sendall(cmd.encode() + b"\r")
s.settimeout(900)
buf = b""
while b"RESULT-42=" not in buf or b"\n" not in buf.partition(b"RESULT-42=")[2]:
    chunk = s.recv(65536)
    if not chunk:
        sys.exit("Builder disconnected")
    buf = (buf + chunk)[-65536:]
sys.exit(int(buf.partition(b"RESULT-42=")[2].splitlines()[0]))
PY
