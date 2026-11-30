#!/usr/bin/python3 -I
"""Root-only entry point. Install with the fixed_release modules as siblings."""
import os
from pathlib import Path
import stat
import subprocess
import sys
import tarfile

INSTALL = Path("/usr/lib/bros/fixed-release")


def main():
    if os.geteuid() != 0 or Path(__file__) != INSTALL / "bro-fixed-release.py" or not sys.flags.isolated:
        raise ValueError("Run the independently installed fixed-release helper as root.")
    for path in (*INSTALL.parents, INSTALL):
        info = path.lstat()
        if info.st_uid != 0 or not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o022:
            raise ValueError(f"Unsafe helper directory: {path}")
    for name in ("bro-fixed-release.py", "fixed_release.py", "fixed_release_adopter.py",
                 "fixed_release_alpm.py", "fixed_release_apply.py", "fixed_release_recovery.py"):
        info = (INSTALL / name).lstat()
        if info.st_uid != 0 or not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022:
            raise ValueError(f"Unsafe helper file: {name}")
    if len(sys.argv) != 2:
        raise ValueError("Usage: bro-fixed-release.py ABSOLUTE_STAGE_DIRECTORY")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(INSTALL))
    from fixed_release_apply import apply
    from fixed_release_recovery import STATE, protect, read, recover
    uid = int(os.environ.get("SUDO_UID", "0"))

    def protect_for_caller(root, state, journal, old_paths, new_paths):
        plan = read(state / "recovery-plan.json")
        if uid not in (0, plan["uid"]):
            raise ValueError("This update belongs to another administrator.")
        protect(root, state, journal, old_paths, new_paths)

    try:
        print(apply(Path(sys.argv[1]), protect=protect_for_caller))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, KeyboardInterrupt):
        number = None
        try:
            if (STATE / "journal.json").exists():
                number = read(STATE / "recovery.json")["snapshot"]
                if recover(number, uid, failure=True):
                    print(f"Restored packages and configuration from checkpoint #{number}.",
                          file=sys.stderr)
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
            checkpoint = f" Checkpoint #{number} is available for recovery." if number else ""
            print(f"Package recovery stopped. {error}{checkpoint}", file=sys.stderr)
        raise


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, tarfile.TarError, KeyboardInterrupt) as error:
        sys.exit(f"Fixed release: {error}")
