"""One per-user preference and the last observed rate per local volume. Standard library only."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import pwd
import stat
import sys
import tempfile

KEY = "check_every_file"
DEFAULTS = {KEY: True}
_ANY = object()


class Conflict(ValueError):
    pass


def config_file():
    base = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    return Path(os.getenv("HYPRBRO_CONFIG") or base / "hyprbro") / "bigbro.json"


def _rates():
    base = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state")
    return Path(os.getenv("HYPRBRO_STATE") or base / "hyprbro") / "file-check-speeds.json"


def _read(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return {}
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 16384:
            raise ValueError("file checks")
        try:
            fields = json.loads(handle.read(16385))
        except RecursionError as error:
            raise ValueError("file checks") from error
    if not isinstance(fields, dict):
        raise ValueError("file checks")
    return fields


def _fence(path):
    sandbox = os.getenv("HYPRBRO_TEST_SANDBOX")
    if os.getenv("HYPRBRO_NO_LIVE") == "1" or sandbox:
        real = Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()
        if path.resolve().is_relative_to(real) and not (sandbox and path.resolve().is_relative_to(Path(sandbox).resolve())):
            raise PermissionError("test fence")


@contextmanager
def _edit(path):
    _fence(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path.with_suffix(".lock"), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "rb") as lock:
        fcntl.flock(fd, fcntl.LOCK_EX)
        fields = _read(path)
        yield fields
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, prefix=".checks-", delete=False) as output:
            temp = Path(output.name)
            try:
                json.dump(fields, output, allow_nan=False)
                output.write("\n")
                output.flush()
                os.fsync(output.fileno())
                output.close()
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
        parent = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)


def _value(fields, key):
    if key != KEY or key in fields and type(fields[key]) is not bool:
        raise ValueError(KEY)
    return fields.get(key)


def explicit(key=KEY):
    return _value(_read(config_file()), key)


def enabled():
    """Only an explicit Off can skip the direct read."""
    return explicit() is not False


def save(key, value, *, expected=_ANY):
    if type(value) is not bool:
        raise ValueError(KEY)
    with _edit(config_file()) as fields:
        if _value(fields, key) is not expected and expected is not _ANY:
            raise Conflict(KEY)
        fields[key] = value


def reset(key=KEY, *, expected=_ANY):
    with _edit(config_file()) as fields:
        if _value(fields, key) is not expected and expected is not _ANY:
            raise Conflict(KEY)
        fields.pop(key, None)


def drive_key(fd):
    """Hash a pinned volume's UUID with the disk serial where available. Never key by mount name."""
    device = os.fstat(fd).st_dev
    try:
        uuid = next(entry.name for entry in Path("/dev/disk/by-uuid").iterdir()
                    if entry.is_symlink() and entry.exists() and entry.stat().st_rdev == device)
    except (StopIteration, OSError):
        return None
    serial = ""
    try:
        node = Path(f"/sys/dev/block/{os.major(device)}:{os.minor(device)}").resolve(strict=True)
        disk = node.parent if (node / "partition").exists() else node
        for parent in (disk, *disk.parents):
            if parent == Path("/sys"):
                break
            if (parent / "serial").is_file():
                serial = (parent / "serial").read_text().strip()
                break
    except (OSError, UnicodeError):
        pass
    return hashlib.sha256(os.fsencode(uuid + "\n" + serial)).hexdigest()


def _rate(value):
    return type(value) in (int, float) and 0 < value <= 1 << 40 and math.isfinite(value)


def last_rate(key):
    """Bytes per second. An unknown drive or stale estimate never blocks a copy."""
    if key:
        try:
            rate = _read(_rates()).get(key)
            if _rate(rate):
                return rate
        except (OSError, ValueError):
            pass
    return None


def remember_rate(key, rate):
    if not key or not _rate(rate):
        return
    try:
        with _edit(_rates()) as entries:
            entries.pop(key, None)
            entries[key] = round(rate, 3)
            while len(entries) > 32:
                del entries[next(iter(entries))]
    except (ValueError, OSError):
        pass


def main(args):
    try:
        if args in (["get"], ["get", KEY]):
            value = enabled()
            print(json.dumps({KEY: value} if len(args) == 1 else value))
        elif args in (["unset"], ["unset", KEY]):
            reset()
        elif len(args) == 3 and args[:2] == ["set", KEY] and args[2] in ("true", "false", "on", "off"):
            save(KEY, args[2] in ("true", "on"))
        else:
            return 2
    except (OSError, ValueError):
        print("Could not read or save Check every file.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
