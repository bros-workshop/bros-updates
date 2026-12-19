"""Keep system changes and the boot partition on the same, persistent installation."""
from pathlib import Path


def persistent_root(mountinfo, uid_map):
    roots = [row.split() for row in mountinfo.splitlines() if row.split()[4:5] == ["/"]]
    if len(roots) != 1:
        return False
    row = roots[0]
    fs = row[row.index("-") + 1]
    flags = row[5].split(",")
    # Testguard and its root-hook fixtures mount a read-only host tree inside
    # an unprivileged, single-ID user namespace. There is no real root there.
    if "ro" in flags and len(uid_map.split()) == 3 and uid_map.split()[2] == "1":
        return True
    if fs in {"overlay", "overlayfs", "tmpfs", "ramfs", "squashfs"} or "rw" not in flags:
        return False
    return ".snapshots" not in row[3].split("/") and not row[3].endswith("/snapshot")


def require_persistent_root():
    try:
        if persistent_root(Path("/proc/self/mountinfo").read_text(), Path("/proc/self/uid_map").read_text()):
            return
    except (OSError, ValueError, IndexError):
        pass
    raise RuntimeError("BrOS could not verify a writable, permanent system root. "
                       "Changes made in a snapshot can disappear while boot files stay changed. "
                       "Restart into the normal BrOS entry and try again.")


if __name__ == "__main__":
    try:
        require_persistent_root()
    except RuntimeError as error:
        raise SystemExit(str(error))
