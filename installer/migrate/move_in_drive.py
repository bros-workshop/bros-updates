#!/usr/bin/python3 -IB
"""Move In's drive helper. It runs as root through pkexec, after the person gave a password.

One run serves one Move In, so there is one password. The screen writes a line and reads one back:

  scan                    List the Windows drives in this PC and whose folders they hold. Read-only.
  hold PARTUUID PROFILE   Get that drive ready and open it read-write for the caller under
                          /run/bros/move-in/UID/Windows. "close" closes it cleanly.

It closes the drive and ends when the screen closes its end or goes away.

It only touches an internal NTFS partition that holds a Windows Users folder.
It never forces a mount and never unlocks BitLocker. It does two chores itself.
It lets go of a Fast Startup session: Windows saved no open apps there, so it
starts normally next time, and it turns Fast Startup off when the registry is
settled, like BrOS setup does. And it clears Windows' "check this drive" flag
(a Linux mount or a power cut can leave it) after read-only checks find no
errors. A drive with real errors opens read-only and Windows repairs it.
Every argument is checked again here; the caller is not trusted.
"""
import json
import os
from pathlib import Path
import pwd
import signal
import stat
import struct
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
if not (HERE / "winshare.py").is_file():
    HERE = HERE.parent / "windows/share"
sys.path.insert(0, str(HERE))
import winshare  # noqa: E402

BASE = Path("/run/bros/move-in")
BASIC = {winshare.BASIC_DATA, "0x7"}
SKIP = winshare.SKIP_USER_DIRS | {"administrator", "wdagutilityaccount", "guest", "defaultuser0"}
PERSONAL = ("documents", "pictures", "desktop", "downloads", "music", "videos", "ntuser.dat")
POWER = "Control\\Session Manager\\Power"
OPTIONS = "nosuid,nodev,noexec,noatime"
ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}

BITLOCKER = ("Windows locks this drive with BitLocker. In Windows, open Settings, search for "
             "\"Device encryption\" or \"Manage BitLocker\", turn it off and wait until it says Off. "
             "Then come back to BrOS.")
HIBERNATED = ("Windows is asleep with apps still open. Restart into Windows, save your work, "
              "then choose Restart from the Start menu to come back to BrOS.")
CHECK = ("Windows needs to check its drive. Restart into Windows once and let it start fully, "
         "then come back to BrOS.")
OPEN = "The Windows drive is open in Files. Eject it there, then try again."
STEPS = {"bitlocker": BITLOCKER, "hibernated": HIBERNATED, "check": CHECK, "open": OPEN}


def run(*args):
    return subprocess.run([str(a) for a in args], capture_output=True, text=True, env=ENV)


# Read-only checks before the check flag is cleared. ntfs-3g.probe confirms no
# hibernation and a settled journal (ntfsfix would empty one), ntfsfix compares
# $MFT with its mirror and the boot sectors, ntfsresize walks every record against
# the cluster bitmap. None of them writes.
CHECKS = (("ntfs-3g.probe", "--readwrite"), ("ntfsfix", "--no-action"),
          ("ntfsresize", "--info", "--force", "--no-progress-bar"))


def clear_check_flag(path):
    """Clear the dirty flag when the read-only checks find no errors. True when it's gone."""
    try:
        if any(run(*check, path).returncode for check in CHECKS):
            return False
        if run("ntfsfix", "--clear-dirty", path).returncode:
            return False
        ntfs = winshare.probe_ntfs(path)
    except (OSError, winshare.Refused):
        return False
    return not ntfs["dirty"]


def find(folder, name):
    """Windows names ignore case."""
    try:
        for entry in os.listdir(folder):
            if entry.casefold() == name.casefold():
                return Path(folder) / entry
    except OSError:
        pass
    return None


# ---------------------------------------------------------------- registry

