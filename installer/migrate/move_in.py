"""Move In. One consent, one immutable inventory, one file in flight.

The caller supplies a private Windows view and a persistent BrOS home. No
mounts, elevated privileges or arbitrary deletion paths in this worker.
"""
from collections.abc import Callable
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass, field
from functools import cached_property
import errno
import fcntl
import os
from pathlib import Path
import re
import stat
import sys
from uuid import uuid4

import migration_io as io

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "bigbro"), str(ROOT / "core/lib")]
import copy_checks
import local_copy

DEFAULTS = ("Documents", "Pictures", "Music", "Videos", "Desktop", "Downloads")
RESERVED = {"windows", "program files", "program files (x86)", "programdata", "appdata",
            "application data", "local settings", "system volume information", "recovery",
            "boot", "efi", "perflogs", "desktop.ini", "thumbs.db", "start menu",
            "all users", "public", "default", "default user", "defaultapppool",
            "steamapps", "steam", "windowsapps", "microsoftedgebackups"}
# System, device, reparse, offline, encrypted, recall-on-open/data-access.
UNSAFE = 0x4 | 0x40 | 0x400 | 0x1000 | 0x4000 | 0x40000 | 0x400000
CHANGED = "This item changed. Its Windows copy needs a fresh review."
DISCONNECTED = "Waiting for the same two drives. BrOS will continue when they return."
BUSY = "This file is open. BrOS will try again when it closes."
DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
READ = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
MARK = "user.bros.move"
STATE = ".local/state/hyprbro/move-in"


def steam_login(name):
    folded = name.rstrip(" .").casefold()
    return folded.startswith(("ssfn", "loginusers.vdf", "steamlogin", "steamrefresh",
                              "config.vdf", "localconfig.vdf", "registry.vdf")) or folded in {
        "steamguard", "steam.key", "refresh_token", "access_token", "login_token", "logintoken",
        "steamauthticket",
    }


def steam_private(name):
    """Names refused inside a Steam library. Browser stores are only meaningful
    there; a personal folder called Cookies is somebody's recipes."""
    return steam_login(name) or name.rstrip(" .").casefold() in {
        "htmlcache", "cookies", "cookies-journal", "cookies.sqlite", "login data", "local storage",
        "session storage", "webcache", "connection_log.txt",
    }


def allowed(name):
    folded = name.rstrip(" .").casefold()
    return (bool(folded) and not name.startswith((".", "$", "~$"))
            and not folded.startswith(("ntuser.", "ntuser_", "usrclass."))
            and not steam_login(name) and folded not in RESERVED and "/" not in name and "\0" not in name)


def personal(path):
    parts = io.relpath(path).parts
    io.require(parts and all(allowed(p) for p in parts), "Windows keeps this folder.")
    return parts


def portable(name):
    # Preserve distinct names even after replacing forbidden characters or
    # shortening a UTF-16 component to fit a 255-byte Linux directory entry.
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f\ud800-\udfff\u202a-\u202e\u2066-\u2069]', "_", name).rstrip(" .")
    if re.fullmatch(r"(?i:con|prn|aux|nul|com[1-9]|lpt[1-9])", safe.split(".")[0]):
        safe = "_" + safe
    if safe == name and len(safe.encode()) <= 235:
        return safe
    return safe.encode()[:210].decode(errors="ignore") + " " + io.key(name)[:10]


def destination(relative):
    parts = personal(relative)
    prefix = () if parts[0] in DEFAULTS else ("From Windows",)
    return prefix + tuple(map(portable, parts))


def ntfs_flags(fd):
    data = os.getxattr(fd, "system.ntfs_attrib")
    io.require(len(data) == 4, CHANGED)
    return int.from_bytes(data, "little")


def mount_id(fd):
    for line in Path(f"/proc/self/fdinfo/{fd}").read_text().splitlines():
        if line.startswith("mnt_id:"):
            return int(line.split()[1])
    raise ValueError(DISCONNECTED)


def identity(fd):
    info = os.fstat(fd)
    return (mount_id(fd), info.st_dev, info.st_ino)


