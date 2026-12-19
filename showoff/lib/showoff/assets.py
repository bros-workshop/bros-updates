"""Show Off reads its verified score, spectrum, wordmark and boot film from media/.
Archive tools remain for compatibility with older release and factory readers.

Manifest format, one file per line, sorted by name; blank lines and lines starting with # are skipped:

    <sha256 hex>  <bytes>  <name>

Names are relative POSIX paths (clips/boot-terminal.mp4, score.opus, spectrum.json).
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import sys
import tarfile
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
    """A manifest, source folder or archive that cannot be accepted. The message is one plain line."""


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


def media_root() -> Path:
    digest = hashlib.sha256(MANIFEST.read_bytes()).hexdigest()
    return env.xdg("XDG_DATA_HOME", ".local/share") / "hyprbro" / "showoff-releases" / digest


def root() -> Path:
    v = os.environ.get("HYPRBRO_SHOWOFF_ASSETS", "")
    if v.startswith("/"):
        return Path(v)
    try:
        cached = media_root()
        if cached.is_dir():
            return cached
    except OSError:
        pass
    return env.xdg("XDG_DATA_HOME", ".local/share") / "hyprbro" / "showoff"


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


class _Hashing:
    """A file object that remembers the sha256 of what was read through it."""

    def __init__(self, f):
        self.f, self.h = f, hashlib.sha256()

    def read(self, n=-1):
        block = self.f.read(n)
        self.h.update(block)
        return block


def pack(src_dir, archive_path, *, manifest_path=None) -> str:
    """Write one uncompressed tar of exactly the manifest's files from `src_dir`, byte-identical for the same
    files; return the archive's sha256."""
    src, archive = Path(src_dir), Path(archive_path)
    listed = manifest(manifest_path)
    found = _tree(src)
    extra = [n for n in found if n not in listed]
    if extra:
        raise Bad(f"{extra[0]} is in {_shown(src)} but not in the asset manifest" + _more(extra))
    problems = check(base=src, manifest_path=manifest_path)
    if problems:
        raise Bad(problems[0] + _more(problems))
    if _inside(archive, src):
        raise Bad("the archive cannot be written inside the folder being packed")
    temp = None
    try:
        fd, temp = _temp_beside(archive)
        with os.fdopen(fd, "w+b") as out:
            os.fchmod(out.fileno(), 0o644)
            with tarfile.open(fileobj=out, mode="w:", format=tarfile.USTAR_FORMAT, encoding="utf-8") as tar:
                for name in sorted(listed):
                    size, digest = listed[name]
                    try:
                        asset, _ = _open_asset(src, name)
                    except _Problem as e:
                        raise Bad(str(e)) from None
                    with os.fdopen(asset, "rb") as f:
                        info = tarfile.TarInfo(name)                  # a regular file; owner names empty, ids 0
                        info.size, info.mtime, info.mode = size, 0, 0o644
                        info.uid = info.gid = 0
                        info.uname = info.gname = ""
                        reader = _Hashing(f)
                        tar.addfile(info, reader)
                        if reader.h.hexdigest() != digest or f.read(1):
                            raise Bad(f"{name} changed while it was being packed")
            out.flush()
            os.fsync(out.fileno())
            total = _digest(out.fileno())[1]
        os.replace(temp, archive)
    except (OSError, ValueError, tarfile.TarError) as e:          # ValueError: a name too long for the tar format
        raise Bad(f"cannot pack into {_shown(archive)} ({_why(e)})") from None
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return total


def _more(items: list) -> str:
    return f" (and {len(items) - 1} more)" if len(items) > 1 else ""


