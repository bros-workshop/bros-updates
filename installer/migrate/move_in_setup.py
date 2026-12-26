"""Move In's drives: a private NTFS3 view of Windows and the person's BrOS home.

The drive helper (move_in_drive.py, run through pkexec) finds the Windows
partition, gets it ready and mounts it under /run/bros/move-in/UID/Windows
with a root-owned setup.json. The UI never names a drive path. The offline
test guest supplies the same view for its two virtio drives (synthetic).
"""
from contextlib import ExitStack
from dataclasses import dataclass
import errno
import json
from functools import cached_property
import math
import os
import re
from pathlib import Path
import stat
import subprocess
import threading
import time

import move_in as m
from move_in import io, local_copy

UNAVAILABLE = "BrOS didn't find Windows on this PC."
PASSWORD = "Move In needs your password to open the Windows drive."
HOME_TYPES = {"btrfs", "ext4", "xfs", "f2fs"}


def device(path, types, serial):
    with ExitStack() as stack:
        fd = m.pin(stack, path, m.DIR)
        mount = m.mount_id(fd)
        row, = (line.split() for line in Path("/proc/self/mountinfo").read_text().splitlines()
                if line.startswith(f"{mount} "))
        fs = row[row.index("-") + 1]
        options = set(row[5].split(","))
        io.require(fs in types and row[3] == "/" and ("rw" in options or fs == "ntfs3" and "ro" in options), m.DISCONNECTED)
        if fs == "ntfs3":
            io.require(row[4] == str(path) and {"nosuid", "nodev", "noexec"} <= options, m.DISCONNECTED)
        disk = Path("/sys/dev/block") / row[2]
        io.require(disk.resolve(strict=True).name.startswith("vd") and
                   (disk / "serial").read_text().strip() == serial, m.DISCONNECTED)
        size = int((disk / "size").read_text()) * 512
        uuid, = (link.name for link in Path("/dev/disk/by-uuid").iterdir()
                 if link.is_symlink() and link.exists() and link.stat().st_rdev == os.fstat(fd).st_dev)
        return [serial, uuid, size, fs, os.fstat(fd).st_ino]


def mount_row(fd):
    mount = m.mount_id(fd)
    row, = (line.split() for line in Path("/proc/self/mountinfo").read_text().splitlines()
            if line.startswith(f"{mount} "))
    return row, row[row.index("-") + 1], set(row[5].split(","))


def windows_device(path):
    """The real Windows view: an NTFS3 mount of a whole partition, as the helper made it."""
    with ExitStack() as stack:
        fd = m.pin(stack, path, m.DIR)
        row, fs, options = mount_row(fd)
        io.require(fs == "ntfs3" and row[3] == "/" and row[4] == str(path)
                   and {"nosuid", "nodev", "noexec"} <= options, m.DISCONNECTED)
        disk = Path("/sys/dev/block") / row[2]
        io.require((disk / "partition").is_file(), m.DISCONNECTED)
        # Device numbers can change between starts. The partition's place on its disk can't.
        start, size = (int((disk / name).read_text()) for name in ("start", "size"))
        return [start, size * 512, fs, os.fstat(fd).st_ino]


def home_device(path):
    """BrOS home. A Btrfs subvolume has no block device of its own, so use the filesystem id."""
    with ExitStack() as stack:
        fd = m.pin(stack, path, m.DIR)
        _, fs, options = mount_row(fd)
        io.require(fs in HOME_TYPES and "rw" in options, m.DISCONNECTED)
        return [f"{os.fstatvfs(fd).f_fsid:x}", fs, os.fstat(fd).st_ino]


def real(root, data, uid):
    """The helper's view of a real Windows drive in this PC."""
    windows = root / "Windows"
    home = Path.home()
    io.require(data["owner"] == uid and m.allowed(data["profile"]) and type(data["readonly"]) is bool
               and isinstance(data["uuids"], list) and len(data["uuids"]) == 1
               and re.fullmatch("[0-9A-F]{16}", data["uuids"][0]), UNAVAILABLE)
    mapping = data.get("letters", {})
    io.require(mapping in ({}, {"C": "Windows"}) and data.get("steam_account") is None, UNAVAILABLE)
    letters = {"C": windows} if mapping else {}
    serial = data["uuids"][0]
    io.require(os.path.ismount(windows), UNAVAILABLE)

    def identify():
        return [[serial] + windows_device(windows), home_device(home), [mapping, None]]

    from move_in_steam import library as steam_library
    a, _, _ = identify()
    label = data.get("label") or "Windows"
    io.require(isinstance(label, str) and len(label) <= 64, UNAVAILABLE)
    room = os.statvfs(home)
    return m.Drives(windows, home, data["profile"], f"{label} · {amount(a[2])}",
                    amount(room.f_blocks * room.f_frsize), identify, letters=letters,
                    steam_library=steam_library(home))


