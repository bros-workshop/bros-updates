"""A local, cancelable copy. Never follow a link, replace a path, or remove a file."""
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import stat
import time

from fixed_release_trust import directory
import local_copy
import copy_checks
from local_copy import CHUNK, Refused, stamp
import update_media as media
import home_sizes as home
import words as w

FOLDERS = ("Documents", "Pictures", "Videos", "Music", "Desktop", "Downloads")
DRIVE_FS = {"ext2", "ext3", "ext4", "xfs", "btrfs", "f2fs", "vfat", "exfat", "ntfs3"}
MAX_ENTRIES = 100_000
SLICE = .023


def mount_id(fd):
    try:
        return media.mount_id(fd)
    except media.MediaError as exc:
        raise OSError from exc


def media_root():
    return Path("/run/media") / pwd.getpwuid(os.getuid()).pw_name


def reserve(space):
    # Keep headroom for allocation tables, directory growth and continued use of the drive.
    return max(64 << 20, min(1 << 30, space.f_blocks * space.f_frsize // 50))


def disk_sequence(device):
    """When sysfs exposes it, distinguish a replug even if Linux reuses the device number."""
    node = media.BLOCK_DEVICES / f"{os.major(device)}:{os.minor(device)}"
    try:
        disk = node.resolve(strict=True)
        if (disk / "partition").exists():
            disk = disk.parent
        return int((disk / "diskseq").read_text().strip())
    except (OSError, ValueError):
        return None


@dataclass(frozen=True)
class Drive:
    path: Path
    mount: int
    key: tuple
    fs: str
    block: int
    writable: bool
    margin: int
    sequence: int | None
    free: int = field(compare=False)

    @property
    def id(self):
        return str(self.mount)

    @contextmanager
    def pin(self):
        if self not in drives():
            raise Refused("drive")
        with directory(self.path) as fd:
            self.check(fd)
            yield fd

    def check(self, fd):
        if (mount_id(fd) != self.mount or home.identity(os.fstat(fd)) != self.key
                or disk_sequence(self.key[0]) != self.sequence):
            raise Refused("drive")

    def room(self, fd, required=0):
        self.check(fd)
        space = os.fstatvfs(fd)
        if not self.writable or space.f_flag & os.ST_RDONLY:
            raise Refused("read_only")
        if space.f_frsize * space.f_bavail <= self.margin + required:
            raise Refused("full")


def drives():
    """Only removable volumes mounted by Files. Never create a missing mount point."""
    table = home.mounts()
    result = []
    for mount, path in media.mounts():
        if (path.parent != media_root() or table.get(path) not in DRIVE_FS or
                not path.name.isprintable() or len(path.name) > 64):
            continue
        try:
            with directory(path) as fd:
                if mount_id(fd) != mount:
                    continue
                space = os.fstatvfs(fd)
                can_write = (not space.f_flag & os.ST_RDONLY and
                             os.access(".", os.W_OK | os.X_OK, dir_fd=fd, effective_ids=True))
                key = home.identity(os.fstat(fd))
                result.append(Drive(path, mount, key, table[path], space.f_frsize, can_write,
                                    reserve(space), disk_sequence(key[0]), space.f_bavail * space.f_frsize))
        except OSError:
            continue
    return result


def separate(fd, drive):
    device = os.fstat(fd).st_dev
    return device != drive.key[0] and (not drive.sequence or disk_sequence(device) != drive.sequence)


@contextmanager
def source(folder, drive=None):
    root = Path.home()
    table = home.mounts()
    if folder not in FOLDERS or not home.local(root, table) or root / folder in table:
        raise Refused("source")
    with directory(root) as base:
        fd = os.open(folder, home.FLAGS, dir_fd=base)
        try:
            if mount_id(fd) != mount_id(base) or (drive and not separate(fd, drive)):
                raise Refused("source")
            yield fd
        finally:
            os.close(fd)


def folders():
    for folder in FOLDERS:
        try:
            with source(folder):
                yield folder
        except (OSError, Refused):
            continue


@contextmanager
def child(parent, name, mount):
    """Check type and mount on a pinned inode before opening it for data."""
    pin = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=parent)
    try:
        info = os.fstat(pin)
        if mount_id(pin) != mount or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
            raise Refused("link")
        yield pin, info
    finally:
        os.close(pin)


def publish(parent, old, new):
    for n in range(1, 1000):
        try:
            return local_copy.publish(parent, old, new if n == 1 else f"{new} ({n})")
        except FileExistsError:
            continue
    raise Refused("write")


def incompatible(name, size, fs):
    if fs == "vfat" and size > media.DRIVE_BUNDLE_CEILING:
        return "size"
    if fs in {"vfat", "exfat", "ntfs3"} and (re.search(r'[<>:"\\|?*\x00-\x1f]', name) or name.endswith((" ", "."))):
        return "name"
    return ""


@dataclass(frozen=True)
class Plan:
    ability = "backup.run"
    folder: str
    drive: Drive
    fingerprint: str
    files: int
    size: int
    required: int
    preference: bool | None
    volume_key: str | None
    last_rate: float | None

    @property
    def checking(self):
        return self.preference is not False

    @property
    def check_seconds(self):
        return self.size / self.last_rate if self.last_rate and self.checking else None

    def recheck(self):
        if preference() is not self.preference:
            raise Refused("preference")


def preference():
    try:
        return copy_checks.explicit()
    except (ValueError, OSError) as error:
        raise Refused("preference") from error


@dataclass(frozen=True)
class Receipt:
    drive: Drive
    name: str
    key: tuple
    checked: bool = True
    repairs: int = 0

    def uri(self):
        with self.drive.pin() as parent, child(parent, self.name, self.drive.mount) as (_, info):
            if home.identity(info) != self.key or not stat.S_ISDIR(info.st_mode):
                raise Refused("drive")
        return (self.drive.path / self.name).as_uri()


def walk(root, mount, table, path, relative=()):
    # On Btrfs an already open directory can retain the old upper directory index.
    fd = os.open(".", home.FLAGS, dir_fd=root)
    try:
        yield from entries_at(fd, mount, table, path, relative)
    finally:
        os.close(fd)


def entries_at(root, mount, table, path, relative):
    """Yield open, pinned entries. Closing the iterator releases the entire branch."""
    with os.scandir(root) as entries:
        for item in entries:
            name = item.name
            key = relative + (name,)
            if path / name in table:
                raise Refused("link")
            with child(root, name, mount) as (pin, info):
                yield key, pin, info
                if stat.S_ISDIR(info.st_mode):
                    if len(key) >= 48:
                        raise Refused("limit")
                    yield from walk(pin, mount, table, path / name, key)


@contextmanager
def target(root, key, mount, ids):
    """Walk only the exact directories in the source snapshot or new destination."""
    fd = os.dup(root)
    try:
        for depth, name in enumerate(key, 1):
            inner = os.open(name, home.FLAGS, dir_fd=fd)
            os.close(fd)
            fd = inner
            if home.identity(os.fstat(fd)) != ids[key[:depth]][:2] or mount_id(fd) != mount:
                raise Refused("drive")
        yield fd
    finally:
        os.close(fd)


class Job:
    """A bounded slice of drive work. The caller owns scheduling and cancellation."""
    def __init__(self, folder, drive, plan=None):
        self.folder, self.drive = folder, drive
        if plan is not None:
            if plan.folder != folder or plan.drive != drive or folder not in FOLDERS:
                raise Refused("changed")
            self.name = w.BACKUP_NAME.format(folder=folder, date=datetime.now().date())
            self.partial = w.BACKUP_PART.format(name=self.name, suffix=secrets.token_hex(4))
        self.plan = plan
        self.files = self.size = self.done = self.count = 0
        self.issues = []
        self.repairs = 0
        self.phase_started = None
        self.started = False
        self.step = "recheck" if plan else "count"
        self.iterator = self.run() if plan else self.inspect()

    def advance(self):
        end = time.monotonic() + SLICE
        try:
            while True:
                next(self.iterator)
                if time.monotonic() >= end:
                    return None
        except StopIteration as result:
            return result.value

    def close(self):
        self.iterator.close()

    def rate(self):
        if self.done and self.phase_started is not None:
            elapsed = time.monotonic() - self.phase_started
            if elapsed > 0:
                return self.done / elapsed
        return None

    def estimate(self):
        """Estimate using this copy's pace. Prefer real read speed as soon as verification starts."""
        if self.step in {"write", "verify"} and (rate := self.rate()):
            extra = self.plan.size / rate if self.plan.checking else 0
            left = max(0, self.plan.size - self.done) / rate
            return extra, left + (extra if self.step == "write" else 0)
        return None, None

    def examine(self, root, tree=None):
        current = stamp(os.fstat(root))
        folder = Path.home() / self.folder
        count = 1
        if tree is not None and current != tree[()]:
            raise Refused("changed")
        if tree is None:
            self.tree = {(): current}
            self.required = block = self.drive.block
        for key, _, info in walk(root, mount_id(root), home.mounts(), folder):
            count += 1
            if count > MAX_ENTRIES:
                raise Refused("limit")
            if tree is not None:
                if tree.get(key) != stamp(info):
                    raise Refused("changed")
            else:
                self.tree[key] = stamp(info)
                regular = stat.S_ISREG(info.st_mode)
                size = info.st_size if regular else 0
                reason = incompatible(key[-1], size, self.drive.fs)
                if reason:
                    self.issues.append((reason, "/".join(key)))
                self.files += int(regular)
                self.size += size
                self.required += max(1, -(-size // block)) * block
            yield
        if current != stamp(os.fstat(root)) or (tree is not None and count != len(tree)):
            raise Refused("changed")

    def inspect(self):
        with self.drive.pin() as volume, source(self.folder, self.drive) as root:
            self.drive.room(volume)
            yield from self.examine(root)
            if self.issues:
                raise Refused("format")
            if not self.files:
                raise Refused("empty")
            self.drive.room(volume, self.required)
            key = copy_checks.drive_key(volume)
            return Plan(self.folder, self.drive, (yield from self.fingerprint()), self.files, self.size, self.required,
                        preference(), key, copy_checks.last_rate(key))

    def fingerprint(self):
        # Directory enumeration order can change. Include relative names and every pinned
        # inode stamp, including empty folders, without sending a file list out of the window.
        digest = hashlib.sha256()
        for n, path in enumerate(sorted(self.tree)):
            digest.update(json.dumps((path, self.tree[path]), ensure_ascii=True).encode("ascii"))
            if n % 128 == 127:
                yield
        return digest.hexdigest()

    def consume(self, steps):
        """Expose bounded work between blocks to the caller, including during repairs."""
        before = self.done
        try:
            while True:
                update = next(steps)
                self.step = "repair" if update.repairs else update.phase
                self.done = max(self.done, before + update.done)
                yield
        except StopIteration as result:
            return result.value
        finally:
            steps.close()

    def write(self, pin, parent, name):
        with open(f"/proc/self/fd/{pin}", "rb", buffering=0) as src:
            dst = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=parent)
            try:
                if mount_id(dst) != self.drive.mount:
                    raise Refused("drive")
                steps = local_copy.write_file(src.fileno(), dst, check=self.plan.checking)
                return (yield from self.consume(steps))
            finally:
                os.close(dst)

    def transfer(self, root, dest, leaf):
        original = self.tree
        ids, written = {(): home.identity(os.fstat(dest))}, {}
        self.step = "write"
        self.phase_started = time.monotonic()
        for key, pin, info in walk(root, mount_id(root), home.mounts(), Path.home() / self.folder):
            if original.get(key) != stamp(info):
                raise Refused("changed")
            with target(dest, key[:-1], self.drive.mount, ids) as parent:
                if stat.S_ISDIR(info.st_mode):
                    os.mkdir(key[-1], 0o700, dir_fd=parent)
                    with child(parent, key[-1], self.drive.mount) as (_, new):
                        ids[key] = home.identity(new)
                else:
                    written[key] = yield from self.write(pin, parent, key[-1])
                    ids[key] = written[key].destination[:2]
                    if stamp(os.fstat(pin)) != original[key]:
                        raise Refused("changed")
                    self.count += 1
                os.fsync(parent)
            yield
        if len(ids) != len(original):
            raise Refused("changed")
        self.observed_rate = self.rate()
        self.phase_started = time.monotonic()
        self.step, self.count, self.done = "verify" if self.plan.checking else "sizes", 0, 0
        mount = mount_id(root)
        for key, pin, info in walk(dest, self.drive.mount, home.mounts(), leaf):
            if ids.get(key) != home.identity(info):
                raise Refused("destination")
            if stat.S_ISREG(info.st_mode):
                if info.st_size != original[key][3]:
                    raise Refused("size")
                with target(root, key[:-1], mount, original) as parent, child(parent, key[-1], mount) as (src, _):
                    result = yield from self.consume(local_copy.check_file(src, pin, written.pop(key)))
                self.repairs += result.repairs
                self.count += 1
            del ids[key]
            yield
        if len(ids) != 1 or self.count != self.plan.files:
            raise Refused("destination")
        if self.plan.checking:
            self.observed_rate = self.rate()

    def run(self):
        self.step = "recheck"
        with self.drive.pin() as volume, source(self.folder, self.drive) as root:
            yield from self.examine(root)
            if (self.issues or self.files != self.plan.files or self.size != self.plan.size or
                    self.required != self.plan.required or (yield from self.fingerprint()) != self.plan.fingerprint):
                raise Refused("changed")
            self.drive.room(volume, self.plan.required)
            self.plan.recheck()
            os.mkdir(self.partial, 0o700, dir_fd=volume)
            self.started = True
            dest = os.open(self.partial, home.FLAGS, dir_fd=volume)
            try:
                key = home.identity(os.fstat(dest))
                if mount_id(dest) != self.drive.mount:
                    raise Refused("drive")
                yield from self.transfer(root, dest, self.drive.path / self.partial)
                self.step = "final"
                with source(self.folder, self.drive) as again:
                    yield from self.examine(again, self.tree)
                with self.drive.pin() as now:
                    self.drive.room(now)
                    with child(now, self.partial, self.drive.mount) as (_, info):
                        if home.identity(info) != key:
                            raise Refused("drive")
                    finished = publish(now, self.partial, self.name)
                    receipt = Receipt(self.drive, finished, key, self.plan.checking, self.repairs)
                    receipt.uri()
                    copy_checks.remember_rate(self.plan.volume_key, self.observed_rate)
                    return receipt
            finally:
                os.close(dest)