def fingerprint(info):
    # st_dev can be renumbered on restart. The volume is checked separately.
    return [info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def pin(stack, path, flags, parent=None):
    fd = os.open(path, flags, dir_fd=parent)
    stack.callback(os.close, fd)
    if parent is not None:
        io.require(mount_id(fd) == mount_id(parent), DISCONNECTED)
    return fd


def descend(stack, root, parts, *, create=False, flags=None):
    fd = root
    for part in parts:
        io.require(part not in ("", ".", "..") and "/" not in part, CHANGED)
        if create:
            try:
                os.mkdir(part, mode=0o700, dir_fd=fd)
            except FileExistsError:
                pass
            os.fsync(fd)  # includes a directory linked just before a crash
        fd = pin(stack, part, DIR, fd)
        if flags:
            io.require(not flags(fd) & UNSAFE, CHANGED)
    return fd


@contextmanager
def exclusive(fd):
    # A write lease also detects readers without advisory locks. Never wait on
    # someone else's open file. A break request downgrades F_GETLEASE.
    try:
        fcntl.fcntl(fd, fcntl.F_SETLEASE, fcntl.F_WRLCK)
    except BlockingIOError as error:
        raise BlockingIOError(errno.EBUSY, BUSY) from error
    try:
        yield
    finally:
        fcntl.fcntl(fd, fcntl.F_SETLEASE, fcntl.F_UNLCK)


@dataclass(frozen=True)
class Drives:
    windows: Path
    home: Path
    profile: str
    source_name: str
    target_name: str
    # Fresh stable disk and filesystem identities from the setup adapter.
    identify: Callable[[], list]
    flags: Callable[[int], int] = ntfs_flags
    letters: dict[str, Path] = field(default_factory=dict)
    steam_account: str | None = None
    # The folder this PC's Steam reads, under Home. None without a Steam.
    steam_library: tuple | None = (".local", "share", "Steam")

    @property
    def state(self):
        return self.home / STATE

    def roots(self, stack):
        io.require(allowed(self.profile), CHANGED)
        source = pin(stack, self.windows, DIR)
        home = pin(stack, self.home, DIR)
        who = descend(stack, source, ("Users", self.profile), flags=self.flags)
        return who, home

    def verify(self, who, home, expected):
        with ExitStack() as stack:
            a, b = self.roots(stack)
            io.require(identity(a) == identity(who) and identity(b) == identity(home)
                       and self.identify() == expected, DISCONNECTED)


@dataclass
class Folder:
    name: str
    files: list
    left: list

    @cached_property
    def volumes(self):
        # The frozen inventory can contain hundreds of thousands of entries.
        # Recompute selection totals per view without walking every file.
        result = {}
        for item in self.files:
            view = item.get("view", "")
            size, count = result.get(view, (0, 0))
            result[view] = (size + item["stamp"][1], count + 1)
        return result

    @property
    def size(self):
        return sum(size for size, _ in self.volumes.values())


def inspect_file(drives, fd):
    info = os.fstat(fd)
    io.require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and
               not drives.flags(fd) & UNSAFE, CHANGED)
    return fingerprint(info)


def scan(drives, folder):
    result = Folder(folder, [], [])

    def walk(parent, path):
        for name in sorted(os.listdir(parent)):
            relative = str(path / name)
            try:
                io.require(allowed(name), CHANGED)
                info = os.stat(name, dir_fd=parent, follow_symlinks=False)
                with ExitStack() as stack:
                    if stat.S_ISDIR(info.st_mode):
                        walk(descend(stack, parent, (name,), flags=drives.flags), path / name)
                    else:
                        io.require(stat.S_ISREG(info.st_mode), CHANGED)
                        fd = pin(stack, name, READ, parent)
                        result.files.append({"path": relative, "stamp": inspect_file(drives, fd)})
            except (ValueError, FileNotFoundError, PermissionError):
                result.left.append(relative)

    parts = personal(folder)
    with ExitStack() as stack:
        who, home = drives.roots(stack)
        try:
            root = descend(stack, who, parts, flags=drives.flags)
        except FileNotFoundError:
            return result
        except (ValueError, NotADirectoryError, PermissionError):
            result.left.append(folder)
            return result
        walk(root, Path(folder))
    return result


def read_record(path):
    record = io.json_file(io.checked(path.parent, path.name))
    io.require(record["digest"] == io.key(record["body"]), "The saved move needs a fresh review.")
    return record["body"]