def prepared():
    uid = os.getuid()
    root = Path("/run/bros/move-in") / str(uid)
    home = Path.home()
    windows = root / "Windows"
    io.require(uid and root.is_dir(), UNAVAILABLE)
    trusted = io.checked(Path("/"), root.relative_to("/"))
    for folder in (trusted, trusted.parent, trusted.parent.parent):
        info = folder.stat()
        io.require(info.st_uid == 0 and not info.st_mode & 0o022, UNAVAILABLE)
    setup = io.checked(root, "setup.json")
    info = setup.stat()
    io.require(stat.S_ISREG(info.st_mode) and info.st_size < 4096 and info.st_uid == 0
               and not info.st_mode & 0o022, UNAVAILABLE)
    data = io.json_file(setup)
    if data["synthetic"] is False:
        return real(root, data, uid)
    io.require(data["synthetic"] is True and data["owner"] == uid and m.allowed(data["profile"]), UNAVAILABLE)

    # No implicit C:. The broker binds each letter to the Windows view
    # or to a separately qualified synthetic NTFS partition.
    mapping = data.get("letters", {})
    account = data.get("steam_account")
    io.require(isinstance(mapping, dict) and len(set(mapping.values())) == len(mapping)
               and all(re.fullmatch("[A-Z]", k) and v in ("Windows", "Games-" + k)
                       for k, v in mapping.items()), UNAVAILABLE)
    io.require(account is None or isinstance(account, str) and
               re.fullmatch("[1-9][0-9]{0,9}", account) and int(account) < 2**32, UNAVAILABLE)
    letters = {letter: root / name for letter, name in sorted(mapping.items())}

    def identify():
        actual = [device(windows, {"ntfs3"}, "MoveIn-Windows"), device(home, {"ext4"}, "MoveIn-BrOS")]
        for path in letters.values():
            if path != windows:
                actual.append(device(path, {"ntfs3"}, "MoveIn-" + path.name))
        io.require([d[1] for d in actual] == data["uuids"] and len(set(data["uuids"])) == len(actual),
                   m.DISCONNECTED)
        if mapping or account:
            actual.append([mapping, account])
        return actual

    a, b, *_ = identify()
    return m.Drives(windows, home, data["profile"], f"{a[0]} · {amount(a[2])}",
                    f"{b[0]} · {amount(b[2])}", identify, letters=letters, steam_account=account)


HELPER = Path("/usr/local/lib/hyprbro/move-in/move_in_drive.py")


class Blocked(ValueError):
    """One thing to do first. The text says what; restart says whether it's done in Windows."""
    def __init__(self, text, restart=True):
        super().__init__(text)
        self.restart = restart


class NoPassword(ValueError):
    """The password window was closed, or the password was wrong."""


class WindowsDrive:
    """Ask the drive helper for Windows and hold it open while Move In runs.

    One helper serves the whole move, so the password is asked once. It unmounts
    when this process closes it or goes away, even after a crash.
    """
    def __init__(self, helper=HELPER):
        self.helper = helper
        self.proc = None
        self.starting = threading.Lock()  # Closing Move In while the password window comes up still finds it.
        self.answered = self.held = False
        self.status = {}

    def available(self):
        return self.helper.is_file()

    @property
    def running(self):
        """False when the next question needs the password again."""
        return self.answered and self.proc is not None and self.proc.poll() is None

    def ask(self, question):
        if not self.running:
            self.answered = self.held = False
            with self.starting:
                self.proc = subprocess.Popen(["pkexec", "--disable-internal-agent", str(self.helper), "open"],
                                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, close_fds=True)
        proc = self.proc
        if proc is None:
            raise NoPassword(PASSWORD)
        try:
            proc.stdin.write(question + "\n")
            proc.stdin.flush()
            line = proc.stdout.readline()
        except (BrokenPipeError, ValueError):  # ValueError: closed from the other side meanwhile.
            line = ""
        if line.startswith("{"):
            self.answered = True
            return json.loads(line)
        proc, self.proc = self.proc, None
        if proc is None:
            raise NoPassword(PASSWORD)  # Closed while the password window was up.
        # pkexec's own answers: 126 for a closed window, 127 for a refusal.
        if proc.wait() in (126, 127):
            raise NoPassword(PASSWORD)
        raise ValueError(UNAVAILABLE)

    def scan(self):
        data = self.ask("scan")
        return data["drives"], data["steps"]

    def hold(self, drive, profile):
        if self.held and self.running:
            self.ask("close")
        self.held = False
        self.status = self.ask(f"hold {drive['partuuid']} {profile}")
        if self.status["state"] in ("bitlocker", "open"):
            raise Blocked(self.status["step"], restart=self.status["state"] != "open")
        io.require(self.status["state"] not in ("missing", "busy"), UNAVAILABLE)
        self.held = True
        return self.status

    def close(self):
        with self.starting:
            proc, self.proc = self.proc, None
        self.held = False
        if proc and proc.poll() is None:
            try:
                if not self.answered:
                    proc.terminate()  # Takes the password window away. Afterwards it is root's, and ends by itself.
                proc.stdin.close()
            except OSError:
                pass
            try:
                proc.wait(timeout=120)
            except subprocess.TimeoutExpired:
                pass


