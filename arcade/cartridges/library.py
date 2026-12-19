"""One-shot cartridge discovery and verified installation. No resident service."""
import ctypes as ct
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import urllib.request

from patch import LIMIT, apply, check

BASES = {
    "c25b145e37456171ada4b0d440bf88a19f4d509f": ("Fire Emblem: The Sacred Stones (US)", 16 << 20),
    "f3ae088181bf583e55daf962a92bb46f4f1d07b7": ("Emerald (English)", 16 << 20),
    "41cb23d8dccc8ebd7c649cd8fbb58eeace6e2fdc": ("FireRed (English, revision 0)", 16 << 20),
    "dd5945db9b930750cb39d00c84da8571feebf417": ("FireRed (English, revision 1)", 16 << 20),
    "48671a710cab196cdddd1560e76ef1edfb689943": ("The Sacred Stones (Virtual Console)", 16 << 20),
}
# Mention only editions of the requested game. Other games discovered in the same folder are irrelevant.
ALTERNATES = {
    "41cb23d8dccc8ebd7c649cd8fbb58eeace6e2fdc": {"dd5945db9b930750cb39d00c84da8571feebf417"},
    "c25b145e37456171ada4b0d440bf88a19f4d509f": {"48671a710cab196cdddd1560e76ef1edfb689943"},
}
ROOT = Path(os.getenv("XDG_DATA_HOME") or Path.home()/".local/share")/"hyprbro/arcade"
# Big Bro backs up the Documents tree. Keep games and originals outside it.
SAVES = Path.home()/"Documents/BrOS Arcade/Saves"
CATALOG = Path(__file__).with_name("catalog.json")


def bind(name, result, *args):
    function = getattr(archive, 'archive_'+name)
    function.restype = result
    function.argtypes = args
    return function


archive = ct.CDLL('libarchive.so.13')
ptr, integer = ct.c_void_p, ct.c_int
new = bind('read_new', ptr)
free = bind('read_free', integer, ptr)
enable_zip = bind('read_support_format_zip', integer, ptr)
enable_7z = bind('read_support_format_7zip', integer, ptr)
open_fd = bind('read_open_fd', integer, ptr, integer, ct.c_size_t)
header = bind('read_next_header', integer, ptr, ct.POINTER(ptr))
entry_size = bind('entry_size', ct.c_int64, ptr)
entry_type = bind('entry_filetype', ct.c_uint, ptr)
read_data = bind('read_data', ct.c_ssize_t, ptr, ptr, ct.c_size_t)


def members(file, sizes):
    """Read only matching members, never materialize a member path on disk."""
    reader = new()
    if not reader:
        raise MemoryError
    try:
        enable_zip(reader)
        enable_7z(reader)
        if open_fd(reader, file.fileno(), 65536):
            return
        entry = ptr()
        budget = 256 << 20
        for _ in range(4096):
            if header(reader, ct.byref(entry)):
                break
            n = entry_size(entry)
            if n < 0 or n > budget:
                break
            budget -= n
            if n not in sizes or not stat.S_ISREG(entry_type(entry)):
                continue
            buf = ct.create_string_buffer(n)
            if read_data(reader, buf, n) == n:
                yield buf.raw
    finally:
        free(reader)


def candidates(file, sizes):
    info = os.fstat(file.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_size > 256 << 20:
        return
    if info.st_size in sizes:
        yield file.read(info.st_size)
    if os.pread(file.fileno(), 6, 0).startswith((b'PK\x03\x04', b'7z\xbc\xaf\x27\x1c')):
        file.seek(0)
        yield from members(file, sizes)


def atomic(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            f.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def roots():
    home = Path.home()
    yield from (home/'Downloads', home/'Games', home/'Documents', home)
    for line in Path('/proc/self/mountinfo').read_text(errors='replace').splitlines():
        mount = Path(re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), line.split()[4]))
        if mount.parts[:3] in (('/', 'run', 'media'), ('/', 'media', os.getenv('USER'))) or mount.parent == Path('/media'):
            yield mount


def files(folders):
    seen = set()
    for root in folders:
        if root.is_symlink():
            continue
        if root.is_file():
            yield root
            continue
        for folder, dirs, names in os.walk(root):
            here = Path(folder)
            if here in seen or here == ROOT:
                dirs.clear()
                continue
            seen.add(here)
            dirs[:] = [d for d in dirs if not d.startswith('.')]
            for name in names:
                if not name.startswith('.'):
                    yield here/name


def read_only(path):
    return os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb', buffering=0)


def original(key):
    check(key in BASES)
    return ROOT/'originals'/key


def scan(wanted, folders=None, previous=None):
    return scan_paths(wanted, files(roots() if folders is None else folders), previous)


def patch_path(key):
    check(re.fullmatch('[0-9a-f]{64}', key))
    return ROOT/'patches'/key


def local_patch(item):
    """A raw verified patch may also be inside the creator's ZIP or a local collection."""
    if not item.get('local_only'):
        return None
    key = item.get('member_sha256') or item['sha256']
    size = item.get('member_size') or item['size']
    check(item['original_sha1'] in BASES and 0 < size <= 2*LIMIT)
    return key, size


