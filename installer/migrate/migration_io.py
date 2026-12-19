"""Durable records, locking and path checks shared by installer migrations."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile


def require(condition, message):
    if not condition:
        raise ValueError(message)


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def key(data):
    return hashlib.sha256(canonical(data)).hexdigest()


def json_file(path):
    with open(path, "rb") as stream:
        return json.load(stream)


def relpath(value):
    path = Path(value)
    require(not path.is_absolute() and ".." not in path.parts, "Invalid relative migration path.")
    return path


def checked(root, relative, *, missing=False):
    """Reject symlinks in every component, including the final path."""
    for part in relpath(relative).parts:
        root /= part
        try:
            mode = root.lstat().st_mode
        except FileNotFoundError:
            if missing:
                continue
            raise
        require(not stat.S_ISLNK(mode), f"A migration path is a symbolic link: {root}")
    return root


def free(path):
    stats = os.statvfs(path)
    return stats.f_bavail * stats.f_frsize


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_file(path, contents, *, owner=None):
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".write-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(contents)
            if owner:
                os.fchown(stream.fileno(), *owner)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        sync_dir(path.parent)
    finally:
        Path(temp).unlink(missing_ok=True)


def assert_private(path):
    info = path.stat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid() and not info.st_mode & 0o077,
            f"Migration work directory must be private: {path}")


def lock(path):
    stream = os.fdopen(os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600), "r+")
    try:
        require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), "Invalid migration lock.")
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BaseException:
        stream.close()
        raise
    return stream
