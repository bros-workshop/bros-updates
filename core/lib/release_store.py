"""The release folder on disk: unpack a release cheaply, and clean up once an update has finished.

stage REPO COMMIT TARGET [BASE]   unpack a committed release. A file identical to the one in BASE shares its disk
                                  space (btrfs reflink), so an update writes only what changed.
tidy REPO                         keep the running release, the one before it, and anything a process, a setting or
                                  an unfinished update still names. Remove the rest, with the working folders that
                                  interrupted updates left behind.

Only exact names BrOS itself makes are removed, only when this account owns them, and never through a link. A
release is renamed before it is deleted, so a power cut leaves either a whole release or a `.gone.` folder that the
next run finishes.
"""
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import time


LEFT_OUT = "core/update/not-installed"
SCREENSHOTS = (":(exclude)*/shots/*", ":(exclude)docs/perf/*")
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
COMPILED = re.compile(r"[^.]+\.cpython-[0-9]+\.pyc")
RELEASE_ID = re.compile(r"(?:tree-)?[0-9a-f]{12,64}")
FICLONE = 0x40049409
FIDEDUPERANGE = 0xC0189436
FS_IOC_FIEMAP = 0xC020660B
DAY = 24 * 60 * 60
# An update installs for a few minutes between unpacking a release and switching to it. A program that started in
# that time still runs the release before.
INSTALLING = 60 * 60
TEMPORARY = r"[a-z0-9_]{8}"
UPDATE_FOLDER = re.compile("(?:fetch|media-git|media-assets|stable-refs|fixed-desktop|fixed-system|packages)-" + TEMPORARY)
CHECKPOINT = re.compile(r"fixed-desktop-([0-9a-f]{40})-([0-9a-f]{40})-[1-9][0-9]*\.json")
BUILD_FOLDER = re.compile(r"(?:tree|(?:tree-)?[0-9a-f]{12,64})\.[0-9]+")
WORK_FOLDER = re.compile(r"(?:outline|notices|showoff)\.[A-Za-z0-9]{8}")
# Show Off's films, before releases carried them in showoff/media (published with 2026.12.0).
SHOW = re.compile(r"boot\.mp4|brand/BrOS-wordmark-cap128\.png|(?:score|spectrum)(?:-86)?\.(?:opus|json)|clips/(?:"
                  r"arcade-(?:grind|launcher|night|shatter)|boot-(?:terminal|torus)|desk-business|prism-toasts|peace-menu|"
                  r"lock-(?:nightmarket-(?:decks|walk)|prism-ignite|zalgo-slider)|roulette(?:-bruddy)?|"
                  r"saver-(?:burnout|starfield)|unlock-vaporwave)\.mp4")
SHOW_ARCHIVE = 78602240, "6c666ba05cdb08aaccc9c0fb0cb9f24a26b650e841230815fc12403efedb185d"
PLUGINS = {"drip": "drip", "kickflip": "kickflip", "notices": "notices",
           "outline": "outline", "pacer": "pacer", "showoff": "showoff-mixer"}


# ------------------------------------------------------------------------------------------------ unpacking

def pathspec(git, commit):
    """What a release leaves in the repository. Each release names its own list, so a later one can change it."""
    if not git("ls-tree", commit, "--", LEFT_OUT).strip():
        return [".", *SCREENSHOTS]
    lines = (line.strip() for line in git("show", f"{commit}:{LEFT_OUT}").splitlines())
    return [".", *SCREENSHOTS, *(f":(exclude){line}" for line in lines if line and not line.startswith("#"))]


def clone(source, target):
    """Make an empty file share everything in another. False on a filesystem that cannot."""
    try:
        fcntl.ioctl(target, FICLONE, source)
        return True
    except OSError:
        return False


