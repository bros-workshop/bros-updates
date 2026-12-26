"""Personal backups. Publish one immutable index after all file and directory flushes."""
from collections import Counter
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass, field, replace
import errno
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import stat
import time
from unicodedata import category

import backup_drive as usb
from backup_drive import Refused, stamp
import backpack_drive as drives
import copy_checks
import local_copy as copier

DEFAULT = (*usb.FOLDERS[:-1], "BrOS settings")
SETTINGS = (".config/hyprbro/deck-overrides.json", ".config/hyprbro/bigbro.json",
            ".config/hyprbro/topshelf.json", ".local/state/hyprbro/deck.json",
            ".local/share/hyprbro/reminders.json",
            ".config/kdeglobals", ".config/dolphinrc", ".config/gtk-3.0/settings.ini")
SKIP = {".cache", "steamapps", "SteamLibrary", ".steam", ".ssh", ".gnupg", "node_modules"}
PREFIX = "BrOS Backups "
INDEX = re.compile(r"([0-9a-f]{64})-([0-9a-f]{64})\.json")
MAX_INDEX = 64 << 20
GB = 10**9
# Checkpoint short jobs from their first file. Bound later batches by both
# count and bytes so long runs do not need a metadata write per small file.
FIRST_FILES = 10
BATCH_FILES = 64
BATCH_BYTES = 8 << 20


def require(ok, reason="changed"):
    if not ok:
        raise Refused(reason)


def valid(path):
    # A Mac's screenshot names and some emoji hold spaces and joiners Python calls unprintable. They are ordinary names.
    # Control characters, line breaks and names that are not text stay out.
    return (isinstance(path, str) and len(path) <= 4096
            and (path.isprintable() or not any(category(c) in ("Cc", "Cs", "Zl", "Zp") for c in path))
            and all(p not in ("", ".", "..") for p in path.split("/")))


@contextmanager
def folder(root, parts, mount, create=False):
    with ExitStack() as stack:
        for name in parts:
            require(valid(name) and "/" not in name)
            if create:
                try:
                    os.mkdir(name, 0o700, dir_fd=root)
                    os.fsync(root)
                except FileExistsError:
                    pass
            root = os.open(name, usb.home.FLAGS, dir_fd=root)
            stack.callback(os.close, root)
            require(usb.mount_id(root) == mount, "drive")
        yield root


@contextmanager
def file(root, name, mount, new=False):
    if new:
        fd = os.open(name, os.O_RDWR | os.O_NOFOLLOW | os.O_EXCL | os.O_CREAT, 0o600, dir_fd=root)
    else:
        with usb.child(root, name, mount) as (pin, info):
            require(stat.S_ISREG(info.st_mode), "link")
            fd = os.open(f"/proc/self/fd/{pin}", os.O_RDONLY)
    try:
        require(usb.mount_id(fd) == mount, "drive")
        yield fd
    finally:
        os.close(fd)


@contextmanager
def home(pack):
    require(usb.home.local(Path.home(), usb.home.mounts()), "source")
    with usb.directory(Path.home()) as fd:
        require(usb.separate(fd, pack.disk), "source")
        yield fd


def choices():
    return list(drives.saved().get("folders", DEFAULT))