def _folder_for(dest_fd: int, name: str, *, create: bool) -> int | None:
    """An fd of the folder that will hold `name` under `dest_fd`, never through a symlink. Without `create`, a
    folder that does not exist yet gives None. Also refuses a folder sitting where the file itself must go."""
    parts = name.split("/")
    fd = os.dup(dest_fd)
    try:
        for i, part in enumerate(parts[:-1]):
            if create:
                try:
                    os.mkdir(part, 0o755, dir_fd=fd)
                except FileExistsError:
                    pass
            try:
                mode = os.stat(part, dir_fd=fd, follow_symlinks=False).st_mode
            except FileNotFoundError:
                return None
            if not stat.S_ISDIR(mode):
                kind = "a symlink" if stat.S_ISLNK(mode) else "not a folder"
                raise Bad(f"{'/'.join(parts[:i + 1])} in the destination is {kind}; nothing was installed there")
            inner = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            os.close(fd)
            fd = inner
        try:
            if stat.S_ISDIR(os.stat(parts[-1], dir_fd=fd, follow_symlinks=False).st_mode):
                raise Bad(f"{name} in the destination is a folder; nothing was installed there")
        except FileNotFoundError:
            pass
        found, fd = fd, None
        return found
    finally:
        if fd is not None:
            os.close(fd)


def _receive(tar, member, listed: dict, dest: Path, temps: dict) -> None:
    """Verify one archive member and write it to a temporary file in `dest`; record it in `temps`."""
    name = member.name
    fault = _name_fault(name)
    if fault:
        raise Bad(f"the archive has a member with {fault} in its name: {_shown(name)}")
    if member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE) or member.issparse():
        raise Bad(f"the archive member {name} is not a plain file")
    if name not in listed:
        raise Bad(f"the archive member {name} is not in the asset manifest")
    if name in temps:
        raise Bad(f"the archive has {name} twice")
    size, digest = listed[name]
    if member.size != size:
        raise Bad(f"{name} is {member.size} bytes in the archive, the manifest says {size}")
    fd, temp = tempfile.mkstemp(prefix=".unpack-", suffix=".part", dir=dest)
    temps[name] = Path(temp)
    h, n = hashlib.sha256(), 0
    with os.fdopen(fd, "wb") as out, tar.extractfile(member) as data:
        os.fchmod(out.fileno(), 0o644)
        while block := data.read(_CHUNK):
            h.update(block)
            n += len(block)
            out.write(block)
        out.flush()
        os.fsync(out.fileno())
    if n != size:
        raise Bad(f"{name} is cut short in the archive")
    if h.hexdigest() != digest:
        raise Bad(f"{name} in the archive does not match the manifest (sha256)")


def unpack(archive_path, dest=None, *, manifest_path=None) -> None:
    """Install a packed archive into `dest` (None: root()), verifying as it goes. Every file is first written to a
    temporary name in `dest`; files are renamed into place only after the whole archive matched the manifest, so a
    refused archive installs nothing and leaves what was already there alone."""
    archive = Path(archive_path)
    dest = root() if dest is None else Path(dest)
    listed = manifest(manifest_path)
    temps: dict[str, Path] = {}
    made: list[Path] = []
    done = False
    try:
        with tarfile.open(archive, mode="r:", encoding="utf-8") as tar:
            missing = [d for d in (dest, *dest.parents) if not os.path.lexists(d)]
            for folder in reversed(missing):
                folder.mkdir(exist_ok=True)
                made.append(folder)
            dest_fd = os.open(dest, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
            try:
                for name in listed:                       # refuse a destination we could not install into, up front
                    folder = _folder_for(dest_fd, name, create=False)
                    if folder is not None:
                        os.close(folder)
                for member in tar:
                    _receive(tar, member, listed, dest, temps)
                absent = [n for n in listed if n not in temps]
                if absent:
                    raise Bad(f"the archive lacks {absent[0]}" + _more(absent))
                for name in sorted(temps):
                    folder = _folder_for(dest_fd, name, create=True)
                    try:
                        os.replace(temps[name].name, name.rsplit("/", 1)[-1], src_dir_fd=dest_fd, dst_dir_fd=folder)
                    finally:
                        os.close(folder)
                done = True
            finally:
                os.close(dest_fd)
    except (OSError, ValueError, EOFError, tarfile.TarError) as e:
        raise Bad(f"cannot unpack {_shown(archive)} ({_why(e)})") from None
    finally:
        for temp in temps.values():
            temp.unlink(missing_ok=True)
        if not done:
            for folder in reversed(made):                      # only folders this call created, and only if empty
                try:
                    folder.rmdir()
                except OSError:
                    pass


def unpack_media(archive) -> None:
    # A release finds its clips by manifest. Leave the running and previous
    # releases' directories alone, and publish this one only after validation.
    dest = media_root()
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".showoff-", dir=dest.parent) as scratch:
        prepared = Path(scratch) / "clips"
        unpack(archive, prepared)
        try:
            prepared.rename(dest)
        except OSError:
            if check(base=dest):
                raise


