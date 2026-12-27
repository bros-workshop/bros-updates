"""Root-only Limine target evidence. Import a trusted copy with python -IB.

Persist current_target() only after a successful desktop check, in protected
storage shared across boots. Pass successes newest first. Only an actual
successful boot of an immutable snapshot qualifies. A normal boot is useful
for diagnosis but does not vouch for a subsequent pre-update copy.

choose_target() proves identity, not authority to reboot. Stock Limine has
no checked consume-before-launch contract. arm_once() therefore refuses it.
Keep the caller's lock through arm/reboot/cancel. Never retry a failed arm.
"""
import fcntl
import hashlib
import os
from pathlib import Path
import re
import stat
import struct
import time
import uuid

_ESP = Path("/boot")
_EFI = Path("/sys/firmware/efi/efivars")
_BLI = "4a67b082-0a4c-41cf-b6c7-440b29bb8c4f"
_GLOBAL = "8be4df61-93ca-11d2-aa0d-00e098032b8c"
_BROS = "7c47ea23-0d54-46fb-b109-4c79a67cd616"
_LIMINE = "03884334-1756-4978-9c8c-86fb8998b4ea"
_TICKET = struct.Struct("<IHH16s64s")
_ERRORS = (OSError, ValueError, KeyError, TypeError, struct.error, OverflowError)
_TITLES = {"BrOS": "linux-cachyos", "Spare BrOS": "linux-cachyos-lts"}
_HOUSE = "House settings"
_KERNEL = r"linux-cachyos(?:-lts)?|(?:Spare )?BrOS"
# LoaderEntrySelected escapes punctuation. Disk paths still use kernel-id.
_EFI_TITLES = {re.sub(r"[^A-Za-z0-9+_.@-]", "-", title): title for title in _TITLES}
_STAMP = r"([1-9][0-9]{0,9})[ ]{1,10}│ [0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}"


def _need(condition):
    if not condition:
        raise ValueError("uncertain boot evidence")


def _read(path, limit=4096):
    with path.open("rb") as f:
        data = f.read(limit + 1)
    _need(len(data) <= limit)
    return data


