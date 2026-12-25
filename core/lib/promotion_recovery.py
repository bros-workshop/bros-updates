"""Finish or reverse an interrupted, authenticated system generation at boot."""
import io
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixed_release_trust import OID, TAG, git, require


STATE = Path("/var/lib/bros-fixed-release")
UNITS = Path("/etc/systemd/system")
UNIT = "bros-promotion-recovery.service"
LEGACY_UNIT = "bros-fixed-release-legacy-recovery.service"
LOGIN_ROOT = Path("/run/bros-promotion-login")
LOGIN_SERVICE = "bros-promotion-login.service"
LOGIN_TIMER = "bros-promotion-login.timer"
LOGIN_SCRIPT = "bros-promotion-login.py"
JOURNAL_STOPPED = "d93fb3c9c24d451a97cea615ce59c00b"
ENV = {"PATH": "/usr/bin", "HOME": "/", "LC_ALL": "C.UTF-8", "GIT_CONFIG_GLOBAL": "/dev/null",
       "GIT_CONFIG_NOSYSTEM": "1", "GIT_NO_REPLACE_OBJECTS": "1", "GIT_NO_LAZY_FETCH": "1"}
BOOT = f"""[Unit]
Description=Recover an interrupted BrOS update
After=local-fs.target
Before={LEGACY_UNIT} plymouth-quit.service display-manager.service
ConditionPathExists={STATE}/promotion.json

[Service]
Type=oneshot
TimeoutStartSec=120s
TimeoutStopSec=5s
ExecStart=/usr/bin/python3 -IB {STATE}/promotion-runtime/core/lib/promotion_recovery.py
ExecStopPost=-/usr/bin/python3 -IB {STATE}/promotion-runtime/core/lib/promotion_recovery.py boot-failed

[Install]
WantedBy=multi-user.target display-manager.service
"""
# PCs that finished the move from a 12.0-era release still have its boot service. It has work only while the move's
# stage is there, and none while a promotion is recorded.
LEGACY_CONDITION = f"""[Unit]
ConditionPathExists=!{STATE}/promotion.json
ConditionPathExists={STATE}/legacy-stage
"""
LOGIN_SERVICE_TEXT = f"""[Unit]
Description=Finish BrOS update recovery in the desktop session
After=graphical-session.target
PartOf=graphical-session.target
ConditionPathExists=|{LOGIN_ROOT}/%U/request.json
ConditionPathExists=|{LOGIN_ROOT}/%U/halfpipe
ConditionPathExists=|{LOGIN_ROOT}/boot-failed
ConditionPathExists=|%h/.local/state/hyprbro/updates/undo-source.json

[Service]
Type=oneshot
TimeoutStartSec=8min
Environment=XDG_RUNTIME_DIR=%t DBUS_SESSION_BUS_ADDRESS=unix:path=%t/bus
ExecStart=/usr/bin/python3 -IB /etc/systemd/user/{LOGIN_SCRIPT}
"""
LOGIN_TIMER_TEXT = f"""[Unit]
Description=Start BrOS update recovery after graphical login
PartOf=graphical-session.target

[Timer]
OnActiveSec=1s
AccuracySec=1s
Unit={LOGIN_SERVICE}

[Install]
WantedBy=graphical-session.target
"""


def remove_legacy_requires(units):
    link = units / "display-manager.service.requires" / UNIT
    if (not link.parent.is_symlink() and link.is_symlink()
            and link.readlink() in (units / UNIT, Path("..") / UNIT)):
        link.unlink()


