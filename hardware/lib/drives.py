"""USB drives and cards, and the safe way to take one out.

UDisks does the work, with the same calls and the same rights as Files. Nothing is ever forced: a drive that is
still in use stays open, and the answer names what is using it.
"""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hardware.lib.inventory import _display  # noqa: E402

NAME = "org.freedesktop.UDisks2"
TOP = "/org/freedesktop/UDisks2"
DRIVE, BLOCK, FILES, CRYPT, SWAP = (f"{NAME}.{part}" for part in ("Drive", "Block", "Filesystem", "Encrypted", "Swapspace"))
FOREVER = 2**31 - 1  # A slow stick can need minutes for its last writes.
MEDIA = ("/run/media/", "/media/")
SHELLS = {"bash", "zsh", "fish", "sh", "nu"}
# Words that say "a drive" without saying which one.
PLAIN = {"a", "an", "the", "my", "this", "that", "usb", "thumb", "flash", "external", "removable", "portable", "hard",
         "drive", "drives", "stick", "disk", "device", "key", "sd", "memory", "card", "please", "now", "safely", "bro"}


class Failed(Exception):
    """UDisks said no. `busy` when files on the drive are still open."""
    def __init__(self, kind=""):
        super().__init__(kind)
        self.busy = kind.endswith(".DeviceBusy")
        self.denied = "NotAuthorized" in kind
        self.gone = kind.endswith((".NotMounted", ".UnknownObject", ".UnknownMethod"))


class UDisks:
    def __init__(self):
        from gi.repository import Gio, GLib
        self.gio, self.glib = Gio, GLib
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)

    def objects(self):
        try:
            return self.bus.call_sync(NAME, TOP, "org.freedesktop.DBus.ObjectManager", "GetManagedObjects", None,
                                      self.glib.VariantType("(a{oa{sa{sv}}})"), 0, 10000, None).unpack()[0]
        except self.glib.Error as error:
            raise Failed(self.gio.DBusError.get_remote_error(error) or "") from error

    def call(self, path, interface, method):
        options = self.glib.Variant("(a{sv})", ({"auth.no_user_interaction": self.glib.Variant("b", True)},))
        try:
            self.bus.call_sync(NAME, path, interface, method, options, None, 0, FOREVER, None)
        except self.glib.Error as error:
            raise Failed(self.gio.DBusError.get_remote_error(error) or "") from error


def connect():
    """Tests reach only a stand-in service on their own bus."""
    guarded = os.environ.get("HYPRBRO_NO_LIVE") == "1" or os.environ.get("HYPRBRO_TEST_SANDBOX")
    if guarded and not os.environ.get("DBUS_SYSTEM_BUS_ADDRESS"):
        return None
    try:
        return UDisks()
    except Exception:  # No system bus, or no PyGObject.
        return None


@dataclass(frozen=True)
class Volume:
    path: str
    label: str
    mounts: tuple[str, ...]
    locked_by: str = ""  # the encrypted partition behind it
    format: str = ""


@dataclass(frozen=True)
class Drive:
    path: str
    name: str
    size: str
    words: frozenset
    blocks: frozenset  # sdb, sdb1
    volumes: tuple[Volume, ...]
    media: bool
    power: bool
    system: str = ""  # where the running system uses it

    @property
    def mounts(self):
        return tuple(m for v in self.volumes for m in v.mounts)


def _text(raw):
    return os.fsdecode(bytes(raw)).rstrip("\0") if raw else ""


def _size(total):
    for scale, unit in ((10**12, "TB"), (10**9, "GB"), (10**6, "MB")):
        if total >= scale:
            return f"{total / scale:.3g} {unit}"
    return ""


def _words(text):
    return re.findall(r"\w+", text.casefold())


