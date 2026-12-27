"""Reuse complete Fit themes under the builder's existing publication lock.

Only the inactive directory moves into the cache. The installed theme always
stands alone, even across a cache clean or a crash during a ride.
"""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil


KEEP = 11
_SOURCE = {}


def _source(group):
    # The builders' stamps hash only some of their own modules. An update that
    # changes the code behind a kind of theme retires the cached ones.
    if group not in _SOURCE:
        h = hashlib.sha1()
        fit = Path(__file__).resolve().parent.parent
        for path in [*sorted((fit / group).glob("*.py")), *(fit / "lib" / n for n in ("fitdeck.py", "launchers.py", "theme_cache.py"))]:
            h.update(path.name.encode() + b"\0" + path.read_bytes())
        _SOURCE[group] = h.hexdigest()[:16]
    return _SOURCE[group]


def _current(directory, group):
    try:
        return (Path(directory) / ".hyprbro-fit-source").read_text().strip() == _source(group)
    except OSError:
        return False


def _cache(group):
    root = os.environ.get("HYPRBRO_FIT_THEME_CACHE")
    return Path(root) / group if root else None


@contextmanager
def _locked(cache):
    # Cursor workers have independent build locks but share an eviction
    # limit. Never prune a directory another worker is moving into place.
    fd = os.open(cache, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _inventory(directory):
    # Check for a partial cache clean before reviving a theme. Include
    # aliases, but exclude GTK's own disposable index and our receipt.
    sizes, folders = {}, [("", os.fspath(directory))]
    while folders:
        prefix, folder = folders.pop()
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    folders.append((prefix + entry.name + "/", entry.path))
                elif entry.name not in (".hyprbro-fit-files", "icon-theme.cache"):
                    sizes[prefix + entry.name] = entry.stat(follow_symlinks=False).st_size
    return sizes


def whole(directory):
    """True when no picture of the theme went missing or was cut short since it was drawn."""
    try:
        with open(os.path.join(directory, ".hyprbro-fit-files")) as f:
            return json.load(f) == _inventory(directory)
    except (OSError, ValueError):
        return False


def parked(group):
    """Folders of the themes in the cache, the most recently used first."""
    cache = _cache(group)
    try:
        found = [d for d in cache.iterdir() if re.fullmatch("[a-f0-9]{16}", d.name)] if cache else []
        return sorted(found, key=lambda d: d.stat().st_mtime_ns, reverse=True)
    except OSError:
        return []


def restore(out_dir, stamp, group):
    out_dir = os.path.abspath(out_dir)
    cache = _cache(group)
    if not cache:
        return False
    src = cache / stamp
    moved = False
    try:
        with _locked(cache):
            if src.is_symlink() or (src / ".hyprbro-fit-stamp").read_text().strip() != stamp:
                return False
            if not _current(src, group):
                return False
            expected = json.loads((src / ".hyprbro-fit-files").read_text())
            if "index.theme" not in expected:
                return False
            stage = out_dir + ".hyprbro-new"
            if os.path.exists(stage):
                shutil.rmtree(stage)
            src.rename(stage)
            moved = True
        if _inventory(stage) != expected:
            raise ValueError("incomplete theme")
    except (OSError, ValueError, TypeError, KeyError):
        if moved:
            shutil.rmtree(stage, ignore_errors=True)
        return False
    publish(out_dir, stage, group, restored=True)
    return True


def _park(cache, old, group, settled=True):
    try:
        if old.is_symlink() or not (old / ".hyprbro-fit-files").is_file() or not _current(old, group):
            return
        stamp = (old / ".hyprbro-fit-stamp").read_text().strip()
        if not re.fullmatch("[a-f0-9]{16}", stamp):
            return
        cache.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(cache).free < 1024**3:
            return
        with _locked(cache):
            dst = cache / stamp
            if dst.exists():
                shutil.rmtree(dst)
            old.rename(dst)
            os.utime(dst)
            if (dst / "icon-theme.cache").is_file():
                os.utime(dst / "icon-theme.cache")   # GTK trusts its index while it is no older than the theme
        if settled and group == "icons" and not os.environ.get("HYPRBRO_FIT_SETTLE_LATER"):
            settle(group)
    except OSError:
        pass  # Optional, including when data and cache are on separate filesystems.


@contextmanager
def aside(group, name):
    """-> a path to draw a theme at that goes straight into the cache. One caller at a time (lib/ready.py)."""
    cache = _cache(group)
    room = cache.parent / "drawing" / group
    shutil.rmtree(room, ignore_errors=True)   # cut off earlier
    room.mkdir(parents=True)
    try:
        yield str(room / name)
        _park(cache, room / name, group, settled=False)
    finally:
        shutil.rmtree(room, ignore_errors=True)


def ready(group, stamp):
    """True when the cache holds this theme, whole and drawn by the code of this release."""
    cache = _cache(group)
    return bool(cache) and (cache / stamp / ".hyprbro-fit-files").is_file() and _current(cache / stamp, group)


def on_disk(folder):
    return sum(p.lstat().st_blocks * 512 for p in Path(folder).rglob("*"))


def settle(group, keep=None):
    """Drop parked themes that no longer fit. keep(folder) decides, the most recently used first; without it KEEP
    icon sets stay, enough for the Decks BrOS ships and a few more. A Deck ride leaves this until it has painted.
    Another ride may take a theme back at any point."""
    cache = _cache(group)
    if not cache or not cache.is_dir():
        return
    with open(cache / ".settle", "a") as busy:
        try:
            fcntl.flock(busy, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        gone = cache / ".gone"
        shutil.rmtree(gone, ignore_errors=True)
        gone.mkdir()
        with _locked(cache):
            kept = 0
            for entry in parked(group):
                if _current(entry, group) and (keep(entry) if keep else kept < KEEP):
                    kept += 1
                else:
                    entry.rename(gone / entry.name)
        shutil.rmtree(gone)


def exchange(stage, live):
    """Exchange two complete directories in one rename. Clients can open the live pointer throughout."""
    import ctypes
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    if rename(-100, os.fsencode(stage), -100, os.fsencode(live), 2):  # AT_FDCWD, RENAME_EXCHANGE
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), live)


def publish(out_dir, stage, group, restored=False):
    cache = _cache(group)
    if cache and not restored:
        try:
            (Path(stage) / ".hyprbro-fit-source").write_text(_source(group) + "\n")
            (Path(stage) / ".hyprbro-fit-files").write_text(json.dumps(_inventory(stage)))
        except OSError:
            pass
    old = Path(os.path.abspath(out_dir) + ".hyprbro-old")
    if old.exists():
        shutil.rmtree(old)
    if group == "cursors" and os.path.exists(out_dir):
        exchange(stage, out_dir)
        old = Path(stage)
    else:
        if os.path.exists(out_dir):
            os.rename(out_dir, old)
        try:
            os.rename(stage, out_dir)
        except OSError:
            if old.exists():
                old.rename(out_dir)
            raise
    if old.exists():
        if cache:
            _park(cache, old, group)
        if old.exists():
            shutil.rmtree(old)