def record(path, body):
    io.write_file(path, io.canonical({"digest": io.key(body), "body": body}))


def available(parent, name):
    for n in range(1, 100000):
        candidate = name if n == 1 else f"{Path(name).stem} ({n}){Path(name).suffix}"
        try:
            os.stat(candidate, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            return candidate
    raise FileExistsError(name)


class NeedsWindows(Exception):
    """There is a durable plan. Only Windows may repair this source."""
    def __init__(self, *, full=False):
        self.full = full
        super().__init__("Windows needs to check its drive. Your files are safe in BrOS or Windows.")


@dataclass(frozen=True)
class Progress:
    """Display only. Take the boundary from the worker, never a UI counter or an intent."""
    job: str
    index: int
    count: int
    moved: int
    remaining: int
    next_file: str
    game: str | None
    check: bool


class NeedsSpace(OSError):
    """Advisory snapshot. Only the journal and a fresh observation can resume."""
    def __init__(self, progress, app, required, free):
        super().__init__(errno.ENOSPC, "BrOS needs more room for this move.")
        self.progress = progress
        self.job, self.index = progress.job, progress.index
        self.app = app
        self.required, self.free = required, free


def readonly(fd):
    return bool(os.fstatvfs(fd).f_flag & os.ST_RDONLY)


def cancel_pending(home):
    # Withdrawing consent must work even if Windows has disappeared.
    with ExitStack() as stack:
        state = descend(stack, pin(stack, home, DIR), Path(STATE).parts)
        root = Path(f"/proc/self/fd/{state}")
        io.assert_private(root)
        with io.lock(root / "lock"):
            (root / "plan").unlink(missing_ok=True)
            os.fsync(state)


def groups(files):
    result = {}
    last = None
    for item in files:
        app = item.get("app")
        if app:
            io.require(app == last or app not in result, CHANGED)
            result.setdefault(app, []).append(item)
        last = app
    return result


def paths(drives, item):
    import move_in_steam as games
    if "app" in item:
        return games.route(drives, item)
    return personal(item["path"]), destination(item["path"])


def source_root(stack, drives, who, item):
    if "app" not in item:
        return who
    view = item["view"]
    return pin(stack, drives.letters[view] if view else drives.windows, DIR)


def any_readonly(drives, who, files):
    with ExitStack() as stack:
        return readonly(who) or any(readonly(pin(stack, drives.letters[k], DIR))
                                    for k in {f.get("view") for f in files} if k)


class Move:
    def __init__(self, drives, progress=lambda *args: None, checkpoint=lambda step: None):
        self.drives = drives
        self.progress = progress
        self.step = checkpoint

    @contextmanager
    def session(self):
        with ExitStack() as stack:
            self.who, self.home = self.drives.roots(stack)
            state = descend(stack, self.home, Path(STATE).parts, create=True)
            root = Path(f"/proc/self/fd/{state}")
            io.assert_private(root)
            self.plan = root / "plan"
            self.cursor = root / "cursor"
            with io.lock(root / "lock"):
                yield

    def start(self, folders, check, expected, *, rates=None):
        import move_in_steam as games
        files = [item for folder in folders for item in folder.files]
        io.require(type(check) is bool and files and len({(f.get("view"), f["path"]) for f in files}) == len(files),
                   "Pick each folder only once.")
        with self.session():
            io.require(not self.plan.exists(), "A move is already in progress.")
            self.drives.verify(self.who, self.home, expected)
            io.require(not any_readonly(self.drives, self.who, files), "Windows needs to check this drive first.")
            if selected := groups(files):
                games.validate(self.drives, selected)
            self.cursor.unlink(missing_ok=True)
            # Bind the job (and every cursor and Steam marker) to the exact
            # approval, including a pause before the first publication.
            plan = dict(nonce=uuid4().hex, source=expected, profile=self.drives.profile,
                        files=files, check=check, rates=rates)
            job = io.key(plan)
            record(self.plan, dict(plan, id=job))
            self.step("approved")
            return self._run(job)

    def resume(self, expected_job=None):
        with self.session():
            if self.plan.exists():
                return self._run(expected_job)

    def cancel(self):
        cancel_pending(self.drives.home)

    def _run(self, expected_job=None):
        import move_in_steam as games
        plan = read_record(self.plan)
        job = plan["id"]
        io.require(expected_job is None or expected_job == job, CHANGED)
        if "nonce" in plan:
            io.require(job == io.key({k: v for k, v in plan.items() if k != "id"}), CHANGED)
        else:
            # Previous journals used a random UUID, including in file markers.
            io.require(re.fullmatch("[0-9a-f]{32}", job), CHANGED)
        self.expected = plan["source"]
        self.check = plan["check"]
        io.require(plan["profile"] == self.drives.profile and type(self.check) is bool, CHANGED)
        self.drives.verify(self.who, self.home, self.expected)
        saved = read_record(self.cursor) if self.cursor.exists() else None
        start = 0
        if saved:
            start = saved["index"]
            io.require(saved["job"] == job and type(start) is int and 0 <= start < len(plan["files"]), CHANGED)
        # A receipt per deferred removal keeps appending work linear. The
        # cursor cannot pass an item until its receipt or deletion is durable.
        self.read_only = any_readonly(self.drives, self.who, plan["files"])
        self.approved = plan["files"]
        self.job = job
        self.games = groups(self.approved)
        self.budgeted_app = None
        for group in self.games.values():
            io.require(group[-1].get("manifest") and not any("manifest" in f for f in group[:-1]), CHANGED)
        self.prefix = "waiting-" + plan["id"] + "-"
        queued = {}
        for name in os.listdir(self.plan.parent):
            if name.startswith(self.prefix):
                entry = read_record(self.plan.parent / name)
                i = entry["index"]
                io.require(entry["job"] == plan["id"] and 0 <= i <= start
                           and name == self.prefix + str(i), CHANGED)
                queued[i] = entry
        if not self.read_only:
            for i, entry in sorted(queued.items()):
                item = plan["files"][i]
                self.progress(i, item, None)
                self.one(item, dict(index=i, job=plan["id"]), entry)
                (self.plan.parent / (self.prefix + str(i))).unlink()
                io.sync_dir(self.plan.parent)
                self.step("settled")
        for index in range(start, len(plan["files"])):
            if index not in queued:
                item = plan["files"][index]
                self.progress(index, item, None)
                try:
                    self.one(item, dict(index=index, job=plan["id"]), saved)
                except OSError as error:
                    if self.read_only and error.errno in (errno.ENOSPC, errno.EDQUOT):
                        raise NeedsWindows(full=True) from error
                    raise
                self.step("complete")
            saved = None
        if self.games:
            games.register(self.home, self.drives)
        if self.read_only:
            raise NeedsWindows()
        self.plan.unlink()
        io.sync_dir(self.plan.parent)
        self.step("finished")
        return len(plan["files"])

    def defer(self, receipt, original):
        record(self.plan.parent / (self.prefix + str(receipt["index"])),
               dict(receipt, original=original))
        self.step("deferred")

    def progress_at(self, index):
        item = self.approved[index]
        game = self.games.get(item.get("app"))
        moved = sum(f["stamp"][1] for i, f in enumerate(self.approved) if i < index)
        remaining = sum(f["stamp"][1] for i, f in enumerate(self.approved) if i >= index)
        return Progress(self.job, index, len(self.approved), moved, remaining,
                        portable(Path(item["path"]).name),
                        portable(game[-1]["manifest"]) if game else None, self.check)

    def check_room(self, cursor, item):
        app = item.get("app")
        if app and app == self.budgeted_app:
            return
        required = item["stamp"][1]
        if app:
            # First unpublished file on this run. A saved intent might
            # have linked successfully, or it might need another copy.
            game = self.games[app]
            first = game.index(item)
            required = sum(game[i]["stamp"][1] for i in range(first, len(game)))
        free = io.free(self.home)
        if required > free:
            raise NeedsSpace(self.progress_at(cursor["index"]), app, required, free)
        self.budgeted_app = app

    def one(self, item, cursor, saved):
        import move_in_steam as games
        parts, names = paths(self.drives, item)
        game = self.games.get(item.get("app"))
        if game and "manifest" not in item and not (saved and "original" in saved):
            games.vacant(self.drives, ("steamapps", f"appmanifest_{item['app']}.acf"))
        io.require(len(parts) >= 2, CHANGED)
        if not saved:
            self.check_room(cursor, item)
        with ExitStack() as stack:
            root = source_root(stack, self.drives, self.who, item)
            parent = descend(stack, root, parts[:-1], flags=self.drives.flags)
            output = descend(stack, self.home, names[:-1], create=True)
            self.step("directories")
            target = None
            if saved:
                name = saved["name"]
                io.require(name and "/" not in name and name not in (".", "..")
                           and (not game or name == names[-1]), CHANGED)
                try:
                    target = pin(stack, name, READ, output)
                except FileNotFoundError:
                    # An intent can precede publication. A pending removal cannot.
                    io.require("original" not in saved, CHANGED)
                if target is not None:
                    info = os.fstat(target)
                    io.require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and
                               [info.st_ino, info.st_size, info.st_mtime_ns] == saved["file"] and
                               os.getxattr(target, MARK) == saved["token"].encode(), CHANGED)
            try:
                src = pin(stack, parts[-1], READ, parent)
            except FileNotFoundError:
                # Only a durable publication can explain an absent original.
                io.require(target is not None, CHANGED)
                if self.read_only:
                    self.defer(saved, False)
                else:
                    os.fsync(parent)
                return
            io.require(inspect_file(self.drives, src) == item["stamp"], CHANGED)
            with exclusive(src):
                pass  # don't spend time on an open file
            self.step("idle")

            def update(event):
                self.step(event.phase)
                self.progress(cursor["index"], item, event)

            if target is None:
                if saved:
                    self.check_room(cursor, item)
                # A cut, ENOSPC or a failed check discards the anonymous inode.
                target = os.open(".", os.O_TMPFILE | os.O_RDWR, 0o600, dir_fd=output)
                stack.callback(os.close, target)
                self.step("temporary")
                receipt = local_copy.copy_file(src, target, check=self.check, progress=update)
                self.step("checked")
                token = games.marker(cursor["job"], item) if game else uuid4().hex
                os.setxattr(target, MARK, token.encode())
                os.utime(target, ns=(item["stamp"][2], item["stamp"][2]))
                os.fsync(target)
                info = os.fstat(target)
                name = names[-1] if game else available(output, names[-1])
                saved = dict(cursor, name=name, token=token,
                             file=[info.st_ino, info.st_size, info.st_mtime_ns])
                record(self.cursor, saved)
                self.step("intent")
                if "manifest" in item:
                    self.step("manifest-ready")
                    games.vacant(self.drives, names[len(self.drives.steam_library):])
                    games.check_payload(self.home, self.drives.steam_library, game, cursor["job"])
                # linkat with AT_SYMLINK_FOLLOW publishes without replacement.
                os.link(f"/proc/self/fd/{target}", name, dst_dir_fd=output, follow_symlinks=True)
                published = local_copy.stamp(os.fstat(target))
                self.step("linked")
            else:
                receipt = local_copy.compare_file(src, target, check=self.check or "original" in saved,
                                                  progress=update)
                published = receipt.destination
            os.fsync(target)
            os.fsync(output)
            self.step("published")
            self.step("retire")
            self.drives.verify(self.who, self.home, self.expected)
            with exclusive(src), exclusive(target):
                again = descend(stack, self.home, names[:-1])
                fresh = source_root(stack, self.drives, self.who, item)
                origin = descend(stack, fresh, parts[:-1], flags=self.drives.flags)
                current = os.stat(name, dir_fd=again, follow_symlinks=False)
                before = os.stat(parts[-1], dir_fd=origin, follow_symlinks=False)
                io.require(identity(parent) == identity(origin) and identity(output) == identity(again)
                           and os.path.samestat(current, os.fstat(target)) and current.st_nlink == 1
                           and local_copy.stamp(current) == published
                           and current.st_size == receipt.size and current.st_mtime_ns == item["stamp"][2]
                           and os.path.samestat(before, os.fstat(src)) and receipt.source_matches(src)
                           and inspect_file(self.drives, src) == item["stamp"]
                           and all(fcntl.fcntl(fd, fcntl.F_GETLEASE) == fcntl.F_WRLCK for fd in (src, target)),
                           CHANGED)
                if self.read_only:
                    self.defer(saved, True)
                    return
                io.require(not readonly(parent), DISCONNECTED)
                os.unlink(parts[-1], dir_fd=parent)
                os.fsync(parent)
            self.step("flushed")