class Hive:
    """Just enough of a regf hive to read and flip one DWORD in place."""

    def __init__(self, data):
        if data[:4] != b"regf" or len(data) < 8192 or data[4096:4100] != b"hbin":
            raise ValueError("Not a registry hive.")
        self.data = data
        self.clean = struct.unpack_from("<I", data, 4)[0] == struct.unpack_from("<I", data, 8)[0]
        self.root = struct.unpack_from("<I", data, 36)[0]

    def cell(self, offset):
        start = 4096 + offset + 4
        if not 4096 < start < len(self.data) - 4:
            raise ValueError("Registry cell out of range.")
        return start

    def u16(self, at):
        return struct.unpack_from("<H", self.data, at)[0]

    def u32(self, at):
        return struct.unpack_from("<I", self.data, at)[0]

    def name(self, at, length, compressed):
        raw = self.data[at:at + length]
        return raw.decode("latin-1") if compressed else raw.decode("utf-16-le", "replace")

    def children(self, nk):
        count, listing = self.u32(nk + 20), self.u32(nk + 28)
        if count and listing != 0xFFFFFFFF:
            yield from self.listing(self.cell(listing), 0)

    def listing(self, at, depth):
        if depth > 2:
            raise ValueError("Registry list too deep.")
        kind, count = self.data[at:at + 2], self.u16(at + 2)
        step = 8 if kind in (b"lf", b"lh") else 4
        if kind not in (b"lf", b"lh", b"li", b"ri"):
            raise ValueError("Unknown registry list.")
        for i in range(count):
            child = self.cell(self.u32(at + 4 + step * i))
            if kind == b"ri":
                yield from self.listing(child, depth + 1)
            else:
                yield child

    def key(self, path):
        nk = self.cell(self.root)
        for part in path.split("\\"):
            for child in self.children(nk):
                if self.data[child:child + 2] != b"nk":
                    raise ValueError("Unknown registry key.")
                if self.name(child + 76, self.u16(child + 72), self.u16(child + 2) & 0x20).casefold() == part.casefold():
                    nk = child
                    break
            else:
                return None
        return nk

    def dword(self, nk, wanted):
        """(file offset of the inline data, value) for a REG_DWORD, else None."""
        count, listing = self.u32(nk + 36), self.u32(nk + 40)
        if not count or listing == 0xFFFFFFFF:
            return None
        values = self.cell(listing)
        for i in range(count):
            vk = self.cell(self.u32(values + 4 * i))
            if self.data[vk:vk + 2] != b"vk":
                raise ValueError("Unknown registry value.")
            length, size, _, kind, flags = struct.unpack_from("<HIIIH", self.data, vk + 2)
            if self.name(vk + 20, length, flags & 1).casefold() == wanted.casefold():
                if kind != 4 or size != 0x80000004:
                    return None
                return vk + 8, self.u32(vk + 8)
        return None

    def fast_startup(self):
        """(offset, value) of HiberbootEnabled in the current control set, or None."""
        select = self.key("Select")
        current = select and self.dword(select, "Current")
        if not current:
            return None
        power = self.key(f"ControlSet{current[1]:03d}\\{POWER}")
        return power and self.dword(power, "HiberbootEnabled")


def hive_path(root):
    folder = root
    for part in ("Windows", "System32", "config", "SYSTEM"):
        folder = find(folder, part)
        if folder is None:
            return None
    return folder


def fast_startup(root):
    """True when Windows has Fast Startup on, False when off, None when unknown."""
    path = hive_path(root)
    if path is None:
        return None
    try:
        found = Hive(path.read_bytes()).fast_startup()
    except (OSError, ValueError, struct.error):
        return None
    return None if found is None else found[1] == 1


def session(root):
    """True when hiberfil.sys holds a saved session Windows would bring back."""
    path = find(root, "hiberfil.sys")
    if path is None:
        return False
    with open(path, "rb") as stream:
        return stream.read(4).lower() in winshare.HIBERNATED


# ---------------------------------------------------------------- drives

def partitions(lsblk=None):
    """Internal partitions that could hold Windows, with their disk."""
    cols = "NAME,PATH,TYPE,SIZE,PARTUUID,PARTTYPE,FSTYPE,MOUNTPOINTS,RO,RM,TRAN,LABEL,MAJ:MIN"
    tree = lsblk if lsblk is not None else json.loads(run("lsblk", "-J", "-b", "-o", cols).stdout or "{}")
    found = []

    def walk(devices, disk):
        for dev in devices or ():
            if dev.get("type") == "disk":
                walk(dev.get("children"), dev)
            elif dev.get("type") == "part" and disk is not None:
                found.append((dev, disk))
    walk(tree.get("blockdevices"), None)
    out = []
    for dev, disk in found:
        if lsblk is None and not (dev.get("parttype") and dev.get("partuuid")):
            dev = probed(dev)
        if (dev.get("parttype") or "").lower() not in BASIC or not dev.get("partuuid"):
            continue
        if disk.get("rm") or dev.get("rm") or disk.get("tran") in ("usb", "mmc", "sdio"):
            continue  # Move In works with drives inside the PC.
        if (dev.get("fstype") or "").lower() not in ("ntfs", "bitlocker", ""):
            continue
        out.append(dev)
    return out


def probed(dev):
    """Read the partition entry directly when udev hasn't recorded it yet."""
    out = run("blkid", "-p", "-o", "export", "--", dev["path"]).stdout
    fields = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    return dict(dev, parttype=fields.get("PART_ENTRY_TYPE"), partuuid=fields.get("PART_ENTRY_UUID"),
                fstype=fields.get("TYPE", dev.get("fstype")))


def holders(dev):
    return winshare.holders(Path(dev["path"]).name)