def choices(drives, saved=None):
    """Every (drive, profile) Move In can open. A saved move picks its own."""
    usable = [(d, p) for d in drives if d["state"] not in ("bitlocker", "open") for p in d["people"]]
    if saved:
        mine = [(d, p) for d, p in usable if p == saved["profile"]
                and d.get("serial") == saved["source"][0][0]]
        return mine[:1]
    return usable


def still_here(saved):
    """Is a saved move's Windows partition in this PC? Reads sysfs only, so it needs no password."""
    start, size = saved["source"][0][1:3]
    for part in Path("/sys/class/block").iterdir():
        try:
            if ((part / "partition").is_file() and int((part / "start").read_text()) == start
                    and int((part / "size").read_text()) * 512 == size):
                return True
        except OSError:
            continue
    return False


def blocked_step(drives, steps):
    """What to do first when no drive can open, or None when there's no Windows at all."""
    for state in ("open", "bitlocker", "check", "hibernated"):
        if any(d["state"] == state for d in drives):
            return Blocked(steps[state], restart=state != "open")
    return None


def amount(n):
    if n == 0:
        return "Empty"
    if n == 1:
        return "1 byte"
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1000:
            return f"{n:.2f}".rstrip("0").rstrip(".") + f" {unit}"
        n /= 1000
    return f"{n:.2f} PB"


