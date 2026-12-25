#!/usr/bin/python3 -I
"""Root-only entry point for restoring the recorded first-freeze checkpoint."""
import os
from pathlib import Path
import stat
import subprocess
import sys

INSTALL = Path("/usr/lib/bros/fixed-release")


def stage_desktop(uid, number, script):
    """Run the previous release's installer as the update user, seeing the checkpoint's /usr.

    The system itself stays on the newer release. Everything the caller
    controls (the script, its arguments on stdin, the session environment)
    is used only after this process has given up root for good.
    """
    import ctypes
    from pwd import getpwuid
    from fixed_release_apply import owned
    from fixed_release_recovery import ENV, snapshot_tree

    if uid <= 0:
        raise ValueError("Desktop staging requires the update user.")
    user = getpwuid(uid)
    usr = owned(snapshot_tree(Path("/"), number) / "usr")
    # First, and inherited by everything started below: setuid programs and
    # file capabilities, including the older ones in the checkpoint, stay inert.
    libc = ctypes.CDLL(None, use_errno=True)
    no_new_privs = (ctypes.c_ulong(1), ctypes.c_ulong(0), ctypes.c_ulong(0), ctypes.c_ulong(0))
    if libc.prctl(38, *no_new_privs) or libc.prctl(39, *(ctypes.c_ulong(0),) * 4) != 1:
        raise OSError(ctypes.get_errno(), "Could not disable new privileges for desktop staging.")
    os.initgroups(user.pw_name, user.pw_gid)
    # Only this process and its children see the mount. The checkpoint is a
    # read-only subvolume, so the view cannot be written through either.
    os.unshare(os.CLONE_NEWNS)
    subprocess.run(["/usr/bin/mount", "--make-rprivate", "/"], env=ENV, check=True)
    subprocess.run(["/usr/bin/mount", "--bind", "-o", "ro,nosuid,nodev", usr, "/usr"], env=ENV, check=True)
    os.setresgid(user.pw_gid, user.pw_gid, user.pw_gid)
    os.setresuid(uid, uid, uid)
    if os.getresuid() != (uid,) * 3 or os.getresgid() != (user.pw_gid,) * 3:
        raise ValueError("Desktop staging could not give up administrator privileges.")
    os.execve("/usr/bin/python3", ["python3", "-IB", script, "--install"], ENV)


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
    stage = len(args) == 6 and args[0] == "stage-desktop"
    verify_active = stage or (len(args) == 4 and args[0] == "verify-active")
    if stage or (len(args) == 4 and args[0] in {"discover", "verify-active"}):
        number = None
        predecessor, commit, tag = args[1:4]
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
                         "TRANSITION TAG, restore-pending SNAPSHOT PREDECESSOR, retry-packages SNAPSHOT, or "
                         "stage-desktop PREDECESSOR TRANSITION TAG SNAPSHOT INSTALLER.")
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
    if stage:
        if result != args[4]:
            raise ValueError("The active checkpoint changed before desktop staging.")
        stage_desktop(uid, result, args[5])
    elif number is None:
        print(result)
    elif retry:
        print(f"Restored your system packages and package settings (safety point #{number}).")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, KeyboardInterrupt) as error:
        sys.exit(str(error) or "BrOS package recovery interrupted.")
