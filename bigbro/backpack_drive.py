"""Explicit pairing in Home. A label, path or file on a drive cannot grant write access."""
import calendar
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import subprocess
import time

import backup_drive as usb
from backup_drive import Refused
import copy_checks
from lingo import env


def settings():
    return env.state_dir() / "backpack.json"


def saved():
    return copy_checks._read(settings())


def remember(**fields):
    with copy_checks._edit(settings()) as config:
        config.update(fields)


# What a drive needs to be picked up again where it was left.
RECORD = ("vault", "auth", "label", "limit", "good", "last", "incomplete", "folders", "unreliable")


def _let_go(config):
    """The drive in use becomes an earlier one. Its key stays, so its backups stay trusted."""
    key = config.pop("key", None)
    record = {name: config.pop(name) for name in RECORD if name in config}
    config.pop("offered", None)
    if key:
        past = config.setdefault("past", {})
        past.pop(key, None)
        past[key] = record
        while len(past) > 5:
            del past[next(iter(past))]


def stop():
    with copy_checks._edit(settings()) as config:
        _let_go(config)


def use(key, **record):
    """One drive at a time. Without a new record, an earlier drive goes on where it stopped."""
    with copy_checks._edit(settings()) as config:
        if not record:
            record = dict(config.get("past", {})[key])
        _let_go(config)
        config.get("past", {}).pop(key, None)
        config.update(record, key=key)


def earlier(key):
    return saved().get("past", {}).get(key)


def forget(key):
    with copy_checks._edit(settings()) as config:
        config.get("past", {}).pop(key, None)


def date(ns, fmt="%b %-d, %Y  ·  %-I:%M %p"):
    return time.strftime(fmt, time.localtime(ns / 1e9))


def status(*, show_check=True):
    config = saved()
    if not config.get("key") and config.get("past"):
        return "No Backpack in use"
    last, good = config.get("last"), config.get("good")
    if config.get("incomplete"):
        state = "Last backup didn’t finish"
    elif last and last != good:
        state = date(last, "%b %-d") + " backup wasn’t checked"
    elif good:
        return "Last backup   ·   " + date(good) + ("   ·   All files checked" if show_check else "")
    else:
        return "No backups yet"
    return state + ("   ·   Last verified " + date(good) if good else "   ·   No verified backup yet")


def ago(ns):
    """The day of a backup, as a person says it."""
    then, today = (time.localtime(t) for t in (ns / 1e9, time.time()))
    days = calendar.timegm((*today[:3], 0, 0, 0)) // 86400 - calendar.timegm((*then[:3], 0, 0, 0)) // 86400
    if days in (0, 1):
        return ("today", "yesterday")[days]
    return f"{days} days ago" if 1 < days < 31 else time.strftime("%b %-d, %Y", then)


def page():
    """What Backpack's page in Toggles says at the top. It reads and writes nothing on the drive."""
    config = saved()
    last, good, key = config.get("last"), config.get("good"), config.get("key")
    packs = list(available())
    pack = known(packs, key) if key else packs[0] if packs else None
    title, warn = "No backup yet", False
    if not key and config.get("past"):
        title = "No Backpack in use"
    elif config.get("incomplete"):
        title, warn = "Last backup didn’t finish", True
    elif last and last != good:
        title, warn = date(last, "%b %-d") + " backup wasn’t checked", True
    elif good:
        title = "Last backup " + ago(good)
    if pack:
        size = pack.capacity / 1e9
        size = f"{size / 1000:.1f} TB" if size >= 1000 else f"{size:.0f} GB"
        detail = f"{size} USB drive, plugged in"
        if not key and earlier(pack.key):
            detail += ". It holds earlier backups"
    else:
        detail = "Plug in your Backpack drive to back up" if key else "Plug in a USB drive to start"
    return {"title": title, "detail": detail, "warn": warn, "lamps": [1, 1 if pack else 0], "hide": [] if key else ["stop"]}


def serial_for(disk):
    serial = ""
    for parent in (disk, *disk.parents):
        if parent == Path("/sys"):
            break
        # A SCSI slot can expose an unreadable serial node. Use the nearest USB
        # device itself, never a parent hub's or host controller's serial.
        if (parent / "idVendor").is_file() and (parent / "idProduct").is_file():
            serial = (parent / "serial").read_text().strip()
            break
    if len(set(serial.casefold())) < 3 or serial.lower() in {"unknown", "none", "123456789", "0123456789"}:
        raise Refused("drive")
    return serial


