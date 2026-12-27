"""A snapshot of local block devices. Only an explicit mount choice starts a walk."""
import json
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import time

if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root / p) for p in ("bigbro", "lingo/lib", "core/lib", "")]

import backpack_drive
import home_sizes
from storage import printable


def intent(text):
    return re.fullmatch(r"(?:(?:show(?: me)?|open|list) )?(?:(?:my|the) )?"
                        r"(?:disks|drives|(?:disk )?partitions|disk map|disks and partitions)"
                        r"|how much space is on each drive", text)


def read(path):
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return ""


def devices(blocks, udev):
    # No opening devices, filesystem probes or automount requests. sysfs sizes
    # and offsets are in 512-byte sectors, even on a disk with 4 KiB sectors.
    nodes = {}
    for entry in sorted(blocks.iterdir()):
        if re.fullmatch(r"(?:ram|loop|zram)\d+", entry.name):
            continue
        try:
            node = entry.resolve(strict=True)
            number = (node / "dev").read_text().strip()
            length = int((node / "size").read_text()) * 512
            if not length:
                continue
            part = read(node / "partition")
            parents = [node.parent.name] if part else [p.name for p in (node / "slaves").iterdir()]
            fields = dict(line[2:].split("=", 1) for line in read(udev / ("b" + number)).splitlines()
                          if line.startswith("E:") and "=" in line)
            usb = fields.get("ID_BUS") == "usb" or any(re.fullmatch(r"usb\d+", p) for p in node.parts)
            nodes[entry.name] = dict(number=number, size=length, start=int(read(node / "start") or 0)*512,
                                     model=printable(read(node / "device/model")), parents=parents,
                                     sequence=read(node / "diskseq") if not parents else "",
                                     removable=usb or read(node / "removable") == "1", part=part,
                                     format=printable(fields.get("ID_FS_TYPE", "")))
        except (OSError, ValueError):
            continue  # A device can disappear between the two reads.
    return nodes


def mounts(lines, nodes, btrfs):
    numbers = {node["number"]: name for name, node in nodes.items()}
    pools = {}
    for folder in btrfs.glob("*/devices"):
        members = {numbers.get(read(link / "dev")) for link in folder.iterdir()} - {None}
        for name in members:
            pools[name] = sorted(members)
    for line in lines:
        left, _, right = line.partition(" - ")
        columns = left.split()
        fs, source = right.split()[:2]
        name = numbers.get(columns[2])
        # Btrfs subvolumes have synthetic major:minor values. The kernel
        # reports the backing device as the source for all of them.
        if not name and source.startswith("/dev/"):
            name = source[5:]
        if name not in nodes:
            continue
        members = pools.get(name, [name]) if fs == "btrfs" else [name]
        path = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), columns[4])
        yield dict(path=path, origin=[fs, columns[2], int(columns[0])], members=members,
                   ro="ro" in columns[5].split(","))


def measure(mount, key):
    fs, _, mount_id = mount["origin"]
    if fs not in home_sizes.AUDIT_FS:
        mount["reason"] = "Can’t count this format"
        return
    try:
        fd = home_sizes.directory(Path(mount["path"]))
        try:
            home_sizes.check_mount(fd, mount_id)
            space = os.fstatvfs(fd)
            dev = os.fstat(fd).st_dev
        finally:
            os.close(fd)
    except PermissionError:
        mount["reason"] = "No permission to read here"
        return
    except OSError:
        mount["reason"] = "Unavailable · Refresh to check again"
        return
    if space.f_blocks:
        mount.update(total=space.f_blocks * space.f_frsize,
                     used=(space.f_blocks - space.f_bfree) * space.f_frsize,
                     free=max(0, space.f_bavail) * space.f_frsize)
    mount["ro"] |= bool(space.f_flag & os.ST_RDONLY)
    if key:
        try:
            mount["pack"] = backpack_drive.identity(dev, fs) == key
        except (OSError, KeyError, ValueError, backpack_drive.Refused):
            pass


