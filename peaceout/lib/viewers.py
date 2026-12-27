"""Single-file viewers. Only the file the viewer actually holds open can come back.

Never replay argv, parse a title, or put a filename in a shell, compositor request or log.
An inherited descriptor pins the checked file even if a removable drive goes away during startup.
"""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import stat
import subprocess

PDF, FILM = "org.pwmt.zathura", "mpv"
PROGRAMS = {PDF: "/usr/bin/zathura", FILM: "/usr/bin/mpv"}
FORMATS = {".mp4": "mov", ".m4v": "mov", ".mov": "mov", ".webm": "matroska", ".mkv": "matroska", ".avi": "avi"}
LOCAL = {"btrfs", "ext2", "ext3", "ext4", "xfs", "f2fs", "vfat", "exfat", "ntfs3", "bcachefs", "zfs", "iso9660", "udf"}


def local(path):
    """Check the mount before touching the path. Don't wake a network share or automounter."""
    mounts = {}
    for line in Path("/proc/self/mountinfo").read_text(errors="surrogateescape").splitlines():
        before, _, after = line.partition(" - ")
        point = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), before.split()[4])
        mounts[point] = after.partition(" ")[0]
    for parent in (path, *path.parents):
        if str(parent) in mounts:
            return mounts[str(parent)] in LOCAL
    return False


def kind(app, path):
    ext = path.suffix.lower()
    if app == PDF:
        return "pdf" if ext == ".pdf" else None
    return FORMATS.get(ext) if app == FILM else None


@contextmanager
def checked(app, name):
    """No redirects, devices, pipes, playlists or network protocols, including in a hand-edited record."""
    if not isinstance(name, str) or not name.isprintable() or not name.startswith("/") or name.startswith("//"):
        raise ValueError("Invalid path")
    path = Path(name)
    fmt = kind(app, path)
    if not fmt or ".." in path.parts or str(path) != name or not local(path):
        raise ValueError("Unsupported file")
    # Walk without following links. Inspect the final inode before opening it for I/O.
    fd = os.open("/", os.O_PATH)
    try:
        for part in path.parts[1:]:
            child = os.open(part, os.O_PATH | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Not a regular file")
        with open(f"/proc/self/fd/{fd}", "rb", buffering=0) as source:
            head = os.pread(source.fileno(), 16, 0)
            if not {"pdf": head.startswith(b"%PDF-"), "matroska": head.startswith(b"\x1aE\xdf\xa3"),
                    "mov": head[4:8] in (b"ftyp", b"moov", b"mdat", b"wide"),
                    "avi": head.startswith(b"RIFF") and head[8:12] == b"AVI "}[fmt]:
                raise ValueError("Unexpected file contents")
            yield source.fileno(), fmt, [os.fstatvfs(fd).f_fsid, info.st_ino, info.st_size, info.st_mtime_ns]
    finally:
        os.close(fd)


def current(app, pid):
    """Use the live descriptor even after a drag-and-drop. Skip ambiguous windows."""
    proc = Path("/proc")/str(int(pid))
    if str((proc/"exe").readlink()) != PROGRAMS[app]:
        return None
    candidates = {}
    for link in (proc/"fd").iterdir():
        try:
            path = link.readlink()
            if not path.is_absolute() or not kind(app, path):
                continue
            flags = re.search(r"^flags:\s*([0-7]+)", (proc/"fdinfo"/link.name).read_text(), re.M)
            # Ignore output files and our own handoff descriptor (see launch).
            mask = os.O_ACCMODE | os.O_PATH | (os.O_NONBLOCK if app == PDF else 0)
            if flags and int(flags[1], 8) & mask == os.O_RDONLY:
                candidates[path] = link
        except OSError:
            continue
    if len(candidates) != 1:
        return None
    path, link = candidates.popitem()
    with checked(app, str(path)) as (fd, _, identity):
        if os.path.samestat(link.stat(), os.fstat(fd)):
            return {"file": str(path), "identity": identity}
    return None


def pdf_available():
    return any(Path("/usr/lib/zathura").glob("libpdf-*.so"))


def launch(slot):
    app = slot["app"]
    with checked(app, slot.get("file")) as (fd, fmt, identity):
        if identity != slot.get("identity"):
            raise ValueError("File changed")
        if app == PDF:
            if not pdf_available():
                raise ValueError("PDF support is unavailable")
            # /proc/self/fd is treated as stdin by Zathura, which would make a temporary copy.
            # Zathura keeps this handle after changing documents. O_NONBLOCK is inert
            # on a regular file and distinguishes it from the PDF plugin's active copy.
            os.set_blocking(fd, False)
            args = ["--", f"/dev/fd/{fd}"]
        else:
            # Don't let a profile, watch-later record, external reference or playlist override pause.
            args = ["--no-config", "--no-load-scripts", "--no-ytdl", "--no-autoload-files",
                    "--no-access-references", "--no-resume-playback", "--pause=yes", "--title=Film — mpv",
                    "--demuxer=lavf", f"--demuxer-lavf-format={fmt}", "--demuxer-lavf-o=protocol_whitelist=file",
                    "--", f"fdclose://{fd}"]
        return subprocess.Popen([PROGRAMS[app], *args], pass_fds=(fd,), cwd=Path.home(), start_new_session=True,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
