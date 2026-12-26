"""Read Stable release bundles from mounted removable block devices."""
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import errno
import re
import stat
import subprocess

from fixed_release_trust import directory


MOUNTINFO = Path("/proc/self/mountinfo")
BLOCK_DEVICES = Path("/sys/dev/block")
# A sanity ceiling, not a product limit: the largest file FAT32 can hold. It
# is separate from the root verifier's own cap so each can move on its own.
DRIVE_BUNDLE_CEILING = 4 * 1024**3 - 1
# Indexing writes about one more copy of the bundle, so ask for two copies and
# a margin on the disk that holds the update state.
SPACE_MARGIN = 256 * 1024**2
MOUNT_ESCAPE = re.compile(r"\\([0-7]{3})")
TAG_LINE = re.compile(rb"([0-9a-f]{40}) refs/tags/(v[0-9.]+)\n")


class MediaError(Exception):
    """A named removable update could not be read or authenticated."""


@dataclass(frozen=True)
class Bundle:
    volume: int
    mount: int
    name: str
    tag: str


def index_timeout(size):
    """300 seconds plus one second per MiB, so a slow stick is not a size cap."""
    return 300 + -(-size // 2**20)


def free_bytes(path):
    stats = os.statvfs(path)
    return stats.f_bavail * stats.f_frsize


def space_message(size):
    start = "There isn't enough free space on this computer to read the update from the drive."
    if not size:
        return f"{start} Free up some space and try again."
    return f"{start} Free up about {-(-(2 * size + SPACE_MARGIN) // 10**9)} GB and try again."


def require_space(state, size):
    if free_bytes(state) < 2 * size + SPACE_MARGIN:
        raise MediaError(space_message(size))


def unescape_mount(value):
    return MOUNT_ESCAPE.sub(lambda match: chr(int(match[1], 8)), value)


def removable(device):
    # A partition inherits its disk's removable bit and bus. USB SATA/NVMe
    # bridges often report a fixed disk (removable=0).
    try:
        device = (BLOCK_DEVICES / device).resolve(strict=True)
    except OSError:
        return False
    return any((node / "removable").is_file() and (node / "removable").read_text().strip() == "1"
               or (node / "subsystem").resolve().as_posix() == "/sys/bus/usb"
               for node in (device, *device.parents))


def mounts():
    for line in MOUNTINFO.read_text(errors="surrogateescape").split("\n"):
        before, separator, after = line.partition(" - ")
        fields, filesystem = before.split(" "), after.split(" ")
        if not separator or len(fields) < 6 or len(filesystem) < 3 or fields[4] == "/":
            continue
        if fields[3] != "/" and filesystem[0] != "btrfs":
            continue
        device = fields[2]
        if filesystem[0] == "btrfs" and device.startswith("0:"):
            # Btrfs reports an anonymous filesystem device in mountinfo.
            # Its kernel-reported source identifies the block device instead.
            source = Path(unescape_mount(filesystem[1]))
            if not source.is_relative_to("/dev") or ".." in source.parts:
                continue
            try:
                info = source.stat()
            except OSError:
                continue
            if not stat.S_ISBLK(info.st_mode):
                continue
            device = f"{os.major(info.st_rdev)}:{os.minor(info.st_rdev)}"
        try:
            if removable(device):
                yield int(fields[0]), Path(unescape_mount(fields[4]))
        except OSError:
            # A device may disappear while sysfs is being read.
            continue


def mount_id(fd):
    with open(f"/proc/self/fdinfo/{fd}", encoding="ascii") as info:
        for line in info:
            if line.startswith("mnt_id:"):
                return int(line.split()[1])
    raise MediaError("BrOS could not identify the mounted update volume.")


@contextmanager
def newest_bundles(release_version, minimum, *, requested=None):
    newest, found = minimum, []
    with ExitStack() as pinned:
        for mount, path in mounts():
            with ExitStack() as trial:
                volume = None
                try:
                    volume = trial.enter_context(directory(path))
                    if mount_id(volume) != mount:
                        continue
                    with os.scandir(volume) as entries:
                        for entry in entries:
                            if not (entry.name.startswith("BrOS-") and entry.name.endswith(".bundle")):
                                continue
                            tag = entry.name.removeprefix("BrOS-").removesuffix(".bundle")
                            if requested is not None and tag != requested:
                                continue
                            version = release_version(tag)
                            if not version or version < newest:
                                continue
                            if version > newest:
                                newest = version
                                found.clear()
                                pinned.close()
                            found.append(Bundle(volume, mount, entry.name, tag))
                except OSError:
                    # Keep names already seen so a disconnect cannot turn a
                    # recognized update into a fallback to the network.
                    pass
                if found and found[-1].volume == volume:
                    pinned.callback(trial.pop_all().close)
        yield found


@contextmanager
def regular_file(bundle, name, limit):
    fd = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=bundle.volume)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_size <= 0 or mount_id(fd) != bundle.mount:
            raise MediaError(f"{name} must be a regular file on the update volume.")
        if before.st_size > limit:
            raise MediaError(f"{name} is larger than BrOS can read from an update drive.")
        with open(f"/proc/self/fd/{fd}", "rb") as stream:
            yield stream, before.st_size
        after = os.fstat(fd)
        if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise MediaError(f"{name} changed while BrOS was reading it.")
    finally:
        os.close(fd)


def import_bundle(bundle, reader, ref, state=None):
    """Index a drive bundle. `state` is a directory on the disk Git writes to."""
    size = 0
    try:
        with regular_file(bundle, bundle.name, DRIVE_BUNDLE_CEILING) as (stream, size):
            if stream.readline(64) != b"# v2 git bundle\n":
                raise MediaError("Use a self-contained version 2 Git bundle.")
            tag = TAG_LINE.fullmatch(stream.readline(256))
            if not tag or tag[2].decode() != bundle.tag or stream.readline(2) != b"\n":
                raise MediaError(f"The bundle must contain only refs/tags/{bundle.tag}, with no prerequisites.")
            oid = tag[1].decode()
            offset = stream.tell()
            if size - offset < 32:  # Pack header and SHA-1 trailer.
                raise MediaError("The update file is missing its Git pack.")
            if state is not None:
                require_space(state, size)
            # Discard Python's read-ahead before passing the pinned descriptor
            # to Git at the first byte of the pack.
            os.lseek(stream.fileno(), offset, os.SEEK_SET)
            result = reader("index-pack", "--stdin", "--strict", "--threads=1",
                            f"--max-input-size={size - offset}", stdin=stream,
                            timeout=index_timeout(size))
            if (not re.fullmatch(r"pack\t[0-9a-f]{40}\n", result.stdout)
                    or os.lseek(stream.fileno(), 0, os.SEEK_CUR) != size):
                raise MediaError("The bundle contains data outside its Git pack.")
        reader("update-ref", ref, oid)
    except OSError as exc:
        if exc.errno == errno.ENOSPC:
            raise MediaError(space_message(size)) from exc
        raise MediaError("BrOS couldn't read the update file. Check that the drive is connected and try again.") from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaError("Reading the update drive took too long. Try again, or use the usual online update.") from exc
    except subprocess.SubprocessError as exc:
        if "no space left on device" in (getattr(exc, "stderr", None) or "").lower():
            raise MediaError(space_message(size)) from exc
        raise MediaError("Git couldn't read a complete, valid pack from the update drive.") from exc
    return oid