def layout(nodes, points):
    """Keep partition sizes separate from the space shared by mounts and layers."""
    disks = []
    for name, node in nodes.items():
        if node["parents"] or node["part"]:
            continue
        parts = sorted((k for k, n in nodes.items() if n["part"] and name in n["parents"]),
                       key=lambda k: nodes[k]["start"])
        disk = dict(name=name, model=node["model"], size=node["size"], removable=node["removable"],
                    system=False, pack=False, shortcut=False, parts=[],
                    sequence=(name, node["sequence"]) if node.get("sequence") else None)
        for part in parts or [name]:
            leaf = nodes[part]
            layers = {part}
            while above := {k for k, n in nodes.items() if layers.intersection(n["parents"])} - layers:
                layers.update(above)
            targets = [m for m in points if layers.intersection(m["members"])]
            targets.sort(key=lambda m: (len(m["path"]), m["path"]))
            disk["system"] |= any(m["path"] in ("/", "/boot", "/boot/efi", "/usr") for m in targets)
            disk["pack"] |= any(m.get("pack", False) for m in targets)
            disk["shortcut"] |= node["removable"] and any(m.get("shortcut", False) for m in targets)
            disk["parts"].append(dict(name=part, size=leaf["size"], start=leaf["start"], format=leaf["format"],
                                      mounts=targets, layered=len(layers) > 1))
        disks.append(disk)
    return sorted(disks, key=lambda d: (not d["system"], d["removable"], d["name"]))


def inventory():
    nodes = devices(Path("/sys/class/block"), Path("/run/udev/data"))
    lines = Path("/proc/self/mountinfo").read_text(errors="surrogateescape").splitlines()
    points = list(mounts(lines, nodes, Path("/sys/fs/btrfs")))
    try:
        key = backpack_drive.saved().get("key")
    except (OSError, ValueError):
        key = None
    # A desktop shortcut is a useful label, never proof of backup pairing.
    try:
        shortcut = os.readlink(Path.home() / "Backpack")
    except OSError:
        shortcut = None
    for point in points:
        point["shortcut"] = point["path"] == shortcut
        measure(point, key)
    return layout(nodes, points)


class Snapshot:
    """Even statvfs on a sick device must be interruptible from the glass."""
    def __init__(self):
        self.pending = bytearray()
        self.worker = subprocess.Popen([sys.executable, "-ISB", __file__, str(os.getpid())],
                                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL, bufsize=0)
        os.set_blocking(self.worker.stdout.fileno(), False)

    def advance(self):
        block = self.worker.stdout.read()
        if block:
            self.pending.extend(block)
        if block == b"" or self.pending.endswith(b"\n"):
            return json.loads(self.pending)
        return None

    def close(self):
        self.worker.stdout.close()
        if self.worker.poll() is None:
            self.worker.kill()
        try:
            self.worker.wait(timeout=.15)
        except subprocess.TimeoutExpired:
            # A blocked kernel read will finish with SIGKILL pending.
            pass


