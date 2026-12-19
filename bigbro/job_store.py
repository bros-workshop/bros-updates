"""Private receipts for approved jobs. A record can report work, never launch or restart it."""
from contextlib import contextmanager
import fcntl
import hashlib
import os
from pathlib import Path
import re
import secrets
import stat
import time

from lingo import env
from private_json import read as _read, write as _write

ID = re.compile(r"[0-9a-f]{24}")
LIVE = {"waiting", "running"}
FINISHED = {"done", "failed", "stopped"}
KEEP = 12


def _lock(path, *, exclusive=True):
    fd = os.open(path, os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_RDWR, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
            raise ValueError("job lock")
        fcntl.flock(fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        return fd
    except BaseException:
        os.close(fd)
        raise


def _held(path):
    try:
        fd = _lock(path)
    except BlockingIOError:
        return True
    os.close(fd)
    return False


class Store:
    def __init__(self):
        self.path = env.state_dir() / "bigbro/jobs"
        runtime = os.getenv("XDG_RUNTIME_DIR")
        self.run = Path(runtime) / "bigbro-jobs" if runtime else self.path / "run"
        self.window = None

    def prepare(self):
        for path in (self.path, self.run):
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
            metadata = path.lstat()
            if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
                raise PermissionError("private job directory")

    def open(self):
        if self.window is None:
            self.prepare()
            self.window = _lock(self.run / "window", exclusive=False)

    def close(self):
        if self.window is not None:
            os.close(self.window)
            self.window = None

    def visible(self):
        return _held(self.run / "window")

    def create(self, kind, label, needs, details):
        self.prepare()
        self.trim()
        ident = secrets.token_hex(12)
        row = dict(id=ident, kind=kind, label=label, needs=list(needs), order=time.monotonic_ns(),
                   state="waiting", details=details, started=time.time())
        fd = _lock(self.run / (ident + ".active"))
        try:
            self.save(row)
            return row, fd
        except BaseException:
            os.close(fd)
            raise

    def save(self, row):
        ident = row["id"]
        if not ID.fullmatch(ident):
            raise ValueError("job")
        _write(self.path / (ident + ".json"), row, durable=True)

    def progress(self, ident, progress):
        _write(self.run / (ident + ".progress"), progress)

    def read(self, ident):
        if not isinstance(ident, str) or not ID.fullmatch(ident):
            return None
        try:
            path = self.path / (ident + ".json")
            row = _read(path)
            if row.get("id") != ident:
                return None
            if row.get("state") in LIVE and not _held(self.run / (ident + ".active")):
                # The worker may have published the receipt between the read and lock check.
                row = _read(path)
                if row.get("id") == ident and row.get("state") in LIVE:
                    row = dict(row, state="stopped", reason="lost", ended=time.time())
                    self.save(row)
            if (row["id"] != ident or row["state"] not in LIVE | FINISHED or type(row["order"]) is not int
                    or type(row["started"]) not in (float, int) or not isinstance(row["label"], str)
                    or type(row.get("ended", 0)) not in (float, int)
                    or not isinstance(row["kind"], str) or not isinstance(row.get("reason", ""), str)
                    or not isinstance(row["details"], dict) or not isinstance(row["needs"], list)
                    or not all(isinstance(name, str) for name in row["needs"])):
                return None
            if row["state"] in LIVE:
                try:
                    row["progress"] = _read(self.run / (ident + ".progress"))
                except (OSError, ValueError):
                    pass
            return row
        except (KeyError, OSError, TypeError, ValueError, RecursionError):
            return None

    def rows(self):
        return sorted((job for path in self.path.glob("*.json") if (job := self.read(path.stem))),
                      key=lambda row: row["started"], reverse=True)

    def trim(self):
        finished = [row for row in self.rows() if row["state"] in FINISHED]
        for row in finished[KEEP - 1:]:
            ident = row["id"]
            (self.path / (ident + ".json")).unlink(missing_ok=True)
            (self.path / (ident + ".seen")).unlink(missing_ok=True)
            for ext in (".active", ".progress", ".stop"):
                (self.run / (ident + ext)).unlink(missing_ok=True)

    def stop(self, ident):
        row = self.read(ident)
        if row and row["state"] in LIVE:
            _write(self.run / (ident + ".stop"), {})
            return True
        return False

    def stopped(self, ident):
        return (self.run / (ident + ".stop")).exists()

    def unread(self, row):
        return not (self.path / (row["id"] + ".seen")).exists()

    def seen(self, row):
        _write(self.path / (row["id"] + ".seen"), {})

    @contextmanager
    def turn(self, row):
        """Acquire shared resources in one order. Earlier requests get first refusal."""
        ident = row["id"]
        needs = set(row["needs"])
        taken = []
        try:
            while not self.stopped(ident):
                ahead = any(other["state"] in LIVE and (other["order"], other["id"]) < (row["order"], ident)
                            and needs.intersection(other["needs"]) for other in self.rows())
                if not ahead:
                    try:
                        for resource in sorted(needs):
                            name = hashlib.sha256(resource.encode()).hexdigest()
                            taken.append(_lock(self.run / ("using-" + name)))
                    except BlockingIOError:
                        while taken:
                            os.close(taken.pop())
                    else:
                        yield not self.stopped(ident)
                        return
                time.sleep(.2)
            yield False
        finally:
            while taken:
                os.close(taken.pop())