def mounted(dev):
    return any(dev.get("mountpoints") or []) or os.path.realpath(dev["path"]) in winshare._mounted_sources()


FLAGS = {"ro": 1, "nosuid": 2, "nodev": 4, "noexec": 8, "noatime": 1024}


def _libc():
    import ctypes
    return ctypes, ctypes.CDLL(None, use_errno=True)


def mount(dev, target, options):
    """mount(2) directly: no fstab, helpers or user-supplied options are consulted."""
    ctypes, libc = _libc()
    flags, data = 0, []
    for option in options.split(","):
        if option in FLAGS:
            flags |= FLAGS[option]
        elif option != "rw":
            data.append(option)
    if libc.mount(dev["path"].encode(), str(target).encode(), b"ntfs3", ctypes.c_ulong(flags),
                  ",".join(data).encode()):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), dev["path"])


def unmount(target, *, patient=True):
    ctypes, libc = _libc()
    for _ in range(50 if patient else 1):
        if not os.path.ismount(target) or not libc.umount2(str(target).encode(), 0):
            return True
        time.sleep(0.2)
    # Still in use: detach now; the driver closes the volume when the last file does.
    libc.umount2(str(target).encode(), 2)
    return False


def private_point():
    BASE.mkdir(parents=True, exist_ok=True, mode=0o755)
    point = BASE / ".probe"
    if os.path.ismount(point):
        unmount(point)
    point.mkdir(exist_ok=True, mode=0o700)
    info = point.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0:
        raise OSError("unsafe probe folder")
    os.chmod(point, 0o700)
    return point


def people(root):
    users = find(root, "Users")
    if users is None:
        return []
    out = []
    for entry in sorted(os.listdir(users)):
        path = users / entry
        if (entry.startswith((".", "$")) or entry.casefold() in SKIP or path.is_symlink()
                or not path.is_dir()):
            continue
        try:
            inside = {name.casefold() for name in os.listdir(path)}
        except OSError:
            continue
        if inside & set(PERSONAL):
            out.append(entry)
    return out


def look(dev):
    """Facts about one partition. Read-only, through a root-only mount."""
    facts = {"partuuid": dev["partuuid"].lower(), "device": dev["path"], "size": int(dev.get("size") or 0),
             "label": dev.get("label") or "", "people": [], "windows": False, "state": "ready"}
    try:
        ntfs = winshare.probe_ntfs(dev["path"])
    except winshare.Refused as refused:
        if refused.code == "bitlocker":
            return facts | {"state": "bitlocker"}
        if refused.code in ("not-ntfs", "bad-boot", "short-read"):
            return None
        return facts | {"state": "check"}
    facts["serial"] = ntfs["serial"]
    if ntfs["size"] > facts["size"] > 0:
        return None
    if mounted(dev):
        return facts | {"state": "open"}
    if holders(dev):
        return None
    point = private_point()
    try:
        mount(dev, point, "ro," + OPTIONS)
    except OSError:
        return facts | {"state": "check"}
    try:
        facts["people"] = people(point)
        facts["windows"] = find(point, "Windows") is not None
        if session(point):
            # A saved session with Fast Startup on is Windows' quick start.
            # Anything else may hold someone's open apps.
            facts["state"] = "fast-startup" if fast_startup(point) else "hibernated"
    finally:
        unmount(point)
    if ntfs["dirty"] or ntfs["chkdsk"]:
        # Only the dirty flag on an otherwise ready drive: hold() may clear it.
        facts["flagged"] = facts["state"] == "ready" and not ntfs["chkdsk"]
        facts["state"] = "check"
    if not facts["people"]:
        return None
    return facts


def scan(lsblk=None):
    out = []
    for dev in partitions(lsblk):
        facts = look(dev)
        if facts:
            out.append(facts)
    return out


def let_go_of_fast_startup(dev):
    """Discard the Fast Startup session and turn Fast Startup off. Returns the chores done."""
    point = private_point()
    mount(dev, point, "rw," + OPTIONS)
    done = []
    try:
        path = find(point, "hiberfil.sys")
        if path is not None:
            fd = os.open(path, os.O_WRONLY | os.O_NOFOLLOW)
            try:
                os.pwrite(fd, bytes(4096), 0)
                os.fsync(fd)
            finally:
                os.close(fd)
            done.append("Closed the Fast Startup session Windows saved at shutdown")
        hive = hive_path(point)
        if hive is not None:
            with open(hive, "r+b") as stream:
                data = stream.read()
                try:
                    parsed = Hive(data)
                    found = parsed.fast_startup() if parsed.clean else None
                except (ValueError, struct.error):
                    found = None
                if found and found[1] != 0:
                    stream.seek(found[0])
                    stream.write(struct.pack("<I", 0))
                    stream.flush()
                    os.fsync(stream.fileno())
                    done.append("Turned off Fast Startup in Windows")
    finally:
        os.sync()
        unmount(point)
    return done