class Explorer:
    def __init__(self, size):
        self.size = size
        self.reader = self.scan = None
        self.refresh()

    def close(self):
        self.parent = None
        self.file_ids = []
        self.handoff = self.stale = False
        self.notice = ""
        if self.reader:
            self.reader.close()
            self.reader = None
        if self.scan:
            self.scan.close()
            self.scan = None

    def refresh(self):
        self.close()
        self.records = []
        self.selected = 0
        self.stamp = self.error = ""
        self.revision = secrets.token_hex(4)
        try:
            self.reader = Snapshot()
        except OSError:
            self.error = "I couldn’t read the disk map. Try Refresh."

    def choose(self, target):
        action, value = target
        if action == "refresh" and not self.scan:
            self.refresh()
            return
        if action == "stop":
            self.close()
            self.error = "Count stopped." if self.records else "Disk check stopped."
            return
        self.error = ""
        if action == "file":
            try:
                self.handoff = self.scan.reveal(value, self.peers)
                if not self.handoff:
                    self.notice = "Files didn’t respond."
            except OSError:
                self.notice = "Can’t verify file. Refresh."
                self.stale = True
                self.file_ids.clear()
                self.parent = self.scan.snapshot = None
            return
        if action == "disk":
            self.close()
            self.selected = value
            return
        chain = []
        previous = None
        if action == "mount":
            self.mount = value
            # A pool or mapped volume can sit on more than one physical drive.
            self.peers = [disk["sequence"] for i, disk in enumerate(self.records) if i != self.selected
                          and any(value["origin"] == point["origin"]
                                  for part in disk["parts"] for point in part["mounts"])]
        elif action == "refresh":
            chain = self.scan.chain
            self.close()
        elif action == "back":
            chain = self.scan.chain[:-1]
            previous = self.parent if self.scan.done else None
            self.close()
            if not chain:
                return
        elif action == "folder":
            chain = [*self.scan.chain, value]
            # Keep one bounded report, never a worker, descriptor or action ID.
            parent = self.scan.snapshot if len(self.mount["members"]) == 1 else None
            self.close()
            self.parent = parent
        self.page = secrets.token_hex(4)
        try:
            self.scan = home_sizes.Survey(self.mount["path"], chain, system=False, audit=self.mount["origin"],
                                          sequence=self.records[self.selected]["sequence"], previous=previous)
        except OSError:
            self.close()
            self.error = "I couldn’t start the count. Try Refresh."

    def summary(self, disk, targets):
        parts = []
        for n, part in enumerate(disk["parts"]):
            points = []
            for j, point in enumerate(part["mounts"]):
                fs = point["origin"][0]
                key = f"mount-{self.revision}-{self.selected}-{n}-{j}"
                path = printable(point["path"])
                if not point.get("reason"):
                    targets[key] = ("mount", point)
                label = "System" if path == "/" else "Home" if path == "/home" else path
                usage = {}
                if point.get("total"):
                    total, used, free = (point[k] for k in ("total", "used", "free"))
                    reserved = max(0, total - used - free)
                    usage = dict(total=self.size(total), used=self.size(used), free=self.size(free),
                                 fraction=min(1, used / total), reserve=self.size(reserved) if reserved else "")
                points.append(dict(id=key, path=path, label=label, fs=fs, ro=point["ro"], pack=point.get("pack", False),
                                   reason=point.get("reason", ""), pool=len(point["members"]) > 1, **usage))
            # Show one meter for equal readings on the same backing volume.
            shared = len(points) > 1 and all(m.get("total") for m in part["mounts"]) and len({
                (tuple(m["members"]), m["total"], m["used"], m["free"]) for m in part["mounts"]
            }) == 1
            parts.append(dict(name=part["name"], amount=self.size(part["size"]), format=part["format"], shared=shared,
                              layered=part["layered"], mounts=points))
        return parts

    def count(self, targets):
        scan = self.scan
        rows = []
        for name, stamp, amount in scan.rows:
            key = f"dir-{self.page}-{stamp[0]}-{stamp[1]}"
            targets[key] = ("folder", (name, stamp))
            rows.append(dict(id=key, label=printable(name), amount=self.size(amount),
                             fraction=amount / max(1, scan.rows[0][2])))
        files = [dict(label=printable(name), amount=self.size(amount), links=links,
                      fraction=amount / max(1, scan.largest[0][0])) for amount, name, links in scan.largest]
        # Only the current glass receives these opaque IDs. No paths in commands,
        # voice choices or handoff receipts. Never enable a moving progress row.
        if scan.done and not self.stale and self.records[self.selected]["sequence"] and all(self.peers):
            if not self.file_ids:
                self.file_ids = ["file-" + secrets.token_hex(12) for _ in files]
            for i, key in enumerate(self.file_ids):
                files[i]["id"] = key
                targets[key] = ("file", i)
        targets["folder-back"] = ("back", None)
        details = ["1 file" if scan.files == 1 else f"{scan.files:,} files"]
        if scan.restored:
            details.insert(0, "Snapshot " + scan.restored)
        if scan.skipped:
            details.append(f"{scan.skipped:,} unreadable")
        if scan.barriers:
            details.append("1 mount or private folder skipped" if scan.barriers == 1
                           else f"{scan.barriers:,} mounts or private folders skipped")
        fs = self.mount["origin"][0]
        note = "Allocated space. "
        if scan.linked:
            note += f"{self.size(scan.linked)} in hard links counted once. Removing one link leaves the data in place. "
        if fs in {"btrfs", "xfs", "zfs", "bcachefs", "overlay"}:
            note += "Snapshots or copies can share blocks. Removing a file may free less."
        else:
            note += "Removing a file may free less than shown."
        return dict(page=self.page, path=printable(str(scan.path)), folders=rows, files=files,
                    notice=self.notice, stale=self.stale,
                    total=self.size(scan.total), status="  ·  ".join(details), partial=bool(scan.skipped),
                    nested=len(scan.chain) > 1, note=note, fs=fs)

    def view(self, disk, targets):
        targets.clear()
        if self.handoff:
            self.close()
            return dict(title="Sent to Files.", handoff=True)
        try:
            if self.reader:
                result = self.reader.advance()
                if result is not None:
                    self.records = result
                    self.close()
                    self.stamp = time.strftime("%-I:%M %p")
                    if not result:
                        self.error = "I couldn’t find a local disk. Check the connection and refresh."
            if self.scan:
                self.scan.advance()
        except (OSError, ValueError):
            self.error = ("The mount or folder changed, or I lost access. Refresh and try again."
                          if self.scan else "I couldn’t read the disk map. Try Refresh.")
            self.close()
            self.records = []
            self.stamp = ""
        busy = bool(self.reader or self.scan and not self.scan.done)
        drives, choices = [], []
        for i, item in enumerate([] if self.scan else self.records):
            key = f"disk-{self.revision}-{i}"
            targets[key] = ("disk", i)
            badges = []
            if item["system"]:
                badges.append("System")
            if item["pack"]:
                badges.append("Backpack")
            elif item["shortcut"]:
                badges.append("Backpack shortcut")
            if item["removable"]:
                badges.append("Removable")
            drives.append(dict(id=key, name=item["name"], title=item["model"] or item["name"],
                               amount=self.size(item["size"]), kind="  ·  ".join(badges) or "Internal",
                               usb=item["removable"], parts=[dict(name=p["name"], start=p["start"]/item["size"],
                                                                 share=p["size"]/item["size"]) for p in item["parts"]]))
            choices.append(dict(id=key, text=item["name"]))
        summary = []
        count = None
        if self.scan:
            count = self.count(targets)
            choices.extend(dict(id=r["id"], text=r["label"]) for r in count["folders"])
            choices.append(dict(id="folder-back", text="Back"))
        elif self.records:
            summary = self.summary(self.records[self.selected], targets)
            for part in summary:
                choices.extend(dict(id=m["id"], text="Count " + m["path"]) for m in part["mounts"] if m["id"] in targets)
        if busy:
            targets["disk-stop"] = ("stop", None)
            choices.append(dict(id="disk-stop", text="Stop"))
        else:
            targets["disk-refresh"] = ("refresh", None)
            choices.append(dict(id="disk-refresh", text="Refresh"))
        title = "Disks and partitions"
        spoken = self.error or (count["status"] if count else "I found one disk." if len(drives) == 1
                               else f"I found {len(drives)} disks." if drives else "Checking disks.")
        return dict(title=title, scan=busy, phase="checking" if busy else "idle", checks=int(busy),
                    spoken=spoken, choices=choices, storage=dict(rows=count["folders"] if count else []),
                    disks=dict(drives=drives, parts=summary, selected=self.selected, stamp=self.stamp,
                               revision=self.revision, error=self.error, count=count))


if __name__ == "__main__":
    if home_sizes._libc.prctl(1, signal.SIGKILL, 0, 0, 0) or os.getppid() != int(sys.argv[1]):
        sys.exit(1)
    print(json.dumps(inventory()))