def install_boot_runtime(work, commit, state):
    from fixed_release_apply import atomic, exchange_runtime, owned_tree, sync_dir

    target = state / "promotion-runtime"
    with tempfile.TemporaryDirectory(dir=state) as directory:
        staged = Path(directory) / "runtime"
        staged.mkdir(mode=0o700)
        archive = git(work, "archive", commit, "core/lib")
        with tarfile.open(fileobj=io.BytesIO(archive)) as stream:
            stream.extractall(staged, filter="data")
        for directory_path, dirs, files in os.walk(staged):
            for filename in (*dirs, *files):
                path = Path(directory_path) / filename
                require(not path.is_symlink(), "The signed recovery runtime contains a link.")
        subprocess.run(["/usr/bin/sync", "-f", "--", staged], env=ENV, check=True)
        if target.exists():
            exchange_runtime(staged, target)
        else:
            staged.rename(target)
            sync_dir(state)
    units = owned_tree(UNITS)
    user_units = public_directory(Path("/etc/systemd/user"))
    atomic(user_units / LOGIN_SCRIPT, (target / "core/lib/promotion_login.py").read_bytes(), 0o644)
    atomic(user_units / LOGIN_SERVICE, LOGIN_SERVICE_TEXT.encode(), 0o644)
    atomic(user_units / LOGIN_TIMER, LOGIN_TIMER_TEXT.encode(), 0o644)
    subprocess.run(["/usr/bin/systemctl", "--global", "enable", LOGIN_TIMER], env=ENV, check=True)
    subprocess.run(["/usr/bin/sync", "-f", "--", user_units], env=ENV, check=True)
    remove_legacy_requires(units)
    # The legacy bootstrap can also retry an unfinished package transaction.
    # The recorded promotion owns that retry and keeps it within one boot budget.
    legacy = public_directory(units / f"{LEGACY_UNIT}.d")
    atomic(legacy / "50-bros-promotion.conf", LEGACY_CONDITION.encode(), 0o644)
    atomic(units / UNIT, BOOT.encode(), 0o644)
    subprocess.run(["/usr/bin/systemctl", "enable", UNIT], env=ENV, check=True)
    subprocess.run(["/usr/bin/sync", "-f", "--", units], env=ENV, check=True)


def account_command(account, *command, root=None, **options):
    # Boot has no desktop session, but must save metadata in the account's
    # real home. Keep test callers fenced without importing session variables.
    env = ENV | {"HOME": account.pw_dir, "HYPRBRO_NO_SYSTEMCTL": "1",
                 "HYPRBRO_REPO": str(Path(account.pw_dir) / ".local/src/hyprbro")}
    if os.environ.get("HYPRBRO_NO_LIVE") == "1" or os.environ.get("HYPRBRO_TEST_SANDBOX"):
        env["HYPRBRO_NO_LIVE"] = "1"
    if root is not None:
        env["HYPRBRO_ROOT"] = str(root)
    return subprocess.run(command, user=account.pw_uid, group=account.pw_gid, extra_groups=[], cwd="/",
                          env=env, check=True, **options)


def desktop_state(account):
    home = Path(account.pw_dir)
    release = home / ".local/lib/hyprbro/release"
    checkout = home / ".local/src/hyprbro"
    path = home / ".local/state/hyprbro/updates/releases.json"
    data = account_command(account, "/usr/bin/head", "-c", "8388609", "--", path,
                           capture_output=True, timeout=10).stdout
    require(len(data) <= 8 * 1024**2, "The BrOS desktop update record is too large.")
    record = json.loads(data)
    active = account_command(account, "/usr/bin/readlink", "--", release / "current",
                             capture_output=True, timeout=10).stdout.decode().strip()
    head = account_command(account, "/usr/bin/git", "-C", checkout, "rev-parse", "HEAD",
                           capture_output=True, timeout=10).stdout.decode().strip()
    require(re.fullmatch(r"[0-9a-f]{12,40}", active) and re.fullmatch(r"[0-9a-f]{40}", head),
            "The BrOS desktop has an invalid release identity.")
    return record, active, head


def request_matches(record, marker):
    pending = record.get("pending") or {}
    tag = {"commit": marker["commit"], "tag": marker["tag"]}
    field = "fixed_undo" if marker["undo"] else "generation_request"
    return (pending.get(field) == tag and pending.get("old", {}).get("commit") == marker["predecessor"]
            and pending.get("snapshot") in (marker["snapshot"], None))


def installed_commit(journal):
    return journal["authorization"]["commit"]