def required_space(n):
    """Never round a capacity requirement down."""
    step = 1
    while n >= 1000 * step:
        step *= 1000
    unit = max(1, step // 100)
    return amount((n + unit - 1) // unit * unit) if n else "0 bytes"


def duration(seconds):
    if seconds is None:
        return "time unknown"
    if seconds < 60:
        return "under a minute"
    minutes = round(seconds / 60)
    if minutes < 60:
        return f"about {minutes} min"
    hours, minutes = divmod(minutes, 60)
    return f"about {hours} hr" + (f" {minutes} min" if minutes else "")


@dataclass(frozen=True)
class Rates:
    transfer: float
    verify: float
    per_file: float
    views: dict | None = None

    @cached_property
    def by_view(self):
        return {key: Rates(**values) for key, values in (self.views or {}).items()}

    def for_item(self, item):
        return self.by_view.get(item.get("view", ""), self)

    def estimate(self, folders, check):
        total = 0
        for folder in folders:
            for view, (size, count) in folder.volumes.items():
                # Never borrow another volume's measurement for a missing view.
                rate = self.by_view.get(view) if self.views is not None or view else self
                if rate is None or not rate.valid(check):
                    return None
                total += rate.seconds(size, count, check)
        return total if math.isfinite(total) else None

    def checking(self, folders):
        checked = self.estimate(folders, True)
        if checked is not None:
            return checked - self.estimate(folders, False)

    def valid(self, check):
        def measured(n, *, allow_zero=False):
            return type(n) in (int, float) and math.isfinite(n) and (n >= 0 if allow_zero else n > 0)
        return (measured(self.transfer) and (not check or measured(self.verify))
                and measured(self.per_file, allow_zero=True))

    def seconds(self, size, count, check):
        return size / self.transfer + count * self.per_file + (size / self.verify if check else 0)


@dataclass(frozen=True)
class Staging:
    """Setup's observation for this selection, never a path or a write grant."""
    checked_separate: bool
    usable_bytes: int
    outbound: Rates | None = None  # Windows views to the temporary drive
    inbound: Rates | None = None   # One temporary drive to Home


@dataclass(frozen=True)
class Preview:
    total: int
    free: int
    before_pause: int
    next_bytes: int
    next_game: str | None
    windows_limit: int | None
    staging_short: int | None
    copy_seconds: float | None
    staging_seconds: float | None
    next_file: str | None

    @property
    def ready(self):
        return not self.home_short and self.copy_seconds is not None

    @property
    def home_short(self):
        return max(0, self.total - self.free)

    @property
    def next_short(self):
        return max(0, self.before_pause + self.next_bytes - self.free)


def preview(folders, free, check, rates=None, *, windows_limit=None, staging=None):
    """Compare payloads in review order. No projected bytes enter free."""
    from move_in_steam import Game

    def capacity(n):
        return type(n) is int and n >= 0

    io.require(capacity(free) and type(check) is bool, m.CHANGED)
    size = sum(f.size for f in folders)
    count = sum(len(f.files) for f in folders)
    before = needed = 0
    game = filename = None
    for folder in folders:
        if before + folder.size <= free:
            before += folder.size
            continue
        if isinstance(folder, Game):
            needed, game = folder.size, folder.name
        else:
            # Only visit files in the first personal folder that won't fit.
            for item in folder.files:
                needed = item["stamp"][1]
                if before + needed > free:
                    if "path" in item:
                        filename = m.portable(Path(item["path"]).name)
                    break
                before += needed
        break

    direct = rates.estimate(folders, check) if rates and count else None
    short = staged = None
    if staging and staging.checked_separate is True and capacity(staging.usable_bytes) and count:
        short = max(0, size - staging.usable_bytes)
        if not short and staging.outbound and staging.inbound and staging.inbound.valid(check):
            out = staging.outbound.estimate(folders, check)
            if out is not None:
                seconds = out + staging.inbound.seconds(size, count, check)
                if math.isfinite(seconds):
                    staged = seconds
    return Preview(size, free, before, needed, game,
                   windows_limit if capacity(windows_limit) else None, short, direct, staged, filename)


def measure(drives, folders):
    """Probe at most 8 MiB per source view. Only anonymous files are written."""
    samples = {}
    for folder in folders:
        for item in folder.files:
            key = item.get("view", "")
            if key not in samples or item["stamp"][1] > samples[key]["stamp"][1]:
                samples[key] = item
    if not samples:
        return None
    try:
        rates = {key: sample_rate(drives, item) for key, item in samples.items()}
    except OSError as error:
        if error.errno in (errno.ENOSPC, errno.EDQUOT):
            return None  # Still show sizes and the shortfall in the review.
        raise
    base = rates.get("", next(iter(rates.values())))
    return Rates(base.transfer, base.verify, base.per_file, {key: vars(rate) for key, rate in rates.items()})


def sample_rate(drives, item):
    parts, _ = m.paths(drives, item)
    with ExitStack() as stack:
        who, home = drives.roots(stack)
        root = m.source_root(stack, drives, who, item)
        parent = m.descend(stack, root, parts[:-1], flags=drives.flags)
        src = m.pin(stack, parts[-1], m.READ, parent)
        io.require(m.inspect_file(drives, src) == item["stamp"], m.CHANGED)
        size = min(item["stamp"][1], 8 << 20)
        sample = os.memfd_create("Move In")
        stack.callback(os.close, sample)
        start = time.monotonic()
        if size:
            # Drop only the sampled pages. Some resident NTFS files don't
            # support direct reads, so use an ordinary read there.
            os.posix_fadvise(src, 0, size, os.POSIX_FADV_DONTNEED)
            block = os.pread(src, size, 0)
            io.require(len(block) == size, m.CHANGED)
        else:
            block = os.urandom(65536)
        elapsed = time.monotonic() - start
        io.require(os.write(sample, block) == len(block), m.CHANGED)
        target = os.open(".", os.O_TMPFILE | os.O_RDWR, 0o600, dir_fd=home)
        stack.callback(os.close, target)
        start = time.monotonic()
        os.fsync(target)
        latency = time.monotonic() - start
        start = time.monotonic()
        written = local_copy._drain(local_copy.write_file(sample, target), None)
        middle = time.monotonic()
        local_copy._drain(local_copy.check_file(sample, target, written), None)
        end = time.monotonic()
        return Rates(len(block) / max(elapsed + middle - start, 1e-6),
                     len(block) / max(end - middle, 1e-6), latency)


class Remaining:
    """Weight a partial file by the measured duration of its current pass."""
    def __init__(self, files, rates, check):
        self.files, self.rates, self.check = files, rates, check
        self.start = time.monotonic()
        self.times = [0]
        for item in files:
            self.times.append(self.times[-1] + rates.for_item(item).seconds(item["stamp"][1], 1, check))
        self.offset = None

    def update(self, index, event):
        if self.offset is None:
            self.offset = self.times[index]
        total = self.times[-1] - self.offset
        done = self.times[index] - self.offset
        if event:
            rates = self.rates.for_item(self.files[index])
            if event.phase == "write":
                done += event.done / rates.transfer
            else:
                done += event.size / rates.transfer + event.done / rates.verify
        # Fade the probe out once we have actual timing, including fsync,
        # small files and journal writes on these drives.
        elapsed = time.monotonic() - self.start
        factor = (elapsed + 1) / (done + 1)
        return min(1, done / max(1e-9, total)), max(0, total - done) * factor