def read(disks):
    objects = disks.objects()
    blocks = {path: item for path, item in objects.items() if BLOCK in item}
    result = []
    for path, item in objects.items():
        drive = item.get(DRIVE)
        if not drive or drive.get("Optical") or not drive.get("Size"):
            continue
        if drive.get("ConnectionBus") not in ("usb", "sdio") and not drive.get("Removable") and not drive.get("MediaRemovable"):
            continue
        own = {p: b for p, b in blocks.items() if b[BLOCK].get("Drive") == path}
        if not own or all(b[BLOCK].get("HintIgnore") for b in own.values()):
            continue
        volumes, system = [], ""
        for name, block in blocks.items():
            behind = block[BLOCK].get("CryptoBackingDevice", "/")
            if name not in own and behind not in own:
                continue
            if block.get(SWAP, {}).get("Active"):
                system = "its swap space"
            if FILES not in block:
                continue
            mounts = tuple(filter(None, map(_text, block[FILES].get("MountPoints", ()))))
            system = next((m for m in mounts if not m.startswith(MEDIA)), system)
            volumes.append(Volume(name, _display(block[BLOCK].get("IdLabel"), ""), mounts, behind if behind in own else "",
                                  block[BLOCK].get("IdType", "")))
        labels = [v.label for v in sorted(volumes, key=lambda v: not v.mounts) if v.label]
        maker = _display(" ".join(filter(None, (drive.get("Vendor"), drive.get("Model")))), "USB drive")
        result.append(Drive(path, labels[0] if labels else maker, _size(drive["Size"]),
                            frozenset(_words(" ".join((*labels, maker)))),
                            frozenset(Path(_text(b[BLOCK].get("Device"))).name for b in own.values()),
                            tuple(volumes), bool(drive.get("MediaRemovable")), bool(drive.get("CanPowerOff")), system))
    return sorted(result, key=lambda d: (d.name.casefold(), d.path))


def users(mounts, proc=Path("/proc")):
    """Names of this person's programs with something open there. Other accounts' programs can't be read."""
    def inside(path):
        return any(path == m or path.startswith(m + "/") for m in mounts)

    found = {}
    for folder in proc.iterdir():
        if not folder.name.isdigit() or folder.name == str(os.getpid()):
            continue
        try:
            links = [folder / "cwd", folder / "exe", *(folder / "fd").iterdir()]
            paths = [os.readlink(link) for link in links if link.is_symlink()]
            paths += ["/" + line.partition("/")[2] for line in (folder / "maps").read_text(errors="replace").splitlines()]
            if any(map(inside, paths)):
                found[called(folder)] = None
        except OSError:
            continue
    return list(found)


def called(folder):
    name = (folder / "comm").read_text(errors="replace").strip()
    if name in SHELLS:
        return "a terminal that’s in one of its folders"
    if name == "dolphin":
        return "Files"
    command = (folder / "cmdline").read_bytes().decode(errors="replace")
    if "backpack" in command and name.startswith("python"):
        return "Backpack"
    sys.path.insert(0, str(ROOT / "bigbro"))
    import process_catalog
    del sys.path[0]
    program = process_catalog.catalog().match(name)
    return program.name if program and program.name not in ("Python Program", "Command-Line Helper") else _display(name, "a program")


def listed(names):
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


@dataclass(frozen=True)
class Answer:
    done: bool
    text: str
    again: bool = False  # it can work once the person has done what the text says


