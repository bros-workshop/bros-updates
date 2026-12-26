"""Show Off verifies the media in the signed desktop tree.

Manifest format, one file per line, sorted by name; blank lines and lines starting with # are skipped:

    <sha256 hex>  <bytes>  <name>

Names are relative POSIX paths (score.opus, spectrum.json).
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import sys
import tempfile
import unicodedata
from pathlib import Path

from . import env

MANIFEST = env.COMP_DIR / "assets.manifest"
HEADER = """\
# Show Off's run-time assets (showoff/lib/showoff/assets.py). One file per line, sorted by name:
#   <sha256 hex>  <bytes>  <name>
# Rewrite it with: showoff/bin/showoff-assets manifest SRC_DIR
"""
_LINE = re.compile(r"([0-9a-f]{64})  (0|[1-9][0-9]{0,15})  (.+)")
_CHUNK = 1 << 20


class Bad(Exception):
    """A manifest or source folder that cannot be accepted. The message is one plain line."""


class _Problem(Exception):
    pass


def _shown(text) -> str:
    """`text` made safe to print inside a one-line message."""
    s = str(text)
    return "".join(c if not unicodedata.category(c).startswith("C") else "?" for c in s)


def _why(e: BaseException) -> str:
    return _shown(getattr(e, "strerror", None) or e or type(e).__name__)


def _name_fault(name: str) -> str:
    """Why `name` is not an acceptable asset name, or "" if it is."""
    if not name:
        return "an empty name"
    if any(unicodedata.category(c).startswith("C") for c in name):
        return "a control character"
    if "\\" in name:
        return "a backslash"
    if name.startswith("/"):
        return "an absolute path"
    parts = name.split("/")
    if "" in parts:
        return "an empty part"
    if "." in parts or ".." in parts:
        return "a . or .. part"
    if name != name.strip():
        return "a leading or trailing space"
    return ""


def root() -> Path:
    v = os.environ.get("HYPRBRO_SHOWOFF_ASSETS", "")
    return Path(v) if v.startswith("/") else env.COMP_DIR / "media"


def manifest(path=None) -> dict[str, tuple[int, str]]:
    """{name: (bytes, sha256)} from showoff/assets.manifest (or `path`)."""
    p = Path(path) if path is not None else MANIFEST
    try:
        text = p.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise Bad(f"{_shown(p)} is not UTF-8 text") from None
    except OSError as e:
        raise Bad(f"{_shown(p)} cannot be read ({_why(e)})") from None
    listed: dict[str, tuple[int, str]] = {}
    for number, line in enumerate(text.split("\n"), 1):
        if not line.strip() or line.startswith("#"):
            continue
        where = f"{_shown(p.name)} line {number}"
        m = _LINE.fullmatch(line)
        if not m:
            raise Bad(f"{where} is not '<sha256>  <bytes>  <name>'")
        digest, size, name = m.groups()
        fault = _name_fault(name)
        if fault:
            raise Bad(f"{where} has {fault} in its name: {_shown(name)}")
        if name in listed:
            raise Bad(f"{where} lists {name} twice")
        listed[name] = (int(size), digest)
    for name in listed:
        parts = name.split("/")
        for i in range(1, len(parts)):
            if "/".join(parts[:i]) in listed:
                raise Bad(f"{_shown(p.name)} lists {'/'.join(parts[:i])} as a file and as a folder")
    return listed


def path(name: str, *, manifest_path=None) -> Path:
    """Where the asset `name` lives. Only manifest names are answered; this does not verify (see check)."""
    if name not in manifest(manifest_path):
        raise Bad(f"{_shown(name)} is not in the asset manifest")
    return root() / name


def _open_asset(base: Path, name: str) -> tuple[int, int]:
    """(fd, size) of the regular file `name` under `base`. No symlink below `base` is followed; `base` itself may
    be one (somebody may keep the assets on another disk)."""
    fd = None
    try:
        fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        parts = name.split("/")
        for i, part in enumerate(parts):
            so_far, last = "/".join(parts[:i + 1]), i == len(parts) - 1
            mode = os.stat(part, dir_fd=fd, follow_symlinks=False).st_mode
            if stat.S_ISLNK(mode):
                raise _Problem(f"{so_far} is a symlink, which is not accepted")
            if last and not stat.S_ISREG(mode):
                raise _Problem(f"{name} is not a regular file")
            if not last and not stat.S_ISDIR(mode):
                raise _Problem(f"{so_far} is not a folder")
            kind = os.O_NONBLOCK if last else os.O_DIRECTORY          # nonblocking: never wait on a swapped-in fifo
            inner = os.open(part, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | kind, dir_fd=fd)
            os.close(fd)
            fd = inner
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise _Problem(f"{name} is not a regular file")
        found, fd = fd, None
        return found, st.st_size
    except FileNotFoundError:
        raise _Problem(f"{name} is missing") from None
    except OSError as e:
        raise _Problem(f"{name} cannot be read ({_why(e)})") from None
    finally:
        if fd is not None:
            os.close(fd)


def _digest(fd: int) -> tuple[int, str]:
    h, n = hashlib.sha256(), 0
    os.lseek(fd, 0, os.SEEK_SET)
    while block := os.read(fd, _CHUNK):
        h.update(block)
        n += len(block)
    return n, h.hexdigest()


def check(names=None, *, deep: bool = True, base=None, manifest_path=None) -> list[str]:
    """What is wrong with the installed assets, one plain line each; [] means good. `names` limits the check to
    those entries (None: all of them); deep=False looks at existence, kind and size only. `base` is the folder to
    look in (None: root()). Raises Bad if the manifest itself is unusable."""
    listed = manifest(manifest_path)
    base = root() if base is None else Path(base)
    if isinstance(names, str):
        names = [names]
    problems = []
    for name in (listed if names is None else names):
        if name not in listed:
            problems.append(f"{_shown(name)} is not in the asset manifest")
            continue
        size, digest = listed[name]
        try:
            fd, have = _open_asset(base, name)
        except _Problem as e:
            problems.append(str(e))
            continue
        try:
            if have != size:
                problems.append(f"{name} is {have} bytes, the manifest says {size}")
            elif deep and _digest(fd) != (size, digest):
                problems.append(f"{name} does not match the manifest (sha256)")
        except OSError as e:
            problems.append(f"{name} cannot be read ({_why(e)})")
        finally:
            os.close(fd)
    return problems


def _tree(src: Path) -> list[str]:
    """Every file under `src` as a sorted relative name. Symlinks and anything else unusual are refused."""
    found: list[str] = []

    def walk(folder: Path, prefix: str):
        with os.scandir(folder) as entries:
            for entry in entries:
                name = prefix + entry.name
                if entry.is_symlink():
                    raise Bad(f"{_shown(name)} is a symlink, which is not accepted")
                if entry.is_dir(follow_symlinks=False):
                    walk(Path(entry.path), name + "/")
                elif entry.is_file(follow_symlinks=False):
                    fault = _name_fault(name)
                    if fault:
                        raise Bad(f"a file name has {fault}: {_shown(name)}")
                    found.append(name)
                else:
                    raise Bad(f"{_shown(name)} is not a regular file")

    if not src.is_dir():
        raise Bad(f"{_shown(src)} is not a folder")
    try:
        walk(src, "")
    except OSError as e:
        raise Bad(f"{_shown(e.filename or src)} cannot be read ({_why(e)})") from None
    return sorted(found)


def _inside(file: Path, folder: Path) -> bool:
    return file.resolve().is_relative_to(folder.resolve())


def _temp_beside(target: Path) -> tuple[int, Path]:
    fd, name = tempfile.mkstemp(prefix=f".{target.name[:40]}.", suffix=".part", dir=target.parent)
    return fd, Path(name)


def write_manifest(src_dir, out_path) -> None:
    """Write the manifest of every regular file under `src_dir` to `out_path`."""
    src, out = Path(src_dir), Path(out_path)
    names = _tree(src)
    if _inside(out, src):
        raise Bad("the manifest cannot be written inside the folder it lists")
    lines = [HEADER]
    for name in names:
        try:
            fd, _ = _open_asset(src, name)
        except _Problem as e:
            raise Bad(str(e)) from None
        try:
            size, digest = _digest(fd)
        finally:
            os.close(fd)
        lines.append(f"{digest}  {size}  {name}\n")
    fd, temp = _temp_beside(out)
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchmod(f.fileno(), 0o644)
            f.write("".join(lines).encode("utf-8"))
        os.replace(temp, out)
    finally:
        temp.unlink(missing_ok=True)


USAGE = """usage: showoff-assets manifest SRC_DIR   rewrite the file list
       showoff-assets check [DEST]       verify the listed media"""


def main(argv: list[str]) -> int:
    if argv in (["-h"], ["--help"], ["help"]):
        print(USAGE)
        return 0
    verb, rest = (argv[0], argv[1:]) if argv else ("", [])
    counts = {"manifest": (1,), "check": (0, 1)}
    if verb not in counts or len(rest) not in counts[verb] or not all(rest):
        print(USAGE, file=sys.stderr)
        return 64
    try:
        if verb == "manifest":
            write_manifest(rest[0], MANIFEST)
            listed = manifest()
            print(f"{MANIFEST}: {len(listed)} files, {sum(s for s, _ in listed.values())} bytes")
        else:
            problems = check(base=rest[0] if rest else root())
            if problems:
                print("\n".join(problems))
                return 1
            print("ok")
    except Bad as e:
        print(f"showoff-assets: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"showoff-assets: {_shown(e.filename or verb)}: {_why(e)}", file=sys.stderr)
        return 1
    return 0
