#!/usr/bin/python3 -I
"""Root-only entry point. Install with the fixed_release modules as siblings."""
import json
import os
from pathlib import Path
import pwd
import re
import runpy
import stat
import subprocess
import sys
import tarfile
from contextlib import suppress
import tempfile

INSTALL = Path("/usr/lib/bros/fixed-release")
RECORD_LIMIT = 8 * 1024**2


def safe_directories(directory):
    for path in (*directory.parents, directory):
        info = path.lstat()
        if info.st_uid != 0 or not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o022:
            raise ValueError(f"Unsafe helper directory: {path}")


def authenticate_and_run():
    from fixed_release_trust import authenticate_tag, directory, require, run_signed_apply

    state = Path("/var/lib/bros-fixed-release")
    safe_directories(state)
    require(state.stat().st_mode & 0o077 == 0, "The BrOS generation state must be private.")
    uid = int(os.environ.get("SUDO_UID", "0"))
    if len(sys.argv) == 6 and sys.argv[1] == "--authorize-desktop":
        _, action, stage, tag, commit, previous = sys.argv
        arguments = [previous]
    elif len(sys.argv) == 6 and sys.argv[1] == "--apply-generation":
        _, action, stage, tag, commit, predecessor = sys.argv
        arguments = [predecessor]
    elif len(sys.argv) == 2 and Path(sys.argv[1]) == state / "legacy-stage":
        path = state / "pending.json"
        info = path.lstat()
        require(info.st_uid == 0 and stat.S_ISREG(info.st_mode) and info.st_mode & 0o077 == 0,
                "The BrOS legacy authorization must be private.")
        pending = json.loads(path.read_bytes())
        action, stage, tag, commit, arguments = "--apply-legacy", sys.argv[1], pending["tag"], pending["commit"], []
    else:
        raise ValueError("Expected a transition stage or --authorize-desktop STAGE TAG COMMIT PREVIOUS_CHECKPOINT.")
    pending = {"tag": tag, "commit": commit}
    with directory(Path(stage)) as inputs, tempfile.TemporaryDirectory(prefix="verified-", dir=state) as work:
        private = Path(work)
        try:
            authenticate_tag(private, inputs, pending)
            # Older controllers do not understand a question on this pipe.
            # Only an explicit opt-in enables a prompt before the snapshot.
            if action in ("--apply-generation", "--authorize-desktop"):
                try:
                    os.stat("startup-review", dir_fd=inputs, follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    from boot_identity import review_pipe
                    review_pipe()
            if action == "--apply-generation":
                # This input only removes permission to fetch repairs online.
                with suppress(FileNotFoundError):
                    os.stat("offline", dir_fd=inputs, follow_symlinks=False)
                    arguments.append("offline")
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            print(error, file=sys.stderr)
            return 4
        return run_signed_apply(private, pending, action, arguments, uid)


def desktop_committed(uid, tag, commit, predecessor):
    account = pwd.getpwuid(uid)
    home = Path(account.pw_dir)
    state = home / ".local/state/hyprbro/updates/releases.json"
    active = home / ".local/lib/hyprbro/release/current"
    context = {"user": uid, "group": account.pw_gid, "extra_groups": [], "timeout": 5,
               "env": {"PATH": "/usr/bin", "LC_ALL": "C", "HOME": str(home)}}
    try:
        data = subprocess.check_output(["/usr/bin/head", "-c", str(RECORD_LIMIT + 1), "--", state], **context)
        if len(data) > RECORD_LIMIT:
            # An unread record is not an answer. Never report "not committed" from it.
            raise RuntimeError("BrOS couldn't read the desktop update record because it is too large. "
                               "Nothing was rolled back.")
        desktop = json.loads(data)
        current = desktop.get("current", {})
        return (not desktop.get("pending") and current.get("commit") == commit and current.get("tag") == tag
                and desktop.get("previous", {}).get("commit") == predecessor
                and subprocess.check_output(["/usr/bin/readlink", "--", active], **context).strip() == commit.encode())
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def legacy_boot_verifier(private, tag, commit, state):
    """Use the candidate's verified distro tool before its packages are installed."""
    from fixed_release import closure, select_manifest
    from fixed_release_apply import package_archives
    from fixed_release_recovery import read
    from fixed_release_trust import git

    pending = read(state / "pending.json")
    manifest = json.loads(git(private, "show", f"{commit}:core/update/fixed-release.json"))
    variant = select_manifest(manifest, pending["selected"], pending.get("factory"))
    lock = json.loads(git(private, "show", f"{commit}:core/update/fixed-release-data/lock.json"))
    rows = closure(lock, variant)
    [(archive, _)] = package_archives(private, private, {"tag": tag, "commit": commit},
                                      rows, ["sbsigntools"], None)
    verifier = private / "sbverify"
    with verifier.open("xb") as stream:
        subprocess.run(["/usr/bin/bsdtar", "-xOf", archive, "usr/bin/sbverify"],
                       stdout=stream, check=True, env={"PATH": "/usr/bin", "LC_ALL": "C"})
    verifier.chmod(0o700)
    return verifier


def apply_authenticated(private, action, tag, commit, arguments):
    runtime = private / "runtime"
    safe_directories(runtime / "core/lib")
    if Path(__file__) != runtime / "apply.py" or private.stat().st_mode & 0o077:
        raise ValueError("The verified release runtime is not in its private workspace.")
    sys.path.insert(0, str(runtime / "core/lib"))
    from fixed_release_apply import apply, authorize_desktop, prepare_successor
    from fixed_release_recovery import STATE, read, recover

    uid = int(os.environ.get("SUDO_UID", "0"))
    if action == "--authorize-desktop" and len(arguments) == 1:
        print(authorize_desktop(private, tag, commit, arguments[0]))
    elif action == "--apply-generation" and (len(arguments) == 1 or arguments[1:] == ["offline"]):
        predecessor = arguments[0]
        if len(arguments) == 2:
            os.environ["BROS_FIXED_RELEASE_OFFLINE"] = "1"
        try:
            number = prepare_successor(private, tag, commit, predecessor, uid)
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError,
                tarfile.TarError, KeyboardInterrupt) as error:
            journal = read(STATE / "journal.json")
            authorization = journal["authorization"]
            if (authorization["tag"], authorization["commit"]) == (tag, commit) and journal["phase"] != "restored":
                raise RuntimeError("BrOS could not confirm recovery of the previous system generation.") from error
            # This return path either stops before mutation or finishes recovery.
            print(str(error) or "Update stopped. BrOS is as it was before.", file=sys.stderr)
            sys.exit(4)
        print(f"BROS_CHECKPOINT {number}", flush=True)
        # Keep this one authorization available for rollback. The user-level
        # installer receives neither this pipe nor a reusable sudo ticket.
        try:
            committed = sys.stdin.readline(32) == "commit\n"
        except KeyboardInterrupt:
            committed = False
        if not committed and not desktop_committed(uid, tag, commit, predecessor):
            try:
                if not recover(number, uid, predecessor=predecessor, transition=(commit, tag)):
                    raise ValueError("No matching system checkpoint.")
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
                raise RuntimeError("BrOS could not restore the previous system generation.") from error
        elif (STATE / "promotion.json").is_file():
            from promotion_recovery import complete
            with suppress(OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
                complete(STATE)
    elif action == "--apply-legacy" and not arguments:
        helpers = runpy.run_path(str(runtime / "core/libexec/bro-fixed-release-bootstrap.py"))
        helpers["activate_verified_legacy"](
            uid, tag, commit, lambda: apply_legacy(STATE / "legacy-stage", uid, apply),
            lambda: legacy_boot_verifier(private, tag, commit, STATE))
    else:
        raise ValueError("Invalid authenticated BrOS apply request.")


def apply_legacy(stage, uid, apply):
    from fixed_release_recovery import STATE, protect, read, recover

    def protect_for_caller(root, state, journal, old_paths, new_paths):
        plan = read(state / "recovery-plan.json")
        if uid not in (0, plan["uid"]):
            raise ValueError("This update belongs to another administrator.")
        legacy = read(state / "legacy-controller.json")
        if "stock_sync_unsettled" in legacy:
            journal["stock_sync_unsettled"] = legacy["stock_sync_unsettled"]
        protect(root, state, journal, old_paths, new_paths)

    try:
        print(apply(stage, protect=protect_for_caller))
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


def main():
    if os.geteuid() != 0 or not sys.flags.isolated:
        raise ValueError("Run the independently installed fixed-release helper as root.")
    sys.dont_write_bytecode = True
    if Path(__file__) != INSTALL / "bro-fixed-release.py":
        if len(sys.argv) < 5:
            raise ValueError("Missing authenticated BrOS apply request.")
        _, action, private, tag, commit, *arguments = sys.argv
        apply_authenticated(Path(private), action, tag, commit, arguments)
        return
    safe_directories(INSTALL)
    sys.path.insert(0, str(INSTALL))
    sys.exit(authenticate_and_run())


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as error:
        print(error, file=sys.stderr)
        sys.exit(6)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, tarfile.TarError, KeyboardInterrupt) as error:
        sys.exit(str(error) or "BrOS update interrupted.")
