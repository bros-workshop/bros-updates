"""Bind BrOS boot writes to one ESP on the system drive. Standard library only."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from uuid import UUID

ESP = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"
RECORD = "etc/bros-esp.json"
ERROR = "BrOS could not confirm its startup partition."
HELPER = "/usr/local/lib/hyprbro/boot_identity.py"


class Unavailable(ValueError):
    """No boot writes allowed. Keep an interrupted promotion armed."""


class Changed(Unavailable):
    def __init__(self, message, token):
        super().__init__(message)
        self.token = token


def check(condition):
    if not condition:
        raise ValueError(ERROR)


def command(*args):
    return subprocess.check_output(args, text=True, env={"PATH": "/usr/bin", "LC_ALL": "C"}).strip()


def devno(number):
    return f"{os.major(number)}:{os.minor(number)}"


def block(path):
    info = Path(path).stat()
    check(stat.S_ISBLK(info.st_mode))
    return devno(info.st_rdev)


def inventory(root):
    source = command("/usr/bin/findmnt", "-nro", "SOURCE", "--nofsroot", "--mountpoint", root)
    rows = json.loads(command("/usr/bin/lsblk", "--json", "--list", "--output",
                              "KNAME,PKNAME,MAJ:MIN,TYPE,PTUUID,PARTTYPE,PARTUUID,FSTYPE,UUID,"
                              "WWN,SERIAL,LABEL,PARTLABEL,MOUNTPOINTS"))["blockdevices"]
    if root == Path("/") and source == "overlay":
        return rows, saved_copy(rows, Path("/proc/cmdline").read_text())
    return rows, block(source)


def saved_copy(rows, cmdline):
    """A saved copy started from the menu has an overlay as its root. The options it started with name the drive."""
    options = dict(word.split("=", 1) for word in cmdline.split() if "=" in word)
    check(re.fullmatch(r"subvol=/?@/\.snapshots/[1-9][0-9]*/snapshot", options["rootflags"]))
    tag, _, value = options["root"].partition("=")
    if tag != "UUID":
        return block(options["root"])
    drives = [row["maj:min"] for row in rows if row.get("uuid") == value]
    check(len(drives) == 1)
    return drives[0]


def mounted(boot):
    check(boot.resolve(strict=True) == boot)
    boot.stat()  # Trigger a systemd automount before taking the mount snapshot.
    mounts = [line.split() for line in Path("/proc/self/mountinfo").read_text().splitlines()]
    targets = [row for row in mounts if row[4] == str(boot) and row[row.index("-") + 1] != "autofs"]
    check(not any(row[4].startswith(f"{boot}/") for row in mounts))
    if not targets:
        return None
    number = devno(boot.stat().st_dev)
    check(len(targets) == 1 and targets[0][3] == "/" and targets[0][2] == number and
          targets[0][targets[0].index("-") + 1] == "vfat")
    return number


def probe(devices, number):
    # Cached udev facts can predate a format.
    current = [row for row in devices if row["maj:min"] == number]
    check(len(current) == 1 and re.fullmatch(r"[-a-zA-Z0-9_.!]+", current[0]["kname"]))
    path = "/dev/" + current[0]["kname"]
    check(block(path) == number)
    raw = command("/usr/bin/blkid", "--probe", "--output", "export", "--", path)
    live = dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)
    check(live["TYPE"] == "vfat" and live["UUID"] == current[0]["uuid"] and
          guid(live["PART_ENTRY_UUID"]) == guid(current[0]["partuuid"]))
    return path


def observe(root):
    boot = root / "boot"
    number = mounted(boot)
    devices, system = inventory(root)
    if number is None:
        saved = read(root / RECORD)
        candidates = [row for row in devices if row.get("partuuid") == saved["partuuid"]]
        check(len(candidates) == 1 and not any(candidates[0].get("mountpoints") or []))
        number = candidates[0]["maj:min"]
        identity = identify(devices, system, number)
        check(key(identity) == key(saved))
        match_fstab(root, identity, devices, number)
        path = probe(devices, number)
        check(not any(boot.iterdir()) and mounted(boot) is None)
        command("/usr/bin/mount", "-t", "vfat", "-o", "umask=0077,nodev,nosuid", path, boot)
        check(mounted(boot) == number)
        devices, system = inventory(root)
    probe(devices, number)
    return devices, system, number


def guid(value):
    check(isinstance(value, str) and UUID(value).int != 0)
    return str(UUID(value))


def identify(rows, system, number):
    """Resolve the actual root device, including a single LUKS mapping."""
    def one(key, value):
        check(value)
        matches = [row for row in rows if row.get(key) == value]
        check(len(matches) == 1)
        return matches[0]

    esp = one("maj:min", number)
    data = one("maj:min", system)
    check(data["fstype"] == "btrfs")
    if data["type"] == "crypt":
        data = one("kname", data["pkname"])
        check(data["fstype"] == "crypto_LUKS")
    check(data["type"] == esp["type"] == "part" and data["pkname"] == esp["pkname"])
    drive = one("kname", data["pkname"])
    check(drive["type"] == "disk" and guid(esp["parttype"]) == ESP and esp["fstype"] == "vfat")
    disk, part = guid(drive["ptuuid"]), guid(esp["partuuid"])
    fat = (esp["uuid"] or "").upper()
    check(re.fullmatch("[0-9A-F]{4}-[0-9A-F]{4}", fat) and fat != "0000-0000")
    for key, wanted in (("uuid", fat), ("partuuid", part), ("ptuuid", disk)):
        check(sum((row.get(key) or "").lower() == wanted.lower() for row in rows
                  if key != "ptuuid" or row["type"] == "disk") == 1)
    return {"disk": disk, "device": drive["wwn"] or drive["serial"] or "",
            "partuuid": part, "uuid": fat}


def key(identity):
    fat = identity["uuid"]
    check(re.fullmatch("[0-9A-F]{4}-[0-9A-F]{4}", fat) and fat != "0000-0000")
    return [guid(identity["disk"]), guid(identity["partuuid"]), fat]


def match_fstab(root, identity, devices, number):
    rows = [line.split("#", 1)[0].split() for line in (root / "etc/fstab").read_text().splitlines()]
    entries = [row for row in rows if len(row) >= 2 and row[1].rstrip("/") == "/boot"]
    check(len(entries) == 1 and entries[0][2] in ("vfat", "auto", "fat", "msdos"))
    source = entries[0][0]
    tag, _, value = source.partition("=")
    if source.startswith("/dev/disk/by-"):
        tag, _, value = source.removeprefix("/dev/disk/by-").partition("/")
    elif source.startswith("/dev/"):
        check(block(source) == number)
        return
    tag = tag.lower()
    value = value.strip("\"'").replace(r"\040", " ").replace(r"\x20", " ")
    if tag in ("uuid", "partuuid"):
        check(value.lower() == identity[tag].lower())
    else:
        check(tag in ("label", "partlabel") and value and
              [row["maj:min"] for row in devices if row.get(tag) == value] == [number])


def save(path, identity, *, replace=False):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(json.dumps(identity, sort_keys=True).encode())
            stream.flush()
            os.fchmod(stream.fileno(), 0o644)
            os.fsync(stream.fileno())
            if replace:
                os.replace(tmp, path)
            else:
                os.link(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def read(path):
    info = path.lstat()
    check(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and not info.st_mode & 0o022)
    return json.loads(path.read_bytes())


def bind(root=Path("/"), *, install=None, expected=None, held=None, accept=None):
    """Only a fresh, matching review can change an existing binding."""
    found = ""
    wanted = ""
    path = root / RECORD
    directory = None
    try:
        directory = os.open(path.parent, os.O_DIRECTORY)
        fcntl.flock(directory, fcntl.LOCK_EX)
        saved = read(path) if os.path.lexists(path) else None
        if saved is not None:
            wanted = " " + key(saved)[2]
        rows, system, number = observe(root)
        if held is not None:
            check(devno(os.fstat(held).st_dev) == number)
        device = next(row for row in rows if row["maj:min"] == number)
        check(re.fullmatch(r"[-a-zA-Z0-9_.!]+", device["kname"]))
        found = " Found /dev/" + device["kname"] + "."
        identity = identify(rows, system, number)
        if install is not None:
            check(block(install) == number)
        else:
            match_fstab(root, identity, rows, number)
        previous = saved.get("previous", []) if saved is not None else []
        if expected is not None:
            check(key(expected) == key(identity) or
                  saved is not None and key(expected) in [key(saved), *previous])
        if saved is not None and key(saved) == key(identity):
            return identity
        if install is None:
            machine = (root / "etc/machine-id").read_text().strip()
            check(re.fullmatch(r"[a-f0-9]{32}", machine))
            menu = (root / "boot/limine.conf").read_text().splitlines()
            check(sum(line.strip() == f"comment: machine-id={machine}" for line in menu) == 1)
        if saved is None:
            check(accept is None)
            save(path, identity)
        else:
            check(install is None)
            token = hashlib.sha256(json.dumps([machine, key(saved), key(identity), number]).encode()).hexdigest()
            if token != accept:
                raise Changed(f"BrOS found this computer's startup menu on /dev/{device['kname']} "
                              f"({identity['uuid']}). Use that startup partition for updates and recovery?", token)
            save(path, identity | {"previous": [*previous, key(saved)]}, replace=True)
        return identity
    except Changed:
        raise
    except (OSError, KeyError, IndexError, StopIteration, TypeError, ValueError, subprocess.CalledProcessError) as exc:
        raise Unavailable(f"{ERROR}{found} Connect the BrOS drive with startup partition{wanted} "
                          "and restart. BrOS will try again.") from exc
    finally:
        if directory is not None:
            os.close(directory)


def offer(*, askpass=None, doctor=False):
    """Run prompts as the desktop user. Reprobe as root after consent."""
    prefix = ["/usr/bin/sudo", *([] if doctor else ["-n"]), "/usr/bin/python3", "-IB", HELPER]
    review = subprocess.run([*prefix, "--review"], text=True, capture_output=True)
    if review.returncode == 0:
        return
    if review.returncode != 3:
        raise Unavailable(review.stderr.strip() or ERROR)
    message, token = json.loads(review.stdout)
    if not confirm(message, askpass):
        raise Unavailable("BrOS kept the previous startup partition.")
    result = subprocess.run([*prefix, "--accept", token], text=True, capture_output=True)
    if result.returncode:
        raise Unavailable(result.stderr.strip() or ERROR)


def confirm(message, askpass):
    if sys.stdin.isatty():
        return input(message + " [y/N] ").strip().lower() in {"y", "yes"}
    if askpass:
        return subprocess.run([askpass, "--confirm", "BrOS startup drive", message]).returncode == 0
    return False


def review_pipe():
    """Share the existing one-shot signed update authorization."""
    try:
        bind()
    except Changed as change:
        print("BROS_STARTUP " + json.dumps([str(change), change.token]), flush=True)
        if sys.stdin.readline(80) != change.token + "\n":
            raise Unavailable("BrOS kept the previous startup partition.")
        bind(accept=change.token)


def needs_review(root):
    # Cheap, unprivileged doctor check. Never authorize a write from this.
    try:
        saved = json.loads((root / RECORD).read_bytes())
        devices, system = inventory(root)
        number = mounted(root / "boot")
        current = identify(devices, system, number)
        match_fstab(root, current, devices, number)
        return key(current) != key(saved)
    except (OSError, KeyError, IndexError, TypeError, ValueError, subprocess.CalledProcessError):
        return True


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--doctor"]:
            if needs_review(Path("/")):
                offer(doctor=True)
        elif len(sys.argv) == 3 and sys.argv[1] == "--accept":
            bind(accept=sys.argv[2])
        elif sys.argv[1:] in ([], ["--review"]):
            bind()
        elif len(sys.argv) == 2 and Path(sys.argv[1]).is_absolute():
            bind(Path(sys.argv[1]))
        else:
            sys.exit(2)
    except Changed as error:
        if sys.argv[1:] == ["--review"]:
            print(json.dumps([str(error), error.token]))
            sys.exit(3)
        sys.exit("Run bro doctor to confirm the new BrOS startup partition.")
    except (OSError, EOFError, ValueError) as error:
        sys.exit(str(error))
