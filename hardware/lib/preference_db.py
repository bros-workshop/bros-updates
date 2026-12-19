"""Private, per-user Hardware settings. A public or linked file is never a preference store."""
import os
from pathlib import Path
import sqlite3
import stat


def open_settings(folder: Path, name: str):
    if name not in ("docks.sqlite", "buttons.sqlite"):
        raise ValueError("Unknown settings store")
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("Use a private settings directory.")
    path = folder / name
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_nlink != 1):
            raise PermissionError("Use a private hardware settings file.")
    finally:
        os.close(fd)
    return sqlite3.connect(path, timeout=2, isolation_level=None)
