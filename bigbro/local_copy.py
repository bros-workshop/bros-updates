"""Checked copies of pinned regular files on Linux. Standard library only.

copy_file leaves both fds open, with offsets intact. The caller owns the mount
checks, an exclusive new destination, publication, recovery and any later move.
Raise from the progress callback to cancel. An exception is never a receipt.

Folder copies can drain write_file for each file, flush the tree, then drain
check_file on the same pinned identities. Both iterators return their result
as StopIteration.value and can be closed between blocks.
"""
from contextlib import closing, contextmanager
import ctypes
from dataclasses import dataclass
import errno
import fcntl
import hashlib
import mmap
import os
import stat

CHUNK = 1 << 20
PASSES = 6


class Refused(Exception):
    """A source, destination, or check failed. The receiver must keep the source."""


def stamp(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@dataclass(frozen=True)
class Progress:
    phase: str
    done: int
    size: int
    passes: int = 0
    repairs: int = 0


@dataclass(frozen=True)
class Receipt:
    source: tuple
    destination: tuple
    size: int
    checked: bool
    passes: int
    repairs: int

    def source_matches(self, fd):
        return stamp(os.fstat(fd)) == self.source

    def destination_matches(self, fd):
        return stamp(os.fstat(fd)) == self.destination


@dataclass(frozen=True)
class Written:
    source: tuple
    destination: tuple
    digests: bytes | None


def _matches(fd, expected, reason):
    if stamp(os.fstat(fd)) != expected:
        raise Refused(reason)


def _block(fd, at, amount):
    data = os.pread(fd, amount, at)
    if len(data) != amount:
        raise Refused("changed")
    return data


def _write(fd, at, data):
    if os.pwrite(fd, data, at) != len(data):
        raise Refused("write")


def write_file(source_fd, destination_fd, *, check=True):
    """Copy once and flush. Keep 32 bytes per MiB for the later direct read."""
    if type(check) is not bool:
        raise ValueError("check")
    src, dst = os.fstat(source_fd), os.fstat(destination_fd)
    if not stat.S_ISREG(src.st_mode):
        raise Refused("source")
    flags = fcntl.fcntl(destination_fd, fcntl.F_GETFL)
    anonymous = dst.st_nlink == 0 and flags & os.O_TMPFILE == os.O_TMPFILE
    if (not stat.S_ISREG(dst.st_mode) or dst.st_size or (dst.st_nlink != 1 and not anonymous)
            or os.path.samestat(src, dst)
            or flags & os.O_APPEND or flags & os.O_ACCMODE == os.O_RDONLY):
        raise Refused("destination")
    before, expected = stamp(src), stamp(dst)
    digests = bytearray()
    for at in range(0, src.st_size, CHUNK):
        data = _block(source_fd, at, min(CHUNK, src.st_size - at))
        if check:
            digests.extend(hashlib.sha256(data).digest())
        _matches(destination_fd, expected, "destination")
        _write(destination_fd, at, data)
        expected = stamp(os.fstat(destination_fd))
        yield Progress("write", at + len(data), src.st_size)
    os.fsync(destination_fd)
    _matches(source_fd, before, "changed")
    _matches(destination_fd, expected, "destination")
    if expected[3] != src.st_size:
        raise Refused("size")
    return Written(before, expected, bytes(digests) if check else None)


@contextmanager
def _reopen(fd, mode):
    # Pinned inode only. Never look up a destination by name for a rewrite.
    opened = os.open(f"/proc/self/fd/{fd}", mode)
    try:
        yield opened
    finally:
        os.close(opened)


def _matches_block(fd, buf, at, amount, digest):
    try:
        n = os.preadv(fd, [buf], at)
    except OSError as error:
        if error.errno == errno.EIO:
            return False
        raise
    return n == amount and hashlib.sha256(memoryview(buf)[:n]).digest() == digest


def _verify(source_fd, destination_fd, written, buf, repair):
    expected = written.destination
    size = written.source[3]
    all_blocks = range(0, size, CHUNK)
    todo = all_blocks
    repairs = 0
    for attempt in range(1, PASSES + 1):
        bad = []
        # A buffered read could agree with the writer's pages on a damaged drive.
        with _reopen(destination_fd, os.O_RDONLY | os.O_DIRECT) as direct:
            for at in todo:
                amount = min(CHUNK, size - at)
                offset = 32 * (at // CHUNK)
                digest = written.digests[offset:offset + 32]
                if not _matches_block(direct, buf, at, amount, digest):
                    bad.append(at)
                yield Progress("verify", at + amount, size, attempt, repairs)
        _matches(source_fd, written.source, "changed")
        _matches(destination_fd, expected, "destination")
        if not bad and todo is all_blocks:
            return Receipt(written.source, expected, size, True, attempt, repairs)
        if not repair or attempt == PASSES:
            raise Refused("verify")
        if bad:
            with _reopen(source_fd, os.O_RDONLY) as src, _reopen(destination_fd, os.O_WRONLY) as dst:
                for at in bad:
                    _matches(src, written.source, "changed")
                    data = _block(src, at, min(CHUNK, size - at))
                    offset = 32 * (at // CHUNK)
                    if hashlib.sha256(data).digest() != written.digests[offset:offset + 32]:
                        raise Refused("changed")
                    _matches(dst, expected, "destination")
                    _write(dst, at, data)
                    expected = stamp(os.fstat(dst))
                    repairs += 1
                    yield Progress("repair", at + len(data), size, attempt, repairs)
                os.fsync(dst)
        # Revisit just the bad blocks first. Only a full, clean pass can succeed.
        todo = bad if bad and len(bad) < len(all_blocks) and attempt + 1 < PASSES else all_blocks
    raise Refused("verify")


def check_file(source_fd, destination_fd, written, *, repair=True):
    """Revalidate both files. With checking off, confirm flushed length only."""
    _matches(source_fd, written.source, "changed")
    _matches(destination_fd, written.destination, "destination")
    size = written.source[3]
    if written.destination[3] != size:
        raise Refused("size")
    if written.digests is None or not size:
        return Receipt(written.source, written.destination, size, written.digests is not None, 0, 0)
    try:
        with mmap.mmap(-1, CHUNK) as buf:
            return (yield from _verify(source_fd, destination_fd, written, buf, repair))
    except OSError as error:
        if error.errno in {errno.EINVAL, errno.EOPNOTSUPP, errno.ENOSYS}:
            raise Refused("unsupported") from error
        raise


def _drain(iterator, progress):
    with closing(iterator):
        while True:
            try:
                update = next(iterator)
            except StopIteration as finished:
                return finished.value
            if progress:
                progress(update)


def copy_file(source_fd, destination_fd, *, check=True, progress=None):
    """Return an immutable Receipt. No success before flush and the requested checks."""
    written = _drain(write_file(source_fd, destination_fd, check=check), progress)
    return _drain(check_file(source_fd, destination_fd, written), progress)


def fingerprint(fd, progress=None):
    """Recheck immutable storage against the digest of write_file's block hashes."""
    before = stamp(os.fstat(fd))
    size = before[3]
    digest = hashlib.sha256()
    with _reopen(fd, os.O_RDONLY | os.O_DIRECT) as direct, mmap.mmap(-1, CHUNK) as buf:
        for at in range(0, size, CHUNK):
            n = os.preadv(direct, [buf], at)
            if n != min(CHUNK, size - at):
                raise Refused("verify")
            digest.update(hashlib.sha256(memoryview(buf)[:n]).digest())
            if progress:
                progress(Progress("verify", at + n, size))
    _matches(fd, before, "destination")
    return digest.hexdigest()


def compare_file(source_fd, destination_fd, *, check=True, progress=None):
    """Recover a published copy. Never repair a file someone can already edit."""
    source = stamp(os.fstat(source_fd))
    destination = stamp(os.fstat(destination_fd))
    digests = None
    if check:
        size = source[3]
        digests = b"".join(hashlib.sha256(_block(source_fd, at, min(CHUNK, size - at))).digest()
                           for at in range(0, size, CHUNK))
    written = Written(source, destination, digests)
    return _drain(check_file(source_fd, destination_fd, written, repair=False), progress)


def publish(parent_fd, temporary, final):
    """Atomically name a completed file or folder without replacing anything. Flush its parent."""
    for part in (temporary, final):
        if not isinstance(part, str) or part in {"", ".", ".."} or "/" in part or "\x00" in part:
            raise ValueError("filename")
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    if rename(parent_fd, os.fsencode(temporary), parent_fd, os.fsencode(final), 1):
        raise OSError(ctypes.get_errno(), "renameat2")
    os.fsync(parent_fd)
    return final
