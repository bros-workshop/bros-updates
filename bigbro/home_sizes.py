"""Read-only, on-demand accounting for Home or one selected local mount."""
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
AUDIT_FS = (LOCAL - {"tmpfs", "overlay", "ramfs"}) | {"vfat", "exfat", "ntfs", "ntfs3", "iso9660", "udf"}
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
_metadata = (ctypes.c_uint64 * 3)(os.O_PATH | os.O_NOFOLLOW, 0, 1)


def descend(fd, name, expected):
    child = _libc.syscall(437, fd, os.fsencode(name), _how, ctypes.sizeof(_how))
    if child < 0:
        raise OSError(ctypes.get_errno(), "Cannot enter directory")
    try:
        st = os.fstat(child)
        if identity(st) != tuple(expected[:2]) or (len(expected) == 3 and st.st_ctime_ns != expected[2]):
            raise OSError
        return child
    except OSError:
        os.close(child)
        raise


def pinned(home, chain, table, mount_id=None, *, audit=False):
    if not (table.get(home) in AUDIT_FS if audit else local(home, table)):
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


def check_disk(sequence):
    disk, expected = sequence
    if (Path("/sys/class/block") / disk / "diskseq").read_text().strip() != expected:
        raise OSError("Disk changed")


def file_identity(st):
    return (*identity(st), st.st_ctime_ns, st.st_mtime_ns, st.st_size)


def check_file(root, path, stamp, ancestors):
    """Verify a worker-observed relative path. Never open the leaf for I/O."""
    *parents, name = path.split("/")
    if len(parents) != len(ancestors) or any(p in ("", ".", "..") for p in (*parents, name)):
        raise OSError
    here = os.dup(root)
    try:
        for parent, ino in zip(parents, ancestors):
            child = descend(here, parent, (stamp[0], ino))
            os.close(here)
            here = child
        leaf = _libc.syscall(437, here, os.fsencode(name), _metadata, ctypes.sizeof(_metadata))
        if leaf < 0:
            raise OSError
        try:
            st = os.fstat(leaf)
            if (not stat.S_ISREG(st.st_mode) or file_identity(st) != tuple(stamp)
                    or not os.access(name, os.R_OK, dir_fd=here, effective_ids=True, follow_symlinks=False)
                    or file_identity(os.stat(name, dir_fd=here, follow_symlinks=False)) != tuple(stamp)):
                raise OSError
        finally:
            os.close(leaf)
    finally:
        os.close(here)


def boundaries(root, info):
    # Keep mount paths out of the report.
    import hashlib
    below = sorted((str(path), record) for path, record in info.items() if path.is_relative_to(root))
    return hashlib.sha256(json.dumps(below).encode()).hexdigest()


