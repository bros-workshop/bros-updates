"""Private local ticket storage and the versioned bundle shared with delivery."""
import base64
import ctypes
import errno
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import io
import json
import os
from pathlib import Path
import re
import struct
import tempfile
import uuid
import zipfile
import zlib

MAX_BYTES = 6 * 1024 * 1024
MAX_IMAGES = 3
MAX_DESCRIPTION = 6000
MAX_DIAGNOSTICS = 40 * 1024
CATEGORIES = {"general": "Something else", "steam": "Steam", "nvidia": "NVIDIA",
              "update": "BrOS update", "service": "Desktop service"}
ID_PATTERN = re.compile(r"BR-[A-F0-9]{32}")
PNG = b"\x89PNG\r\n\x1a\n"


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def png_header(data):
    if len(data) < 33 or data[:16] != PNG + b"\x00\x00\x00\x0dIHDR":
        raise ValueError("The screenshot is not a PNG.")
    width, height = struct.unpack_from(">II", data, 16)
    if not (0 < width <= 10000 and 0 < height <= 10000 and width * height <= 35_000_000):
        raise ValueError("The screenshot is too large. Try a smaller region.")
    return width, height


def validate_png(data):
    """Accept only the metadata-free 8-bit RGB format produced by the composer."""
    width, height = png_header(data)
    if data[24:29] != b"\x08\x02\x00\x00\x00":
        raise ValueError("Unsupported screenshot encoding.")
    offset = 8
    pieces = []
    while offset + 12 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, offset)
        end = offset + 8 + length
        if end + 4 > len(data):
            break
        if zlib.crc32(data[offset + 4:end]) != struct.unpack_from(">I", data, end)[0]:
            break
        if kind == b"IHDR" and offset == 8:
            pass
        elif kind == b"IDAT":
            pieces.append(data[offset + 8:end])
        elif kind == b"IEND" and not length and end + 4 == len(data) and pieces:
            stride = width * 3 + 1
            if width > 1920 or height > 1920:
                break
            expected = stride * height
            try:
                decoder = zlib.decompressobj()
                pixels = decoder.decompress(b"".join(pieces), expected + 1)
            except zlib.error:
                break
            if (len(pixels) == expected and decoder.eof and not decoder.unused_data
                    and max(pixels[::stride]) <= 4):
                return
            break
        else:
            break
        offset = end + 4
    raise ValueError("The screenshot contains unexpected PNG data.")


def snapshot(category, description, name, diagnostics, images, *, ticket_id=None):
    ticket = {
        "version": 1,
        "id": ticket_id or f"BR-{uuid.uuid4().hex.upper()}",
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "category": category,
        "description": description.strip(),
        "name": name.strip(),
        "diagnostics": diagnostics,
        "screenshots": [f"screenshot-{index + 1}.png" for index in range(len(images))],
    }
    validate(ticket, images)
    return ticket


def validate(ticket, images):
    if set(ticket) != {"version", "id", "created", "category", "description", "name",
                       "diagnostics", "screenshots"} or type(ticket["version"]) is not int or ticket["version"] != 1:
        raise ValueError("Unknown ticket format.")
    if not isinstance(ticket["id"], str) or not ID_PATTERN.fullmatch(ticket["id"]):
        raise ValueError("Invalid ticket ID.")
    if not isinstance(ticket["category"], str) or ticket["category"] not in CATEGORIES:
        raise ValueError("Choose a problem category.")
    if not isinstance(ticket["created"], str) or not re.fullmatch(
            r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00", ticket["created"], re.ASCII):
        raise ValueError("Invalid ticket date.")
    for key, limit in (("description", MAX_DESCRIPTION), ("name", 160), ("diagnostics", MAX_DIAGNOSTICS)):
        value = ticket[key]
        if (not isinstance(value, str) or len(value.encode()) > limit
                or any(ord(ch) < 32 and ch not in "\n\t" for ch in value)):
            raise ValueError(f"Invalid or oversized {key}.")
    if not ticket["description"].strip():
        raise ValueError("Describe what went wrong.")
    if len(images) > MAX_IMAGES or ticket["screenshots"] != [f"screenshot-{i + 1}.png" for i in range(len(images))]:
        raise ValueError("A ticket can contain up to three screenshots.")
    if len(json_bytes(ticket)) + sum(map(len, images)) > MAX_BYTES:
        raise ValueError("This ticket is over 6 MiB. Remove a screenshot or choose a smaller region.")
    for image in images:
        validate_png(image)


def sync_dir(directory):
    fd = os.open(directory, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_write(path, payload, *, replace=True):
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".br-ticket-")
    staging = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        if replace:
            os.replace(staging, path)
        else:
            # Linux RENAME_NOREPLACE also works for USB filesystems without hard links.
            libc = ctypes.CDLL(None, use_errno=True)
            if libc.renameat2(-100, os.fsencode(staging), -100, os.fsencode(path), 1) != 0:
                error = ctypes.get_errno()
                if error in (errno.EINVAL, errno.ENOSYS, errno.EOPNOTSUPP):
                    raise OSError("This drive does not support safe ticket export.")
                raise OSError(error, os.strerror(error), path)
    finally:
        staging.unlink(missing_ok=True)
    sync_dir(path.parent)


class Store:
    def __init__(self, root=None):
        state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
        if not state.is_absolute():
            state = Path.home() / ".local/state"
        self.root = root or Path(os.environ.get("HYPRBRO_STATE") or state / "hyprbro") / "tickets"

    @contextmanager
    def locked(self):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.root / ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def path(self, ticket_id):
        if not ID_PATTERN.fullmatch(ticket_id):
            raise ValueError("Invalid ticket ID.")
        return self.root / f"{ticket_id}.json"

    def read(self, ticket_id):
        with self.path(ticket_id).open("rb") as handle:
            data = handle.read(2 * MAX_BYTES + 1)
        if len(data) > 2 * MAX_BYTES:
            raise ValueError("Stored ticket is too large.")
        record = json.loads(data)
        if record["ticket"]["id"] != ticket_id:
            raise ValueError("Stored ticket ID does not match its filename.")
        return record

    def write(self, record, *, new=False):
        atomic_write(self.path(record["ticket"]["id"]), json_bytes(record), replace=not new)

    def save(self, ticket, images):
        validate(ticket, images)
        record = {"ticket": ticket, "images": [base64.b64encode(image).decode("ascii") for image in images],
                  "state": "saved", "exported": False}
        with self.locked():
            self.write(record, new=True)
        return record

    def ids(self):
        return sorted((path.stem for path in self.root.glob("BR-*.json") if ID_PATTERN.fullmatch(path.stem)),
                      key=lambda ticket_id: self.path(ticket_id).stat().st_mtime, reverse=True)

    def export(self, ticket_id, directory):
        with self.locked():
            record = self.read(ticket_id)
            ticket, images = unpack(record)
            path = directory / f"{ticket_id}.zip"
            data = io.BytesIO()
            with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("ticket.json", json_bytes(ticket))
                if ticket["diagnostics"]:
                    archive.writestr("diagnostics.txt", ticket["diagnostics"])
                for name, image in zip(ticket["screenshots"], images):
                    archive.writestr(name, image)
            atomic_write(path, data.getvalue(), replace=False)
            record["exported"] = True
            self.write(record)
            return path


def unpack(record):
    images = [base64.b64decode(image, validate=True) for image in record["images"]]
    ticket = record["ticket"]
    validate(ticket, images)
    return ticket, images