# ---------------------------------------------------------------- holding

def owner():
    raw = os.environ.get("PKEXEC_UID", "")
    if os.geteuid() != 0 or not raw.isdigit() or int(raw) == 0:
        raise SystemExit("Move In's drive helper runs through pkexec for a person.")
    user = pwd.getpwuid(int(raw))
    return user.pw_uid, user.pw_gid


def say(**fields):
    print(json.dumps(fields), flush=True)


def write_setup(root, data):
    temp = root / ".setup.json"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "w") as stream:
        json.dump(data, stream)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, root / "setup.json")


def hold(partuuid, profile, *, stdin=sys.stdin):
    uid, gid = owner()
    import fcntl
    BASE.mkdir(parents=True, exist_ok=True, mode=0o755)
    os.chmod(BASE.parent, 0o755)
    os.chmod(BASE, 0o755)
    lock = os.open(BASE / f".{uid}.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _hold(uid, gid, partuuid, profile, stdin)
    except BlockingIOError:
        say(state="busy")
    finally:
        os.close(lock)


def _hold(uid, gid, partuuid, profile, stdin):
    root = BASE / str(uid)
    windows = root / "Windows"
    # Tidy anything a killed helper left behind.
    (root / "setup.json").unlink(missing_ok=True)
    if os.path.ismount(windows):
        unmount(windows)
    root.mkdir(exist_ok=True, mode=0o755)
    os.chown(root, 0, 0)
    os.chmod(root, 0o755)
    windows.mkdir(exist_ok=True, mode=0o755)
    os.chown(windows, 0, 0)

    facts = next((f for f in scan() if f["partuuid"] == partuuid.lower()), None)
    if facts is None or profile not in facts["people"] and facts["state"] not in ("bitlocker", "open"):
        return say(state="missing")
    if facts["state"] in ("bitlocker", "open"):
        return say(state=facts["state"], step=STEPS[facts["state"]])
    dev = {"path": facts["device"]}
    chores = []
    if facts["state"] == "check" and facts.get("flagged") and clear_check_flag(facts["device"]):
        chores.append("Checked the drive and cleared Windows’ drive check flag")
        facts = next((f for f in scan() if f["partuuid"] == partuuid.lower()), None)
        if facts is None or profile not in facts["people"]:
            return say(state="missing")
    if facts["state"] == "fast-startup":
        chores = let_go_of_fast_startup(dev)
        facts = next((f for f in scan() if f["partuuid"] == partuuid.lower()), None)
        if facts is None or profile not in facts["people"]:
            return say(state="missing")
    readonly = facts["state"] != "ready"
    ident = f"uid={uid},gid={gid},umask=077,windows_names"
    mount(dev, windows, ("ro," if readonly else "rw,") + OPTIONS + "," + ident)
    try:
        if not readonly and (os.statvfs(windows).f_flag & os.ST_RDONLY or session(windows)):
            readonly, facts["state"] = True, "check"
        step = STEPS.get(facts["state"])
        write_setup(root, {"synthetic": False, "owner": uid, "profile": profile,
                           "uuids": [facts["serial"]], "partuuid": facts["partuuid"],
                           "label": facts["label"], "letters": {"C": "Windows"} if facts["windows"] else {},
                           "steam_account": None, "readonly": readonly, "step": step})
        say(state=facts["state"], readonly=readonly, chores=chores, step=step)
        for line in stdin:
            if line.strip() == "close":
                break
    finally:
        (root / "setup.json").unlink(missing_ok=True)
        os.sync()
        tidy = unmount(windows)
        try:
            clean = not winshare.probe_ntfs(facts["device"])["dirty"]
        except winshare.Refused:
            clean = False
        if tidy and not clean and not readonly:
            # ntfs3 marks a volume while it's open read-write. Don't leave the mark behind.
            clean = clear_check_flag(facts["device"])
        say(closed=True, unmounted=tidy, clean=clean)


def serve(stdin=sys.stdin):
    owner()
    for line in stdin:
        verb, _, rest = line.rstrip("\n").partition(" ")
        partuuid, _, profile = rest.partition(" ")
        if verb == "scan":
            say(drives=scan(), steps=STEPS)
        elif verb == "hold" and 0 < len(partuuid) <= 40 and 0 < len(profile) <= 64 \
                and "/" not in profile and profile not in (".", ".."):
            hold(partuuid, profile, stdin=stdin)
        else:
            say(state="missing")


def stop(*_):
    raise SystemExit(0)


def main(argv):
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    if argv == ["open"]:
        serve()
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
