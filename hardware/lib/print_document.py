"""A private, immutable PDF snapshot. Only a confined Poppler sees its contents."""
import fcntl
import os
import re
import stat
import subprocess

LIMIT = 512 * 1024 * 1024
CHUNK = 1024 * 1024


class Refused(ValueError):
    pass


def chunks(fd, size):
    offset = 0
    while offset < size:
        data = os.pread(fd, min(size - offset, CHUNK), offset)
        if not data:
            raise OSError
        yield data
        offset += len(data)


def snapshot(fd):
    copy = None
    try:
        info = os.fstat(fd)
        if info.st_size > LIMIT:
            raise Refused("This document is too big to print at once. Try printing some pages.")
        if not stat.S_ISREG(info.st_mode) or os.pread(fd, 5, 0) != b"%PDF-":
            raise Refused("This document isn’t a PDF. Export it as a PDF and try again.")
        copy = os.memfd_create("print", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
        for data in chunks(fd, info.st_size):
            if os.write(copy, data) != len(data):
                raise OSError
        fcntl.fcntl(copy, fcntl.F_ADD_SEALS, fcntl.F_SEAL_WRITE | fcntl.F_SEAL_SHRINK |
                    fcntl.F_SEAL_GROW | fcntl.F_SEAL_SEAL)
        return copy
    except Exception:
        if copy is not None:
            os.close(copy)
        raise
    finally:
        os.close(fd)


def render(fd, page, count=None):
    # Expose a seekable file inside the private PID namespace. Reading "-" would
    # make Poppler buffer the entire PDF again for each page.
    def run(*args):
        with open(f"/proc/self/fd/{fd}", "rb") as pdf:
            return subprocess.run([
                "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session",
                "--clearenv", "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib",
                "--symlink", "usr/lib", "/lib64", "--ro-bind", "/etc/fonts", "/etc/fonts",
                "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--chdir", "/tmp",
                "/usr/bin/prlimit", "--as=805306368", "--cpu=15", "--", *args, "/proc/self/fd/0"
            ], stdin=pdf, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                check=True, timeout=20).stdout

    if count is None:
        count = int(re.search(rb"(?m)^Pages:\s+([0-9]+)$", run("/usr/bin/pdfinfo"))[1])
    if not 1 <= page <= count <= 10000:
        raise ValueError
    ppm = run("/usr/bin/pdftoppm", "-f", str(page), "-l", str(page), "-singlefile",
              "-scale-to", "960")
    match = re.match(rb"P6\n(\d{1,3}) (\d{1,3})\n255\n", ppm)
    w, h = map(int, match.groups())
    pixels = ppm[match.end():]
    if not 0 < w <= 960 or not 0 < h <= 960 or len(pixels) != w*h*3:
        raise ValueError
    return count, w, h, pixels