def eject(disks, drive, *, waiting=lambda: None, proc=Path("/proc")):
    """Close every part of the drive, then let go of it. The answer is what to tell the person."""
    if drive.system:
        return Answer(False, f"The running system uses {drive.name} ({drive.system}), so it has to stay plugged in.")
    late = threading.Timer(1.5, waiting)
    late.daemon = True
    late.start()
    try:
        for volume in drive.volumes:
            for _ in volume.mounts:
                try:
                    disks.call(volume.path, FILES, "Unmount")
                except Failed as error:
                    if error.busy:
                        names = users(volume.mounts, proc)
                        return Answer(False, f"{drive.name} is still in use by {listed(names)}. Close it first." if len(names) == 1
                                      else f"{drive.name} is still in use by {listed(names)}. Close them first." if names
                                      else f"A file on {drive.name} is still open. Close the apps that use it first.", True)
                    if error.denied:
                        return Answer(False, f"Another account opened {drive.name}. Eject it from there.")
                    if not error.gone:
                        return Answer(False, f"{drive.name} didn’t close. Keep it plugged in and try again.", True)
            if volume.locked_by:
                try:
                    disks.call(volume.locked_by, CRYPT, "Lock")
                except Failed:
                    pass
        # Success is what UDisks shows afterward, not the lack of an error.
        now = next((d for d in read(disks) if d.path == drive.path), None)
        if now and now.mounts:
            return Answer(False, f"{drive.name} didn’t close. Keep it plugged in and try again.", True)
        # Everything is written. A stick or card is let go like Files does it; a disk also stops spinning. A card
        # reader is never switched off, because a built-in one would stay off until the next start.
        try:
            if drive.media:
                disks.call(drive.path, DRIVE, "Eject")
            elif drive.power:
                disks.call(drive.path, DRIVE, "PowerOff")
        except Failed:
            pass
        return Answer(True, f"{drive.name} is safe to unplug.")
    except Failed:
        return Answer(False, f"Couldn’t check {drive.name}. Keep it plugged in and try again.", True)
    finally:
        late.cancel()


def find(drives, text):
    words = [w for w in _words(text) if w not in PLAIN]
    found = [d for d in drives if all(w in d.words or w in _words(d.size) for w in words)]
    # "My backup drive" is what it's for, seldom its name.
    return found or (list(drives) if set(words) <= {"backup", "backpack"} else [])


def titled(drive, drives):
    twins = sum(d.name.casefold() == drive.name.casefold() for d in drives) > 1
    return f"{drive.name} {drive.size}".strip() if twins else drive.name


def files_command(mounts):
    app = ["dolphin", "--new-window", *mounts]
    return ["uwsm", "app", "--", *app] if shutil.which("uwsm") else app


def act(op, block, *, waiting=lambda name: None, launch=None):
    """Hardware's two buttons for the drive the kernel calls `block`: "files" or "eject"."""
    disks = connect()
    try:
        drive = disks and next((d for d in read(disks) if block in d.blocks), None)
    except Failed:
        disks = None
    if not disks:
        return Answer(False, "The drive service isn’t answering. Use Files for this drive.")
    if not drive:
        return Answer(False, "This drive isn’t ready. Refresh to check again.")
    if op == "eject":
        answer = eject(disks, drive, waiting=lambda: waiting(drive.name))
        return Answer(answer.done, answer.text + (" Then choose Eject again." if answer.again else ""))
    try:
        (launch or start)(files_command(drive.mounts))
    except OSError:
        return Answer(False, "Files didn’t open.")
    # Opening a drive for the first time stays a choice made in Files (docs/decisions/drive-access.md).
    return Answer(bool(drive.mounts), "" if drive.mounts else f"Choose {drive.name} in the left column of Files to open it.")


def start(command):
    subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def main(args):
    if args[:1] in (["-h"], ["--help"]):
        print("bro eject [NAME]   close a USB drive or card so it’s safe to unplug")
        return 0
    disks = connect()
    try:
        drives = read(disks) if disks else None
    except Failed:
        drives = None
    if drives is None:
        print("The drive service isn’t answering. Eject the drive in Files.")
        return 1
    if not drives:
        print("No USB drive is plugged in.")
        return 1
    found = find(drives, " ".join(args))
    if len(found) != 1:
        names = [f"bro eject {titled(d, drives)}" for d in (found or drives)]
        lead = "More than one drive is plugged in" if found else "No drive with that name is plugged in"
        print(f"{lead}. Say: {' or '.join(names)}")
        return 1
    drive = found[0]
    answer = eject(disks, drive, waiting=lambda: print(f"Finishing the last writes to {drive.name}. Keep it plugged in.", flush=True))
    print(answer.text + (f" Then say: bro eject {titled(drive, drives)}" if answer.again else ""))
    return 0 if answer.done else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
