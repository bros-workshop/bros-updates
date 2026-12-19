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
                 "fixed_release_alpm.py", "fixed_release_apply.py", "fixed_release_recovery.py", "boot_identity.py"):
        info = (INSTALL / name).lstat()
        if info.st_uid != 0 or not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022:
            raise ValueError(f"Unsafe helper file: {name}")
    args = sys.argv[1:]
    retry = len(args) == 2 and args[0] == "retry-packages"
    verify_active = len(args) == 4 and args[0] == "verify-active"
    if len(args) == 4 and args[0] in {"discover", "verify-active"}:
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
        raise ValueError("Expected discover or verify-active PREDECESSOR TRANSITION TAG, restore SNAPSHOT PREDECESSOR "
                         "TRANSITION TAG, restore-pending SNAPSHOT PREDECESSOR, or retry-packages SNAPSHOT.")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(INSTALL))
    from fixed_release_recovery import recover
    uid = int(os.environ.get("SUDO_UID", "0"))
    before_restore = None
    if uid and args[0] == "restore":
        from promotion_recovery import STATE, arm, desktop_state
        from pwd import getpwuid
        desktop, _, _ = desktop_state(getpwuid(uid))
        pending = desktop.get("pending") or {}
        if pending.get("fixed_undo") == {"commit": transition[0], "tag": transition[1]}:
            # Delay arming until the root transaction has passed its checks.
            # A refused package rollback must not leave a boot request behind.
            def before_restore(journal):
                previous = journal.get("previous")
                if previous:
                    arm(STATE, {"undo": True, "uid": uid, "snapshot": number, "predecessor": predecessor,
                                "commit": transition[0], "tag": transition[1],
                                "system_before": previous["authorization"]["commit"]})
                elif pending.get("desktop_first"):
                    raise ValueError("The previous signed BrOS generation is missing.")
    result = recover(number, uid, predecessor=predecessor, transition=transition,
                     check_only=number is None, failure=retry, active_only=verify_active,
                     before_restore=before_restore)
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