def release(tag: str, directory: str) -> Path:
    """Prepare the publisher's --assets directory. The release tool uploads at cut time."""
    if not re.fullmatch(r"v20[0-9]{2}\.(1[0-2]|[1-9])\.(0|[1-9][0-9]{0,5})", tag):
        raise Bad("expected a release tag such as v2026.12.0")
    pin = env.COMP_DIR / "assets.release"
    with tempfile.TemporaryDirectory(dir=directory) as work:
        archive = Path(work) / "showoff.tar"
        digest = pack(env.COMP_DIR / "media", archive)
        target = Path(directory) / f"showoff-assets-{digest[:12]}.tar"
        url = f"https://github.com/bros-workshop/bros-updates/releases/download/{tag}/{target.name}"
        line = f"{digest}  {archive.stat().st_size}  {url}\n"
        archive.replace(target)
    fd, temp = _temp_beside(pin)
    try:
        with os.fdopen(fd, "w") as out:
            os.fchmod(out.fileno(), 0o644)
            out.write("# Compatibility attachment for older update readers.\n# sha256  bytes  URL\n" + line)
        temp.replace(pin)
    finally:
        temp.unlink(missing_ok=True)
    return target


USAGE = """\
usage: showoff-assets manifest SRC_DIR       rewrite showoff/assets.manifest from the files in SRC_DIR
       showoff-assets pack SRC_DIR ARCHIVE   one reproducible archive of exactly the manifest's files
       showoff-assets unpack ARCHIVE [DEST]  verify an archive and install it
       showoff-assets check [DEST]           say "ok", or what is missing or wrong
       showoff-assets release TAG DIR        pack and pin the compatibility attachment before signing"""


def main(argv: list[str]) -> int:
    if argv in (["-h"], ["--help"], ["help"]):
        print(USAGE)
        return 0
    verb, rest = (argv[0], argv[1:]) if argv else ("", [])
    counts = {"manifest": (1,), "pack": (2,), "unpack": (1, 2), "unpack-media": (1,), "check": (0, 1), "release": (2,)}
    if verb not in counts or len(rest) not in counts[verb] or not all(rest):
        print(USAGE, file=sys.stderr)
        return 64
    try:
        if verb == "manifest":
            write_manifest(rest[0], MANIFEST)
            listed = manifest()
            print(f"{MANIFEST}: {len(listed)} files, {sum(s for s, _ in listed.values())} bytes")
        elif verb == "release":
            print(release(*rest))
        elif verb == "pack":
            digest = pack(rest[0], rest[1])
            print(f"{digest}  {os.path.getsize(rest[1])}  {rest[1]}")
        elif verb == "unpack-media":
            unpack_media(rest[0])
        elif verb == "unpack":
            dest = Path(rest[1]) if len(rest) > 1 else root()
            unpack(rest[0], dest)
            print(f"installed {len(manifest())} files into {dest}")
        else:
            from .live import assets_root
            problems = check(base=rest[0] if rest else assets_root())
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