def coherent(record, active, head, journal, marker):
    wanted = marker["predecessor"] if marker["undo"] else marker["commit"]
    system = marker["system_before"] if marker["undo"] else marker["commit"]
    desktop = record.get("current") or {}
    return (not record.get("pending") and desktop.get("commit") == head == wanted
            and desktop.get("id") == active and wanted.startswith(active)
            and installed_commit(journal) == system and journal["phase"] in {"active", "restored"})


def clear(state):
    from fixed_release_apply import sync_dir

    (state / "promotion.json").unlink(missing_ok=True)
    sync_dir(state)


def restored_then_undone(state, desktop, active, head, journal, marker, *, incoming=None):
    """A frozen controller can undo the predecessor before its next boot.

    Its restore removes our boot unit. The next authenticated apply may be the
    first chance to retire the old marker. Require both root restore receipts
    in order, tied to this attempt and the actual generation now running.
    """
    from fixed_release_recovery import active_evidence, read

    trial, before = marker["commit"], marker["predecessor"]
    current, auth = desktop.get("current") or {}, journal["authorization"]
    pending = desktop.get("pending")
    if incoming is not None:
        # validate_request already matched the incoming intent. Only its
        # initial, unstarted apply may stand in for an at-rest desktop.
        if (incoming["undo"] or incoming["uid"] != marker["uid"]
                or incoming["predecessor"] != head or incoming["system_before"] != head
                or pending.get("snapshot") is not None or pending.get("old", {}).get("id") != active
                or any(pending.get(key) for key in ("fixed_undo", "user_only", "fixed_desktop",
                                                    "local_edge", "packages_started", "new_components"))):
            return False
    elif pending is not None:
        return False
    if (marker["undo"] or before != marker["system_before"] or len({trial, before, head}) != 3
            or not all(OID.fullmatch(value) for value in (trial, before, head))
            or current.get("commit") != head or current.get("id") != active or not head.startswith(active)
            or journal["phase"] != "active" or auth.get("channel") != "stable"
            or auth["commit"] != head or auth["tag"] != current.get("tag")):
        return False

    failed = state / f"restored-{trial}.json"
    undone = state / f"restored-{before}.json"
    try:
        first, second = read(failed), read(undone)
    except FileNotFoundError:
        return False
    snapshot = desktop.get("snapshots", {}).get("fixed_release")
    tags = (auth["tag"], second.get("tag"), marker["tag"])
    if (not all(isinstance(tag, str) and TAG.fullmatch(tag) for tag in tags)
            or not all(isinstance(n, str) and re.fullmatch(r"[1-9][0-9]{0,9}", n)
                       for n in (snapshot, marker["snapshot"]))
            or snapshot == marker["snapshot"]):
        return False
    base, prior, target = (tuple(map(int, tag[1:].split("."))) for tag in tags)
    if not base < prior < target:
        return False
    if (first != {"snapshot": marker["snapshot"], "uid": marker["uid"], "predecessor": before,
                  "tag": marker["tag"], "active": before}
            or second != {"snapshot": snapshot, "uid": marker["uid"], "predecessor": head,
                          "tag": tags[1], "active": head}):
        return False
    # Old receipts are keyed by commit and survive later updates. Neither
    # receipt may predate this marker, even when retrying the same version.
    paths = (state / "promotion.json", failed, undone, state / "journal.json")
    start, rollback, undo, end = (p.stat().st_mtime_ns for p in paths)
    return (start < rollback < undo < end
            and journal.get("active_evidence") == active_evidence(Path("/")))


def validate_request(state, marker):
    from fixed_release_recovery import read

    account = pwd.getpwuid(marker["uid"])
    desktop, active, head = desktop_state(account)
    require(request_matches(desktop, marker), "BrOS could not match the pending desktop update to its system checkpoint.")
    path = state / "promotion.json"
    if path.exists():
        prior = read(path)
        if prior == marker:
            return account
        if marker["undo"] and prior.get("session_trial") and prior == marker | {
                "undo": False, "session_trial": prior["session_trial"]}:
            # A manual undo of this exact trial supersedes the first-login check.
            return account
        accepted = {prior["predecessor"]: prior["system_before"]}
        if not prior["undo"]:
            accepted[prior["commit"]] = prior["commit"]
        old = desktop["pending"]["old"]
        journal = read(state / "journal.json")
        if restored_then_undone(state, desktop, active, head, journal, prior, incoming=marker):
            return account
        # A completed undo can leave a marker until reboot. A new apply
        # starts from that exact desktop and root generation.
        require(not marker["undo"] and prior["uid"] == marker["uid"] and head in accepted
                and old["commit"] == head and old["id"] == active and head.startswith(active)
                and installed_commit(journal) == accepted[head] and journal["phase"] == "active",
                "Finish the recorded BrOS update before starting another one.")
    return account