class Base:
    """The running release, as a source for files Git says did not change."""

    def __init__(self, git, tree, commit, paths):
        self.tree = Path(tree)
        marker = self.tree / ".hyprbro-release"
        self.written = marker.stat().st_mtime_ns
        old = next(line[7:] for line in marker.read_text().splitlines() if line.startswith("commit="))
        rows = git("diff-tree", "-r", "-z", "--no-renames", "--name-only", f"{old}^{{commit}}", commit).split("\0")
        if any(row.rpartition("/")[2] == ".gitattributes" for row in rows):  # it decides what a file looks like unpacked
            raise ValueError("Git writes files differently in this release.")
        changed = set(rows)
        rows = git("diff-tree", "-r", "-z", "--no-renames", "--root", EMPTY_TREE, commit, "--", *paths).split("\0")
        self.files = [(path, header.split()[1]) for header, path in zip(rows[::2], rows[1::2])]
        self.unchanged = {path for path, _ in self.files} - changed

    def share(self, target):
        """Put every file it can into the new release. Return (names shared, names still to unpack)."""
        done, rest = set(), []
        for name, mode in self.files:
            if (name in self.unchanged and mode in {"100644", "100755"}
                    and self.copy(name, target, 0o777 if mode == "100755" else 0o666)):
                done.add(name)
            else:
                rest.append(name)
        return done, rest

    def copy(self, name, target, mode):
        try:
            source = os.open(self.tree / name, os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            return False
        try:
            info = os.fstat(source)
            # Nothing writes in a release. If something did, that file comes from Git again.
            if not stat.S_ISREG(info.st_mode) or info.st_ctime_ns > self.written:
                return False
            path = target / name
            path.parent.mkdir(parents=True, exist_ok=True)
            file = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
            try:
                if info.st_size and not clone(source, file):
                    os.unlink(path)
                    return False
                os.utime(file, ns=(info.st_mtime_ns, info.st_mtime_ns))
            finally:
                os.close(file)
        finally:
            os.close(source)
        return True

    def keep_compiled(self, names, target):
        """Carry over compiled Python. It names the time and size of its source, which were carried over too."""
        for folder in sorted({os.path.dirname(name) for name in names if name.endswith(".py")}):
            old = self.tree / folder / "__pycache__"
            for path in children(old):
                module = f"{folder}/{path.name.partition('.')[0]}.py".lstrip("/")
                new = target / folder / "__pycache__" / path.name
                if not COMPILED.fullmatch(path.name) or module not in names or path.is_symlink() or new.exists():
                    continue
                new.parent.mkdir(exist_ok=True)
                shutil.copy2(path, new)


def stage(repo, commit, target, base=None):
    target = Path(target)

    def git(*args):
        return subprocess.run(("git", "-C", str(repo), *args), check=True, text=True, stdout=subprocess.PIPE).stdout

    paths, shared = pathspec(git, commit), set()
    batches = [(*paths,)]
    if base:
        try:
            base = Base(git, base, commit, paths)
            shared, rest = base.share(target)
            batches = [tuple(f":(literal){name}" for name in rest[start:start + 2000])
                       for start in range(0, len(rest), 2000)]
        except (OSError, ValueError, StopIteration, subprocess.CalledProcessError):
            shared = set()  # no release to share with: unpack all of it
    for batch in batches:
        with subprocess.Popen(("git", "-C", str(repo), "archive", commit, "--", *batch),
                              stdout=subprocess.PIPE) as archive:
            subprocess.run(("tar", "-x", "-C", target), stdin=archive.stdout, check=True)
        if archive.returncode:
            raise ValueError("Git could not read the release.")
    if shared:
        base.keep_compiled(shared, target)


# ------------------------------------------------------------------------------------------------- cleaning up

def read_json(path):
    try:
        value = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{path} is not a BrOS record.")
    return value


def own_folder(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()


def children(folder):
    """The entries of a folder that is really a folder of this account."""
    try:
        return sorted(folder.iterdir()) if own_folder(folder) else []
    except OSError:
        return []


def staged_at(tree):
    """When a release was unpacked: its marker is written once, before the release is used."""
    try:
        return (tree / ".hyprbro-release").stat().st_mtime
    except OSError:
        return tree.lstat().st_mtime


class Store:
    def __init__(self, repo):
        env, home = os.environ, Path.home()
        self.home = home
        self.repo = Path(repo)
        self.lib = Path(env.get("HYPRBRO_LIB") or home / ".local/lib/hyprbro")
        self.state = Path(env.get("HYPRBRO_STATE") or home / ".local/state/hyprbro")
        self.config = Path(env.get("XDG_CONFIG_HOME") or home / ".config")
        self.data = Path(env.get("XDG_DATA_HOME") or home / ".local/share")
        self.cache = Path(env.get("XDG_CACHE_HOME") or home / ".cache") / "hyprbro"
        self.release = self.lib / "release"
        self.wanted = self.release / ".tidy"
        self.updates = self.state / "updates"

    def previous(self):
        try:
            return (self.release / "previous").read_text().strip()
        except FileNotFoundError:
            return ""

    def settled(self):
        """(running release, releases to keep, their commits), or None while an update is unfinished."""
        record = read_json(self.updates / "releases.json")
        unfinished = ("pending", "component_activation", "source_migration_pending")
        if (any(record.get(name) for name in unfinished) or (self.updates / "route.json").exists()
                or (self.updates / "undo-source.json").exists()
                or (self.updates / "follow.json").exists()  # the desktop only visits this release
                or Path(f"/run/bros-promotion-login/{os.getuid()}/request.json").exists()):
            return None
        current = os.readlink(self.release / "current")
        if not RELEASE_ID.fullmatch(current) or not (self.release / current).is_dir():
            return None
        previous = self.previous()
        sides = [side for side in (record.get("current"), record.get("previous")) if isinstance(side, dict)]
        keep = {current, previous, *(side.get("id") for side in sides), *(side.get("commit") for side in sides)}
        return current, previous, frozenset(keep), frozenset(side.get("commit") for side in sides)

    def releases(self):
        return [path for path in children(self.release) if RELEASE_ID.fullmatch(path.name) and own_folder(path)]

    def processes(self):
        """The text of every place a process can name a file, with its start time. Other accounts show less."""
        boot = next(int(line.split()[1]) for line in Path("/proc/stat").read_text().splitlines()
                    if line.startswith("btime "))
        tick = os.sysconf("SC_CLK_TCK")
        for proc in Path("/proc").iterdir():
            if not proc.name.isdigit() or int(proc.name) == os.getpid():
                continue
            try:
                command = (proc / "cmdline").read_bytes()
                started = boot + int((proc / "stat").read_text().rsplit(")", 1)[1].split()[19]) / tick
            except (OSError, IndexError):
                continue
            seen = [command]
            for link in ("cwd", "exe", "root"):
                try:
                    seen.append(os.fsencode(os.readlink(proc / link)))
                except OSError:
                    pass
            try:
                seen.append((proc / "maps").read_bytes())
                seen += (os.fsencode(os.readlink(entry)) for entry in (proc / "fd").iterdir())
            except OSError:
                pass
            yield started, command, b"\n".join(seen)

    def in_use(self, candidates, previous):
        """Candidates a running program may still read from, and plugin files a program has loaded."""
        lib = b"(?:" + b"|".join(re.escape(os.fsencode(path)) for path in {self.lib, self.lib.resolve()}) + b")/"
        named = re.compile(lib + rb"release/((?:tree-)?[0-9a-f]{12,64})(?![0-9a-f])")
        through_current = re.compile(lib + rb"release/current/")
        loaded = re.compile(lib + rb"([a-z]+/hypr-[a-z-]+-[0-9a-f]{12}\.so)")
        used, plugins = set(), set()
        kept = self.release / previous
        since = staged_at(kept) + INSTALLING if previous and kept.is_dir() else 0
        for started, command, seen in self.processes():
            used.update(os.fsdecode(name) for name in named.findall(seen))
            plugins.update(self.lib / os.fsdecode(name) for name in loaded.findall(seen))
            # Started through release/current before the release we keep: it resolved an older one, and cannot say which.
            if started < since and through_current.search(command):
                used.update(path.name for path in candidates if staged_at(path) <= started)
        return used, plugins

    def referenced(self, candidates):
        config = os.environ.get("HYPRBRO_CONFIG") or self.config / "hyprbro"
        hypr = os.environ.get("HYPRBRO_HYPR") or self.config / "hypr"
        script = Path(__file__).with_name("release-references.py")
        found = subprocess.run([sys.executable, "-IB", script, self.release, self.state, config, hypr, self.config,
                                self.data, self.home, *(path.name for path in candidates)],
                               check=True, text=True, stdout=subprocess.PIPE).stdout
        return set(found.split())

    def finish_removals(self):
        """Delete what an earlier step, or an earlier run, already took out of use."""
        for path in children(self.release):
            if path.name.startswith(".gone.") and own_folder(path):
                shutil.rmtree(path, ignore_errors=True)
                if path.exists():  # an old root hook left files here that this account cannot remove
                    print(f"bro: heads up: could not finish pruning {path} (will retry after the next update)",
                          file=sys.stderr)

    def retire(self, path):
        for number in range(1000):
            gone = self.release / (f".gone.{path.name.lstrip('.')}" + (f".{number}" if number else ""))
            if not gone.exists():
                path.rename(gone)
                return

    def leftovers(self, commits):
        """Working folders of updates and builds that stopped before they could clean up."""
        old = time.time() - DAY

        def stale(path):
            return own_folder(path) and path.lstat().st_mtime < old

        for path in children(self.updates):
            if UPDATE_FOLDER.fullmatch(path.name) and stale(path):
                yield path
            elif (match := CHECKPOINT.fullmatch(path.name)) and commits and not set(match.groups()) <= commits:
                yield path
        for component in children(self.cache / "build"):
            for path in children(component):
                if BUILD_FOLDER.fullmatch(path.name) and stale(path) and not Path("/proc", path.suffix[1:]).exists():
                    yield path
        for path in children(self.cache / "tmp"):
            if WORK_FOLDER.fullmatch(path.name) and stale(path):
                yield path
        # The rebuild after a system package change used to leave a whole copy of the source.
        for name in ("snapshot", "snapshot.new"):
            path = self.cache / "pin" / name
            if (path / "core/libexec/bro-pin").is_file() and stale(path):
                yield path

    def old_show(self, kept):
        """The show's films from before releases carried them, once neither kept release plays them."""
        own = "boot.mp4", "score/cues.json"  # through 2026.12.5, and since
        if not kept or not all(any((self.release / name / "showoff/media" / file).is_file() for file in own) for name in kept):
            return
        folder = self.data / "hyprbro/showoff"
        for part in (folder, folder / "clips", folder / "brand"):
            for path in children(part):
                if SHOW.fullmatch(str(path.relative_to(folder))) and path.is_file() and not path.is_symlink():
                    yield path
        for path in children(self.data / "hyprbro/showoff-releases"):
            if re.fullmatch(r"[0-9a-f]{64}", path.name) and own_folder(path):
                yield path
        for path in children(self.cache / "showoff/download"):
            if path.name in {"showoff-assets-6c666ba05cdb.tar", "showoff-assets-6c666ba05cdb.tar.part", "last.txt"}:
                yield path
        archive = self.data / "hyprbro/showoff-assets.tar"
        size, digest = SHOW_ARCHIVE
        if archive.is_file() and not archive.is_symlink() and archive.stat().st_size == size:
            with archive.open("rb") as file:
                if hashlib.file_digest(file, "sha256").hexdigest() == digest:
                    yield archive

    def old_plugins(self, loaded):
        """Compiled plugins no session can load: keep the current one, and the newest for each of two other Hyprlands."""
        for component, stem in PLUGINS.items():
            folder = self.lib / component
            try:
                current = (folder / "current").read_text().strip().rpartition("/")[2]
            except OSError:
                continue
            name = re.compile(rf"hypr-{stem}-([0-9a-f]{{12}})\.so")
            if not own_folder(folder) or not name.fullmatch(current) or not (folder / current).is_file():
                continue
            try:
                rows = [line.split("\t") for line in (folder / "builds").read_text().splitlines()]
            except FileNotFoundError:
                rows = []
            newest = {}
            for row in rows:
                if len(row) > 1 and (folder / row[0]).is_file():
                    newest.pop(row[1], None)
                    newest[row[1]] = row[0]
            running = next((row[1] for row in rows if len(row) > 1 and row[0] == current), None)
            newest.pop(running, None)
            keep = {current, *list(newest.values())[-2:]}
            gone = []
            for path in children(folder):
                match = name.fullmatch(path.name)
                if (not match or path.name in keep or path in loaded or path.is_symlink() or not path.is_file()
                        or hashlib.sha256(path.read_bytes()).hexdigest()[:12] != match[1]):
                    continue
                gone.append(path)
            if not gone:
                continue
            if rows:
                names = {path.name for path in gone}
                kept = "".join("\t".join(row) + "\n" for row in rows if row[0] not in names)
                staged = folder / "builds.new"
                staged.write_text(kept)
                staged.replace(folder / "builds")
            yield from gone

    def tidy(self, *, locked):
        """True when there is nothing left to do."""
        lock = None if locked else os.open(self.home, os.O_RDONLY | os.O_DIRECTORY)
        try:
            if lock is not None:
                # Wait for a running update without polling, then let go: finding references can take seconds.
                fcntl.flock(lock, fcntl.LOCK_EX)
            before = self.settled()
            if before is None:
                return False
            if lock is not None:
                fcntl.flock(lock, fcntl.LOCK_UN)
            current, previous, keep, commits = before
            candidates = [path for path in self.releases() if path.name not in keep]
            used, plugins = self.in_use(candidates, previous)
            if candidates:
                used |= self.referenced(candidates)
            if lock is not None:
                fcntl.flock(lock, fcntl.LOCK_EX)
                if self.settled() != before:
                    return False
            for path in candidates:
                if path.name in used:
                    print(f"  kept release {path.name} (still in use)")
                else:
                    self.retire(path)
            for path in children(self.release):
                # Unpacking and pointer switches hold the lock, so these belong to one that was cut short.
                if re.fullmatch(rf"\.new\.[0-9]+|\.promotion-{TEMPORARY}", path.name) and own_folder(path):
                    self.retire(path)
            folder = os.open(self.release, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(folder)  # the new names reach the disk before anything inside them goes
            finally:
                os.close(folder)
            kept = {name for name in (current, previous) if name}
            leftovers = [*self.leftovers(commits), *self.old_plugins(plugins), *self.old_show(kept)]
            for path in leftovers:
                if path.is_dir():
                    shutil.rmtree(path, ignore_errors=True)
                else:
                    path.unlink()
            show = self.data / "hyprbro/showoff"
            for path in (show / "clips", show / "brand", show, self.data / "hyprbro/showoff-releases"):
                if own_folder(path) and not any(path.iterdir()):
                    path.rmdir()
        finally:
            if lock is not None:
                os.close(lock)
        self.finish_removals()
        return True


# --------------------------------------------------------------------------------------------------- sharing

def first_extent(fd):
    """Where the file starts on disk, or None. Two files that start in the same place already share."""
    request = bytearray(struct.pack("=QQLLLL", 0, 1, 1, 0, 1, 0) + bytes(56))
    fcntl.ioctl(fd, FS_IOC_FIEMAP, request)
    mapped = struct.unpack_from("=L", request, 20)[0]
    physical, flags = struct.unpack_from("=Q", request, 40)[0], struct.unpack_from("=L", request, 72)[0]
    return physical if mapped and physical and not flags & 0x206 else None  # not unknown, delayed or inline


def share_file(source, target):
    """Let two identical files use the same disk space. The kernel compares them itself, so files that differ, or
    change meanwhile, are left alone."""
    with open(os.open(source, os.O_RDONLY | os.O_NOFOLLOW), "rb") as one, \
            open(os.open(target, os.O_RDONLY | os.O_NOFOLLOW), "rb") as two:
        size = os.fstat(one.fileno()).st_size
        if size <= 4096 or os.fstat(two.fileno()).st_size != size:
            return
        place = first_extent(one.fileno())
        if place is None or place == first_extent(two.fileno()):
            return
        for start in range(0, size, 16 << 20):
            request = bytearray(struct.pack("=QQHHLqQQlL", start, min(16 << 20, size - start), 1, 0, 0,
                                            two.fileno(), start, 0, 0, 0))
            fcntl.ioctl(one.fileno(), FIDEDUPERANGE, request)
            if struct.unpack_from("=l", request, 48)[0]:
                return


def share(pairs):
    for source, target in pairs:
        try:
            share_file(source, target)
        except OSError as error:
            if error.errno in {errno.EXDEV, errno.ENOTTY, errno.EOPNOTSUPP}:
                return  # another filesystem, or one that cannot share


def same_places(source, target):
    for folder, folders, files in os.walk(source):
        relative = Path(folder).relative_to(source)
        folders[:] = [name for name in folders if (target / relative / name).is_dir()
                      and not (target / relative / name).is_symlink()]
        yield from ((Path(folder, name), target / relative / name) for name in files)


def main(command, *args):
    if command == "stage":
        stage(*args)
        return 0
    if command != "tidy" or os.geteuid() == 0:
        raise ValueError("Unknown release folder command.")
    store = Store(args[0])
    locked = os.environ.get("HYPRBRO_INSTALL_LOCKED") == "1"
    if not store.tidy(locked=locked):
        store.finish_removals()
        return 0
    if not locked:
        # The release before and the checkout hold most of the same files.
        current = store.release / os.readlink(store.release / "current")
        for tree in (store.release / store.previous(), store.repo):
            if tree not in (current, store.release) and tree.is_dir():
                share(same_places(current, tree))
        # Deck wallpapers are kept once more outside the release, named by content.
        wallpapers = {path.stat().st_size: path for path in children(store.data / "hyprbro/wallpapers/files")
                      if path.is_file()}
        share((path, wallpapers[path.stat().st_size]) for path in current.glob("longboard/decks/*/*")
              if path.is_file() and path.stat().st_size in wallpapers)
    store.wanted.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(*sys.argv[1:]))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        sys.exit(f"bro: release files: {error}")