def scan(pack, groups, progress=lambda *_: None):
    """Only local descendants. Keep .git, skip caches, links, nested mounts and game payloads.
    A folder with too many files for one backup is left out whole, and the others go on."""
    files, skipped, large = {}, [], []
    table = usb.home.mounts()
    visited = first = 0

    def visit(parent, name, path, depth):
        nonlocal visited
        visited += 1
        require(visited - first <= usb.MAX_ENTRIES and depth < 48, "limit")
        if visited % 128 == 0:
            progress("count", visited)
        if name in SKIP or not valid(path) or Path.home() / path in table:
            skipped.append(path)
            return
        try:
            with usb.child(parent, name, mount) as (pin, info):
                if stat.S_ISREG(info.st_mode):
                    # One file the drive can't hold or we can't read must not stop the rest.
                    if usb.incompatible("data", info.st_size, pack.disk.fs) or not os.access(name, os.R_OK, dir_fd=parent):
                        skipped.append(path)
                    else:
                        files[path] = list(stamp(info))
                else:
                    require(path not in SETTINGS, "source")
                    with folder(parent, [name], mount) as here:
                        require(os.path.samestat(info, os.fstat(here)))
                        for child in sorted(os.listdir(here)):
                            visit(here, child, path + "/" + child, depth + 1)
        except FileNotFoundError:
            return  # Removed between listdir and opening it.
        except PermissionError:
            skipped.append(path)
        except Refused as exc:
            if exc.args != ("link",):
                raise
            skipped.append(path)

    with home(pack) as base:
        mount = usb.mount_id(base)
        for group in groups:
            require(valid(group) and not group.startswith(".") and "/" not in group and group not in SKIP)
            first, kept, left = visited, len(files), len(skipped)
            for path in SETTINGS if group == DEFAULT[-1] else (group,):
                parts = path.split("/")
                try:
                    with folder(base, parts[:-1], mount) as parent:
                        os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
                except FileNotFoundError:
                    if path not in SETTINGS:
                        skipped.append(path)
                    continue
                try:
                    with folder(base, parts[:-1], mount) as parent:
                        visit(parent, parts[-1], path, 0)
                except Refused as exc:
                    if exc.args != ("limit",):
                        raise
                    for found in list(files)[kept:]:
                        del files[found]
                    skipped[left:] = [group]
                    large.append(group)
    return files, skipped, large


def links(skipped):
    """The folders among them that are links, and where each one leads."""
    found = {}
    for path in skipped:
        here = Path.home() / path
        try:
            if here.is_symlink() and here.is_dir():
                found[path] = here.resolve()
        except (OSError, RuntimeError):
            continue
    return found


@dataclass
class Snapshot:
    name: str
    date: int
    checked: bool
    files: dict
    size: int
    # Run details for the finish screen, not part of the stored date.
    busy: list = field(default_factory=list, compare=False)
    copied: int = field(default=0, compare=False)
    written: int = field(default=0, compare=False)


def read_index(root, name, key=None, prefix=""):
    match = INDEX.fullmatch(name)
    require(match, "index")
    with file(root, prefix + name, usb.mount_id(root)) as fd:
        size = os.fstat(fd).st_size
        require(0 < size <= MAX_INDEX, "index")
        raw = os.pread(fd, size, 0)
    require(hashlib.sha256(raw).hexdigest() == match[1], "index")
    if key:
        require(hmac.compare_digest(hmac.digest(key, raw, "sha256").hex(), match[2]), "index")
    doc = json.loads(raw)
    require(prefix == "retired-" or doc.get("temporary", False) is bool(prefix), "index")
    require(doc["format"] == 1 and type(doc["checked"]) is bool and type(doc["date"]) is int
            and 0 < doc["date"] < 2**63 and isinstance(doc["files"], dict)
            and len(doc["files"]) <= usb.MAX_ENTRIES, "index")
    for path, row in doc["files"].items():
        require(valid(path) and re.fullmatch("[0-9a-f]{32}", row["id"])
                and re.fullmatch("[0-9a-f]{64}", row["hash"])
                and len(row["stamp"]) == 6 and all(type(n) is int for n in row["stamp"])
                and 0 <= row["stamp"][3] < 2**63, "index")
    return Snapshot(name, doc["date"], doc["checked"], doc["files"], size)


def names(root):
    # Btrfs retains the upper directory index on an open enumeration.
    fd = os.open(".", usb.home.FLAGS, dir_fd=root)
    try:
        return os.listdir(fd)
    finally:
        os.close(fd)


def history(root, key=None):
    snaps = []
    total = 0
    for name in names(root):
        if INDEX.fullmatch(name):
            snap = read_index(root, name, key)
            total += snap.size
            require(total <= 256 << 20, "limit")
            snaps.append(snap)
    return sorted(snaps, key=lambda s: s.date, reverse=True)


