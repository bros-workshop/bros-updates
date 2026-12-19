"""Explicit pairing in Home. A label, path or file on a drive cannot grant write access."""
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


def date(ns, fmt="%b %-d, %Y  ·  %-I:%M %p"):
    return time.strftime(fmt, time.localtime(ns / 1e9))


def status(*, show_check=True):
    config = saved()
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


def known(packs, key):
    found = [p for p in packs if p.key == key]
    return found[0] if len(found) == 1 else None


def offer():
    config = saved()
    if not config.get("key"):
        return
    pack = known(available(), config["key"])
    if not pack or not pack.disk.writable or pack.disk.free <= pack.disk.margin:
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