def arm(state, marker):
    from fixed_release_apply import record

    account = validate_request(state, marker)
    staged = Path(account.pw_dir) / ".local/lib/hyprbro/release" / marker["commit"]
    # The published predecessor's archive command has no persistence barrier.
    account_command(account, "/usr/bin/sync", "-f", "--", staged, timeout=120)
    if "session_trial" in marker:
        desktop, _, _ = desktop_state(account)
        require(request_matches(desktop, marker), "The Halfpipe checkpoint changed.")
        # Keep the original account-side invocation private. It is consumed
        # only by the unprivileged update helper, never by a root command.
        marker["session_trial"]["resume"] = {key: desktop["pending"][key]
            for key in ("branch", "components", "release_previous", "undo_registry") if key in desktop["pending"]}
    record(state / "promotion.json", marker)


def complete(state, *, undo_uid=None):
    from fixed_release_apply import exclusive
    from fixed_release_recovery import read

    path = state / "promotion.json"
    with exclusive(state):
        if path.exists():
            marker = read(path)
            journal = read(state / "journal.json")
            if undo_uid is not None:
                # The older system may lack our boot unit. Only this user's
                # exact, root-recorded restore may retire its pending marker.
                require(undo_uid > 0 and marker["uid"] == undo_uid and marker["undo"]
                        and OID.fullmatch(marker["commit"]) and journal["phase"] == "active",
                        "The pending system undo belongs to a different update.")
                receipt = read(state / f"restored-{marker['commit']}.json")
                require(receipt == {"snapshot": marker["snapshot"], "uid": undo_uid,
                                    "predecessor": marker["predecessor"], "tag": marker["tag"],
                                    "active": marker["system_before"]},
                        "The protected system undo receipt does not match.")
            desktop, active, head = desktop_state(pwd.getpwuid(marker["uid"]))
            settled = coherent(desktop, active, head, journal, marker)
            if undo_uid is not None:
                require(settled and desktop.get("undone") == marker["predecessor"]
                        and desktop.get("snapshots", {}).get("fixed_release") == marker["snapshot"],
                        "The desktop does not match the system undo.")
            if settled and "session_trial" not in marker:
                clear(state)


def desktop_recovery(state, account, stage, operation, *arguments, proof=None, resume=None):
    # Boot may prepare recovery or repair a pointer. Only the login service
    # can run the user's installer or refresh a desktop session.
    with tempfile.TemporaryDirectory(prefix="bros-promotion-", dir="/run") as temporary:
        runtime = Path(temporary)
        shutil.copytree(state / "promotion-runtime/core/lib", runtime / "lib")
        if proof is not None:
            path = runtime / "system-proof.json"
            path.write_text(json.dumps(proof))
            path.chmod(0o644)
            arguments = (*arguments, str(path))
        runtime.chmod(0o755)
        account_command(account, "/usr/bin/python3", "-IB", runtime / "lib/update.py",
                        operation, *arguments, timeout=60, root=stage,
                        input=json.dumps(resume).encode() if resume is not None else None)


def public_directory(path):
    from fixed_release_apply import owned_tree

    try:
        path.mkdir(mode=0o755)
        path.chmod(0o755)
    except FileExistsError:
        pass
    return owned_tree(path)