class Counter:
    """Keep only hard-link identities, the current level and the active directory stack."""
    def __init__(self, info, audit=None, sequence=None):
        self.audit = audit
        self.sequence = sequence
        self.largest = []
        self.link_bytes = self.barriers = 0
        self.info = info
        self.table = {path: record[0] for path, record in info.items()}
        self.links = set()
        self.files = self.skipped = self.total = self.direct = 0
        self.rows = {}
        self.outside = {}
        self.next_update = time.monotonic() + .04

    def validate(self, info):
        if info.get(self.home) != tuple(self.audit):
            raise OSError("Mount changed")
        # A replug can reuse both the device number and mount path.
        if self.sequence:
            check_disk(self.sequence)

    def reuse(self, fd, previous):
        # Validate only the visible paths. Descendant totals remain a dated snapshot.
        if (not self.sequence or previous["sequence"] != self.sequence or previous["origin"] != self.audit
                or previous["root"] != list(self.root) or previous["changed"] != self.changed
                or previous["mounts"] != boundaries(self.path, self.info)
                or time.clock_gettime(time.CLOCK_BOOTTIME) - previous["finished"] > 300):
            return False
        try:
            for name, stamp, _ in previous["rows"]:
                child = descend(fd, name, stamp)
                try:
                    if not os.access(".", os.X_OK, dir_fd=child, effective_ids=True):
                        return False
                finally:
                    os.close(child)
            for _, path, _, stamp, ancestors in previous["largest"]:
                check_file(fd, path, stamp, ancestors)
        except OSError:
            return False
        current = mount_info()
        self.validate(current)
        return boundaries(self.path, current) == previous["mounts"] and os.fstat(fd).st_ctime_ns == self.changed

    def report(self, done=False):
        if self.audit:
            self.validate(mount_info())
        rows = heapq.nlargest(48, self.rows.values(), key=lambda row: row[2])
        data = dict(root=self.root, shared=self.shared, rows=rows, total=self.total, direct=self.direct,
                    files=self.files, skipped=self.skipped, outside=self.outside, done=done,
                    largest=sorted(self.largest, reverse=True), linked=self.link_bytes, barriers=self.barriers)
        if (done and self.audit and self.sequence and self.files >= 5000
                and sum(row[1].count("/") for row in self.largest) <= 512):
            data.update(finished=time.clock_gettime(time.CLOCK_BOOTTIME), origin=self.audit,
                        stamp=time.strftime("%-I:%M:%S %p"),
                        sequence=self.sequence, changed=self.changed, mounts=boundaries(self.path, self.info))
        print(json.dumps(data), flush=True)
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
        branch = []
        ancestors = []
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
                    branch.pop()
                    ancestors.pop()
                    os.close(fd)
                continue
            if time.monotonic() >= self.next_update:
                self.report()
            name = item.name
            below = blocked.get(name) if blocked else None
            if below == {} or self.audit and name in {".ssh", ".gnupg", ".pki"}:
                self.barriers += 1
                continue
            try:
                st = item.stat(follow_symlinks=False)
                if st.st_dev != dev:
                    self.barriers += 1
                    continue
                if stat.S_ISLNK(st.st_mode):
                    continue
                row = group
                if stat.S_ISDIR(st.st_mode):
                    if row is None:
                        stamp = (*identity(st), st.st_ctime_ns) if self.audit else identity(st)
                        row = [name, stamp, 0]
                        self.rows[name] = row
                    child = descend(fd, name, identity(st))
                    try:
                        stack.append((child, os.scandir(child), below, row))
                        branch.append(name)
                        ancestors.append(st.st_ino)
                    except OSError:
                        os.close(child)
                        raise
                elif stat.S_ISREG(st.st_mode):
                    if st.st_nlink > 1:
                        if identity(st) in self.links:
                            continue
                        self.links.add(identity(st))
                        self.link_bytes += st.st_blocks * 512
                    if self.audit:
                        amount = st.st_blocks * 512
                        if len(self.largest) < 48 or amount > self.largest[0][0]:
                            entry = (amount, "/".join((*branch, name)), st.st_nlink,
                                     file_identity(st), tuple(ancestors))
                            if len(self.largest) < 48:
                                heapq.heappush(self.largest, entry)
                            else:
                                heapq.heapreplace(self.largest, entry)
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

    def run(self, home, chain, system, previous=None):
        self.home = home
        if self.audit:
            self.validate(self.info)
        origin = self.info[volume(home, self.info)]
        self.shared = origin[0] in ("btrfs", "zfs")
        fd = pinned(home, chain, self.table, origin[2], audit=bool(self.audit))
        try:
            info = os.fstat(fd)
            self.root = identity(info)
            self.path = home.joinpath(*(name for name, _ in chain[1:]))
            self.changed = info.st_ctime_ns
            if self.audit and not os.access(".", os.R_OK | os.X_OK, dir_fd=fd, effective_ids=True):
                raise PermissionError
            if previous and self.audit and self.reuse(fd, previous):
                print('{"restored":true}', flush=True)
                return
            self.total = self.direct = info.st_blocks * 512
            self.walk(fd, self.path)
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
    def __init__(self, home, chain=(), *, system=True, audit=None, sequence=None, previous=None):
        self.audit = tuple(audit) if audit else None
        self.sequence = sequence
        self.proofs = []
        self.previous = previous
        self.snapshot = self.restored = None
        self.largest = []
        self.linked = self.barriers = 0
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
            request = json.dumps([str(home), chain, system and len(chain) <= 1, audit, sequence,
                                  json.loads(previous) if previous else None]).encode()
            # FileIO may write only part of a long chain.
            while request:
                request = request[self.worker.stdin.write(request):]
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
            if data.get("restored"):
                self.snapshot = self.previous
                data = json.loads(self.snapshot)
                self.restored = data["stamp"]
            elif data.get("finished") and len(lines[-1]) <= 65536:
                self.snapshot = lines[-1]
            self.previous = None
            if not self.chain:
                self.chain = [("", data["root"])]
            self.shared = data["shared"]
            self.rows = data["rows"]
            # Require the original change time when entering a row from the snapshot.
            # Once the worker has verified it, allow an explicit Refresh after new writes.
            if not self.restored:
                for row in self.rows:
                    row[1] = row[1][:2]
            if len(self.chain[-1][1]) == 3:
                name, stamp = self.chain[-1]
                self.chain[-1] = (name, stamp[:2])
            self.outside = data["outside"]
            self.largest = [entry[:3] for entry in data["largest"]]
            if data["done"] and self.audit:
                self.proofs = [entry[3:] for entry in data["largest"]]
            self.linked, self.barriers = data["linked"], data["barriers"]
            self.files, self.skipped = data["files"], data["skipped"]
            self.total, self.direct = data["total"], data["direct"]
            self.done = data["done"]
            if self.done:
                self.close()

    def close(self):
        self.previous = None
        if self.worker.poll() is None:
            self.worker.kill()
        try:
            self.worker.wait(timeout=.15)
        except subprocess.TimeoutExpired:
            # Don't block the instrument on a disk waiting for I/O in the kernel.
            pass
        self.worker.stdin.close()
        self.worker.stdout.close()

    def reveal(self, index, peers):
        if not self.done or not self.sequence or not self.audit or not 0 <= index < len(self.proofs):
            raise OSError
        # Reopen just the selected path, even for a previously validated Back result.
        info = mount_info()
        if info.get(self.home) != self.audit:
            raise OSError
        for sequence in (*peers, self.sequence):
            check_disk(sequence)
        table = {path: record[0] for path, record in info.items()}
        fd = pinned(self.home, self.chain, table, self.audit[2], audit=True)
        try:
            if self.restored:
                if not self.snapshot:
                    raise OSError
                report = json.loads(self.snapshot)
                if (time.clock_gettime(time.CLOCK_BOOTTIME) - report["finished"] > 300
                        or os.fstat(fd).st_ctime_ns != report["changed"]
                        or boundaries(self.path, info) != report["mounts"]):
                    raise OSError
            name = self.largest[index][1]
            uri = (self.path / name).as_uri()
            check_file(fd, name, *self.proofs[index])
            try:
                return show_uri(uri, select=True)
            except (OSError, subprocess.TimeoutExpired):
                return False
        finally:
            os.close(fd)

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
    home, chain, system, audit, sequence, previous = json.load(sys.stdin)
    Counter(mount_info(), audit, sequence).run(Path(home), chain, system and not audit, previous)
