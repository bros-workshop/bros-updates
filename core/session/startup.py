"""One-shot notices for a verified recovery boot. No persistent helper."""
import fcntl
import os
from pathlib import Path
import re
import subprocess
import time

RESTORE = "/usr/bin/limine-snapper-restore"
KEEP = Path(__file__).resolve().with_name("keep-copy")
VOLATILE = "Changes to the system won’t stay after you restart."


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


def drive_full(paths, stat=os.statvfs):
    for path in paths:
        try:
            disk = stat(path)
        except OSError:
            continue
        if disk.f_bavail == 0 or (disk.f_files > 0 and disk.f_favail == 0):
            return True
    return False


if __name__ == "__main__":
    if drive_full(("/", Path.home())):
        storage = Path(__file__).resolve().parents[2] / "bigbro/bin/bro-bigbro"
        if os.access(storage, os.X_OK):
            offer("storage", "Your drive is full.", "Choose what to keep.", "Free up space",
                  [str(storage), "@storage"])
    note = current()
    if note and os.access(RESTORE, os.X_OK):
        offer("snapshot", "You’re using a saved copy of BrOS.", note, "Keep this copy",
              ["/usr/bin/kitty", "-e", str(KEEP)] if note == VOLATILE else [RESTORE])