def publish_login(state, marker, *, ready):
    from fixed_release_apply import atomic, exchange_runtime, owned_tree

    directory = public_directory(public_directory(LOGIN_ROOT) / str(marker["uid"]))
    if ready:
        lib = directory / "lib"
        with tempfile.TemporaryDirectory(dir=directory) as temporary:
            runtime = Path(temporary) / "lib"
            source = owned_tree(state / "promotion-runtime/core/lib")
            shutil.copytree(source, runtime)
            if lib.exists():
                exchange_runtime(runtime, owned_tree(lib))
            else:
                runtime.rename(lib)
    request = {k: v for k, v in marker.items() if k != "session_trial"}
    atomic(directory / "request.json", json.dumps(request | {"ready": ready}).encode(), 0o644)


def boot_failed():
    from fixed_release_apply import atomic, owned_tree

    failure = LOGIN_ROOT / "boot-failed"
    result = os.environ.get("SERVICE_RESULT")
    if result == "success" and LOGIN_ROOT.exists():
        owned_tree(LOGIN_ROOT)
        failure.unlink(missing_ok=True)
    elif result not in (None, "success"):
        atomic(public_directory(LOGIN_ROOT) / "boot-failed", b"BrOS recovery did not finish.\n", 0o644)
        start_missed()


