"""Show Off's run-time files over the air: the one archive pinned in showoff/assets.release, fetched over HTTPS.

The install hook (user level, at its very end) and the first `bro show off` that finds the files missing call
`ensure()`. It downloads the pinned archive from the public update host's GitHub release, checks the archive's own
size and sha256 against the pin, then installs it with assets.unpack(), which checks every file against
showoff/assets.manifest. Nothing here may fail or hold up an update: every failure is one plain line, the classic
reel plays meanwhile, and the next `bro update` or `bro show off` tries again, resuming a partial download.

Rules:
  - https only, to github.com and the hosts GitHub sends release downloads to; any other redirect is refused;
  - a stall timeout (no bytes for STALL seconds), never a total-time limit;
  - the partial file lives in ~/.cache/hyprbro/showoff/download/ and is resumed with a Range request;
  - never with HYPRBRO_NO_LIVE=1 (tests, the dry-run jail, the show's own stages) or HYPRBRO_SHOWOFF_NO_FETCH=1;
  - tests point HYPRBRO_SHOWOFF_FETCH_TEST_URL at a file: URL or a loopback http server; nothing else is accepted
    there, and the pinned size and sha256 still decide.
Standard library only.
"""

from __future__ import annotations

import fcntl
import hashlib
import os
import re
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import assets, env

RELEASE = env.COMP_DIR / "assets.release"
HOSTS = frozenset({"github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"})
URL_PATH = re.compile(r"/bros-workshop/bros-updates/releases/download/[A-Za-z0-9._-]+/showoff-assets-([0-9a-f]{12})\.tar")
STALL = 90.0                                     # seconds without a byte before giving up on this try
MAX_REDIRECTS = 5
_LINE = re.compile(r"([0-9a-f]{64})  ([1-9][0-9]{0,15})  (\S+)")
_CHUNK = 1 << 16

GETTING = "Getting the show's clips ({mb} MB)…"
LATER = "The show's clips will arrive with the next update; the classic reel plays until then."


class Failed(Exception):
    """One plain line saying why this try did not install the files."""


