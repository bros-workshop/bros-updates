"""Bounded recovery for the first freeze. The caller can select only its checkpoint."""
from contextlib import contextmanager, nullcontext, suppress
import ctypes
import errno
import fcntl
import hashlib
import os
from pathlib import Path
import re
import runpy
import shutil
import stat
import subprocess
import struct
import sys
import tempfile
import uuid

import boot_identity
import roles
from fixed_release import HEADERS, BOOT_SIGNER_FILES, OID, TAG, digest, directory, require
from fixed_release_adopter import inventory, load_json, package_differences
from fixed_release_alpm import HEADER_TREE, Transaction
from fixed_release_apply import (SIGNER_DIR, SIGNER_HOOKS, SIGNER_STATE, exchange_runtime, exclusive,
                                 flush_packages, mismatch_report, owned, owned_tree, record, sync_dir)

STATE = Path("/var/lib/bros-fixed-release")
DB = "var/lib/pacman"
CONFIG = "etc/pacman.conf"
TOKEN = ".bros-recovery-lock"
BOOT_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
EFI_SEED = "loader/random-seed"
RAW_LIMINE = "EFI/limine/limine_x64.efi"
PACKAGED_LIMINE = "usr/share/limine/BOOTX64.EFI"
LIMINE_ENROLLMENT = b"CONFIG_B2SUM_SIGNATURE++"
SHIM_LOADERS = {"efi/boot/bootx64.efi": "EFI/BOOT/grubx64.efi",
                "efi/bros/shimx64.efi": "EFI/BrOS/grubx64.efi"}
EFI_GLOBAL = "8be4df61-93ca-11d2-aa0d-00e098032b8c"
VERIFIER_RUNTIME = "usr/lib/bros/fixed-release"
STAGED = ".bros-recovery"
LIBC = ctypes.CDLL(None, use_errno=True)
ENV = {"PATH": "/usr/bin", "LC_ALL": "C"}


def read(path):
    return load_json(owned(path, private=True, file=True).read_bytes())


def snapshot_tree(root, number):
    path = owned_tree(root / ".snapshots" / number / "snapshot")
    result = subprocess.check_output(
        ["/usr/bin/btrfs", "property", "get", "-ts", path, "ro"], env=ENV)
    require(result.strip() == b"ro=true", "The recorded Snapper subvolume must be read-only.")
    return path


def retain_snapshot(number):
    command = ["/usr/bin/snapper", "--no-dbus", "-c", "root"]
    columns = "number,default,active,user,type,cleanup,userdata,read-only,description"
    result = subprocess.check_output(
        [*command, "--jsonout", "list", "--type", "single", "--columns", columns], env=ENV)
    rows = [row for row in load_json(result)["root"] if row["number"] == int(number)]
    marker = {"bros-update": "fixed-release"}
    require(len(rows) == 1 and rows[0]["user"] == "root" and rows[0]["cleanup"] == ""
            and rows[0]["read-only"] is True and rows[0]["type"] == "single"
            and rows[0]["active"] is False and rows[0]["default"] is False
            and (rows[0]["userdata"] == marker or
                 rows[0]["userdata"] in (None, {}) and
                 re.fullmatch(r"BrOS before update \((?:v[0-9]+\.[0-9]+\.[0-9]+|[0-9a-f]{12,40})\)",
                              rows[0]["description"])),
            "The checkpoint is not a protected pre-update Snapper snapshot.")


def mount_points():
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        field = line.split()[4]
        yield Path(re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), field))


def verify_database_mounts(database):
    allowed = {database, database / "local", database / "sync"}
    require(not any(path.is_relative_to(database) and path not in allowed for path in mount_points()),
            "Nested mounts inside pacman database entries are unsupported.")


