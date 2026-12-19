"""Read-only, on-demand accounting for the filesystem holding Home."""
import ctypes
import heapq
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import time

LOCAL = {"btrfs", "ext2", "ext3", "ext4", "xfs", "f2fs", "tmpfs", "overlay", "zfs", "bcachefs", "ramfs"}
FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK


def mount_info():
    # Check mountpoints before stat or open, including same-device bind mounts.
    found = {}
    for line in Path("/proc/self/mountinfo").read_text(errors="surrogateescape").splitlines():
        fields, _, info = line.partition(" - ")
        path = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), fields.split()[4])
        found[Path(path)] = (info.split()[0], fields.split()[2], int(fields.split()[0]))
    return found


def mounts():
    return {path: info[0] for path, info in mount_info().items()}


def local(home, table):
    return next((table[p] in LOCAL for p in (home, *home.parents) if p in table), False)


def identity(st):
    return st.st_dev, st.st_ino


def volume(path, table):
    return next(p for p in (path, *path.parents) if p in table)


def sources(home, info):
    """Independent roots only. Btrfs subvolumes have distinct st_dev values."""
    origin = info[volume(home, info)][:2]
    for path in map(Path, ("/var/cache/pacman/pkg", "/usr", "/opt", "/var/lib", "/etc")):
        mount = volume(path, info)
        if (info[mount][:2] == origin and not home.is_relative_to(path)
                and not path.is_relative_to(home)):
            yield path, info[mount][2]


def check_mount(fd, expected):
    # A drive can be replaced between reading mountinfo and opening its root.
    for line in Path(f"/proc/self/fdinfo/{fd}").read_text().splitlines():
        if line.startswith("mnt_id:") and int(line.split()[1]) == expected:
            return
    raise OSError


