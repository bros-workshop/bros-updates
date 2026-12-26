"""Small, user-private records. Only a real file of this user can be read."""
import json
import os
from pathlib import Path
import stat
import tempfile


def write(path, record, *, durable=False):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, prefix=".progress-", delete=False) as out:
        part = Path(out.name)
        try:
            json.dump(record, out, allow_nan=False, separators=(",", ":"))
            if durable:
                out.flush()
                os.fsync(out.fileno())
            out.close()
            part.replace(path)
        finally:
            part.unlink(missing_ok=True)
    if durable:
        parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)


def read(path, limit=16384):
    for attempt in range(2):
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(fd)
            # A worker may have replaced the receipt between open and fstat.
            # Reopen the name once and apply every check to the new file.
            if not attempt and info.st_nlink == 0:
                continue
            # Still 0: the swap is under way, and Btrfs drops the old file's link before the name moves on.
            # A worker paused right there can take a while, and the old file is whole.
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077
                    or info.st_nlink > 1 or info.st_size > limit):
                raise ValueError("private record")
            record = json.loads(handle.read(limit + 1))
            if not isinstance(record, dict):
                raise ValueError("private record")
            return record
