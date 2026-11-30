#!/usr/bin/python3 -I
"""Root-only entry point for restoring the recorded first-freeze checkpoint."""
import os
from pathlib import Path
import stat
import subprocess
import sys

INSTALL = Path("/usr/lib/bros/fixed-release")


def main():
    if os.geteuid() != 0 or Path(__file__) != INSTALL / "bro-fixed-release-recover.py" or not sys.flags.isolated:
        raise ValueError("Run the independently installed recovery helper as root.")
    for path in (*INSTALL.parents, INSTALL):
        info = path.lstat()
        if info.st_uid != 0 or not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o022:
            raise ValueError(f"Unsafe helper directory: {path}")
    for name in ("bro-fixed-release-recover.py", "fixed_release.py", "fixed_release_adopter.py",
                 "fixed_release_alpm.py", "fixed_release_apply.py", "fixed_release_recovery.py"):
        info = (INSTALL / name).lstat()
        if info.st_uid != 0 or not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022:
            raise ValueError(f"Unsafe helper file: {name}")
    args = sys.argv[1:]
    retry = len(args) == 2 and args[0] == "retry-packages"
    if len(args) == 4 and args[0] == "discover":
        number = None
        predecessor, commit, tag = args[1:]
        transition = (commit, tag)
    elif len(args) == 5 and args[0] == "restore":
        number, predecessor, commit, tag = args[1:]
        transition = (commit, tag)
    elif len(args) == 3 and args[0] == "restore-pending":
        number, predecessor = args[1:]
        transition = None
    elif retry:
        number = args[1]
        predecessor = transition = None
    else:
        raise ValueError("Expected discover PREDECESSOR TRANSITION TAG, restore SNAPSHOT PREDECESSOR "
                         "TRANSITION TAG, restore-pending SNAPSHOT PREDECESSOR, or retry-packages SNAPSHOT.")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(INSTALL))
    from fixed_release_recovery import recover
    uid = int(os.environ.get("SUDO_UID", "0"))
    result = recover(number, uid, predecessor=predecessor, transition=transition,
                     check_only=number is None, failure=retry)
    if not result:
        if retry:
            raise ValueError("No interrupted package update matches that safety snapshot.")
        return 3
    if number is None:
        print(result)
    elif retry:
        print(f"Restored your system packages and package settings (safety point #{number}).")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, KeyboardInterrupt) as error:
        sys.exit(str(error) or "BrOS package recovery interrupted.")