def indexes(pack, vault, key=None):
    with pack.pin() as volume:
        with folder(volume, [vault], pack.disk.mount) as root:
            return history(root, key)


def vaults(pack):
    with pack.pin() as volume:
        return sorted(n for n in os.listdir(volume) if re.fullmatch(PREFIX + "[a-f0-9]{16}", n))


def write_index(root, doc, key, prefix=""):
    if prefix:
        doc = dict(doc, temporary=True)
    data = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    require(len(data) <= MAX_INDEX, "limit")
    name = hashlib.sha256(data).hexdigest() + "-" + hmac.digest(key, data, "sha256").hex() + ".json"
    temp = "pending-" + secrets.token_hex(16)
    with file(root, temp, usb.mount_id(root), True) as dest, os.fdopen(os.memfd_create("index"), "wb") as src:
        src.write(data)
        src.flush()
        copier.copy_file(src.fileno(), dest)
    return copier.publish(root, temp, prefix + name)


def retained(snaps, limit, block):
    """Charge shared objects just once. The newest whole snapshot is never eligible."""
    seen, used = set(), 0
    sum_size = 0
    for i, snap in enumerate(snaps):
        sum_size += snap.size
        if i:
            used += -(-snap.size // block) * block
        for row in snap.files.values():
            if row["id"] not in seen:
                seen.add(row["id"])
                if i:
                    used += -(-row["stamp"][3] // block) * block
        if used > limit or sum_size > 128 << 20:
            return i
    return len(snaps)


def checkpoints(root, key, files):
    """Only signed, flushed batches can survive cleanup of a write intent."""
    ready = {}
    for name in names(root):
        if not (name.startswith("ready-") and INDEX.fullmatch(name[6:])):
            continue
        batch = read_index(root, name[6:], key, prefix="ready-")
        if files is not None:
            # Keep completed work until a date is published. Drop superseded
            # objects, but never discard an entire mixed batch for one edit.
            matching = {p: r for p, r in batch.files.items() if files.get(p) == r["stamp"]}
            ready.update(matching)
            if len(matching) == len(batch.files):
                continue
            if matching:
                checkpoint(root, key, matching)
        copier.publish(root, name, "retired-" + batch.name)
    return ready


def checkpoint(root, key, rows):
    os.fsync(root)
    write_index(root, dict(format=1, date=time.time_ns(), checked=False, files=rows), key, prefix="ready-")


def prune(root, snaps, limit, block, key, *, ready=None):
    keep = len(snaps) if ready is not None else retained(snaps, limit, block)
    live = {r["id"] for s in snaps[:keep] for r in s.files.values()}
    if ready is not None:
        live.update(r["id"] for r in ready.values())
    else:
        checkpoints(root, key, None)
    for snap in reversed(snaps[keep:]):
        copier.publish(root, snap.name, "retired-" + snap.name)
    sweep(root, key, live)


def sweep(root, key, live):
    # A cut after retiring a date can leave extra data. Only authenticated old
    # indexes authorize cleanup, and never an object used by a surviving date.
    entries = set(names(root))
    for name in entries:
        if name.startswith("retired-") and INDEX.fullmatch(name[8:]):
            old = read_index(root, name[8:], key, prefix="retired-")
            for row in old.files.values():
                if row["id"] in entries and row["id"] not in live:
                    try:
                        os.unlink(row["id"], dir_fd=root)
                    except FileNotFoundError:
                        pass
            os.fsync(root)
            os.unlink(name, dir_fd=root)
            os.fsync(root)


def account(pack):
    cfg = drives.saved()
    require(cfg.get("key") == pack.key and re.fullmatch(PREFIX + "[a-f0-9]{16}", cfg["vault"]), "drive")
    return cfg["vault"], bytes.fromhex(cfg["auth"])


def pair(pack):
    """Only after explicit approval. Never adopt or modify an existing directory."""
    with pack.pin() as volume:
        pack.disk.room(volume)
        vault = PREFIX + secrets.token_hex(8)
        os.mkdir(vault, 0o700, dir_fd=volume)
        os.fsync(volume)
        pack.match(volume)
        drives.use(pack.key, vault=vault, auth=secrets.token_hex(32),
                   label=pack.disk.path.name, limit=pack.capacity // 10,
                   good=None, last=None, incomplete=False, folders=list(DEFAULT))


def again(pack):
    """An earlier drive goes on with the backups it holds. False when they are gone from it."""
    record = drives.earlier(pack.key)
    if not record or record["vault"] not in vaults(pack):
        return False
    drives.use(pack.key)
    return True


@dataclass
class Rates:
    write: float
    verify: float
    latency: float

    def estimate(self, size, count, checked, recheck=0):
        extra = (size + recheck) / self.verify if checked else 0
        return size / self.write + count * self.latency + extra, extra


def measure(pack, target, size=2 << 20):
    """Small round trip in the approved vault, including flush and direct read."""
    sample = os.urandom(size)
    name = "speed-" + secrets.token_hex(16)
    with os.fdopen(os.memfd_create("probe"), "wb") as src:
        src.write(sample)
        src.flush()
        with file(target, name, pack.disk.mount, True) as dst:
            try:
                start = time.monotonic()
                os.fsync(dst)
                middle = time.monotonic()
                written = copier._drain(copier.write_file(src.fileno(), dst), None)
                flushed = time.monotonic()
                copier._drain(copier.check_file(src.fileno(), dst, written), None)
                end = time.monotonic()
                return Rates(len(sample) / max(flushed - middle, 1e-6),
                             len(sample) / max(end - flushed, 1e-6), middle - start)
            finally:
                if os.path.samestat(os.fstat(dst), os.stat(name, dir_fd=target, follow_symlinks=False)):
                    os.unlink(name, dir_fd=target)
                    os.fsync(target)


@dataclass
class Review:
    pack: drives.Pack
    vault: str
    previous: Snapshot | None
    files: dict
    skipped: list
    rates: Rates
    preference: bool | None
    ready: dict = field(default_factory=dict)
    vault_inode: int = 0
    free: int | None = None
    auth_id: bytes = field(default=b"", repr=False)
    links: dict = field(default_factory=dict)
    large: list = field(default_factory=list)       # folders with too many files for one backup

    def linked(self, groups):
        """Folders in the selection that lead outside it: their files are in no copy."""
        kept = [Path.home() / g for g in groups if g not in self.links]
        return {p: there for p, there in self.links.items()
                if p.split("/")[0] in groups and not any(there.is_relative_to(k) for k in kept)}

    def select(self, groups):
        return {p: st for p, st in self.files.items()
                if (DEFAULT[-1] if p in SETTINGS else p.split("/")[0]) in groups}

    def reusable(self, path, st):
        old = self.previous.files if self.previous else {}
        for row in (old.get(path), self.ready.get(path)):
            if row and row["stamp"] == st:
                return row

    def changes(self, selected):
        return {p: st for p, st in selected.items() if not self.reusable(p, st)}

    def required(self, selected):
        block = self.pack.disk.block
        changed = self.changes(selected)
        data = sum(max(1, -(-v[3] // block)) * block for v in changed.values())
        # Write intent, published index and the batches of completed objects.
        batches = min(len(changed), FIRST_FILES + 1 + len(changed) // BATCH_FILES + data // BATCH_BYTES)
        return (data + 2 * (sum(360 + len(json.dumps(p)) for p in selected) + block)
                + sum(360 + len(json.dumps(p)) for p in changed) + batches * block)


def review(pack, groups, progress=lambda *_: None, rates=None, *, approval=None):
    vault, key = account(pack)
    if approval:
        require(vault == approval.vault and hashlib.sha256(key).digest() == approval.auth_id, "drive")
        # A reconnect continues only the reviewed paths. Do not walk fresh
        # downloads or directories that arrived during the interruption.
        files, skipped, large = {}, approval.skipped, approval.large
        with home(pack) as base:
            for i, path in enumerate(approval.select(groups)):
                if i % 128 == 0:
                    progress("count", i)
                with source(base, path) as src:
                    if src is not None:
                        files[path] = list(stamp(os.fstat(src)))
    else:
        files, skipped, large = scan(pack, groups, progress)
    with pack.pin() as volume, folder(volume, [vault], pack.disk.mount) as root:
        fcntl.flock(root, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rows = history(root, key)
        previous = rows[0] if rows else None
        if approval:
            require(previous == approval.previous, "index")
            if pack.disk.mount == approval.pack.disk.mount:
                require(os.fstat(root).st_ino == approval.vault_inode, "drive")
        ready = checkpoints(root, key, files)
        prune(root, rows, 0, pack.disk.block, key, ready=ready)
        space = os.fstatvfs(volume)
        free = space.f_frsize * space.f_bavail
        if not rates:
            # Leave space for a short retry even on a nearly full drive.
            sample = min(2 << 20, max(pack.disk.block, (free - pack.disk.margin) // 2))
            pack.disk.room(volume, sample)
            rates = measure(pack, root, sample)
        inode = os.fstat(root).st_ino
    return Review(pack, vault, previous, files, skipped, rates, usb.preference(), ready, inode, free,
                  hashlib.sha256(key).digest(), approval.links if approval else links(skipped), large)


def transfer(source, dest, checking, progress):
    # Preserve a content fingerprint even for a sizes-only run. That run never
    # counts as verified. The shared copier alone owns writes, repairs and flushes.
    written = copier._drain(copier.write_file(source, dest), progress)
    fingerprint = hashlib.sha256(written.digests).hexdigest()
    if not checking:
        written = copier.Written(written.source, written.destination, None)
    receipt = copier._drain(copier.check_file(source, dest, written), progress)
    return fingerprint, receipt.repairs


@contextmanager
def source(base, path):
    """Distinguish a disappearing input from a missing file on the drive."""
    parts = path.split("/")
    mount = usb.mount_id(base)
    with ExitStack() as stack:
        try:
            parent = stack.enter_context(folder(base, parts[:-1], mount))
            fd = stack.enter_context(file(parent, parts[-1], mount))
        except (FileNotFoundError, NotADirectoryError):
            fd = None
        except Refused as exc:
            if exc.args != ("link",):
                raise
            fd = None
        yield fd


def reuse(root, row, checked, progress):
    with file(root, row["id"], usb.mount_id(root)) as obj:
        require(os.fstat(obj).st_size == row["stamp"][3], "size")
        if checked:
            require(copier.fingerprint(obj, progress) == row["hash"], "verify")


def save_one(plan, base, volume, root, path, name, checked, progress, busy):
    disk = plan.pack.disk
    for _ in range(3):
        with source(base, path) as src:
            if src is None:
                return None, 0
            st = list(stamp(os.fstat(src)))
            row = plan.reusable(path, st)
            repairs = 0
            created = None
            if row:
                try:
                    reuse(root, row, checked, progress)
                except (FileNotFoundError, Refused) as exc:
                    # A damaged unpublished checkpoint can be replaced with a
                    # fresh object. Never modify or silently repair a dated copy.
                    if row is not plan.ready.get(path) or (isinstance(exc, Refused)
                            and exc.args not in (("verify",), ("size",))):
                        raise
                    row = None
            if not row:
                require(not usb.incompatible("data", st[3], disk.fs), "size")
                disk.room(volume, st[3])
                with file(root, name, disk.mount, True) as dest:
                    try:
                        digest, repairs = transfer(src, dest, checked, progress)
                        row = dict(id=name, stamp=st, hash=digest)
                    except Refused as exc:
                        if exc.args != ("changed",):
                            raise
                    created = os.fstat(dest)
            # An editor can replace the name while the old inode stays open.
            with source(base, path) as current:
                if current is None:
                    return None, 0
                if row and list(stamp(os.fstat(current))) == st:
                    return row, repairs
            if created is not None:
                require(os.path.samestat(created, os.stat(name, dir_fd=root, follow_symlinks=False)), "drive")
                os.unlink(name, dir_fd=root)
    busy.append(path)
    old = plan.previous.files.get(path) if plan.previous else None
    if old:
        reuse(root, old, checked, progress)
    return old, 0


def save(plan, groups, checked, limit, progress=lambda *_: None):
    pack = plan.pack
    vault, key = account(pack)
    require(vault == plan.vault and hashlib.sha256(key).digest() == plan.auth_id, "drive")
    require(0 <= limit <= pack.capacity and type(checked) is bool)
    files = plan.select(groups)
    require(files, "empty")
    require(len(files) <= usb.MAX_ENTRIES, "limit")
    disk = pack.disk
    with pack.pin() as volume, folder(volume, [vault], disk.mount) as root, home(pack) as base:
        fcntl.flock(root, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(os.fstat(root).st_ino == plan.vault_inode, "drive")
        previous = history(root, key)
        require((previous[0] if previous else None) == plan.previous, "index")
        disk.room(volume, plan.required(files))
        require(usb.preference() is plan.preference, "preference")
        drives.remember(incomplete=True, folders=list(groups), limit=limit)
        rows, busy, batch = {}, [], {}
        repairs = copied = written = buffered = 0
        # Even an unchanged file can need a new object by the time we reach it.
        pending = {p: dict(id=secrets.token_hex(16), stamp=st, hash="0" * 64) for p, st in files.items()}
        write_index(root, dict(format=1, date=time.time_ns(), checked=False, files=pending),
                    key, prefix="retired-")
        progress("start", len(plan.changes(files)))
        try:
            for path in files:
                name = pending[path]["id"]
                row, count = save_one(plan, base, volume, root, path, name, checked,
                                      lambda event: progress(path, event), busy)
                if not row:
                    continue
                rows[path] = row
                repairs += count
                if row["id"] == name:
                    batch[path] = row
                    copied += 1
                    buffered += row["stamp"][3]
                    written += row["stamp"][3]
                    if copied <= FIRST_FILES or len(batch) >= BATCH_FILES or buffered >= BATCH_BYTES:
                        checkpoint(root, key, batch)
                        batch, buffered = {}, 0
                progress("file", path)
        except (InterruptedError, Refused) as exc:
            if batch and (isinstance(exc, InterruptedError) or exc.args == ("stop",)):
                pack.match(volume)
                checkpoint(root, key, batch)
            raise
        if batch:
            checkpoint(root, key, batch)
        # Omit a file removed after its turn. Later edits and new paths belong
        # to the next date. Never relabel saved bytes with a newer stamp.
        for path in list(rows):
            with source(base, path) as src:
                if src is None:
                    del rows[path]
        progress("flush", len(rows))
        with pack.pin() as current, folder(current, [vault], disk.mount) as again:
            require(os.path.samestat(os.fstat(again), os.fstat(root)) and account(pack) == (vault, key), "drive")
            current_dates = history(root, key)
            require((current_dates[0] if current_dates else None) == plan.previous, "index")
            if not rows:
                # No restorable date. Keep every earlier date even at a zero limit.
                prune(root, current_dates, 0, disk.block, key, ready={})
                return Snapshot("", 0, False, {}, 0, busy=busy), repairs
            date = time.time_ns()
            require(not previous or date > previous[0].date, "clock")
            name = write_index(root, dict(format=1, date=date, checked=checked, files=rows), key)
            latest = read_index(root, name, key)
            progress("published", date)
            pack.match(current)
            prune(root, [latest, *current_dates], limit, disk.block, key)
            pack.match(current)
            drives.remember(incomplete=False, last=date, **({"good": date} if checked else {}))
            if checked != (plan.preference is not False):
                copy_checks.save(copy_checks.KEY, checked, expected=plan.preference)
            return replace(latest, busy=busy, copied=copied, written=written), repairs


def destination(snap):
    return "Recovered " + time.strftime("%Y-%m-%d", time.localtime(snap.date / 1e9))


def location(base, path, row, trusted):
    """An unpaired archive cannot seed hidden configuration or project hooks."""
    parts = path.split("/")
    if not trusted and any(p.startswith(".") for p in parts):
        return "Separate copy"
    try:
        with folder(base, parts[:-1], usb.mount_id(base)) as parent:
            info = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
        return "Newer on this PC" if info.st_mtime_ns > row["stamp"][4] else "Still here"
    except FileNotFoundError:
        return "Deleted or moved"
    except (OSError, Refused):
        return "Separate copy"


def auth(pack, vault):
    cfg = drives.saved()
    for record in (cfg if cfg.get("key") == pack.key else {}, cfg.get("past", {}).get(pack.key, {})):
        if record.get("vault") == vault and re.fullmatch(PREFIX + "[a-f0-9]{16}", vault):
            return bytes.fromhex(record["auth"])


@dataclass(frozen=True)
class Kept:
    """What deleting the backups on an earlier drive would take away."""
    vault: str
    dates: tuple
    size: int
    only: int  # files that are in these backups and no longer on this computer


def kept(pack):
    record = drives.earlier(pack.key)
    require(record, "drive")
    if record["vault"] not in vaults(pack):
        drives.forget(pack.key)     # Someone already deleted the folder.
        return None
    snaps = indexes(pack, record["vault"], auth(pack, record["vault"]))
    size = sum(s.size for s in snaps) + sum({r["id"]: r["stamp"][3] for s in snaps for r in s.files.values()}.values())
    with home(pack) as base:
        paths = {p: r for s in snaps for p, r in s.files.items()}
        only = sum(location(base, p, r, True) == "Deleted or moved" for p, r in paths.items())
    return Kept(record["vault"], tuple(s.date for s in snaps), size, only)


def erase(pack, progress=lambda *_: None):
    """Only on a drive that was let go, only what this computer signed, oldest date first.

    A stop or a pulled cable between two dates leaves the later ones whole. Returns how many
    other files kept the folder from going too."""
    record = drives.earlier(pack.key)
    require(record and drives.saved().get("key") != pack.key, "drive")
    vault = record["vault"]
    key = auth(pack, vault)
    with pack.pin() as volume:
        with folder(volume, [vault], pack.disk.mount) as root:
            fcntl.flock(root, fcntl.LOCK_EX | fcntl.LOCK_NB)
            snaps = history(root, key)
            checkpoints(root, key, None)  # A backup that never finished has signed records of its own.
            uses = Counter(r["id"] for s in snaps for r in s.files.values())
            for i, snap in enumerate(reversed(snaps)):
                progress("date", (i + 1, len(snaps), snap.date))
                pack.match(volume)
                uses.subtract(r["id"] for r in snap.files.values())
                copier.publish(root, snap.name, "retired-" + snap.name)
                sweep(root, key, {ident for ident, n in uses.items() if n})
            progress("last", None)
            sweep(root, key, ())
            for name in names(root):
                if re.fullmatch("(?:pending|speed)-[0-9a-f]{32}", name):
                    os.unlink(name, dir_fd=root)
            os.fsync(root)
            left = len(names(root))
        pack.match(volume)
        if not left:
            os.rmdir(vault, dir_fd=volume)
            os.fsync(volume)
    drives.forget(pack.key)
    return left


def recovery_name(base, snap):
    for i in range(1, 1000):
        name = destination(snap) + (f" ({i})" if i > 1 else "")
        try:
            os.stat(name, dir_fd=base, follow_symlinks=False)
        except FileNotFoundError:
            return name
    raise Refused("full")


def restore(pack, vault, snapshot, paths, checked, progress=lambda *_: None, original=None, target=None):
    """Verify privately. Publish each missing file no-replace, divert conflicts to a new tree."""
    require(re.fullmatch(PREFIX + "[a-f0-9]{16}", vault) and paths and set(paths) <= snapshot.files.keys())
    key = auth(pack, vault)
    with pack.pin() as volume, folder(volume, [vault], pack.disk.mount) as root, home(pack) as base, ExitStack() as stack:
        fcntl.flock(root, fcntl.LOCK_SH | fcntl.LOCK_NB)
        require(read_index(root, snapshot.name, key) == snapshot, "index")
        space = os.fstatvfs(base)
        require(space.f_bavail * space.f_frsize > sum(snapshot.files[p]["stamp"][3] for p in paths), "full")
        mount = usb.mount_id(base)
        recovered, results = None, []
        for path in paths:
            row = snapshot.files[path]
            parts = path.split("/")
            missing = (original is None or path in original) and location(base, path, row, key) == "Deleted or moved"
            if not missing and recovered is None:
                target = target or recovery_name(base, snapshot)
                require(re.fullmatch(re.escape(destination(snapshot)) + r"( \([0-9]{1,3}\))?", target))
                os.mkdir(target, 0o700, dir_fd=base)
                os.fsync(base)
                recovered = stack.enter_context(folder(base, [target], mount))
            with folder(base if missing else recovered, parts[:-1], mount, True) as parent:
                temp = ".recover-" + secrets.token_hex(16)
                with file(root, row["id"], pack.disk.mount) as src, file(parent, temp, mount, True) as dst:
                    try:
                        require(os.fstat(src).st_size == row["stamp"][3], "size")
                        digest, _ = transfer(src, dst, checked, lambda event: progress(path, event))
                        require(digest == row["hash"], "corrupt")
                        os.fchmod(dst, row["stamp"][2] & 0o700)
                        os.utime(dst, ns=(time.time_ns(), row["stamp"][4]))
                        os.fsync(dst)
                        pack.disk.check(volume)
                        with folder(base if missing else recovered, parts[:-1], mount) as again:
                            require(os.path.samestat(os.fstat(again), os.fstat(parent)))
                        require(os.path.samestat(os.stat(temp, dir_fd=parent, follow_symlinks=False), os.fstat(dst)))
                        copier.publish(parent, temp, parts[-1])
                    except Exception:
                        try:
                            if os.path.samestat(os.stat(temp, dir_fd=parent, follow_symlinks=False), os.fstat(dst)):
                                os.unlink(temp, dir_fd=parent)
                        except FileNotFoundError:
                            pass
                        raise
                results.append(Path.home() / ("" if missing else target) / path)
            progress("file", path)
        pack.match(volume)
        return results


def restore_rates(pack, vault, snap):
    """Read a bounded sample from this drive and time a private write back in Home."""
    row = max(snap.files.values(), key=lambda r: r["stamp"][3])
    with pack.pin() as volume, folder(volume, [vault], pack.disk.mount) as root, home(pack) as base:
        with file(root, row["id"], pack.disk.mount) as src:
            start = time.monotonic()
            data = os.pread(src, 2 << 20, 0) or bytes(65536)
        with os.fdopen(os.memfd_create("sample"), "wb") as sample:
            sample.write(data)
            sample.flush()
            fd = os.open(".", os.O_TMPFILE | os.O_RDWR, 0o600, dir_fd=base)
            try:
                before = time.monotonic()
                os.fsync(fd)
                latency = time.monotonic() - before
                written = copier._drain(copier.write_file(sample.fileno(), fd), None)
                middle = time.monotonic()
                copier._drain(copier.check_file(sample.fileno(), fd, written), None)
                end = time.monotonic()
            finally:
                os.close(fd)
    return Rates(len(data) / max(middle - start, 1e-6), len(data) / max(end - middle, 1e-6), latency)


PAUSED = ("The drive came out or stopped responding. Reconnect the same drive. "
          "Your backup will continue when it’s back. Keep this window open.")


def interrupted(error):
    return ((isinstance(error, OSError) and error.errno in {errno.EIO, errno.ENODEV, errno.ENXIO})
            or (isinstance(error, Refused) and error.args == ("drive",)))


def resume(plan, groups, checked, limit, progress):
    """Rebuild the exact approval on a newly pinned mount. No switch to another device."""
    pack = drives.known(drives.available(), plan.pack.key)
    require(pack and pack.disk.writable, "drive")
    again = review(pack, groups, progress, plan.rates, approval=plan)
    require(again.preference is plan.preference, "preference")
    return save(again, groups, checked, limit, progress)