def describe(path, *, boot=False, package=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    mode = info.st_mode
    if stat.S_ISLNK(mode) and (boot or package):
        if package:
            require(info.st_uid == 0, f"Unsafe recovery package link: {path}")
            return ["link", os.readlink(path), info.st_uid, info.st_gid]
        return ["link", os.readlink(path)]
    if not boot:
        require(info.st_uid == 0 and not mode & 0o022, f"Unsafe recovery object: {path}")
    if stat.S_ISREG(mode):
        return ["file", stat.S_IMODE(mode), info.st_uid, info.st_gid, digest(path)]
    require(stat.S_ISDIR(mode), f"Unsupported recovery object: {path}")
    return ["directory", stat.S_IMODE(mode), info.st_uid, info.st_gid]


# FAT names are case insensitive. Protect Windows in both directions,
# including checkpoints made before this exclusion.
WINDOWS = "--exclude=/[Ee][Ff][Ii]/[Mm][Ii][Cc][Rr][Oo][Ss][Oo][Ff][Tt]"


def bros_files(entries):
    if not isinstance(entries, dict):
        return entries
    return {k: v for k, v in entries.items() if not (k.lower() + "/").startswith("efi/microsoft/")}


def tree(path, *, boot=False, esp=False):
    entries = {}

    def scan(current):
        if esp and str(current.relative_to(path)).lower() == "efi/microsoft":
            return
        entry = describe(current, boot=boot)
        if entry is None:
            return
        entries[str(current.relative_to(path))] = entry
        if entry[0] == "directory":
            for child in current.iterdir():
                scan(child)

    scan(path)
    return entries


def boot_evidence(root, *, include_windows=False):
    names = ("boot", "efi", "usr/lib/modules")
    roots = [root / name for name in names]
    for path in roots:
        require(path.resolve() == path, f"Unexpected symlink in boot path: {path}")
    evidence = {name: tree(path, boot=True, esp=name == "boot" and not include_windows)
                for name, path in zip(names, roots)}
    evidence["limine_package"] = describe(root / "usr/share/limine/BOOTX64.EFI", boot=True)
    identity = root / "proc/sys/kernel/random/boot_id"
    evidence["boot_id"] = identity.read_text().strip() if identity.exists() else None
    seed = (evidence["boot"] or {}).get(EFI_SEED)
    if seed is not None and seed[0] == "file":
        seed.append((root / "boot" / EFI_SEED).lstat().st_size)
    evidence["mounts"] = sorted(str(path.relative_to(root)) for path in mount_points()
                                if any(path.is_relative_to(base) for base in roots))
    evidence.update(firmware_evidence(root))
    return evidence


def firmware_evidence(root):
    evidence = {}
    variables = root / "sys/firmware/efi/efivars"
    if variables.is_dir():
        security = {"PK", "KEK", "db", "dbx", "SecureBoot", "SetupMode", "MokListRT", "MokSBStateRT"}
        for path in variables.iterdir():
            name = path.name.split("-", 1)[0]
            if name in security or re.fullmatch(r"Boot(?:Order|Next|[0-9A-Fa-f]{4})", name):
                evidence[path.name] = describe(path, boot=True)
    return evidence


def boot_evidence_changes(before, after):
    """Name changed evidence keys and paths without printing their contents."""
    missing = object()
    changes = sorted(name for name in before.keys() | after.keys()
                     if name != "boot" and before.get(name, missing) != after.get(name, missing))
    old_boot, new_boot = before.get("boot", missing), after.get("boot", missing)
    old_boot, new_boot = bros_files(old_boot), bros_files(new_boot)
    if old_boot != new_boot:
        if isinstance(old_boot, dict) and isinstance(new_boot, dict):
            changes.extend("/boot/" + name for name in sorted(old_boot.keys() | new_boot.keys())
                           if old_boot.get(name, missing) != new_boot.get(name, missing))
        else:
            changes.append("/boot")
    return changes


def stock_menu_identity(menu):
    """Fingerprint the boot menu outside BrOS's generated Snapshots subtree."""
    # The stock formatter can insert a blank separator around the submenu.
    lines = [line for line in menu.splitlines() if line.strip()]
    titles = [(index, len(match[1]), match[2].strip()) for index, line in enumerate(lines)
              if (match := re.fullmatch(rb"\s*(/+)\+?([^/].*)", line))]
    parent = None
    history = []
    for position, (index, depth, title) in enumerate(titles):
        if depth == 1:
            parent = title
        if depth == 2 and parent == b"BrOS" and title == b"Snapshots":
            end = next((idx for idx, level, _ in titles[position + 1:] if level <= depth), len(lines))
            history.append((index, end))
    require(len(history) <= 1, "BrOS found more than one generated boot history menu.")
    if history:
        start, end = history[0]
        require(start + 1 < end and lines[start + 1].strip() == b"### Auto-generated by limine-snapper-sync",
                "BrOS could not identify the generated boot history menu.")
        lines = lines[:start] + lines[end:]
    return hashlib.sha256(b"\n".join(lines)).hexdigest()


def stock_boot_checkpoint(root):
    boot = root / "boot"
    return {"menu": stock_menu_identity((boot / "limine.conf").read_bytes()),
            "loaders": loader_checkpoint(boot)}


def reconcile_stock_boot(root, before, after, checkpoint, verifier):
    """Accept only stock snapshot history writes recorded during legacy staging."""
    changes = boot_evidence_changes(before, after)
    if not changes:
        return []
    message = "Boot or EFI evidence changed during the desktop refresh in " + ", ".join(changes) + "."
    require(checkpoint is not None and all(path.startswith("/boot/") for path in changes), message)
    old, new = bros_files(before["boot"]), after["boot"]
    machine = (root / "etc/machine-id").read_text().strip()
    require(re.fullmatch(r"[0-9a-f]{32}", machine), message)
    history = f"{machine}/limine_history"
    menu, index = "limine.conf", f"{history}/snapshots.json"
    loaders = {RAW_LIMINE, *SHIM_LOADERS.values()}

    def allowed(name):
        entry = new.get(name)
        if entry is None or entry[0] != "file" or entry[2:4] != [0, 0]:
            return False
        previous = old.get(name)
        if previous is not None and previous[:4] != entry[:4]:
            return False
        if name in {menu, index, *loaders}:
            return previous is not None
        # The stock sync copies the preceding menu or index to a .old peer.
        if name in {f"{menu}.old", f"{index}.old"}:
            return entry == old.get(name.removesuffix(".old"))
        # New history images must be exact copies of the unchanged active images.
        match = re.fullmatch(rf"{history}/(initramfs|vmlinuz)_sha256_([0-9a-f]{{64}})", name)
        return bool(match and previous is None and entry[-1] == match[2]
                    and entry == old.get(f"{machine}/linux-cachyos/{match[1]}"))

    paths = {path.removeprefix("/boot/") for path in changes}
    require(all(allowed(name) for name in paths), message)
    require(stock_menu_identity((root / "boot" / menu).read_bytes()) == checkpoint["menu"], message)
    changed_loaders = paths & loaders
    if menu in paths:
        changed_loaders.update(loaders & new.keys())
    saved_loaders = checkpoint["loaders"]
    require(all(saved_loaders["codes"].get(name, {}).get("sha256") for name in changed_loaders), message)
    try:
        verify_changed_efi(root, changed_loaders, None, checkpoint=saved_loaders, get_verifier=verifier)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise ValueError(f"{message} {error}") from error
    return changes


def boot_evidence_matches(observed, checkpoint):
    if "boot" in checkpoint:
        checkpoint = checkpoint | {"boot": bros_files(checkpoint["boot"])}
    if "boot" in observed:
        observed = observed | {"boot": bros_files(observed["boot"])}
    if observed == checkpoint:
        return True
    current_id, old_id = observed.get("boot_id"), checkpoint.get("boot_id")
    if not (current_id and old_id and current_id != old_id
            and BOOT_ID.fullmatch(current_id) and BOOT_ID.fullmatch(old_id)):
        return False

    def without_seed(evidence):
        boot = evidence["boot"]
        return {key: value for key, value in evidence.items() if key not in {"boot_id", "boot"}} | {
            "boot": None if boot is None else {key: value for key, value in boot.items() if key != EFI_SEED}
        }

    current_seed = (observed["boot"] or {}).get(EFI_SEED)
    old_seed = (checkpoint["boot"] or {}).get(EFI_SEED)
    # The EFI loader replaces its fixed-size entropy seed during a cold boot.
    # Preserve the root-owned regular file and compare all other boot objects.
    if current_seed != old_seed:
        if not (current_seed and old_seed and len(current_seed) == len(old_seed) == 6
                and current_seed[0] == "file" and current_seed[:4] == old_seed[:4]
                and current_seed[2] == 0 and current_seed[5] == old_seed[5] == 32):
            return False
    return without_seed(observed) == without_seed(checkpoint)


def loader_package_changed(additions):
    """Whether a package transaction installed a new Limine loader package."""
    return any(roles.role_of(row["name"]) == "bootloader" for row in additions)


def verify_boot(root, state, expected=None, *, loader_changed=False):
    if expected is None:
        expected = read(state / "recovery.json")["boot"]
    observed = boot_evidence(root)
    if loader_changed:
        # The new package's loader file. The ESP copies are still checked.
        observed["limine_package"] = expected.get("limine_package")
    require(boot_evidence_matches(observed, expected),
            "Boot or EFI evidence changed since the pre-update checkpoint.")


# The signed hooks install only inside these system directories. The root
# snapshot supplies the previous bytes; the FAT filesystem has its own copy.
# Never roll back the machine key, vendor files or other installer tools.
SIGNER_STAMP = f"{SIGNER_STATE}/published.json"
SIGNER_PATHS = (
    *SIGNER_HOOKS, *(f"{SIGNER_DIR}/{name}" for name, _ in reversed(BOOT_SIGNER_FILES.values())),
    SIGNER_STAMP, f"{SIGNER_STATE}/published.new",
)
HOOK_ROOTS = (
    "etc/boot/hooks/pre.d/00-bros-esp", "etc/boot/hooks/post.d/90-bros-labels",
    "etc/default", "etc/hyprbro", "etc/mkinitcpio.conf.d", "etc/pacman.d/hooks",
    "etc/pam.d", "etc/plymouth", "etc/sddm.conf.d", "etc/systemd/system", "etc/udev/rules.d",
    "etc/os-release", "etc/lsb-release", "etc/limine-entry-tool.conf",
    "usr/lib/hyprbro", "usr/local/lib/hyprbro", "usr/lib/bros/fixed-release",
    "usr/share/plymouth/themes", "usr/share/sddm/themes", "usr/share/polkit-1",
    "var/lib/hyprbro",
)


def root_hook_checkpoint(root, checkpoint, snapshot, *, predecessor=None):
    boot_identity.bind(root)
    boot = root / "boot"
    mounts = set(mount_points())
    require(boot in mounts and not any(p != boot and p.is_relative_to(boot) for p in mounts),
            "BrOS cannot protect the boot partition on this layout.")
    for name in SIGNER_PATHS + HOOK_ROOTS:
        target = root / name
        require(not any(m == target or m.is_relative_to(target) for m in mounts),
                "BrOS cannot protect system files on this layout.")
        # Bootstrap infrastructure is installed between the first snapshot
        # and activation. All other protected system bytes must still match.
        active = tree(target, boot=True)
        prior = tree(snapshot / name, boot=True)
        # USB repair can create a 0644 cache that the snapshot hook rewrites
        # as 0600. A new stamp must describe the freshly published files.
        if name == SIGNER_STAMP and active and prior and active["."][0] == prior["."][0] == "file":
            if active["."][-1] != prior["."][-1]:
                stamp = load_json(target.read_bytes())
                published = {"package": digest(root / "usr/share/limine/BOOTX64.EFI"),
                             "menu": boot_menu_checksum(boot).decode()}
                require(all(stamp == published | {"loader": digest(boot / slot)} for slot in SHIM_LOADERS.values()),
                        "The Secure Boot cache does not match the startup files.")
            continue
        if name == "usr/lib/bros/fixed-release" and not prior:
            continue
        if name == "etc/systemd/system":
            paths = {"bros-fixed-release-legacy-recovery.service",
                     "multi-user.target.wants/bros-fixed-release-legacy-recovery.service"}
            active = {p: value for p, value in active.items() if p not in paths}
            prior = {p: value for p, value in prior.items() if p not in paths}
        require(active == prior, "System files changed since BrOS took its safety snapshot.")
    # These frozen helpers run rsync --delete over the entire ESP. They
    # need both Windows bytes and hashes if a cut leaves them in charge.
    # Current recovery always excludes Windows, even for such a backup.
    whole_esp = predecessor in {"v2026.12.0", "v2026.12.1", "v2026.12.2"}
    evidence = boot_evidence(root, include_windows=whole_esp)
    require(not any(entry[0] not in {"file", "directory"} for entry in evidence["boot"].values()),
            "BrOS cannot protect this boot partition.")
    saved = checkpoint / "boot"
    with tempfile.TemporaryDirectory(prefix=".boot-checkpoint-", dir=checkpoint) as temporary:
        staged = Path(temporary) / "boot"
        exclude = [] if whole_esp else [WINDOWS]
        subprocess.run(["/usr/bin/rsync", "-a", *exclude, "--", f"{boot}/", f"{staged}/"], env=ENV, check=True)
        recorded = {name: entry[:5] if name == EFI_SEED else entry for name, entry in evidence["boot"].items()}
        require(tree(staged, boot=True) == recorded == tree(boot, boot=True, esp=not whole_esp),
                "The boot backup did not match.")
        if saved.exists():
            shutil.rmtree(owned(saved))
        staged.rename(saved)
        sync_dir(checkpoint)
    subprocess.run(["/usr/bin/sync", "-f", saved], env=ENV, check=True)
    return evidence


def enrolled_certificate(root, der):
    # The firmware db and shim's MokListRT use EFI_SIGNATURE_LIST records.
    x509 = uuid.UUID("a5c059a1-94e4-4aa7-87b5-ab155c2bf072").bytes_le
    variables = root / "sys/firmware/efi/efivars"
    for path in (*variables.glob("db-*"), *variables.glob("MokListRT-*")):
        data = path.read_bytes()[4:]
        while data:
            require(len(data) >= 28, "BrOS could not read the enrolled boot certificates.")
            kind, size, header, item = struct.unpack_from("<16sIII", data)
            start = 28 + header
            require(start < size <= len(data) and item > 16 and (size - start) % item == 0,
                    "BrOS could not read the enrolled boot certificates.")
            if kind == x509 and any(data[i + 16:i + item] == der for i in range(start, size, item)):
                return True
            data = data[size:]
    return False


def boot_option(root):
    variables = root / "sys/firmware/efi/efivars"
    entry = (variables / f"BootCurrent-{EFI_GLOBAL}").read_bytes()[4:]
    require(len(entry) == 2, "BrOS could not identify the booted EFI entry.")
    number = int.from_bytes(entry, "little")
    option = (variables / f"Boot{number:04X}-{EFI_GLOBAL}").read_bytes()[4:]
    paths, partitions, _ = option_fields(option)
    return paths, set(partitions)


def option_fields(option):
    require(len(option) >= 8, "BrOS could not read the booted EFI entry.")
    end = next((i for i in range(6, len(option) - 1, 2) if option[i:i + 2] == b"\0\0"), len(option))
    start = end + 2
    length = int.from_bytes(option[4:6], "little")
    require(start + length <= len(option), "BrOS could not read the booted EFI device path.")
    nodes = option[start:start + length]
    paths = []
    partitions, offsets = [], []
    while nodes:
        require(len(nodes) >= 4, "BrOS could not read the booted EFI device path.")
        kind, subtype, size = struct.unpack_from("<BBH", nodes)
        require(4 <= size <= len(nodes), "BrOS could not read the booted EFI device path.")
        if (kind, subtype) == (4, 1) and size == 42 and nodes[40:42] == b"\2\2":
            offsets.append(start + length - len(nodes) + 4)
            partitions.append(uuid.UUID(bytes_le=nodes[24:40]))
        if (kind, subtype) == (4, 4):
            require(size >= 6 and not size % 2 and nodes[size - 2:size] == b"\0\0",
                    "BrOS could not read the booted EFI loader path.")
            paths.append(nodes[4:size - 2].decode("utf-16-le").lower().replace("\\", "/").lstrip("/"))
        nodes = nodes[size:]
    return paths, partitions, offsets


def startup_before_restore(root, saved, phase):
    esp = boot_identity.bind(root, expected=saved.get("esp"))
    # A voluntary undo can wait. An interrupted transaction may already
    # have replaced the kernel modules or a subset of the system files.
    if phase == "active":
        return recovery_boot(root, saved["boot"], esp)
    return None


def verify_interrupted_boot(root, expected):
    """Report changed firmware choices without trapping recovery in a retry loop."""
    observed = boot_evidence(root)
    def choices(evidence):
        return {k: v for k, v in evidence.items()
                if re.fullmatch(rf"Boot(?:Order|Next|[0-9a-fA-F]{{4}})-{EFI_GLOBAL}", k)}

    old, current = choices(expected), choices(observed)
    # Never relax verification of keys, modules, mounts or startup files.
    require(boot_evidence_matches(observed, {k: v for k, v in expected.items() if k not in old} | current),
            "Boot or EFI evidence changed since the pre-update checkpoint.")
    if old != current:
        print("BrOS restored the system. The firmware startup choices changed. "
              "If needed, choose BrOS in the startup menu.", file=sys.stderr)


def recovery_boot(root, checkpoint, esp):
    """Prove an EFI renumbering before undo. Never change the firmware."""
    current = firmware_evidence(root)
    old = {k: v for k, v in checkpoint.items() if k not in
           {"boot", "efi", "usr/lib/modules", "limine_package", "boot_id", "mounts"}}
    if old == current:
        return checkpoint
    error = ("The firmware startup choices changed. Start BrOS from its original startup "
             "partition before trying undo again.")
    variables = root / "sys/firmware/efi/efivars"
    active = (variables / f"BootCurrent-{EFI_GLOBAL}").read_bytes()[4:]
    require(len(active) == 2, error)
    number = int.from_bytes(active, "little")
    key = f"Boot{number:04X}-{EFI_GLOBAL}"
    order = f"BootOrder-{EFI_GLOBAL}"
    removed = old.keys() - current.keys()
    previous = next(iter(removed)) if removed else key
    require(len(removed) <= 1 and re.fullmatch(rf"Boot[0-9A-F]{{4}}-{EFI_GLOBAL}", previous)
            and key in current and previous in old and order in current and order in old
            and (previous == key or key not in old)
            and {k: v for k, v in old.items() if k not in (previous, order)} ==
                {k: v for k, v in current.items() if k not in (key, order)}, error)
    def load(name):
        data = (variables / name).read_bytes()
        require(current[name][0] == "file" and hashlib.sha256(data).hexdigest() == current[name][-1], error)
        return data

    raw = load(key)
    paths, partitions, offsets = option_fields(raw[4:])
    require(partitions == [uuid.UUID(esp["partuuid"])] and len(paths) == 1 and
            paths[0] in (*SHIM_LOADERS, RAW_LIMINE.lower()), error)

    # Old releases saved hashes only. Recover the exact old hashes by
    # substituting only the GPT slot in HD() and the boot number in BootOrder.
    # The GUID, loader, arguments, other entries and trust variables stay pinned.
    def matches(name, prior_name, data):
        return current[name][:4] + [hashlib.sha256(data).hexdigest()] == old[prior_name]

    pos = 4 + offsets[0]
    require(matches(key, previous, raw) or any(
        matches(key, previous, raw[:pos] + struct.pack("<I", slot) + raw[pos+4:])
        for slot in range(1, 129)), error)
    data = load(order)
    require(len(data) >= 6 and len(data) % 2 == 0, error)
    entries = list(struct.unpack(f"<{len(data)//2-2}H", data[4:]))
    require(entries.count(number) == 1, error)
    entries[entries.index(number)] = int(previous[4:8], 16)
    require(matches(order, order, data[:4] + struct.pack(f"<{len(entries)}H", *entries)), error)
    return {k: v for k, v in checkpoint.items() if k != previous} | current


def booted_shims(root):
    try:
        paths, partitions = boot_option(root)
    except (OSError, ValueError):
        paths, partitions = None, set()
    part = None
    if partitions:
        try:
            source = subprocess.check_output(["/usr/bin/findmnt", "-nro", "SOURCE", "--mountpoint", root / "boot"],
                                             env=ENV, text=True).strip()
            value = subprocess.check_output(["/usr/bin/lsblk", "-ndo", "PARTUUID", "--", source],
                                            env=ENV, text=True).strip()
            part = uuid.UUID(value)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    require(part is None or len(partitions) != 1 or part in partitions,
            "BrOS booted from another EFI partition.")

    known = paths is not None and len(paths) == 1 and paths[0] in SHIM_LOADERS
    fallback = paths == [] and part is not None and partitions == {part}
    selected = SHIM_LOADERS
    if known:
        selected = paths
    elif fallback:
        selected = ["efi/boot/bootx64.efi"]
    boot = root / "boot"
    loaders = set()
    for entry in selected:
        loader = SHIM_LOADERS[entry]
        shim = boot / Path(loader).parent / ("shimx64.efi" if entry.startswith("efi/bros/") else "BOOTX64.EFI")
        if known or fallback or shim.exists():
            vendor = owned(root / "var/lib/bros-secureboot/vendor/shimx64.efi.signed", file=True)
            require(shim.is_file() and digest(shim) == digest(vendor),
                    f"The EFI shim {shim.relative_to(boot)} differs from the installed copy.")
        if known or fallback or (boot / loader).exists():
            loaders.add(loader)
    return loaders


def limine_code(image):
    marker = LIMINE_ENROLLMENT
    require(image.count(marker) == 1, "BrOS could not find exactly one Limine enrollment field.")
    offset = image.index(marker) + len(marker)
    end = offset + 128
    require(end <= len(image), "The Limine enrollment field is truncated.")
    normalized = image[:offset] + b"0" * 128 + image[end:]
    return {"sha256": hashlib.sha256(normalized).hexdigest(), "size": len(normalized)}, image[offset:end]


def unsigned_efi(image):
    """Normalize the signing and build metadata of an EFI PE32+ file."""
    if len(image) < 64 or image[:2] != b"MZ":
        return None
    pe, = struct.unpack_from("<I", image, 60)
    optional = pe + 24
    if optional + 152 > len(image) or image[pe:pe + 4] != b"PE\0\0":
        return None
    sections, = struct.unpack_from("<H", image, pe + 6)
    optional_size, = struct.unpack_from("<H", image, pe + 20)
    magic, = struct.unpack_from("<H", image, optional)
    count, = struct.unpack_from("<I", image, optional + 108)
    if magic != 0x20b or optional_size < 152 or count <= 4 or not sections:
        return None
    table = optional + 144
    cert, length = struct.unpack_from("<II", image, table)
    end = cert if length else len(image)
    section_start = optional + optional_size
    section_end = section_start + sections * 40
    if (bool(cert) != bool(length) or end + length != len(image) or
            section_end > end):
        return None
    for index in range(sections):
        size, position = struct.unpack_from("<II", image, section_start + index * 40 + 16)
        if size and (position < section_end or position + size > end):
            return None
    # The installed signer uses objcopy to add SBAT, which sets a fresh COFF timestamp.
    program = bytearray(image[:end])
    program[pe + 8:pe + 12] = b"\0" * 4
    program[optional + 64:optional + 68] = b"\0" * 4
    program[table:table + 8] = b"\0" * 8
    return bytes(program)


def loader_checkpoint(boot):
    codes = {}
    stale_raw = False
    raw_unenrolled = False
    for name in (RAW_LIMINE, *SHIM_LOADERS.values()):
        path = boot / name
        if not path.exists():
            continue
        image = path.read_bytes()
        if name == RAW_LIMINE:
            code, field = limine_code(image)
            stale_raw = field != boot_menu_checksum(boot)
            raw_unenrolled = field == b"0" * 128
        else:
            program = unsigned_efi(image)
            code = {"sha256": None, "size": len(image)}
            if program is not None and program.count(LIMINE_ENROLLMENT) == 1:
                code = limine_code(program)[0]
        codes[name] = code
    # Distinguish a stock, never-enrolled loader from a previously bound
    # loader whose checksum was erased. Older checkpoints stay strict.
    checkpoint = {"codes": codes, "stale_raw": stale_raw}
    if raw_unenrolled:
        checkpoint["raw_unenrolled"] = True
    return checkpoint


def boot_menu_checksum(boot):
    return hashlib.blake2b((boot / "limine.conf").read_bytes()).hexdigest().encode()


def pe_sections(image):
    """The entry point and each section's name and file bytes, or None when the image is not a PE file."""
    if len(image) < 64 or image[:2] != b"MZ":
        return None
    pe, = struct.unpack_from("<I", image, 60)
    if pe + 44 > len(image) or image[pe:pe + 4] != b"PE\0\0":
        return None
    count, = struct.unpack_from("<H", image, pe + 6)
    optional, = struct.unpack_from("<H", image, pe + 20)
    sections = {b"": image[pe + 40:pe + 44]}
    for index in range(count):
        entry = pe + 24 + optional + index * 40
        if entry + 40 > len(image):
            return None
        name = image[entry:entry + 8].rstrip(b"\0")
        size, position = struct.unpack_from("<II", image, entry + 16)
        if name in sections or position + size > len(image):
            return None
        sections[name] = image[position:position + size]
    return sections


def packaged_loader(root):
    """The installed Limine package's loader with its checksum field blanked, or None."""
    try:
        image = (root / PACKAGED_LIMINE).read_bytes()
    except OSError:
        return None
    if image.count(LIMINE_ENROLLMENT) != 1:
        return None
    offset = image.index(LIMINE_ENROLLMENT) + len(LIMINE_ENROLLMENT)
    return image[:offset] + b"0" * 128 + image[offset + 128:]


def packaged_program(root, program):
    """Whether an unsigned loader is the installed package's program plus the signer's SBAT section.

    A loader package swap (stock Limine to bros-limine) legitimately changes
    the program the signed hooks publish. Accept exactly that program.
    """
    package = packaged_loader(root)
    if package is None or program.count(LIMINE_ENROLLMENT) != 1:
        return False
    offset = program.index(LIMINE_ENROLLMENT) + len(LIMINE_ENROLLMENT)
    expected = pe_sections(package)
    actual = pe_sections(program[:offset] + b"0" * 128 + program[offset + 128:])
    return (bool(expected) and actual is not None and actual.keys() - expected.keys() <= {b".sbat"}
            and all(actual.get(name) == data for name, data in expected.items()))


def verify_raw_limine(root, checkpoint, *, allow_unenrolled=False):
    code, field = limine_code((root / "boot" / RAW_LIMINE).read_bytes())
    package = packaged_loader(root)
    require(code == checkpoint or (package is not None and code == limine_code(package)[0]),
            "The updated raw Limine code differs from its checkpoint.")
    require(field == boot_menu_checksum(root / "boot") or (allow_unenrolled and field == b"0" * 128),
            "The raw Limine loader does not match the current boot menu.")


def verify_changed_efi(root, paths, verifier, *, checkpoint=None, get_verifier=None):
    variables = root / "sys/firmware/efi/efivars"
    states = list(variables.glob("SecureBoot-*"))
    secure_boot = [path.read_bytes()[4:] for path in states]
    if not paths:
        return
    paths = set(paths)
    codes = (checkpoint or {}).get("codes", {})
    if RAW_LIMINE in paths:
        off = states == [variables / f"SecureBoot-{EFI_GLOBAL}"] and secure_boot == [b"\0"]
        verify_raw_limine(root, codes.get(RAW_LIMINE),
                          allow_unenrolled=off and checkpoint is not None and checkpoint.get("raw_unenrolled") is True)
        paths.remove(RAW_LIMINE)
    for name in sorted(paths):
        previous = codes.get(name)
        if checkpoint is not None:
            require(previous is not None, f"BrOS has no checkpoint for the changed EFI loader {name}.")
        if previous and previous["sha256"] is not None:
            program = unsigned_efi((root / "boot" / name).read_bytes())
            require(program is not None, f"BrOS could not read the updated EFI loader {name}.")
            code, field = limine_code(program)
            require(code == previous or packaged_program(root, program),
                    f"The updated EFI loader {name} differs from its checkpoint.")
            require(field == boot_menu_checksum(root / "boot"),
                    f"The updated EFI loader {name} does not match the current boot menu.")
    if secure_boot == [b"\0"]:
        return
    require(secure_boot == [b"\1"], "BrOS could not determine whether Secure Boot is on.")
    paths.update(booted_shims(root))
    if not paths:
        return
    cert = root / "boot/BROS-PC.CER"
    require(enrolled_certificate(root, cert.read_bytes()),
            "The boot signing certificate is no longer enrolled on this machine.")
    if get_verifier is not None:
        verifier = get_verifier()
    owned(verifier, file=True)
    checksum = boot_menu_checksum(root / "boot")
    with tempfile.TemporaryDirectory(prefix="bros-efi-") as temporary:
        pem = Path(temporary) / "certificate.pem"
        subprocess.run(["/usr/bin/openssl", "x509", "-inform", "DER", "-in", cert, "-out", pem],
                       check=True, env=ENV, capture_output=True)
        for name in sorted(paths):
            result = subprocess.run([verifier, "--cert", pem, root / "boot" / name], check=False,
                                    env=ENV, capture_output=True)
            require(result.returncode == 0, f"BrOS could not verify the updated EFI loader {name}.")
            payload = (root / "boot" / name).read_bytes()
            require(payload.count(LIMINE_ENROLLMENT) == 1 and LIMINE_ENROLLMENT + checksum in payload,
                    f"The signed EFI loader {name} does not match the current boot menu.")


def header_boot_plan(before, journal, outgoing, incoming, root):
    """Account only for signed header paths. Runtime module hashes stay exact."""
    removing = HEADERS in journal["removals"]
    if not removing and not any(row["name"] == HEADERS for row in journal["additions"]):
        return before
    modules = dict(before["usr/lib/modules"])
    for path in outgoing if removing else incoming:
        if not path.startswith((HEADER_TREE + "build/", HEADER_TREE + "vdso/")):
            continue
        name = path.removeprefix("usr/lib/modules/").rstrip("/")
        if removing:
            modules.pop(name, None)
        else:
            require(name not in modules, "Headers would replace existing system files.")
            modules[name] = describe(root / path, boot=True)
    return before | {"usr/lib/modules": modules}


def verify_root_hook_boot(root, before, *, verifier=None, loader_enrollment=None, loader_changed=False):
    after = boot_evidence(root)
    # A new loader package changes its packaged loader. verify_changed_efi
    # then accepts published loaders only when they carry that program.
    fixed = sorted(key for key in (before.keys() | after.keys()) - {"boot"}
                   if before.get(key) != after.get(key) and not (loader_changed and key == "limine_package"))
    require(not fixed, "This update changed protected boot evidence for " + ", ".join(fixed) + ".")
    old, new = bros_files(before["boot"]), after["boot"]
    machine = (root / "etc/machine-id").read_text().strip()
    require(re.fullmatch(r"[0-9a-f]{32}", machine), "BrOS could not identify the active boot files.")
    # The installed Limine tools may update history, menu enrollment and the
    # active initramfs. Loader sources, fallback identities and kernel stay put.
    resized = re.compile(rf"{machine}/(?:linux-cachyos/initramfs|limine_history/.*)")
    kept = "limine.conf.good"
    enrollment = {"limine.conf", kept, "limine.conf.bak", "EFI/BrOS/grubx64.efi", "EFI/BOOT/grubx64.efi",
                  RAW_LIMINE, "hyprbro", "hyprbro/limine.conf.before-dropin",
                  "hyprbro/dropin-wallpaper.png", "hyprbro/dropin-font.bin", "hyprbro/dropin-font-OFL.txt"}
    changed = {name for name in old.keys() | new.keys() if old.get(name) != new.get(name)}
    unexpected = sorted(name for name in changed if not (
        (name in enrollment or resized.fullmatch(name))
        and new.get(name) is not None and new[name][0] == ("directory" if name == "hyprbro" else "file")))
    require(not unexpected, "This update changed protected boot files " + ", ".join(unexpected) + ".")
    changed_efi = {name for name in changed if name.lower().endswith(".efi")}
    # A new copy alone is a boot change. Check both slots even if neither
    # EFI file changed, including a signed setup with enforcement off.
    slots = set(SHIM_LOADERS.values())
    if kept in new and changed.intersection({kept, "limine.conf", *slots}):
        menu = new.get("limine.conf")
        require(menu and menu[0] == "file" and new[kept] == menu,
                "The kept limine.conf.good does not match the current boot menu.")
        checksum = boot_menu_checksum(root / "boot")
        for name in slots:
            require(name in new and new[name][0] == "file"
                    and limine_code((root / "boot" / name).read_bytes())[1] == checksum,
                    f"The installed EFI loader {name} does not match limine.conf.good.")
        changed_efi.update(slots)
        if RAW_LIMINE in new:
            changed_efi.add(RAW_LIMINE)
    if loader_enrollment and loader_enrollment.get("stale_raw"):
        changed_efi.add(RAW_LIMINE)
    if changed_efi:
        verify_changed_efi(root, changed_efi, verifier, checkpoint=loader_enrollment)


def protected_boot(checkpoint, saved):
    before = checkpoint / "boot"
    require(before.is_dir(), "BrOS only keeps boot backups for the last two system updates.")
    require(tree(before, boot=True, esp=True) == {name: entry[:5] if name == EFI_SEED else entry
                                        for name, entry in bros_files(saved["boot"]["boot"]).items()},
            "The protected boot backup changed.")
    return before


def prune_boot_backups(state, journal):
    from fixed_release_apply import checkpoint_dir

    def backup(entry):
        return (checkpoint_dir(state, entry["authorization"]) if "previous" in entry else state) / "boot"

    keep = {backup(journal)}
    if "previous" in journal:
        keep.add(backup(journal["previous"]))
    for path in [state / "boot", *(state / "generations").glob("*/boot")]:
        if path not in keep and path.is_dir():
            owned(path.parent, private=True)
            shutil.rmtree(path)
            sync_dir(path.parent)


def restore_hook_files(root, snapshot, names):
    for name in names:
        if name == VERIFIER_RUNTIME:
            continue
        source, target = snapshot / name, root / name
        if not os.path.lexists(source):
            if target.is_dir() and not target.is_symlink():
                shutil.rmtree(target)
            else:
                target.unlink(missing_ok=True)
        elif source.is_dir() and not source.is_symlink():
            require(not target.is_symlink() and (not target.exists() or target.is_dir()),
                    "BrOS could not safely restore system files.")
            target.mkdir(parents=True, exist_ok=True)
            subprocess.run(["/usr/bin/rsync", "-aHAX", "--checksum", "--delete", "--", f"{source}/", f"{target}/"],
                           env=ENV, check=True)
        elif source.is_symlink():
            target.unlink(missing_ok=True)
            target.symlink_to(os.readlink(source))
        elif describe(source, boot=True) != describe(target, boot=True):
            replace_file(source, target)
        require(tree(source, boot=True) == tree(target, boot=True), "BrOS could not verify the restored system files.")


def load_boot_writer(root, snapshot, checkpoint):
    # Undo can replace this interpreter's standard library. Load the entire
    # replacement path (including mmap and dataclasses) before restoring packages.
    # The installed tool may be incomplete or from a different release.
    tool = root / SIGNER_DIR / "boot-commit"
    try:
        if not (snapshot / SIGNER_DIR / "refresh-secure-boot").is_file() or not all(
                (checkpoint / "boot" / name).is_file() for name in SHIM_LOADERS.values()):
            return None
        owned_tree(tool.parent)
        writer = runpy.run_path(str(owned(tool, file=True)))
        steps = ("staging_name", "clear_staging", "check_space", "replace", "sync_dir")
        if all(callable(writer[name]) for name in steps) and issubclass(writer["Refused"], Exception):
            return writer
    except Exception:
        # A frozen recovery helper must still be able to do a plain restore.
        return None
    return None


@contextmanager
def signer_lock(root):
    fd = os.open(root / "run/bros-secureboot.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def restore_esp(before, fd, writer, files):
    esp = Path(f"/proc/self/fd/{fd}")

    def bulk(exclude):
        subprocess.run(["/usr/bin/rsync", "-rlt", "--checksum", "--delete", "--modify-window=2", WINDOWS,
                        *exclude, "--", f"{before}/", f"{esp}/"], pass_fds=(fd,), env=ENV, check=True)
        subprocess.run(["/usr/bin/sync", "-f", esp], pass_fds=(fd,), env=ENV, check=True)

    if not writer:
        bulk([])
        return

    kept = esp / "limine.conf.good"
    names = ("limine.conf", "EFI/BrOS/grubx64.efi", "EFI/BOOT/grubx64.efi", kept.name)
    menu = (before / "limine.conf").read_bytes()
    # Keep the current normal entry usable through the bulk copy and flush.
    candidates = [name for name in sorted(files)
                  if re.fullmatch(r"[0-9a-f]{32}/linux-cachyos/(initramfs|vmlinuz)", name)
                  and (name.endswith("/initramfs") or f"boot():/{name}#".encode() in menu)]
    images = [name for name in candidates
              if not (esp / name).is_file() or digest(esp / name) != files[name][-1]]

    def exclusions(paths):
        return [f"--exclude=/{path.relative_to(esp)}" for name in paths
                for path in (esp / name, writer["staging_name"](esp / name))]

    try:
        # On retry, a staging name might share blocks with an already
        # restored image. Check it before rsync can delete anything.
        for name in (*candidates, *names):
            writer["clear_staging"](esp / name)
        bulk(exclusions((*images, *names)))
        # Keep the current fallback until both restored slots have switched.
        changes = []
        for name in (*images, *names):
            if name != kept.name or (before / name).exists():
                changes.append((esp / name, (before / name).read_bytes(), f"undo:{name}"))
        try:
            writer["check_space"](esp, changes)
        except writer["Refused"]:
            if not images:
                raise
            # A tight ESP can still use the original bulk order for the images.
            del changes[:len(images)]
            bulk(exclusions(names))
            writer["check_space"](esp, changes)
        for change in changes:
            writer["replace"](*change)
        if not (before / kept.name).exists():
            kept.unlink(missing_ok=True)
            writer["sync_dir"](esp)
    except writer["Refused"] as error:
        raise ValueError(str(error)) from error


def restore_root_hooks(root, checkpoint, snapshot, saved, *, writer=None):
    boot_identity.bind(root, expected=saved.get("esp"))
    before = protected_boot(checkpoint, saved)
    signed = (snapshot / SIGNER_DIR / "refresh-secure-boot").is_file()
    restore_hook_files(root, snapshot, HOOK_ROOTS)
    # Never run a hook or call settle with its lock held. Only the ESP copy
    # and direct replacement steps share the signer's critical section.
    with signer_lock(root) if signed else nullcontext():
        # Recheck the mount after waiting and keep it open across rsync --delete.
        fd = os.open(root / "boot", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            boot_identity.bind(root, expected=saved.get("esp"), held=fd)
            restore_esp(before, fd, writer, saved["boot"]["boot"])
        finally:
            os.close(fd)
    require(tree(before, boot=True, esp=True) == tree(root / "boot", boot=True, esp=True),
            "BrOS could not verify the restored boot files.")
    if signed:
        restore_hook_files(root, snapshot, SIGNER_PATHS)


def close_lost_sockets(root):
    """The running systemd keeps listening on a socket after its unit file is gone. Close those of BrOS now."""
    if root != Path("/") or not Path("/run/systemd/system").is_dir():
        return
    def systemctl(*args):
        return subprocess.run(["/usr/bin/systemctl", *args], env=ENV, check=False, timeout=30,
                              capture_output=True, text=True).stdout
    with suppress(OSError, subprocess.SubprocessError):
        found = [dict(line.partition("=")[::2] for line in block.splitlines())
                 for block in systemctl("show", "--property=Id,FragmentPath", "bros-*.socket").split("\n\n")]
        lost = [unit["Id"] for unit in found if unit.get("FragmentPath", "").startswith("/etc/systemd/system/")
                and not os.path.lexists(unit["FragmentPath"])]
        if lost:
            systemctl("stop", *lost, *(name.removesuffix(".socket") + ".service" for name in lost))
            systemctl("daemon-reload")


def restore_runtime(root, snapshot):
    source, target = snapshot / VERIFIER_RUNTIME, root / VERIFIER_RUNTIME
    if not os.path.lexists(source):
        # Factory snapshots predate the verifier, which still supports reentry.
        return
    expected = tree(owned_tree(source))
    if tree(owned_tree(target)) == expected:
        return
    with tempfile.TemporaryDirectory(prefix=".fixed-runtime-undo-", dir=target.parent) as work:
        replacement = Path(work) / "runtime"
        copy(source, replacement)
        require(tree(replacement) == expected, "BrOS could not verify the previous verifier.")
        subprocess.run(["/usr/bin/sync", "-f", replacement], env=ENV, check=True)
        exchange_runtime(replacement, target)


def shell_evidence(root, paths):
    evidence = {}
    # Verified ancestors are root-owned and not writable by other users.
    # Check each once per pass, never reuse the cache across a mutation.
    checked = set()
    for name in paths:
        path = root / name.rstrip("/")
        if path.parent not in checked:
            for parent in reversed(path.parents):
                if parent in checked or not parent.is_relative_to(root):
                    continue
                if not os.path.lexists(parent):
                    break
                owned(parent)
                checked.add(parent)
        evidence[name] = describe(path, package=not name.endswith("/"))
    return evidence


def copy(source, dest):
    subprocess.run(["/usr/bin/cp", "-a", "--", source, dest], env=ENV, check=True)


def replace_file(source, dest):
    with tempfile.TemporaryDirectory(prefix=".bros-recovery-", dir=dest.parent) as temporary:
        staged = Path(temporary) / "file"
        # Avoid one child process per header. Keep cp -a for links,
        # special modes, extended attributes and non-default ownership.
        info = source.lstat()
        if (stat.S_ISREG(info.st_mode) and info.st_uid == info.st_gid == 0
                and stat.S_IMODE(info.st_mode) in (0o644, 0o755)
                and not os.listxattr(source) and not os.listxattr(temporary)
                and staged.parent.stat().st_gid == 0):
            shutil.copy2(source, staged)
        else:
            copy(source, staged)
        if not staged.is_symlink():
            with staged.open("rb") as stream:
                os.fsync(stream.fileno())
        staged.replace(dest)
        sync_dir(dest.parent)


def legacy_hook_paths(snapshot, journal):
    # Before the runtime swap, the 12.0/12.2 helper can restore only its
    # own hook list plus the individual paths recorded in recovery.json.
    if not journal.get("root_hooks"):
        return ()
    paths = HOOK_ROOTS[:2]  # ESP guard and labels, including unsigned installs
    if ((snapshot / SIGNER_DIR / "refresh-secure-boot").is_file()
            and not (snapshot / SIGNER_DIR / "boot-commit").exists()):
        paths += SIGNER_PATHS
    return paths


def protect(root, state, journal, old_paths, new_paths, *, snapshot=snapshot_tree, retain=retain_snapshot):
    plan = read(state / "recovery-plan.json")
    auth = journal["authorization"]
    require(set(plan) == {"recovery", "snapshot", "uid", "predecessor"}
            and plan["recovery"] == auth["recovery"]
            and OID.fullmatch(plan["predecessor"]) and plan["predecessor"] != auth["commit"]
            and auth.get("predecessor", plan["predecessor"]) == plan["predecessor"]
            and isinstance(plan["snapshot"], str) and re.fullmatch(r"[1-9][0-9]*", plan["snapshot"])
            and type(plan["uid"]) is int and plan["uid"] >= 0,
            "Missing root authorization for the recovery checkpoint.")
    before = snapshot(root, plan["snapshot"])
    retain(plan["snapshot"])
    paths = sorted(set(old_paths).union(new_paths, journal.get("app_route_paths", ()),
                                       journal.get("post_retirement_pacsaves", {}), journal.get("nvidia_paths", ()),
                                       legacy_hook_paths(before, journal)))
    expected = shell_evidence(before, paths)
    require(expected == shell_evidence(root, paths), "Shell files differ from the recorded snapshot.")
    require(all(expected[name] is not None for name in old_paths), "Snapshot lacks old shell files.")
    require(all(expected[name] is None or name in old_paths or name.endswith("/") for name in new_paths),
            "Incoming shell package would overwrite an unrelated file.")

    database = owned_tree(root / DB)
    verify_database_mounts(database)
    token = database / TOKEN
    # Pin this transaction's lock inode even if libalpm later unlinks db.lck.
    token.unlink(missing_ok=True)
    os.link(database / "db.lck", token, follow_symlinks=False)
    sync_dir(database)
    evidence = {name: tree(database / name) for name in ("local", "sync")}
    require(all(evidence.values()), "Pacman database directories are missing.")
    backup = state / "recovery-db"
    if backup.exists():
        shutil.rmtree(backup)
    backup.mkdir(mode=0o700)
    for name, expected_db in evidence.items():
        copy(database / name, backup / name)
        require(tree(backup / name) == expected_db, "Protected database copy failed verification.")
    subprocess.run(["/usr/bin/sync", "-f", backup], env=ENV, check=True)
    esp = boot_identity.bind(root) if journal.get("root_hooks") else None
    predecessor = journal.get("previous", {}).get("authorization", {}).get("tag")
    system = root_hook_checkpoint(root, state, before, predecessor=predecessor) if journal.get("root_hooks") else None
    enrollment = loader_checkpoint(state / "boot") if system is not None else None
    if enrollment and enrollment["stale_raw"]:
        journal["raw_limine_enrollment_was_stale"] = True
    config = describe(root / CONFIG)
    require(config is not None and config[0] == "file", "Missing old pacman.conf.")
    record(state / "recovery.json", plan | {"package_paths": expected, "database": evidence,
                                            "config": config, "esp": esp,
                                            "boot": system or boot_evidence(root),
                                            "loader_enrollment": enrollment})


def no_package_process():
    # The deployment must also quiesce package and mirror services. Check mapped
    # libalpm (including non-pacman clients) before adopting a recorded lock.
    for process in Path("/proc").glob("[0-9]*"):
        if process.name == str(os.getpid()):
            continue
        try:
            with (process / "maps").open(errors="replace") as stream:
                require(not any("/libalpm.so" in line for line in stream),
                        "A package manager is running. Retry once it exits.")
        except (FileNotFoundError, ProcessLookupError):
            continue


@contextmanager
def package_lock(database, *, check_processes=no_package_process):
    lock = database / "db.lck"
    token = owned(database / TOKEN, file=True)
    check_processes()
    try:
        os.link(token, lock, follow_symlinks=False)
    except FileExistsError:
        require(os.path.samestat(lock.lstat(), token.lstat()),
                "Pacman lock belongs to another transaction.")
    sync_dir(database)
    check_processes()
    try:
        yield
    finally:
        require(os.path.samestat(lock.lstat(), token.lstat()), "Recovery lost the pacman lock.")
        lock.unlink()
        sync_dir(database)


def filesystem_top(root, path):
    """The highest directory at or below root on path's filesystem. A path that is still to be made counts as its parent."""
    while not path.is_dir():
        path = path.parent
    device = path.stat().st_dev
    while path != root and path.parent.stat().st_dev == device:
        path = path.parent
    return path


def flush_filesystems(paths):
    for path in paths:
        with directory(path) as fd:
            require(LIBC.syncfs(fd) == 0, f"BrOS could not write to disk: {os.strerror(ctypes.get_errno())}")


def stage(source, dest):
    """Copy one package file or link exactly. On Btrfs the copy shares the snapshot's blocks."""
    info = source.lstat()
    if stat.S_ISLNK(info.st_mode):
        dest.symlink_to(os.readlink(source))
    else:
        with source.open("rb") as old, dest.open("xb") as new:
            try:
                fcntl.ioctl(new, fcntl.FICLONE, old.fileno())
            except OSError as error:
                if error.errno not in {errno.EXDEV, errno.EINVAL, errno.ENOTTY, errno.EOPNOTSUPP}:
                    raise
                shutil.copyfileobj(old, new)
    # A change of owner clears special modes and file capabilities, so it goes first.
    os.chown(dest, info.st_uid, info.st_gid, follow_symlinks=False)
    if not stat.S_ISLNK(info.st_mode):
        dest.chmod(stat.S_IMODE(info.st_mode))
    for name in os.listxattr(source, follow_symlinks=False):
        os.setxattr(dest, name, os.getxattr(source, name, follow_symlinks=False), follow_symlinks=False)
    os.utime(dest, ns=(info.st_atime_ns, info.st_mtime_ns), follow_symlinks=False)


@contextmanager
def staged_files(root, snapshot, names, tops):
    """Complete copies of the files to put back, on disk and beside nothing that runs. A cut can leave them behind."""
    folders = {top: top / STAGED for top in sorted(set(tops.values()))}
    try:
        for folder in folders.values():
            if os.path.lexists(folder):
                shutil.rmtree(owned(folder, private=True))
        files = {}
        for number, name in enumerate(names):
            folder = folders[tops[(root / name).parent]]
            folder.mkdir(mode=0o700, exist_ok=True)
            files[name] = folder / str(number)
            stage(snapshot / name, files[name])
        flush_filesystems(folder for folder in folders.values() if folder.exists())
        yield files
    finally:
        for folder in folders.values():
            shutil.rmtree(folder, ignore_errors=True)


def restore_shell(root, snapshot, expected):
    """Put the recorded files back. The journal says "restoring" until all of this is on disk, so a cut means doing it again.

    Waiting for the disk after each file made this take minutes. Instead every file is first completed under
    another name, the disk is waited for once, and only then do the files change places. A file therefore
    never has half its contents under its own name, and the time with two releases mixed is about a second.
    """
    current = shell_evidence(root, expected)
    folders = [name for name, wanted in expected.items()
               if wanted is not None and wanted[0] == "directory" and current[name] != wanted]
    files = [name for name, wanted in expected.items()
             if wanted is not None and wanted[0] != "directory" and current[name] != wanted]
    extra = [name for name in reversed(expected) if expected[name] is None and current[name] is not None]
    tops = {}
    for parent in {(root / name.rstrip("/")).parent for name in expected}:
        tops[parent] = filesystem_top(root, parent)
    with staged_files(root, snapshot, files, tops) as staged:
        for name in folders:
            path, wanted = root / name.rstrip("/"), expected[name]
            if current[name] is None:
                path.mkdir(mode=wanted[1])
            with directory(path) as fd:
                info = os.fstat(fd)
                require(info.st_uid == 0 and not info.st_mode & 0o022,
                        f"Unsafe recovery directory: {path}")
                os.fchown(fd, wanted[2], wanted[3])
                os.fchmod(fd, wanted[1])
        # Missing files first, then the changed ones, and the newer release's own
        # files go last, so a cut in between leaves as little as possible out of reach.
        for name in sorted(files, key=lambda name: current[name] is not None):
            path = root / name
            try:
                staged[name].replace(path)
            except OSError as error:
                if error.errno != errno.EXDEV:
                    raise
                replace_file(snapshot / name, path)  # A bind mount inside the same filesystem.
        for name in extra:
            path = root / name.rstrip("/")
            if current[name][0] == "directory":
                try:
                    path.rmdir()
                except OSError as error:
                    if error.errno != errno.ENOTEMPTY:
                        raise
            else:
                path.unlink()
    if folders or files or extra:
        flush_filesystems(sorted(set(tops.values())))
    actual = shell_evidence(root, expected)
    require(all(actual[name] == entry or entry is None and name.endswith("/")
                and actual[name][0] == "directory" for name, entry in expected.items()),
            "Restored shell file evidence differs from the checkpoint.")


def restore_database(database, state, evidence):
    backup = owned(state / "recovery-db", private=True)
    for name, expected in evidence.items():
        source = backup / name
        dest = database / name
        require(tree(source) == expected, "Protected database backup changed.")
        if tree(dest) != expected:
            # Keep the DB mount itself in place. Replay from protected bytes
            # even if the previous attempt stopped after removing a DB entry.
            dest.mkdir(exist_ok=True)
            for path in dest.iterdir():
                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink()
            if paths := list(source.iterdir()):
                subprocess.run(["/usr/bin/cp", "-a", "--", *paths, f"{dest}/"], env=ENV, check=True)
            info = source.stat()
            os.chown(dest, info.st_uid, info.st_gid)
            dest.chmod(stat.S_IMODE(info.st_mode))
        require(tree(dest) == expected, "Restored database differs from the checkpoint.")


def active_evidence(root):
    return {"local": tree(root / DB / "local"), "config": describe(root / CONFIG)}


def verify_restored_generation(journal, previous, root, saved):
    # The root generation can differ from the desktop commit. Compare its
    # authorization to the protected predecessor and its files to the actual
    # snapshot, including packages installed between the two updates.
    expected = {"local": saved["database"]["local"], "config": saved["config"]}
    require(journal["phase"] == "active" and journal["authorization"] == previous["authorization"]
            and active_evidence(root) == expected,
            "Could not confirm the restored BrOS system generation.")


def recover(number, uid, *, root=Path("/"), state=STATE, snapshot=snapshot_tree,
            check_processes=no_package_process, failure=False, check_only=False,
            predecessor=None, transition=None, active_only=False, before_restore=None):
    from fixed_release_apply import checkpoint_dir
    discovery = number is None
    require((discovery and check_only and predecessor and transition)
            or (isinstance(number, str) and re.fullmatch(r"[1-9][0-9]*", number)),
            "Invalid recovery snapshot number.")
    require(not active_only or discovery, "Active verification only supports discovery.")
    if predecessor is not None:
        require(OID.fullmatch(predecessor), "Invalid predecessor commit.")
    if transition is not None:
        commit, tag = transition
        require(OID.fullmatch(commit) and TAG.fullmatch(tag), "Invalid transition commit or tag.")
    if not os.path.lexists(state):
        return False
    owned(owned_tree(state), private=True)
    with exclusive(state):
        journal_path = state / "journal.json"
        if not journal_path.exists():
            return False
        journal = read(journal_path)
        auth = journal["authorization"]
        if transition is not None and (auth["channel"] != "stable" or
                                       (auth["commit"], auth["tag"]) != transition):
            if discovery:
                return False
            receipt = state / f"restored-{transition[0]}.json"
            if not receipt.exists():
                return False
            return read(receipt) == {"snapshot": number, "uid": uid, "predecessor": predecessor,
                                      "tag": transition[1], "active": auth["commit"]}
        if discovery and journal["phase"] != "active" and "previous" not in journal:
            return False
        checkpoint = checkpoint_dir(state, auth) if "previous" in journal else state
        saved = read(checkpoint / "recovery.json")
        require(saved["recovery"] == auth["recovery"]
                and auth.get("predecessor", saved["predecessor"]) == saved["predecessor"],
                "Recovery authorization differs from journal.")
        if predecessor is not None and saved["predecessor"] != predecessor:
            return False
        if not discovery and saved["snapshot"] != number:
            return False
        require(uid == saved["uid"] or uid == 0 and predecessor is None,
                "This update belongs to another administrator.")
        require(journal["phase"] in {"prepared", "packages-applied", "active", "restoring", "restored"},
                "Unrecognized fixed-release recovery phase.")
        if failure and journal["phase"] == "active":
            return False
        expected_boot = None
        if journal.get("root_hooks") and not check_only:
            expected_boot = startup_before_restore(root, saved, journal["phase"])
        if journal.get("root_hooks") and journal["phase"] != "restored":
            protected_boot(checkpoint, saved)
        if check_only:
            if active_only:
                require(journal["phase"] == "active" and journal.get("active_evidence") == active_evidence(root),
                        "The recorded BrOS package generation is not fully active.")
            require(re.fullmatch(r"[1-9][0-9]*", saved["snapshot"]), "Invalid recorded recovery snapshot.")
            return saved["snapshot"]
        database = owned_tree(root / DB)
        verify_database_mounts(database)
        config = owned_tree(root / "etc") / "pacman.conf"
        with package_lock(database, check_processes=check_processes):
            before = snapshot(root, number)
            expected = saved["package_paths"]
            require(shell_evidence(before, expected) == expected, "The recorded shell snapshot changed.")
            app_worker = "usr/lib/bros-install/install-app"
            # The previous polkit action is useful only when its executable
            # returns. Keep it unavailable until the checkpoint is restored.
            restore_last = ({app_worker: expected[app_worker]}
                            if app_worker in journal.get("app_route_paths", ()) else {})
            regular = {name: value for name, value in expected.items() if name not in restore_last}
            if not journal.get("root_hooks"):
                paths = saved["package_paths"]
                plan = header_boot_plan(saved["boot"], journal, paths, paths, root)
                verify_boot(root, checkpoint, plan, loader_changed=loader_package_changed(journal.get("additions", ())))
            old_config = owned(checkpoint / "pacman.conf.before", private=True, file=True)
            require(digest(old_config) == journal["authorization"]["pacman_conf_sha256"],
                    "Protected pacman.conf differs from the approved checkpoint.")
            if journal["phase"] == "active":
                transaction = Transaction(root, database, state / "alpm.log")
                differences = package_differences(inventory(journal["after"]),
                                                   inventory(transaction.installed_from_disk()))
                if differences:
                    raise ValueError(mismatch_report(state, differences, undo=True))
                require(active_evidence(root) == journal["active_evidence"],
                        "Pacman configuration or installed package records changed since the freeze.")
                pacsaves = journal.get("post_retirement_pacsaves", {})
                require(shell_evidence(root, pacsaves) == pacsaves,
                        "Saved package configuration changed since the update.")
            if journal["phase"] != "restored":
                if before_restore:
                    before_restore(journal)
                journal["phase"] = "restoring"
                record(journal_path, journal)
                writer = load_boot_writer(root, before, checkpoint) if journal.get("root_hooks") else None
                # The legacy path list includes the signer for frozen helpers.
                # Keep it available for a retry until the ESP is verified.
                deferred = legacy_hook_paths(before, journal)
                restore_shell(root, before, {k: v for k, v in regular.items() if k not in deferred})
                restore_database(database, checkpoint, saved["database"])
                # Apply writes the config over the original root-owned file.
                if describe(config) != saved["config"]:
                    replace_file(old_config, config)
                    os.chown(config, saved["config"][2], saved["config"][3])
                    config.chmod(saved["config"][1])
                if journal.get("root_hooks"):
                    restore_root_hooks(root, checkpoint, before, saved, writer=writer)
                flush_packages(root, database)
            require(all(tree(database / name) == entries for name, entries in saved["database"].items()),
                    "Current package database differs from the restored checkpoint.")
            transaction = Transaction(root, database, state / "alpm.log")
            require(inventory(transaction.installed_from_disk()) == inventory(journal["before"]),
                    "Restored installed inventory differs from the checkpoint.")
            actual = shell_evidence(root, regular)
            require(all(actual[name] == entry or entry is None and name.endswith("/")
                        and actual[name][0] == "directory" for name, entry in regular.items())
                    and describe(config) == saved["config"],
                    "Restored shell or pacman.conf differs from the checkpoint.")
            if journal.get("root_hooks") and expected_boot is None:
                verify_interrupted_boot(root, saved["boot"])
            else:
                verify_boot(root, checkpoint, expected_boot)
            if journal["phase"] != "restored":
                restore_shell(root, before, restore_last)
                if journal.get("root_hooks"):
                    restore_runtime(root, before)
                if "previous" in journal:
                    previous = journal["previous"]
                    receipt = {"snapshot": number, "uid": saved["uid"], "predecessor": saved["predecessor"],
                               "tag": auth["tag"], "active": previous["authorization"]["commit"]}
                    record(state / f"restored-{auth['commit']}.json", receipt)
                    record(journal_path, previous)
                    if before_restore:
                        verify_restored_generation(read(journal_path), previous, root, saved)
                else:
                    journal["phase"] = "restored"
                    record(journal_path, journal)
            close_lost_sockets(root)
            return True
