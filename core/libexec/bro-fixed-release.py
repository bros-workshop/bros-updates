#!/usr/bin/python3 -I
"""Root-only entry point. Install with the fixed_release modules as siblings."""
import os
from pathlib import Path
import re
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
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(INSTALL))
    from fixed_release_apply import apply, authorize_desktop
    if len(sys.argv) == 6 and sys.argv[1] == "--authorize-desktop":
        _, _, stage, tag, commit, previous = sys.argv
        print(authorize_desktop(Path(stage), tag, commit, previous))
        return
    if len(sys.argv) != 2:
        raise ValueError("Expected a transition stage or --authorize-desktop STAGE TAG COMMIT PREVIOUS_CHECKPOINT.")
    from fixed_release_recovery import STATE, protect, read, recover
    uid = int(os.environ.get("SUDO_UID", "0"))

    def protect_for_caller(root, state, journal, old_paths, new_paths):
        plan = read(state / "recovery-plan.json")
        if uid not in (0, plan["uid"]):
            raise ValueError("This update belongs to another administrator.")
        protect(root, state, journal, old_paths, new_paths)

    try:
        print(apply(Path(sys.argv[1]), protect=protect_for_caller))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError,
            tarfile.TarError, KeyboardInterrupt) as apply_error:
        number = None
        try:
            if (STATE / "journal.json").exists():
                journal = read(STATE / "journal.json")
                if journal["phase"] in {"prepared", "packages-applied", "restoring"}:
                    saved = read(STATE / "recovery.json")
                    if (uid in (0, saved["uid"]) and saved["recovery"] == journal["authorization"]["recovery"]
                            and re.fullmatch(r"[1-9][0-9]*", saved["snapshot"])):
                        number = saved["snapshot"]
                    if recover(saved["snapshot"], uid, failure=True):
                        sys.exit("That didn't land, so BrOS put your system packages and package settings back "
                                 f"the way they were (safety point #{saved['snapshot']}). "
                                 f"Details: {apply_error or 'Interrupted.'}")
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError,
                KeyboardInterrupt) as recovery_error:
            next_step = "Ask whoever set up your BrOS to help with package recovery."
            if number:
                next_step = (f"The update recorded safety snapshot #{number}. After addressing the recovery error, run:\n"
                             f"  sudo {INSTALL / 'bro-fixed-release-recover.py'} retry-packages {number}")
            sys.exit("That didn't land, and BrOS couldn't put your system packages back by itself. "
                     f"Don't reboot yet. {next_step}\n"
                     f"Details: {recovery_error or 'Interrupted.'} / {apply_error or 'Interrupted.'}")
        raise


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, tarfile.TarError, KeyboardInterrupt) as error:
        sys.exit(str(error) or "BrOS update interrupted.")