def directory(path):
    """Pin each component without following even an intermediate link."""
    fd = os.open("/", FLAGS)
    try:
        for part in path.parts[1:]:
            child = os.open(part, FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except OSError:
        os.close(fd)
        raise


# Linux openat2: reject a mount inserted after reading mountinfo, including bind mounts.
_libc = ctypes.CDLL(None, use_errno=True)
_how = (ctypes.c_uint64 * 3)(FLAGS, 0, 1)  # RESOLVE_NO_XDEV


def descend(fd, name, expected):
    child = _libc.syscall(437, fd, os.fsencode(name), _how, ctypes.sizeof(_how))
    if child < 0:
        raise OSError(ctypes.get_errno(), "Cannot enter directory")
    try:
        if identity(os.fstat(child)) != tuple(expected):
            raise OSError
        return child
    except OSError:
        os.close(child)
        raise


def pinned(home, chain, table, mount_id=None):
    if not local(home, table):
        raise OSError
    fd = directory(home)
    try:
        if mount_id is not None:
            check_mount(fd, mount_id)
        if chain and identity(os.fstat(fd)) != tuple(chain[0][1]):
            raise OSError
        for name, expected in chain[1:]:
            home /= name
            if home in table:
                raise OSError
            child = descend(fd, name, expected)
            os.close(fd)
            fd = child
        return fd
    except OSError:
        os.close(fd)
        raise


class Counter:
    """Keep only hard-link identities, the current level and the active directory stack."""
    def __init__(self, info):
        self.info = info
        self.table = {path: record[0] for path, record in info.items()}
        self.links = set()
        self.files = self.skipped = self.total = self.direct = 0
        self.rows = {}
        self.outside = {}
        self.next_update = time.monotonic() + .12

    def report(self, done=False):
        rows = heapq.nlargest(48, self.rows.values(), key=lambda row: row[2])
        print(json.dumps(dict(root=self.root, shared=self.shared, rows=rows, total=self.total, direct=self.direct,
                              files=self.files, skipped=self.skipped, outside=self.outside, done=done)),
              flush=True)
        self.next_update = time.monotonic() + .22

    def walk(self, root, path, outside=None):
        dev = os.fstat(root).st_dev
        # Only compare full paths along branches containing another mount.
        barriers = {}
        for mount in self.table:
            if mount != path and mount.is_relative_to(path):
                node = barriers
                for part in mount.relative_to(path).parts:
                    node = node.setdefault(part, {})
        stack = [(root, os.scandir(root), barriers, outside)]
        while stack:
            fd, entries, blocked, group = stack[-1]
            try:
                item = next(entries, None)
            except OSError:
                self.skipped += 1
                item = None
            if item is None:
                entries.close()
                stack.pop()
                if stack:
                    os.close(fd)
                continue
            if time.monotonic() >= self.next_update:
                self.report()
            name = item.name
            below = blocked.get(name) if blocked else None
            if below == {}:
                continue
            try:
                st = item.stat(follow_symlinks=False)
                if st.st_dev != dev or stat.S_ISLNK(st.st_mode):
                    continue
                row = group
                if stat.S_ISDIR(st.st_mode):
                    if row is None:
                        row = [name, identity(st), 0]
                        self.rows[name] = row
                    child = descend(fd, name, identity(st))
                    try:
                        stack.append((child, os.scandir(child), below, row))
                    except OSError:
                        os.close(child)
                        raise
                elif stat.S_ISREG(st.st_mode):
                    if st.st_nlink > 1:
                        if identity(st) in self.links:
                            continue
                        self.links.add(identity(st))
                    if outside is None:
                        self.files += 1
                else:
                    continue
                amount = st.st_blocks * 512
                if outside is None:
                    self.total += amount
                if row is None:
                    self.direct += amount
                else:
                    row[2] += amount
            except OSError:
                self.skipped += 1
                if group is None and name in self.rows:
                    del self.rows[name]

    def run(self, home, chain, system):
        origin = self.info[volume(home, self.info)]
        self.shared = origin[0] in ("btrfs", "zfs")
        fd = pinned(home, chain, self.table, origin[2])
        try:
            info = os.fstat(fd)
            self.root = identity(info)
            self.total = self.direct = info.st_blocks * 512
            self.walk(fd, home.joinpath(*(name for name, _ in chain[1:])))
        finally:
            os.close(fd)
        if system:
            self.report()
            for path, mount_id in sources(home, self.info):
                key = "packages" if path.name == "pkg" else "system"
                row = self.outside.setdefault(key, [False, False, 0])
                before = self.skipped
                try:
                    fd = directory(path)
                    try:
                        check_mount(fd, mount_id)
                        row[0] = True
                        row[2] += os.fstat(fd).st_blocks * 512
                        self.walk(fd, path, row)
                    finally:
                        os.close(fd)
                except FileNotFoundError:
                    if key == "packages":
                        row[0] = True
                except OSError:
                    self.skipped += 1
                row[1] |= self.skipped != before
        self.report(True)


class Survey:
    """A pipe, never a cache file. Each drill-down counts just that directory."""
    def __init__(self, home, chain=(), *, system=True):
        self.home = Path(home)
        self.chain = list(chain)
        self.path = self.home.joinpath(*(name for name, _ in chain[1:]))
        self.rows = []
        self.outside = {}
        self.files = self.skipped = self.total = self.direct = 0
        self.done = self.shared = False
        self.pending = b""
        self.worker = subprocess.Popen([sys.executable, "-ISB", __file__, str(os.getpid())],
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL, bufsize=0)
        try:
            self.worker.stdin.write(json.dumps([str(home), chain, system and len(chain) <= 1]).encode())
            self.worker.stdin.close()
            os.set_blocking(self.worker.stdout.fileno(), False)
        except OSError:
            self.close()
            raise

    def advance(self):
        if self.done:
            return
        block = self.worker.stdout.read()
        if block == b"":
            raise OSError
        if not block:
            return
        *lines, self.pending = (self.pending + block).split(b"\n")
        if lines:
            data = json.loads(lines[-1])
            if not self.chain:
                self.chain = [("", data["root"])]
            self.shared = data["shared"]
            self.rows = data["rows"]
            self.outside = data["outside"]
            self.files, self.skipped = data["files"], data["skipped"]
            self.total, self.direct = data["total"], data["direct"]
            self.done = data["done"]
            if self.done:
                self.close()

    def close(self):
        if self.worker.poll() is None:
            self.worker.kill()
        self.worker.wait()
        self.worker.stdin.close()
        self.worker.stdout.close()

    def show(self):
        if not self.chain:
            raise OSError
        info = mount_info()
        table = {path: record[0] for path, record in info.items()}
        os.close(pinned(self.home, self.chain, table, info[volume(self.home, table)][2]))
        return show_uri(self.path.as_uri())


def show_uri(uri, *, select=False):
    # Only a freshly rechecked local item reaches FileManager1. No file association or typed path.
    if not uri.startswith("file:///"):
        raise OSError
    result = subprocess.run(
        ["/usr/bin/busctl", "--user", "--timeout=2s", "call", "org.freedesktop.FileManager1",
         "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1",
         "ShowItems" if select else "ShowFolders", "ass", "1", uri, ""],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
    return result.returncode == 0


if __name__ == "__main__":
    # Also stop on abrupt session death, even while the pipe isn't being written.
    if _libc.prctl(1, signal.SIGKILL, 0, 0, 0) or os.getppid() != int(sys.argv[1]):
        sys.exit(1)
    os.nice(10)
    home, chain, system = json.load(sys.stdin)
    Counter(mount_info()).run(Path(home), chain, system)
