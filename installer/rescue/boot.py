"""One-time UEFI trial. Existing startup files and BootOrder stay in place."""
import hashlib
import re
import struct

from .identity import checked, digest, run
from .media import file_list, sha
from . import trial
from .worker import require


def kernel_entry(menu, machine, filesystem):
    require(re.fullmatch("[a-f0-9]{32}", machine) and
            sum(row.strip() == "comment: machine-id=" + machine for row in menu.splitlines()) == 1,
            "The startup menu belongs to another computer. Connect the original BrOS drive.")
    choices = []
    for block in re.split(r"(?m)^\s*/+[^\n]+$", menu):
        if not re.search(r"(?m)^\s*protocol:\s*linux\s*$", block):
            continue
        images = re.findall(r"(?m)^\s*(?:kernel_path|path|module_path):\s*(\S+)\s*$", block)
        lines = re.findall(r"(?m)^[ \t]*cmdline:[ \t]*(.+)$", block)
        if len(lines) != 1:
            continue
        words = lines[0].split()
        if [w for w in words if w.startswith("rootflags=")] not in (
                ["rootflags=subvol=@"], ["rootflags=subvol=/@"]):
            continue
        if [w for w in words if w.startswith("root=")] != ["root=UUID=" + filesystem]:
            continue
        prefix = f"boot():/{machine}/linux-cachyos/"
        paths = {}
        for image in images:
            path, _, checksum = image.partition("#")
            if path in (prefix + "vmlinuz", prefix + "initramfs") and re.fullmatch("[0-9a-f]{128}", checksum):
                paths[path.removeprefix("boot():/")] = checksum
        if len(paths) == len(images) == 2:
            choices.append(paths)
    require(len(choices) == 1, "BrOS needs one working startup entry. Repair the startup menu first.")
    return choices[0]


def references(esp, machine, filesystem):
    menu = checked(esp, "limine.conf")
    paths = kernel_entry(menu.read_text(), machine, filesystem)
    for path, checksum in paths.items():
        file = checked(esp, path)
        require(file.is_file() and 0 < file.stat().st_size < 512 << 20, "Check the BrOS startup files.")
        with file.open("rb") as stream:
            require(hashlib.file_digest(stream, "blake2b").hexdigest() == checksum,
                    "The saved startup files changed. Repair the startup menu first.")
    return digest([sha(menu), paths])


def retained_kernel(root, esp, machine, version):
    """A patched system keeps its own matching EFI kernel and module tree."""
    error = ("The startup files and installed kernel do not match. Start BrOS from a restore "
             "point, then retry with the stick.")
    require(isinstance(version, str) and re.fullmatch(r"[0-9][0-9a-zA-Z.+_-]*", version), error)
    directory = "usr/lib/modules/" + version + "-cachyos"
    package = checked(root, "var/lib/pacman/local/linux-cachyos-" + version)
    files = file_list(checked(package, "files"))
    require({directory + "/" + name for name in ("vmlinuz", "modules.builtin", "pkgbase")} <= files, error)
    for name in ("modules.dep", "modules.builtin", "pkgbase", "vmlinuz"):
        file = checked(root, directory + "/" + name)
        require(file.is_file() and 0 < file.stat().st_size <= (512 << 20), error)
    kernel = checked(esp, machine + "/linux-cachyos/vmlinuz")
    require((root / directory / "pkgbase").stat().st_size < 128
            and (root / directory / "pkgbase").read_text().strip() == "linux-cachyos"
            and sha(root / directory / "vmlinuz") == sha(kernel), error)


def trial_name(token):
    require(re.fullmatch("[a-f0-9]{64}", token), "Review this repair again.")
    return "@bros-repair-" + token


def check_loader(path):
    # Boot the verified Linux EFI stub directly. A systemd-stub UKI can
    # create loader/random-seed on the first ESP even when loaded from p5.
    with path.open("rb") as stream:
        data = stream.read(4096)
    error = "Use a BrOS stick and kernel with built-in UEFI startup support."
    require(len(data) >= 1024 and data[:2] == b"MZ" and data[514:518] == b"HdrS", error)
    offset, = struct.unpack_from("<I", data, 60)
    require(offset + 96 <= len(data) and data[offset:offset+4] == b"PE\0\0" and
            struct.unpack_from("<H", data, offset+4)[0] == 0x8664 and
            struct.unpack_from("<H", data, offset+24)[0] == 0x20b and
            struct.unpack_from("<H", data, offset+92)[0] == 10, error)


def arm(plan, disk, part, verify):
    """Never replace a pending boot request or reorder other operating systems."""
    loader, options = trial.startup(plan.target.machine_id, plan.target.btrfs_uuid, plan.token)
    guid = plan.target.esp_guid
    def entry(output):
        return trial.entry(output, guid, part, loader, options)
    verify()
    original = run("efibootmgr", "-v")
    before = re.findall(r"^BootOrder: (.+)$", original, re.M)
    require(len(before) == 1, "Restart the stick in UEFI mode.")
    current = entry(original)
    pending = re.findall(r"^BootNext: (.+)$", original, re.M)
    if pending:
        require(pending == [current], "Another restart is scheduled. Let it finish and try again.")
        return
    if not current:
        verify()
        run("efibootmgr", "--create-only", "--disk", disk, "--part", str(part), "--label", "BrOS repair",
            "--loader", loader, "--unicode", options)
        current = entry(run("efibootmgr", "-v"))
    require(current and current not in before[0].split(","), "Your firmware needs a separate trial entry.")
    verify()
    run("efibootmgr", "--bootnext", current)
    after = run("efibootmgr", "-v")
    require(re.findall(r"^BootOrder: (.+)$", after, re.M) == before and
            re.findall(r"^BootNext: (.+)$", after, re.M) == [current] and
            entry(after) == current, "Reconnect the installer and retry startup preparation.")


def fallback(output, guid, part, esp):
    """BootNext is consumed once. The persistent first choice must be BrOS."""
    order = re.findall(r"^BootOrder: ([0-9a-fA-F,]+)$", output, re.M)
    require(len(order) == 1, "Start the installer from your computer’s UEFI startup menu.")
    first = order[0].split(",")[0]
    pattern = rf"^Boot{first}\*\s+[^\n]*?HD\({part},GPT,{re.escape(guid)},[^)]+\)/(?:File\()?([^\s)]+)"
    paths = re.findall(pattern, output, re.I | re.M)
    allowed = ["EFI/BrOS/shimx64.efi", "EFI/limine/limine_x64.efi", "EFI/BOOT/BOOTX64.EFI"]
    matched = [p for p in allowed if len(paths) == 1 and paths[0].replace("\\", "/").lower() == "/" + p.lower()]
    require(len(matched) == 1 and checked(esp, matched[0]).is_file(),
            "Set BrOS first in the computer’s startup list, then choose the stick from its one-time startup menu.")
    return first