def pinned(path=None) -> tuple[str, int, str]:
    """(sha256, bytes, url) of the published archive, from showoff/assets.release (or `path`)."""
    p = Path(path) if path is not None else RELEASE
    try:
        lines = [ln for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")]
    except (OSError, UnicodeDecodeError) as e:
        raise Failed(f"{p.name} cannot be read ({e})") from None
    if len(lines) != 1 or not (m := _LINE.fullmatch(lines[0])):
        raise Failed(f"{p.name} is not one line of '<sha256>  <bytes>  <url>'")
    digest, size, url = m.group(1), int(m.group(2)), m.group(3)
    u = urllib.parse.urlsplit(url)
    named = URL_PATH.fullmatch(u.path)
    if u.scheme != "https" or u.hostname != "github.com" or u.port or u.query or u.fragment or u.username or not named:
        raise Failed(f"{p.name} names a URL that is not a bros-updates release asset on github.com")
    if named.group(1) != digest[:12]:
        raise Failed(f"{p.name} names a file that is not named by the archive's own hash")
    return digest, size, url


def _test_url() -> str:
    """A tests-only source: a file: URL or http(s) on loopback. Anything else is ignored."""
    v = os.environ.get("HYPRBRO_SHOWOFF_FETCH_TEST_URL", "")
    if not v:
        return ""
    u = urllib.parse.urlsplit(v)
    if u.scheme == "file" or (u.scheme in ("http", "https") and u.hostname in ("127.0.0.1", "::1", "localhost")):
        return v
    return ""


def _allowed(url: str, test: bool) -> bool:
    u = urllib.parse.urlsplit(url)
    if test:
        return u.scheme == "file" or (u.scheme in ("http", "https") and u.hostname in ("127.0.0.1", "::1", "localhost"))
    return u.scheme == "https" and u.hostname in HOSTS and not u.username and u.port in (None, 443)


class _Redirects(urllib.request.HTTPRedirectHandler):
    max_redirections = MAX_REDIRECTS

    def __init__(self, test: bool):
        super().__init__()
        self.test = test

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        newurl = urllib.parse.urljoin(req.full_url, newurl)
        if not _allowed(newurl, self.test):
            host = urllib.parse.urlsplit(newurl).hostname or "?"
            raise Failed(f"the download was sent to {host}, which is not allowed")
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and req.has_header("Range"):
            new.add_unredirected_header("Range", req.get_header("Range"))
        return new


def _opener(test: bool):
    handlers = [_Redirects(test), urllib.request.HTTPSHandler()]
    if test:
        handlers += [urllib.request.HTTPHandler(), urllib.request.FileHandler()]
    # build_opener adds the defaults (http, ftp, data, file, proxies) unless a subclass is given; strip what is not ours
    op = urllib.request.OpenerDirector()
    for h in handlers + [urllib.request.HTTPDefaultErrorHandler(), urllib.request.HTTPErrorProcessor()]:
        op.add_handler(h)
    return op


def download_dir() -> Path:
    return env.xdg("XDG_CACHE_HOME", ".cache") / "hyprbro" / "showoff" / "download"


def download(url: str, digest: str, size: int, folder: Path, *, test: bool = False, stall: float = STALL,
             progress=None, _fresh: bool = False) -> Path:
    """Fetch `url` into `folder`/showoff-assets-<hash12>.tar, resuming a partial file; return it once its size and
    sha256 match. A file that ends up wrong is deleted so the next try starts clean."""
    if not _allowed(url, test):
        raise Failed("the archive's URL is not allowed")
    folder.mkdir(parents=True, exist_ok=True)
    name = f"showoff-assets-{digest[:12]}.tar"
    final, part = folder / name, folder / (name + ".part")
    for old in folder.glob("showoff-assets-*.tar*"):            # an older show's leftovers
        if old.name not in (name, name + ".part"):
            old.unlink(missing_ok=True)
    if final.exists():                                         # a try that got it but could not install it
        os.replace(final, part)
    have = part.stat().st_size if part.exists() else 0
    resumed = have > 0
    if have > size:
        part.unlink()
        have = 0
    if have < size:
        req = urllib.request.Request(url, headers={"User-Agent": "BrOS-showoff", "Accept-Encoding": "identity"})
        if have:
            req.add_unredirected_header("Range", f"bytes={have}-")
        try:
            resp = _opener(test).open(req, timeout=stall)
        except urllib.error.HTTPError as e:
            if e.code == 416 and have:                           # nothing past what we have: check what we have
                resp = None
            else:
                raise Failed(f"the update host answered {e.code}") from None
        except Failed:
            raise
        except (urllib.error.URLError, OSError) as e:
            reason = getattr(e, "reason", e)
            raise Failed(f"the update host could not be reached ({reason})") from None
        if resp is not None:
            with resp:
                if not _allowed(resp.geturl(), test):
                    raise Failed("the download ended somewhere that is not allowed")
                status = getattr(resp, "status", None) or 200
                ranged = status == 206 and have and (resp.headers.get("Content-Range") or "").startswith(f"bytes {have}-")
                if not ranged:
                    have = 0                                     # the host sent the whole file: start over
                with open(part, "ab" if have else "wb") as out:
                    try:
                        read = getattr(resp, "read1", resp.read)       # what has arrived: a stall keeps every byte
                        while block := read(_CHUNK):
                            have += len(block)
                            if have > size:
                                break
                            out.write(block)
                            if progress:
                                progress(have, size)
                    except (socket.timeout, TimeoutError):
                        raise Failed(f"the download stalled for {stall:.0f} s") from None
                    except OSError as e:
                        raise Failed(f"the download broke off ({e})") from None
    if have > size or part.stat().st_size > size:
        part.unlink(missing_ok=True)
        raise Failed("the archive is bigger than the pin says")
    if part.stat().st_size < size:
        raise Failed("the download ended early")
    h = hashlib.sha256()
    with open(part, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    if h.hexdigest() != digest:
        part.unlink(missing_ok=True)
        if resumed and not _fresh:                                 # the old part was bad: once more, from zero
            return download(url, digest, size, folder, test=test, stall=stall, progress=progress, _fresh=True)
        raise Failed("the archive does not match its pinned sha256")
    os.replace(part, final)
    return final


def skipped() -> str:
    """Why no download is tried here, or ""."""
    if os.environ.get("HYPRBRO_NO_LIVE") == "1":
        return "HYPRBRO_NO_LIVE=1"
    if os.environ.get("HYPRBRO_DRY_RUN") == "1":
        return "a dry run"
    if os.environ.get("HYPRBRO_SHOWOFF_NO_FETCH") == "1":
        return "HYPRBRO_SHOWOFF_NO_FETCH=1"
    return ""


def ensure(*, quiet: bool = False, release_path=None, manifest_path=None, dest=None) -> str:
    """Make the installed files match the manifest, downloading the pinned archive if they do not.
    Returns "ok" (already there), "installed", "skipped", "busy" (another try is running) or "later"."""
    say = (lambda s: None) if quiet else (lambda s: print("  " + s, flush=True))
    try:
        if not assets.manifest(manifest_path) or not assets.check(manifest_path=manifest_path, base=dest):
            return "ok"
    except assets.Bad:
        return "later"
    if skipped():
        return "skipped"
    folder = download_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        lock = open(folder / ".lock", "w")
    except OSError as e:
        say(LATER)
        _log(f"cannot use {folder}: {e}")
        return "later"
    with lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return "busy"
        try:
            digest, size, url = pinned(release_path)
            test = bool(t := _test_url())
            if test:
                url = t
            say(GETTING.format(mb=round(size / 2**20)))
            tty = not quiet and sys.stdout.isatty()
            shown = [-1]

            def progress(n, total):
                pct = n * 100 // total
                if tty and pct != shown[0]:
                    shown[0] = pct
                    print(f"\r  {pct:3d}%", end="", flush=True)

            try:
                archive = download(url, digest, size, folder, test=test, progress=progress)
            finally:
                if tty and shown[0] >= 0:
                    print("\r      \r", end="", flush=True)
            assets.unpack(archive, dest, manifest_path=manifest_path)
            archive.unlink(missing_ok=True)
            _log("installed")
            return "installed"
        except (Failed, assets.Bad) as e:
            _log(str(e))
            say(LATER)
            return "later"
        except Exception as e:  # noqa: BLE001 - never fail an update over the show's clips
            _log(f"{type(e).__name__}: {e}")
            say(LATER)
            return "later"


def _log(line: str) -> None:
    """Why the last try ended as it did, for `bro doctor` and for whoever asks; never on screen."""
    try:
        d = download_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / "last.txt").write_text(assets._shown(line)[:400] + "\n")
    except OSError:
        pass


def start_in_background() -> bool:
    """The first `bro show off` without its files: try the download detached, so the classic reel plays now and
    the new show next time. Returns whether a try was started."""
    if skipped():
        return False
    import subprocess
    try:
        download_dir().mkdir(parents=True, exist_ok=True)
        log = open(download_dir() / "background.log", "w")
        subprocess.Popen([sys.executable, "-I", "-S", "-c",
                          "import sys; sys.path.insert(0, sys.argv.pop(1)); from showoff.fetch import ensure; ensure(quiet=True)",
                          str(env.COMP_DIR / "lib")],
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, close_fds=True)
        log.close()
        return True
    except OSError:
        return False
