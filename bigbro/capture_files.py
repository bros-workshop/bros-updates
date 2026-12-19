"""BrOS screenshot locations. Only the last recognized saved picture is decoded, on demand."""
from contextlib import contextmanager
from dataclasses import dataclass
import base64
import os
from pathlib import Path
import re
import select
import stat
import subprocess
import sys
import time

# Use the same image library as Top Shelf, outside the long-lived instrument.
# Only an already-open, checked file descriptor crosses this boundary.
if __name__ == "__main__":
    from PIL import Image
    with Image.open(sys.stdin.buffer, formats=["PNG", "JPEG"]) as image:
        if image.width * image.height > 40_000_000 or getattr(image, "is_animated", False):
            sys.exit(2)
        image.thumbnail((864, 468), Image.Resampling.LANCZOS)
        image.convert("RGB").save(sys.stdout.buffer, "PNG")
    sys.exit(0)

import home_sizes


MAX_SIZE = 32 * 1024 * 1024
ERRORS = (OSError, ValueError, subprocess.SubprocessError)


def filename(pattern):
    # Match Top Shelf's timestamp, collision counter and capture mode. An
    # unfamiliar format can still lead to the folder, never an unrelated photo.
    pattern = pattern or "screenshot_%Y%m%d_%H%M%S"
    if (len(pattern) > 100 or any(key not in pattern for key in ("%Y", "%m", "%d")) or
            not re.fullmatch(r"(?:[\w .()-]|%[YmdHMS])+", pattern)):
        return None
    stem = re.sub(r"%[YmdHMS]", lambda m: "[0-9]{4}" if m[0] == "%Y" else "[0-9]{2}", re.escape(pattern))
    return re.compile(stem + r"(?:-[0-9]{1,5})?(?:-(region|window|desktop|annotated))?\.(png|jpg)")


@contextmanager
def opened(path):
    """No directory symlinks, network mounts, device nodes or paths supplied in a sentence."""
    if not path or path.anchor != "/" or ".." in path.parts or not str(path).isprintable():
        raise ValueError
    mounts = home_sizes.mounts()
    current = Path("/")
    fd = os.open(current, home_sizes.FLAGS)
    try:
        for part in path.parts[1:]:
            current /= part
            if not home_sizes.local(current, mounts):
                raise ValueError
            child = os.open(part, home_sizes.FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


@dataclass(frozen=True)
class Folder:
    path: Path
    identity: tuple

    @contextmanager
    def open(self):
        with opened(self.path) as fd:
            if home_sizes.identity(os.fstat(fd)) != self.identity:
                raise ValueError
            yield fd


def folder(path):
    try:
        with opened(path) as fd:
            return Folder(path, home_sizes.identity(os.fstat(fd)))
    except ERRORS:
        return None


def signature(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
            or not 0 < info.st_size <= MAX_SIZE):
        raise ValueError
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size


@dataclass(frozen=True)
class Picture:
    parent: Folder
    name: str
    stamp: tuple

    @property
    def uri(self):
        return (self.parent.path / self.name).as_uri()

    @property
    def mime(self):
        return "image/png" if self.name.endswith(".png") else "image/jpeg"

    @contextmanager
    def open(self):
        with self.parent.open() as root:
            if not home_sizes.local(self.parent.path / self.name, home_sizes.mounts()):
                raise ValueError
            fd = os.open(self.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=root)
            with os.fdopen(fd, "rb", buffering=0) as image:
                if signature(os.fstat(fd)) != self.stamp:
                    raise ValueError
                magic = b"\x89PNG\r\n\x1a\n" if self.mime == "image/png" else b"\xff\xd8\xff"
                if image.read(len(magic)) != magic:
                    raise ValueError
                image.seek(0)
                yield image
                if signature(os.fstat(fd)) != self.stamp:
                    raise ValueError

    def thumbnail(self):
        with self.open() as handle:
            result = subprocess.run([sys.executable, "-IB", __file__], check=True, stdin=handle,
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=3)
        return "data:image/png;base64," + base64.b64encode(result.stdout).decode("ascii")


def latest(folders, capture, pattern):
    """Look at names and metadata in the two configured locations, never recurse."""
    names = filename(pattern)
    if not names:
        return None
    mounts = home_sizes.mounts()
    best = None
    for parent in folders:
        with parent.open() as fd, os.scandir(fd) as entries:
            for index, entry in enumerate(entries):
                if index >= 8192:
                    return None
                match = names.fullmatch(entry.name)
                if not match or not home_sizes.local(parent.path / entry.name, mounts):
                    continue
                if capture == "full" and match[1] not in (None, "desktop") or capture == "region" and match[1] != "region":
                    continue
                try:
                    stamp = signature(entry.stat(follow_symlinks=False))
                except ERRORS:
                    continue
                if best is None or stamp[2] > best.stamp[2]:
                    best = Picture(parent, entry.name, stamp)
    return best


def copy_image(picture, source):
    """Transfer the image, then check the clipboard after Top Shelf takes ownership."""
    with subprocess.Popen(["wl-copy", "--foreground", "--type", picture.mime], stdin=source,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as owner:
        try:
            # Keep this selection alive while the shell takes its copy. Never leave a helper behind.
            owner.wait(timeout=.35)
            return False
        except subprocess.TimeoutExpired:
            owner.terminate()
            try:
                owner.wait(timeout=1)
            except subprocess.TimeoutExpired:
                owner.kill()
                return False
    time.sleep(.08)
    source.seek(0)
    # A different app can take the clipboard between the two calls. Stop at
    # the first difference, including extra bytes. Never buffer a foreign image.
    with subprocess.Popen(["wl-paste", "--no-newline", "--type", picture.mime], stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as reader:
        end = time.monotonic() + 3
        try:
            while (left := end - time.monotonic()) > 0 and select.select([reader.stdout], [], [], left)[0]:
                block = os.read(reader.stdout.fileno(), 65536)
                if not block:
                    return reader.wait(timeout=1) == 0 and source.tell() == picture.stamp[4]
                if block != source.read(len(block)):
                    return False
            return False
        finally:
            if reader.poll() is None:
                reader.kill()
