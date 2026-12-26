"""Where files from a phone land. A name can't leave the folder, nothing is overwritten and nothing may run."""
import ipaddress
import mimetypes
import os
from pathlib import Path
import re
import secrets
import shutil
import time
import unicodedata

KEEP_FREE = 2 << 30     # the PC keeps at least this much for itself
LONGEST = 180           # bytes of a name, below the 255 a file system takes
PLAIN = re.compile(r"(image|photo|video|trim[.\w-]*|[0-9A-F]{8}(-[0-9A-F]{4}){3}-[0-9A-F]{12}|\d{6,}__?[0-9A-F-]{36})", re.I)


class Full(OSError):
    def __init__(self, missing):
        super().__init__("not enough room")
        self.missing = missing


def folder():
    home = Path.home()
    place = ""
    try:
        config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "user-dirs.dirs"
        found = re.search(r'^XDG_DOWNLOAD_DIR="(.*)"', config.read_text(), re.M)
        place = found[1].replace("$HOME", str(home)) if found else ""
    except OSError:
        pass
    base = Path(place) if place.startswith("/") and Path(place) != home else home / "Downloads"
    return base / "From phone"


def clean(name, when=None, kind=""):
    """The last part of any path, readable, visible, and short enough."""
    name = unicodedata.normalize("NFC", str(name)).replace("\\", "/").rpartition("/")[2]
    # Control and format characters go: a right-to-left mark can make an .exe read like a .jpg.
    name = "".join(c for c in name if unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"))
    name = re.sub(r"\s+", " ", name).strip(" .")
    stem, dot, ending = name.rpartition(".")
    if not dot or not re.fullmatch(r"\w{1,12}", ending):
        stem, ending = name, ""
    if not stem or PLAIN.fullmatch(stem):
        # Pictures taken from the page are all called "image". The time they arrived says more.
        kind = str(kind) or mimetypes.guess_type("x." + ending)[0] or ""
        word = {"video": "Video", "image": "Photo"}.get(kind.partition("/")[0], "File")
        stem = time.strftime(f"{word} %Y-%m-%d %H.%M", time.localtime(when or time.time()))
    ending = "." + ending if ending else ""
    room = LONGEST - len(ending.encode())
    stem = stem.encode()[:room].decode(errors="ignore").rstrip(" .") or "File"
    return stem + ending


def names(name):
    stem, ending = os.path.splitext(name)
    yield name
    for number in range(2, 100000):
        yield f"{stem} {number}{ending}"


def address(text):
    """An address, or ValueError."""
    return ipaddress.IPv4Address(str(text))


class Arrival:
    """One file on its way in. It has no name in the folder until it's whole. Its unfinished file is open only while a piece is
    written, so two thousand photos at once don't hold two thousand files."""

    def __init__(self, place, name, size, when=None, kind=""):
        self.place, self.name, self.size, self.kind = Path(place), clean(name, when, kind), size, kind
        self.have, self.path, self.part, self.live = 0, None, None, True

    def open(self):
        new = os.O_CREAT | os.O_EXCL if not self.part else 0
        if new:
            self.place.mkdir(parents=True, exist_ok=True)
            self.part = self.place / f".{secrets.token_hex(8)}.part"
        return os.open(self.part, os.O_WRONLY | new | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)

    def write(self, at, body):
        """A piece the phone sends twice, because the first answer got lost, counts once."""
        if self.path or at + len(body) <= self.have:
            return self.have
        if not self.live or at != self.have or at + len(body) > self.size:
            raise ValueError("out of place")
        file = self.open()
        try:
            done = 0
            while done < len(body):
                done += os.pwrite(file, body[done:], at + done)
        finally:
            os.close(file)
        self.have += done
        return self.have

    def finish(self):
        if self.path:
            return self.path
        if self.have != self.size:
            raise ValueError("not whole yet")
        file = self.open()
        os.fchmod(file, 0o644)
        os.close(file)
        for name in names(self.name):
            try:
                os.link(self.part, self.place / name, follow_symlinks=False)  # Fails if the name is taken, even just now.
            except FileExistsError:
                continue
            self.path = self.place / name
            break
        self.live = False
        self.part.unlink(missing_ok=True)
        return self.path

    def drop(self):
        self.live = False
        if self.part and not self.path:
            self.part.unlink(missing_ok=True)


def room(place, coming=0):
    """Bytes still welcome in this folder, after what is already on its way."""
    place = Path(place)
    while not place.exists():
        place = place.parent
    return shutil.disk_usage(place).free - KEEP_FREE - coming


def sweep(place):
    """Leftovers of a PC that lost power halfway. Only our own unfinished names, and only old ones."""
    try:
        leftovers = list(os.scandir(place))
    except OSError:
        return
    for item in leftovers:
        if re.fullmatch(r"\.[0-9a-f]{16}\.part", item.name) and item.is_file(follow_symlinks=False):
            if time.time() - item.stat(follow_symlinks=False).st_mtime > 3600:
                os.unlink(item.path)