def _absent(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return True
    return False


def _var(name, guid=_BLI):
    return _EFI / (name + "-" + guid)


def _bli(name):
    data = _read(_var(name), 4100)
    _need(data[:4] == b"\x06\0\0\0")
    return data[4:]


def _strings(name):
    value = _bli(name).decode("utf-16-le")
    _need(value.endswith("\0"))
    items = value[:-1].split("\0")
    _need(all(items) and all(s.isascii() for s in items))
    return items


def _mounts():
    result = {}
    for row in _read(Path("/proc/self/mountinfo"), 2 << 20).splitlines():
        left, right = row.decode().split(" - ", 1)
        _, _, dev, root, point, *_ = left.split()
        kind, _, opts = right.split()
        if point in ("/", "/boot", "/var/log", str(_EFI)):
            _need(point not in result)
            result[point] = (kind, root, dev, opts)
    return result


def _platform():
    mounts = _mounts()
    _need(mounts[str(_EFI)][:2] == ("efivarfs", "/"))
    _need(mounts["/boot"][:2] == ("vfat", "/"))
    info, = _strings("LoaderInfo")
    _need(info == "Limine 12.11.1" and _bli("LoaderFeatures") == struct.pack("<Q", 0x200f))
    part, = _strings("LoaderDevicePartUUID")
    _need(str(uuid.UUID(part)) == part and uuid.UUID(part).int)
    dev = mounts["/boot"][2]
    udev = _read(Path("/run/udev/data") / ("b" + dev), 65536).splitlines()
    _need([s for s in udev if s.startswith(b"E:ID_PART_ENTRY_UUID=")] ==
          [b"E:ID_PART_ENTRY_UUID=" + part.encode()])
    for parent in ("EFI/BOOT", "EFI/BrOS", "EFI/limine", "boot/limine", "boot", "limine"):
        _need(_absent(_ESP / parent / "limine.conf"))
    return mounts, part


def _menu(raw):
    """Accept the generated Linux tree and the stock trailing EFI choices.
    Reject aliases, conditional visibility, macros and duplicate paths/IDs.
    """
    _need(b"\0" not in raw and b"${" not in raw and b"\r" not in raw.replace(b"\r\n", b""))
    nodes = {(): {}}
    path = ()
    dirs = set()
    for row in raw.decode().split("\n"):
        line = row.rstrip("\r").strip(" \t")
        if not line or line.startswith("#"):
            continue
        if line.startswith("/"):
            depth = len(line) - len(line.lstrip("/"))
            title = line[depth:]
            if depth == 1:
                if len(nodes) == 1:
                    _need(title in ("+BrOS", "+CachyOS"))
                else:
                    _need(title in ("+Other systems and bootloaders", "EFI fallback", "Windows", _HOUSE))
                title = title.removeprefix("+")
            else:
                _need(depth <= len(path) + 1 and depth <= 4)
                if path[0] == "Other systems and bootloaders":
                    _need(depth == 2 and title == "Windows Boot Manager")
                elif depth == 3:
                    _need(path[1] == "Snapshots" and re.fullmatch(_STAMP, title))
                else:
                    _need(path[0] in ("BrOS", "CachyOS"))
                    _need((depth == 2 and title == "Snapshots") or re.fullmatch(_KERNEL, title))
            path = path[:depth - 1] + (title,)
            _need(path not in nodes)
            dirs.add(path[:-1])
            nodes[path] = {}
            continue
        key, colon, value = line.partition(":")
        _need(colon and re.fullmatch("[A-Za-z_]+", key) and len(line.encode()) < 4096)
        key = key.lower()
        # The drawn menu has one global picture per supported resolution.
        if key == "comment" or (not path and key == "bros_look"):
            continue
        _need(key not in nodes[path])
        if path:
            _need(key in {"protocol", "path", "module_path", "cmdline", "image_path"})
        nodes[path][key] = value.lstrip(" \t")
    header = nodes.pop(())
    entries = {}
    kernels = set()
    for path, opts in nodes.items():
        if path in dirs:
            _need(not opts)
            continue
        # Limine replaces each disallowed UTF-8 BYTE, including all three of │.
        name = re.sub(rb"[^A-Za-z0-9+_.@-]", b"-", ".".join(path).encode()).decode()
        _need(name not in entries and len(name) <= 232)
        if path == (_HOUSE,):
            # A manually selected duplicate is never evidence for automatic
            # recovery. Still account for its exact position in LoaderEntries.
            normal = next(iter(entries.values()))[1]
            _need(normal["protocol"] == "linux" and
                  opts == dict(normal, cmdline=normal["cmdline"] + " bros.house=1"))
            entries[name] = (None, opts)
            continue
        if path[0] in ("Other systems and bootloaders", "EFI fallback", "Windows"):
            _need(entries and opts["protocol"] in {"efi", "efi_chainload"})
            entries[name] = (None, opts)  # only for matching LoaderEntries
            continue
        _need(len(path) in (2, 4) and re.fullmatch(_KERNEL, path[-1]))
        identity = path[:-1] + (_TITLES.get(path[-1], path[-1]),)
        _need(identity not in kernels)
        kernels.add(identity)
        _need(opts["protocol"] == "linux" and set(opts) == {"protocol", "path", "module_path", "cmdline"})
        entries[name] = (path[2].split(" ")[0] if len(path) == 4 else None, opts)
    _need(entries and next(iter(entries.values()))[0] is None)
    return header, entries


def _item(fd, tree, obj, kind, offset):
    """Linux x86_64 BTRFS_IOC_TREE_SEARCH, one exact key, no raw device."""
    buf = bytearray(4096)
    struct.pack_into("<7Q3I", buf, 0, tree, obj, obj, offset, offset, 0, 2**64-1, kind, kind, 1)
    fcntl.ioctl(fd, 0xd0009411, buf)
    _need(struct.unpack_from("<I", buf, 64)[0] == 1)
    _, found, off, typ, length = struct.unpack_from("<3Q2I", buf, 104)
    _need((found, off, typ) == (obj, offset, kind) and 0 < length <= len(buf) - 136)
    return bytes(buf[136:136 + length])


def _subvolume(fd, path):
    # Resolve exactly @/.snapshots/N/snapshot from the top-level tree even
    # when the overlay hides the lower mount. No full filesystem enumeration.
    tree, inode = 5, 256
    for part in path.split("/"):
        name = part.encode()
        crc = 0xfffffffe  # btrfs_name_hash, reflected CRC32C, no final xor
        for byte in name:
            crc ^= byte
            for _ in range(8):
                crc = (crc >> 1) ^ (0x82f63b78 if crc & 1 else 0)
        data = _item(fd, tree, inode, 84, crc)
        obj, kind, _, _, extra, size, typ = struct.unpack_from("<QBQQHHB", data)
        _need(typ == 2 and extra == 0 and size == len(name) and data[30:] == name)
        if kind == 132:
            tree, inode = obj, 256
        else:
            _need(kind == 1 and obj != 256)
            inode = obj
    _need(inode == 256 and tree > 5)
    item = _item(fd, 1, tree, 132, 0)
    # Packed btrfs_root_item, linux/btrfs_tree.h. ROOT_SUBVOL_RDONLY is
    # bit zero here, unlike the SUBVOL_GETFLAGS ioctl's bit one.
    generation, = struct.unpack_from("<Q", item, 160)
    flags, refs = struct.unpack_from("<QI", item, 208)
    gen2, ident, parent = struct.unpack_from("<Q16s16s", item, 239)
    created, = struct.unpack_from("<Q", item, 303)
    seconds, = struct.unpack_from("<Q", item, 339)
    _need(refs == 1 and generation == gen2 and any(ident))
    if path != "@":
        _need(flags == 1 and any(parent) and generation == created)
        _need(0 < seconds < int(time.time() - time.clock_gettime(time.CLOCK_BOOTTIME)))
    else:
        _need(flags == 0)
    return ident.hex(), parent.hex(), generation


def _open_root(path):
    return os.open(path, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)


def _root(mounts, number, running):
    fs, root, _, opts = mounts["/"]
    overlay = running and number is not None
    if overlay:
        _need((fs, root) == ("overlay", "/") and mounts["/var/log"][:2] == ("btrfs", "/@log"))
        _need(re.fullmatch(r"rw,lowerdir=/sysroot,upperdir=(/cowspace_[A-Za-z0-9]{3})/upper,"
                           r"workdir=\1/work(?:,uuid=on)?", opts))
    else:
        _need((fs, root) == ("btrfs", "/@"))
    fd = _open_root("/var/log" if overlay else "/")
    try:
        info = fcntl.ioctl(fd, 0x8400941f, bytes(1024))  # BTRFS_IOC_FS_INFO
        fsid = uuid.UUID(bytes=info[16:32])
        _need(fsid.int)
        base, _, _ = _subvolume(fd, "@")
        if number is None:
            return str(fsid), base, None
        ident, parent, generation = _subvolume(fd, f"@/.snapshots/{number}/snapshot")
        _need(parent == base and ident != base)
        return str(fsid), ident, generation
    finally:
        os.close(fd)


def _measurements(log):
    """TCG2 SHA256 IPL events for Limine's menu, command line and images."""
    pcr, kind, size = struct.unpack_from("<II20xI", log)
    _need((pcr, kind) == (0, 3) and log[32:48] == b"Spec ID Event03\0")
    count, = struct.unpack_from("<I", log, 56)
    _need(0 < count <= 32)
    sizes = dict(struct.iter_unpack("<HH", log[60:60 + 4 * count]))
    pos = 60 + 4 * count
    _need(len(sizes) == count and min(sizes.values()) > 0 and sizes[11] == 32)
    _need(pos < len(log) and pos + 1 + log[pos] == 32 + size)
    pos = 32 + size
    events = []
    while pos < len(log):
        pcr, kind, n = struct.unpack_from("<III", log, pos)
        pos += 12
        _need(0 < n <= count)
        hashes = {}
        for _ in range(n):
            alg, = struct.unpack_from("<H", log, pos)
            pos += 2
            hashes[alg] = log[pos:pos + sizes[alg]]
            pos += sizes[alg]
        length, = struct.unpack_from("<I", log, pos)
        pos += 4
        _need(len(hashes) == n and pos + length <= len(log))
        desc = log[pos:pos + length]
        pos += length
        if kind == 13 and ((pcr == 9 and desc.startswith((b"limine_cfg", b"path: ", b"module_path: ")))
                           or (pcr == 8 and desc.startswith(b"cmdline: "))):
            events.append((desc, hashes[11].hex()))
    return events


def _image(value, machine, kernel, name, snapshot):
    base = f"limine_history/{name}_sha256_([0-9a-f]{{64}})" if snapshot else f"{kernel}/{name}"
    match = re.fullmatch(rf"boot\(\):/({machine}/{base})#([0-9a-f]{{128}})", value)
    _need(match)
    sha, b2 = hashlib.sha256(), hashlib.blake2b()
    with (_ESP / match[1]).open("rb") as f:
        st = os.fstat(f.fileno())
        _need(stat.S_ISREG(st.st_mode) and 0 < st.st_size <= 512 << 20)
        while data := f.read(1 << 20):
            sha.update(data)
            b2.update(data)
        _need(f.tell() == st.st_size and os.fstat(f.fileno()).st_mtime_ns == st.st_mtime_ns)
    _need(b2.hexdigest() == match.groups()[-1] and (not snapshot or sha.hexdigest() == match[2]))
    return sha.hexdigest()


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _record(name, entries, mounts, part, menu, running):
    number, opts = entries[name]
    _need(opts["protocol"] == "linux")
    fsid, volume, generation = _root(mounts, number, running)
    cmd = opts["cmdline"].encode()
    subvol = "@" if not number else f"@/.snapshots/{number}/snapshot"
    words = opts["cmdline"].split()
    _need([s for s in words if s.startswith("root=")] == ["root=UUID=" + fsid])
    _need([s for s in words if s.startswith("rootflags=")] in
          (["rootflags=subvol=" + subvol], ["rootflags=subvol=/" + subvol]))
    machine = _read(Path("/etc/machine-id")).decode().strip()
    _need(re.fullmatch("[0-9a-f]{32}", machine))
    _need("." in name)  # A house start cannot stand in for the normal start.
    kernel = name.rsplit(".", 1)[1]
    kernel = _TITLES.get(_EFI_TITLES.get(kernel), kernel)
    images = [_image(opts[k], machine, kernel, label, number)
              for k, label in (("path", "vmlinuz"), ("module_path", "initramfs"))]
    if running:
        _need(_read(Path("/proc/cmdline")) == cmd + b"\n")
        log = _read(Path("/sys/kernel/security/tpm0/binary_bios_measurements"), 4 << 20)
        _need(_measurements(log) == [
            (b"limine_cfg\0", _digest(menu)), (b"cmdline: " + cmd + b"\0", _digest(cmd)),
            (b"path: " + opts["path"].encode() + b"\0", images[0]),
            (b"module_path: " + opts["module_path"].encode() + b"\0", images[1])])
    return dict(schema=1, entry=name, snapshot=number, esp=part, fs=fsid, volume=volume,
                generation=generation, machine=machine, cmdline=_digest(cmd),
                kernel=images[0], initramfs=images[1])


def _published(entries):
    # The 2048-wide-character buffer stops before the first ID that won't fit.
    expected, used = [], 0
    for entry in entries:
        used += len(entry) + 1
        if used > 2048:
            break
        expected.append(entry)
    return expected


def _observe():
    mounts, part = _platform()
    raw = _read(_ESP / "limine.conf", 2 << 20)
    header, entries = _menu(raw)
    selected, = _strings("LoaderEntrySelected")
    listed = _strings("LoaderEntries")
    _need(listed == _published(entries) and selected in listed)
    current = _record(selected, entries, mounts, part, raw, True)
    boot = _read(Path("/proc/sys/kernel/random/boot_id")).decode().strip()
    _need(str(uuid.UUID(boot)) == boot and uuid.UUID(boot).int)
    return dict(current, boot=boot), header, entries, listed, raw, mounts


def current_target():
    """JSON-ready observation or None. This is not itself a success verdict."""
    try:
        return _observe()[0]
    except _ERRORS:
        return None


def menu_choices():
    """Names people can find in this menu, never evidence of a safe boot."""
    try:
        header, entries = _menu(_read(_ESP / "limine.conf", 2 << 20))
        # Don't direct somebody to a menu configured to skip straight to boot.
        _need(re.fullmatch("[1-9][0-9]?|no", header.get("timeout", "")))
        lts = any(name.endswith((".linux-cachyos-lts", ".Spare-BrOS")) and not number
                  for name, (number, _) in entries.items())
        return lts, any(number for number, _ in entries.values())
    except _ERRORS:
        return False, False


def _normal(header, entries, selected):
    _need(selected == next(iter(entries)) and entries[selected][0] is None)
    remember = header.get("remember_last_entry", "no").lower()
    _need(remember in ("no", "yes"))
    if remember == "yes":
        # Limine saves a NUL-terminated byte path without a leading slash.
        group, leaf = selected.split(".", 1)
        path = (group + "/" + _EFI_TITLES.get(leaf, leaf)).encode("ascii") + b"\0"
        _need(_read(_var("LimineLastBootedEntry", _LIMINE)) == b"\x07\0\0\0" + path)


def _request():
    return _var("BrOSRescueOnce1", _BROS)


def _no_conflict():
    return all(_absent(path) for path in (_var("LoaderEntryOneShot"),
               _var("LoaderConfigTimeoutOneShot"), _var("BootNext", _GLOBAL),
               _var("BrOSTrial1", _BROS)))


def _free():
    return _absent(_request()) and _no_conflict()


def choose_target(previous_records):
    """Newest trusted successful snapshot, or None. Never fall back past
    a stale or ambiguous snapshot. Only initiate from the normal root.
    """
    try:
        _need(type(previous_records) in (list, tuple) and _free())
        current, header, entries, listed, raw, mounts = _observe()
        _need(current["snapshot"] is None)
        _normal(header, entries, current["entry"])
        _need(header["default_entry"] == "2" and re.fullmatch("[1-9][0-9]?", header["timeout"]))
        _need(header.get("hash_mismatch_panic", "yes").lower() == "yes")
        for old in previous_records:
            _need(type(old) is dict and type(old["schema"]) is int and old["schema"] == 1)
            if old["snapshot"] is None:
                continue
            boot, name = old["boot"], old["entry"]
            _need(type(boot) is str and str(uuid.UUID(boot)) == boot and uuid.UUID(boot).int)
            _need(boot != current["boot"] and name in listed and name != current["entry"])
            _need(entries[name][0] and type(old["generation"]) is int)
            now = _record(name, entries, mounts, current["esp"], raw, False)
            _need(old == dict(now, boot=boot) and now["volume"] != current["volume"])
            _need(_free() and _read(_ESP / "limine.conf", 2 << 20) == raw)
            return dict(old)
    except _ERRORS:
        return None
    return None


def _qualified_route(boot_current, esp, menu_digest, epoch):
    # Integration gate. Require trusted build and enrollment evidence,
    # the proven next BootOrder route (including shim and fallback),
    # no loader trial, and qualified monotonic counter and UTC clock.
    # A volatile capability alone cannot establish any of these facts.
    return False


def _offer(target, raw):
    header, entries = _menu(raw)
    selected, = _strings("LoaderEntrySelected")
    _normal(header, entries, selected)
    _need(header["bros_rescue_entry"] == target["entry"] and entries[target["entry"]][0])
    data = _read(_var("BrOSRescueCap1", _BROS))
    _need(data[:4] == b"\x06\0\0\0")
    epoch, current, attempts, esp, digest = _TICKET.unpack(data[4:])
    _need(1 < epoch < 0xffffffff and attempts == 1)
    _need(esp == uuid.UUID(target["esp"]).bytes_le and digest == hashlib.blake2b(raw).digest())
    _need(_read(_var("BootCurrent", _GLOBAL)) == struct.pack("<IH", 6, current))
    _need(_read(_var("SecureBoot", _GLOBAL)) == struct.pack("<IB", 6, 1))
    _need(_read(_var("SetupMode", _GLOBAL)) == struct.pack("<IB", 6, 0))
    _need(_qualified_route(current, target["esp"], digest, epoch) is True)
    return data[4:]


def rescue_supported(target):
    """Preflight only. Must hold the same writer lock as arm_once()."""
    try:
        _need(_owned is None and type(target) is dict and choose_target([target]) == target)
        ticket = _offer(target, _read(_ESP / "limine.conf", 2 << 20))
        _payload(ticket, time.gmtime())
        return True
    except _ERRORS:
        return False


def _payload(ticket, now):
    seconds = now.tm_hour * 3600 + now.tm_min * 60 + now.tm_sec
    # Leave room for the entire five-minute window before UTC midnight.
    _need(0 <= seconds < 86400 - 300)
    date = now.tm_year * 10000 + now.tm_mon * 100 + now.tm_mday
    return b"\x07\0\0\0" + ticket + struct.pack("<II", date, seconds)


_owned = None


def _stamp(st):
    return st.st_dev, st.st_ino, st.st_ctime_ns


def _matches(path, stamp, payload):
    return stat.S_ISREG(path.lstat().st_mode) and (
        _stamp(path.lstat()) == stamp and _read(path) == payload and _stamp(path.lstat()) == stamp)


def arm_once(target):
    """True only for an exclusively created, verified one-shot. No reboot.
    Same process and trusted target object required for cancellation.
    """
    global _owned
    created = False
    try:
        _need(_owned is None and type(target) is dict)
        raw = _read(_ESP / "limine.conf", 2 << 20)
        _need(choose_target([target]) == target)
        path = _request()
        ticket = _offer(target, raw)
        payload = _payload(ticket, time.gmtime())
        _need(_free())
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        try:
            written = os.write(fd, payload)
            _owned = (dict(target), _stamp(os.fstat(fd)), payload)
            created = True
        finally:
            os.close(fd)
        _need(written == len(payload) and _matches(path, _owned[1], payload))
        _need(_read(_ESP / "limine.conf", 2 << 20) == raw)
        _need(_offer(target, raw) == ticket and _no_conflict())
        _need(_matches(path, _owned[1], payload))
        return True
    except _ERRORS:
        if created:
            disarm_owned(target)
        return False


def disarm_owned(target):
    """Cancel only this process's unchanged write. False means unconfirmed."""
    global _owned
    try:
        _need(_owned is not None and target == _owned[0])
        _, stamp, payload = _owned
        path = _request()
        _need(_matches(path, stamp, payload))
        path.unlink()
        _owned = None
        return _absent(path)
    except _ERRORS:
        return False
