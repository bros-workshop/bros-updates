"""One-shot notices for a verified recovery boot. No persistent helper."""
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

RESTORE = "/usr/bin/limine-snapper-restore"
HOUSE = Path(__file__).resolve().parents[2]
KEEP = Path(__file__).resolve().with_name("keep_copy.py")
VOLATILE = "Changes to the system won’t stay after you restart."
TRIED = Path("/sys/firmware/efi/efivars/BrOSStartTried-7c47ea23-0d54-46fb-b109-4c79a67cd616")


def snapshot(cmdline, mountinfo):
    flags = [word for word in cmdline.split() if word.startswith("rootflags=")]
    if len(flags) != 1:
        return None
    match = re.fullmatch(r"rootflags=subvol=/?(@/\.snapshots/[1-9][0-9]*/snapshot)", flags[0])
    roots = [s.split() for s in mountinfo.splitlines() if s.split()[4:5] == ["/"]]
    if not match or len(roots) != 1:
        return None
    row = roots[0]
    tail = row[row.index("-")+1:] if "-" in row else []
    if len(tail) != 3:
        return None
    fs, source, options = tail
    # This exact overlay is created by the packaged overlayfs-setup script
    # on a read-only Btrfs snapshot. Its cowspace upper is a tmpfs.
    if fs == source == "overlay" and row[3] == "/":
        opts = dict(v.split("=", 1) for v in options.split(",") if "=" in v)
        upper = opts.get("upperdir", "")
        if (opts.get("lowerdir") == "/sysroot" and re.fullmatch(r"/cowspace_\w{3}/upper", upper)
                and opts.get("workdir") == upper[:-5] + "work"):
            return VOLATILE
    if fs == "btrfs" and row[3] == "/" + match[1]:
        if "rw" in row[5].split(","):
            return "System changes stay in this copy."
        if "ro" in row[5].split(","):
            return "This copy is read-only."
    return None


def offer(name, title, body, action, command):
    runtime = Path(os.environ["XDG_RUNTIME_DIR"])
    target = runtime / ("bros-" + name + ".notice")
    try:
        with target.open("a+") as marker:
            fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if marker.tell():
                return
            for attempt in range(16):
                result = subprocess.run(["notify-send", "-a", "BrOS", "-u", "critical", "-t", "0",
                                         "-A", "open=" + action, title, body],
                                        stdout=subprocess.PIPE, text=True)
                if result.returncode == 0:
                    marker.write("shown\n")
                    if result.stdout.strip() == "open":
                        subprocess.Popen(command, start_new_session=True)
                    return
                time.sleep(.5)
    except (OSError, KeyError):
        return


def current():
    return snapshot(Path("/proc/cmdline").read_text(), Path("/proc/self/mountinfo").read_text())


def went_back():
    """The boot loader chose this copy by itself, because BrOS didn't start."""
    try:
        return TRIED.read_bytes()[4:] == b"\1"
    except OSError:
        return False


def saved_copy(note, by_itself):
    command = ["/usr/bin/python3", "-IB", str(KEEP)]
    if by_itself:
        return ("BrOS didn’t start last time, so it went back.", "This is the last version that worked. " + note,
                "Keep this copy", command)
    return "You’re using a saved copy of BrOS.", note, "Keep this copy", command


def drive_full(paths, stat=os.statvfs):
    for path in paths:
        try:
            disk = stat(path)
        except OSError:
            continue
        if disk.f_bavail == 0 or (disk.f_files > 0 and disk.f_favail == 0):
            return True
    return False


def out_of_step(release, record, request):
    """The desktop is from another release than the system, and the start didn't take care of it: restore points made
    before BrOS had that step. An unfinished update, Edge and the workbench are not this."""
    try:
        system = re.search(r"^BROS_VERSION=(\S+)$", release.read_text(), re.MULTILINE)
        saved = json.loads(record.read_text())
        current = saved["current"]
        return bool(system and current.get("tag") and current["tag"] != "v" + system[1]
                    and not saved.get("pending") and not current.get("fixed_desktop") and not request.exists())
    except (OSError, ValueError, KeyError, TypeError):
        return False


def house_notice():
    sys.path.insert(0, str(HOUSE / "core/lib"))
    from notices import model, send
    event = model.Event("house", "info", "House settings for this sign-in")
    for _ in range(16):
        if send.deliver(event):
            return
        time.sleep(.25)
    card = model.friendly(event)
    subprocess.run(["notify-send", "-a", "BrOS", "-h", "boolean:suppress-sound:true",
                    card.title, card.step + " " + card.detail])


if __name__ == "__main__":
    house = bool(os.getenv("BROS_HOUSE"))
    if house:
        house_notice()
    state = Path(os.environ.get("HYPRBRO_STATE") or Path.home() / ".local/state/hyprbro")
    if not house and out_of_step(Path("/etc/hyprbro/bros-identity.conf"), state / "updates/releases.json",
                   Path(f"/run/bros-promotion-login/{os.getuid()}/request.json")):
        subprocess.Popen([HOUSE / "bin/bro", "update", "follow-system"], start_new_session=True)
    if drive_full(("/", Path.home())):
        storage = HOUSE / "bigbro/bin/bro-bigbro"
        if os.access(storage, os.X_OK):
            offer("storage", "Your drive is full.", "Choose what to keep.", "Free up space",
                  [str(storage), "@storage"])
    note = current()
    if note and os.access(RESTORE, os.X_OK):
        offer("snapshot", *saved_copy(note, went_back()))
    if not house and Path("/sys/module/nvidia").exists():
        sys.path.insert(0, str(HOUSE / "core/lib"))
        import app_graphics
        app_graphics.signin()