def identity(dev, fs):
    """Require the mounted partition, UUID and physical serial. Reject duplicate UUIDs."""
    number = f"{os.major(dev)}:{os.minor(dev)}"
    node = (usb.media.BLOCK_DEVICES / number).resolve(strict=True)
    disk = node.parent if (node / "partition").exists() else node
    serial = serial_for(disk)
    db = Path("/run/udev/data")
    rows = (db / ("b" + number)).read_text().splitlines()
    fields = dict(line[2:].split("=", 1) for line in rows if line.startswith("E:") and "=" in line)
    uuid = fields["ID_FS_UUID"]
    if not re.fullmatch("[a-fA-F0-9-]{8,64}", uuid) or (Path("/dev/disk/by-uuid") / uuid).stat().st_rdev != dev:
        raise Refused("drive")
    for other in db.glob("b*:*"):
        if other.name != "b" + number and "E:ID_FS_UUID=" + uuid in other.read_text().splitlines():
            raise Refused("drive")
    parts = [uuid, serial, fs, fields.get("ID_PART_ENTRY_UUID", ""),
             fields.get("ID_PART_ENTRY_OFFSET", ""), (node / "size").read_text().strip()]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


@dataclass(frozen=True)
class Pack:
    disk: usb.Drive
    key: str
    capacity: int

    @contextmanager
    def pin(self):
        with self.disk.pin() as fd:
            self.match(fd)
            yield fd

    def match(self, fd):
        self.disk.check(fd)
        try:
            if identity(os.fstat(fd).st_dev, self.disk.fs) != self.key:
                raise Refused("drive")
        except (KeyError, UnicodeError, OSError) as error:
            raise Refused("drive") from error


def available():
    for disk in usb.drives():
        if disk.sequence is None:
            continue
        try:
            with disk.pin() as fd:
                key = identity(os.fstat(fd).st_dev, disk.fs)
                space = os.fstatvfs(fd)
                yield Pack(disk, key, space.f_blocks * space.f_frsize)
        except (KeyError, OSError, UnicodeError, Refused):
            continue


# ntfs-3g has no rename that refuses to replace a file, so a finished copy can't be given its name there. The same goes,
# untested, for the kernel's other NTFS driver. ntfs3 is accepted: every copy on it is flushed and read back.
WINDOWS = ("Windows format. Linux opened it with a driver that can’t finish a backup safely. Eject it, restart this computer "
           "and open it again. If nothing changes, eject it once in Windows. A drive formatted as exFAT works in both.")
FORMAT = "BrOS can’t keep a backup on this format ({fs}). Formatting it as exFAT makes it usable, and erases what’s on it."
TWIN = "It has no serial number of its own, so BrOS couldn’t tell it from another drive. Use a different one."
CLOSED = "Plugged in, but not open yet. Open it in Files."
CLOSED_WINDOWS = CLOSED + " If Files can’t, eject it once in Windows first."


def others(packs):
    """The removable drives that can't be a Backpack now, each with the reason and what to do about it."""
    table, shown = usb.home.mounts(), {pack.disk.path for pack in packs}
    rows = []
    for _, path in usb.media.mounts():
        if path.parent == usb.media_root() and path not in shown:
            fs = table.get(path, "")
            rows.append((path.name, WINDOWS if fs in {"fuseblk", "ntfs"} else TWIN if fs in usb.DRIVE_FS else FORMAT.format(fs=fs)))
    from hardware.lib import drives
    try:
        plugged = drives.read(disks) if (disks := drives.connect()) else ()
    except drives.Failed:
        plugged = ()
    for drive in plugged:
        if drive.volumes and not drive.mounts and not drive.system:
            rows.append((drive.name, CLOSED_WINDOWS if any(v.format == "ntfs" for v in drive.volumes) else CLOSED))
    return rows


def known(packs, key):
    found = [p for p in packs if p.key == key]
    return found[0] if len(found) == 1 else None


def offer():
    config = saved()
    if not config.get("key"):
        return
    pack = known(available(), config["key"])
    # A full drive is offered too: the review says it is short on space. Silence would end the backups unnoticed.
    if not pack or not pack.disk.writable:
        return
    # diskseq changes on removal even when the same port and device number return.
    token = [Path("/proc/sys/kernel/random/boot_id").read_text().strip(), pack.disk.sequence, pack.key]
    with copy_checks._edit(settings()) as row:
        if row.get("offered") == token or row.get("key") != pack.key:
            return
        row["offered"] = token
    result = subprocess.run(["notify-send", "-a", "BrOS", "-h", "boolean:suppress-sound:true",
                             "-t", "15000", "-A", "review=Back up now", "Backpack is connected",
                             "Review your files before copying."], capture_output=True, timeout=60)
    if result.stdout.strip() == b"review":
        subprocess.Popen([str(env.ROOT / "bin/bro"), "backpack"], start_new_session=True)