def start_missed():
    """Power lost between taking the old sign-in package out and putting the new one in leaves no sign-in service when
    this start is planned, so nobody asks for one. Its files are back now: read the units and plan the start again.
    What runs or waits already is left alone, and the new jobs wait for this service."""
    for command in (["daemon-reload"], ["--no-block", "start", "default.target"]):
        try:
            subprocess.run(["/usr/bin/systemctl", *command], env=ENV, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            pass


def startup_screen():
    """The startup screen stays until this service ends. Say what the wait is for."""
    try:
        subprocess.run(["/usr/bin/plymouth", "display-message",
                        "--text=Bringing back the BrOS you had. This takes about a minute."],
                       env=ENV, stderr=subprocess.DEVNULL, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        pass


def never_signed_in(boot, account):
    """That start ended in order, and its journal holds nothing of this account: nobody tried the desktop."""
    def entry(match):
        return subprocess.run(["/usr/bin/journalctl", f"--boot={boot.replace('-', '')}", "--quiet", "--lines=1",
                               "--output=cat", match], env=ENV, capture_output=True, timeout=5).stdout

    try:
        return bool(entry(f"MESSAGE_ID={JOURNAL_STOPPED}")) and not entry(f"_UID={account.pw_uid}")
    except (OSError, subprocess.TimeoutExpired):
        return False


def session_trial(state, account, marker):
    """Give the updated compositor one boot to reach a real graphical login."""
    from fixed_release_apply import atomic, record

    trial = marker["session_trial"]
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    if trial.get("boot") not in (None, boot) and "untried" not in trial and never_signed_in(trial["boot"], account):
        # Shut down at the sign-in screen. That says nothing about the compositor, so it gets one more start.
        trial["untried"] = trial.pop("boot")
    if "boot" not in trial:
        trial["boot"] = boot
        record(state / "promotion.json", marker)
        # The previous release installed this update, and with it its own unit.
        atomic(UNITS / UNIT, BOOT.encode(), 0o644)
    challenge = f"{trial['fork']} {trial['boot']}".encode()
    if trial["boot"] == boot:
        directory = public_directory(public_directory(LOGIN_ROOT) / str(marker["uid"]))
        atomic(directory / "halfpipe", challenge, 0o644)
        return
    receipt = Path(account.pw_dir) / ".local/state/hyprbro/updates/halfpipe-ready"
    try:
        answer = account_command(account, "/usr/bin/head", "-c", "128", "--", receipt,
                                 capture_output=True, timeout=5).stdout
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        answer = b""
    if answer == challenge:
        clear(state)
        return
    stage = Path(account.pw_dir) / ".local/lib/hyprbro/release" / marker["commit"]
    desktop_recovery(state, account, stage, "retry-halfpipe-desktop", marker["snapshot"],
                     marker["predecessor"], marker["commit"], marker["tag"], resume=trial["resume"])
    return desktop_state(account)


def recover_boot(state=STATE):
    from fixed_release_recovery import active_evidence, read, recover

    path = state / "promotion.json"
    if not path.exists():
        return
    marker = read(path)
    account = pwd.getpwuid(marker["uid"])
    desktop, active, head = desktop_state(account)
    journal = read(state / "journal.json")
    if marker.get("session_trial") and coherent(desktop, active, head, journal, marker):
        retry = session_trial(state, account, marker)
        if retry is None:
            return
        desktop, active, head = retry
    if (coherent(desktop, active, head, journal, marker)
            or coherent(desktop, active, head, journal, marker | {"undo": True})
            or restored_then_undone(state, desktop, active, head, journal, marker)):
        clear(state)
        return
    before, trial = marker["predecessor"], marker["commit"]
    require(all(re.fullmatch(r"[0-9a-f]{40}", commit) for commit in (before, trial)), "Invalid recovery source commit.")
    stage = Path(account.pw_dir) / ".local/lib/hyprbro/release" / trial
    old = desktop.get("previous") or {}
    current = desktop.get("current") or {}
    auth = journal["authorization"]
    if (not marker["undo"] and not desktop.get("pending") and current.get("commit") == head == trial
            and old.get("commit") == before and old.get("id") == active and before.startswith(active)
            and journal["phase"] == "active" and auth["commit"] == trial and auth["tag"] == marker["tag"]
            and auth.get("predecessor") == before and journal.get("active_evidence") == active_evidence(Path("/"))):
        desktop_recovery(state, account, stage, "repair-promotion-pointer", proof=marker)
        repaired, active, head = desktop_state(account)
        require(coherent(repaired, active, head, journal, marker), "BrOS could not confirm the repaired release switch.")
        if marker.get("session_trial"):
            session_trial(state, account, marker)
        else:
            clear(state)
        return
    startup_screen()
    publish_login(state, marker, ready=False)
    require(request_matches(desktop, marker), "The interrupted BrOS desktop update does not match its checkpoint.")
    if installed_commit(journal) == trial:
        import boot_identity
        from fixed_release_apply import atomic
        try:
            require(recover(marker["snapshot"], marker["uid"], predecessor=before,
                            transition=(trial, marker["tag"])), "BrOS could not restore the system generation.")
        except boot_identity.Unavailable as exc:
            # Leave promotion.json armed for the next boot. ExecStopPost
            # publishes the generic failure separately.
            message = ("Run bro doctor to confirm the new startup drive, then restart. BrOS will try again."
                       if isinstance(exc, boot_identity.Changed) else str(exc))
            atomic(LOGIN_ROOT / str(marker["uid"]) / "startup", message.encode(), 0o644)
            raise
    else:
        require(installed_commit(journal) == marker["system_before"] and journal["phase"] in {"active", "restored"},
                "The interrupted system update does not match its checkpoint.")
    start_missed()
    # The account can restore its release pointer and checkout before login.
    # Component hooks run only after the graphical session is ready.
    desktop_recovery(state, account, stage, "prepare-promotion-desktop", marker["snapshot"],
                     "undo" if marker["undo"] else "apply", before, trial, marker["tag"])
    desktop, active, head = desktop_state(account)
    restored = read(state / "journal.json")
    require(request_matches(desktop, marker) and head == before and before.startswith(active)
            and desktop["pending"]["old"]["id"] == active,
            "BrOS could not confirm the restored desktop release.")
    require(installed_commit(restored) == marker["system_before"] and restored["phase"] in {"active", "restored"},
            "BrOS could not confirm the previous system generation.")
    publish_login(state, marker, ready=True)
    print("BrOS restored the system and release pointer. Sign in to finish restoring the desktop.", flush=True)


if __name__ == "__main__":
    try:
        require(os.geteuid() == 0 and sys.flags.isolated, "Use BrOS boot recovery as root.")
        if sys.argv[1:] == ["complete"]:
            complete(STATE)
        elif sys.argv[1:] == ["complete-undo"]:
            complete(STATE, undo_uid=int(os.environ.get("SUDO_UID", "0")))
        elif sys.argv[1:] == ["boot-failed"]:
            boot_failed()
        elif len(sys.argv) == 1:
            recover_boot()
        else:
            raise ValueError("Unknown BrOS boot recovery action.")
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        sys.exit(f"BrOS could not finish automatic update recovery: {error} Run bro update status after signing in.")