class LocalGames:
    """Index raw games and exact author archives by size, then SHA-256."""
    def __init__(self, items):
        self.by_size = {}
        self.paths = {}
        for item in items:
            for prefix in ('', 'output_'):
                size, digest = item[prefix+'size'], item[prefix+'sha256']
                self.by_size.setdefault(size, {})[digest] = item['id']

    def match(self, path, size, wanted):
        choices = self.by_size.get(size)
        if not choices or not any(key in wanted for key in choices.values()):
            return None
        with read_only(path) as f:
            data = f.read(size+1)
        if len(data) == size:
            key = choices.get(hashlib.sha256(data).hexdigest())
            if key in wanted:
                self.paths[key] = path
                return key
        return None


def scan_paths(wanted, paths, previous=None, patches=None, games=None):
    """Keep a session-local fingerprint map for rechecks while the shelf is open."""
    remaining = set(wanted)
    found = set()
    patches = patches or {}
    base_sizes = {BASES[k][1] for k in remaining if k in BASES}
    patch_sizes = {patches[k] for k in remaining if k in patches}
    sizes = base_sizes | patch_sizes
    for path in paths:
        if not remaining:
            break
        try:
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_size > 256 << 20:
                continue
            stamp = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
            if previous is not None and previous.get(path) == stamp:
                continue
            if games and (key := games.match(path, info.st_size, remaining)):
                remaining.remove(key)
                found.add(key)
                if info.st_size not in sizes:
                    continue
            if not sizes:
                if previous is not None:
                    previous[path] = stamp
                continue
            with read_only(path) as file:
                matches = {}
                for data in candidates(file, sizes):
                    if len(data) in base_sizes:
                        key = hashlib.sha1(data).hexdigest()
                        if key in BASES and len(data) == BASES[key][1]:
                            matches[key] = data
                    if len(data) in patch_sizes:
                        key = hashlib.sha256(data).hexdigest()
                        if patches.get(key) == len(data):
                            matches[key] = data
                    if remaining <= matches.keys():
                        break
        except OSError:
            continue
        for key, data in matches.items():
            found.add(key)
            if key in remaining:
                atomic(patch_path(key) if key in patches else original(key), data)
                remaining.remove(key)
        if previous is not None:
            previous[path] = stamp
    return found


def verified(path, key, size, digest=hashlib.sha256):
    try:
        with read_only(path) as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size != size:
                return None
            data = f.read(size+1)
        if len(data) == size and digest(data).hexdigest() == key:
            return data
    except OSError:
        pass
    return None


def cached(key):
    return verified(original(key), key, BASES[key][1], hashlib.sha1)


def catalog():
    return {item['id']: item for item in json.loads(CATALOG.read_text())}


def locations(item):
    name = item['id']
    check(re.fullmatch('[a-z0-9-]+', name))
    suffix = item.get("platform", "gba")
    check(suffix in ("gba", "gb", "gbc"))
    return ROOT/"games"/(name+"."+suffix), SAVES/(name+".sav")


def remove(item):
    locations(item)[0].unlink(missing_ok=True)


class SecureRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, url):
        check(url.startswith('https://'))
        return super().redirect_request(req, fp, code, msg, headers, url)


def check_download(item):
    # A locally qualified patch never authorizes a network request.
    check(item['qualified'] and not item.get('local_only') and item['original_sha1'] is None)
    check(item['download'].startswith('https://github.com/') and 0 < item['size'] <= 2*LIMIT)
    check(0 < item['output_size'] <= LIMIT)
    for field in ('sha256', 'output_sha256'):
        check(re.fullmatch('[0-9a-f]{64}', item.get(field) or ''))
    if item['format'] == 'zip':
        check(item.get('member_size') == item['output_size'])
        check(item.get('member_sha256') == item['output_sha256'])
    else:
        check(item['format'] == item['platform'] and item['format'] in ('gba','gb','gbc'))
        check(item['size'] == item['output_size'] and item['sha256'] == item['output_sha256'])


def fetch(item, progress):
    check_download(item)
    url, size = item['download'], item['size']
    data = bytearray()
    progress(0, size)
    with urllib.request.build_opener(SecureRedirect).open(url, timeout=20) as response:
        while chunk := response.read(min(65536, size+1-len(data))):
            data.extend(chunk)
            check(len(data) <= size)
            progress(len(data), size)
    return bytes(data)


def prepare(item, progress, transfer=None, *, local_game=None):
    game, save = locations(item)
    save.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if 'output_size' in item and verified(game, item['output_sha256'], item['output_size']) is not None:
        return game, save
    base = item['original_sha1']
    if base:
        source = cached(base)
        if source is None:
            raise FileNotFoundError(BASES[base][0])
    local = local_patch(item)
    if local:
        key, size = local
        payload = verified(patch_path(key), key, size)
        check(payload is not None)
    else:
        if local_game is not None:
            check(not base)
            raw = verified(local_game, item['output_sha256'], item['output_size'])
            if raw is not None:
                atomic(game, raw)
                return game, save
            payload = verified(local_game, item['sha256'], item['size'])
            check(payload is not None)
        else:
            check(transfer is not None)
            payload = transfer(item, progress)
        check(len(payload) == item['size'] and hashlib.sha256(payload).hexdigest() == item['sha256'])
        if item.get('member_size'):
            with tempfile.TemporaryFile() as f:
                f.write(payload)
                f.seek(0)
                payload = next((p for p in members(f, {item['member_size']})
                                if hashlib.sha256(p).hexdigest() == item['member_sha256']), None)
            check(payload is not None)
    data = apply(source, payload, item['format']) if base else payload
    check(0 < len(data) <= LIMIT and hashlib.sha256(data).hexdigest() == item['output_sha256'])
    if 'output_size' in item:
        check(len(data) == item['output_size'])
    atomic(game, data)
    return game, save
