#!/usr/bin/python3 -I
"""Authenticate the one-time migration from the legacy controller's checkout."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time

ENV = {"PATH": "/usr/bin", "LC_ALL": "C", "HOME": "/",
       "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
       "GIT_NO_REPLACE_OBJECTS": "1"}
REF = "refs/hyprbro/candidate"
MANIFEST = "core/update/fixed-release.json"
DATA = "core/update/fixed-release-data"
PREDECESSORS = "core/update/fixed-release-predecessors.json"
ANCHOR = Path("/etc/skel/.config/hyprbro/updates/allowed_signers")
FINGERPRINT = b"SHA256:p+Oq1wmk2O2q7QEQlfxt47inRU8NRDkmRlkiPbUaVnA"
FIELD = "9dcf7121cc856a8026316c720321422d7c28119a"
LEXAR = "3227e9d06a7b4f8fae2c03dbe8c7d67fe9898e6a"
FACTORY_MEDIA = Path("/var/lib/bros-install/media")
FACTORY_BUNDLES = {
    128441290: (FIELD, "3c71d0160ffed729c80d2a856bd50d697adb622b",
                "480b21cfa533d89cedbbf6f938bd09b7c95ee9a457e20697ca5ca48814032142"),
    150119372: (LEXAR, LEXAR, "4e1ce786a59933be5ac348f7ab53f49e57ebdd19f6bf00273027dbe1f4f2234a"),
}
OID = re.compile(r"[0-9a-f]{40}")
VERSION = re.compile(r"v2026\.11\.[0-9]+")
TAG = re.compile(r"v[0-9]+(?:\.[0-9]+){2}")
BUNDLE_LIMIT = 256 * 1024**2
QOOPA_LIMIT = 128 * 1024**2
INSTALL = Path("/usr/lib/bros/fixed-release")
STATE = Path("/var/lib/bros-fixed-release")
SNAPPER_PLUGINS = Path("/usr/lib/snapper/plugins")
LIMINE_PLUGIN = "10-limine-snapper-sync"
LIMINE_PLUGIN_SHA256 = "e7b138de7ae83c42e1f75ec59fa75eb0b536751bdc8bfbacb1ce0f0121e1540c"
LEGACY_UNIT = "bros-fixed-release-legacy-recovery.service"
LEGACY_BOOT = b"""[Unit]
Description=Recover an interrupted BrOS fixed-release migration
After=local-fs.target
Before=display-manager.service

[Service]
Type=oneshot
TimeoutStartSec=10min
ExecStart=/usr/lib/bros/fixed-release/bro-fixed-release-bootstrap.py --recover-legacy

[Install]
WantedBy=multi-user.target
"""
RUNTIME = {
    **{f"core/lib/{name}.py": 0o644 for name in (
        "fixed_release", "fixed_release_adopter", "fixed_release_alpm",
        "fixed_release_apply", "fixed_release_recovery")},
    "core/libexec/bro-fixed-release-bootstrap.py": 0o755,
    "core/libexec/bro-fixed-release.py": 0o755,
    "core/libexec/bro-fixed-release-recover.py": 0o755,
}


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def child(account):
    return {"user": account.pw_uid, "group": account.pw_gid, "extra_groups": []}


def command(*args, **options):
    return subprocess.check_output(args, env=ENV, timeout=120, **options)


def user_read(path, account, limit):
    # Read the user's evidence with the user's permissions. A symlink in the
    # old controller journal cannot turn this into a privileged file read.
    data = command("/usr/bin/head", "-c", str(limit + 1), "--", path, **child(account))
    check(len(data) <= limit, f"Oversize transition input: {path.name}")
    return data


def root_path(path, *, file=False):
    for parent in reversed(path.parents):
        root_entry(parent, stat.S_ISDIR)
    root_entry(path, stat.S_ISREG if file else stat.S_ISDIR)
    return path


def root_entry(path, kind):
    meta = path.lstat()
    check(meta.st_uid == 0 and kind(meta.st_mode) and not meta.st_mode & 0o022,
          f"Unsafe root path: {path}")


def anchor(path, work, fingerprint):
    data = root_path(path, file=True).read_bytes()
    match = re.fullmatch(rb'bros namespaces="git" ssh-ed25519 ([A-Za-z0-9+/=]+)\n', data)
    check(match, "The factory SSH signer has an invalid format.")
    public = work / "release.pub"
    public.write_bytes(b"ssh-ed25519 " + match[1] + b"\n")
    output = command("/usr/bin/ssh-keygen", "-l", "-E", "sha256", "-f", public)
    check(output.split()[1] == fingerprint, "The factory SSH signer differs from the oz5 fingerprint.")
    (work / "allowed_signers").write_bytes(data)


def local_git(repo, *args, account=None):
    return command("/usr/bin/git", "-c", "core.hooksPath=/dev/null",
                   "-c", "protocol.allow=never", "-C", repo, *args,
                   **(child(account) if account else {}))


def root_git(repo, *args):
    return command("/usr/bin/git", "-C", repo, "-c", "core.hooksPath=/dev/null",
                   "-c", "gpg.format=ssh", "-c", "gpg.ssh.program=/usr/bin/ssh-keygen",
                   "-c", f"gpg.ssh.allowedSignersFile={repo.parent / 'allowed_signers'}",
                   "-c", "protocol.allow=never", "-c", "protocol.file.allow=always",
                   "-c", "fetch.fsckObjects=true", *args, stderr=subprocess.PIPE)


def bundle(repo, account, commit, tag, tag_object, destination):
    ids = local_git(repo, "rev-list", "--objects", "--no-object-names", "--no-walk",
                    commit, account=account)
    check(len(ids) <= 8 * 1024**2 and all(OID.fullmatch(oid) for oid in ids.decode().splitlines()),
          "Invalid candidate Git objects.")
    with destination.open("xb") as stream:
        stream.write(f"# v2 git bundle\n{tag_object} refs/tags/{tag}\n\n".encode())
    with tempfile.TemporaryFile(dir=destination.parent) as object_list:
        object_list.write(tag_object.encode() + b"\n" + ids)
        object_list.seek(0)
        with subprocess.Popen(
            ["/usr/bin/git", "-C", repo, "-c", "core.hooksPath=/dev/null",
             "-c", "protocol.allow=never", "pack-objects", "--stdout", "--quiet"],
            env=ENV, stdin=object_list, stdout=subprocess.PIPE, **child(account),
        ) as pack, destination.open("ab") as stream:
            try:
                remaining = BUNDLE_LIMIT - stream.tell()
                while chunk := pack.stdout.read(min(remaining + 1, 1024**2)):
                    remaining -= len(chunk)
                    check(remaining >= 0, "Candidate Git bundle exceeds the size limit.")
                    stream.write(chunk)
                check(pack.wait(timeout=30) == 0, "Could not pack the legacy candidate.")
            finally:
                if pack.poll() is None:
                    pack.kill()


def signed_blob(repo, commit, name, limit, *, executable=False):
    mode = b"100755" if executable else b"100644"
    entry = root_git(repo, "ls-tree", commit, "--", name)
    check(entry.startswith(mode + b" blob ") and entry.endswith(b"\t" + name.encode() + b"\n"),
          f"Missing signed regular file: {name}")
    oid = entry.split()[2].decode()
    size = int(root_git(repo, "cat-file", "-s", oid))
    check(0 < size <= limit, f"Signed file is outside limits: {name}")
    data = root_git(repo, "cat-file", "blob", oid)
    check(len(data) == size, f"Could not read signed file: {name}")
    return data


def authenticate(work, repo, account, commit, tag, tag_object):
    release = work / "release.bundle"
    bundle(repo, account, commit, tag, tag_object, release)
    private = work / "candidate.git"
    private.mkdir(mode=0o700)
    root_git(private, "init", "--bare", "--template=", ".")
    (private / "shallow").write_text(commit + "\n")
    ref = f"refs/tags/{tag}"
    root_git(private, "fetch", "--no-tags", "../release.bundle", f"{ref}:{ref}")
    check(root_git(private, "rev-parse", ref).strip() == tag_object.encode(),
          "Candidate tag changed while copying.")
    root_git(private, "verify-tag", ref)
    header = f"object {commit}\ntype commit\ntag {tag}\n".encode()
    check(root_git(private, "cat-file", "tag", ref).startswith(header),
          "Signed candidate does not match the selected tag and checkout.")
    version = signed_blob(private, commit, "VERSION", 4096).split()[0]
    check(tag.encode() == b"v" + version and
          signed_blob(private, commit, "core/update/protocol", 1024).strip() == b"1",
          "Signed candidate is not a protocol-1 release for the selected version.")
    return private


def predecessor(policy, old, tag):
    check(isinstance(policy, dict) and set(policy) == {"format", "predecessors"}
          and policy["format"] == "bros-fixed-release-predecessors-v1",
          "Invalid signed predecessor policy.")
    previous = policy["predecessors"]
    check(isinstance(previous, dict) and previous.get(FIELD) == previous.get(LEXAR) == "v2026.11.0"
          and all(OID.fullmatch(commit) and isinstance(version, str) and VERSION.fullmatch(version)
                  for commit, version in previous.items()), "Invalid signed predecessor list.")
    version = previous.get(old["commit"])
    check(version and old.get("tag") in {None, version} and not old.get("unsigned_edge")
          and not old.get("workbench"), "The installed desktop is outside the signed predecessor list.")
    check(tuple(map(int, tag[1:].split("."))) > tuple(map(int, version[1:].split("."))),
          "The signed update must advance the installed desktop version.")
    return version


def retained_factory(media):
    bundle = media / "hyprbro.bundle"
    check(os.path.lexists(bundle), "The signed public predecessor requires its retained factory installer bundle.")
    bundle = root_path(bundle, file=True)
    pin = FACTORY_BUNDLES.get(bundle.stat().st_size)
    check(pin is not None, "The retained installer bundle is outside the qualified factory media.")
    factory, source, checksum = pin
    for name, expected in (("revision", factory), ("source-revision", source)):
        marker = root_path(media / name, file=True)
        check(marker.stat().st_size == 41 and marker.read_bytes() == expected.encode() + b"\n",
              f"Retained installer {name} conflicts with the factory bundle.")
    with bundle.open("rb") as stream:
        check(hashlib.file_digest(stream, "sha256").hexdigest() == checksum,
              "The retained installer bundle differs from the qualified factory media.")
    return factory


def snapshot_identity(number, version, commit):
    check(isinstance(number, str) and re.fullmatch(r"[1-9][0-9]*", number),
          "No in-progress Snapper checkpoint for this update.")
    snapper = ("/usr/bin/snapper", "--no-dbus", "-c", "root")
    data = json.loads(command(*snapper, "--jsonout", "list", "--type", "single",
                              "--columns", "number,default,active,user,type,cleanup,description,userdata,read-only"))
    snapshots = [row for row in data["root"] if row["number"] == int(number)]
    check(len(snapshots) == 1, "The update checkpoint was not found.")
    row = snapshots[0]
    check(row["default"] is False and row["active"] is False and row["user"] == "root"
          and row["type"] == "single" and row["cleanup"] == ""
          and row["read-only"] is True and row["userdata"] in (None, {}, {"bros-update": "pending"})
          and row["description"] in {f"BrOS before update ({version})",
                                     f"BrOS before update ({commit})"},
          "The recorded Snapper checkpoint does not match this update.")
    return row["userdata"]


def check_esp_space(esp, active_initramfs):
    mount = command("/usr/bin/findmnt", "--noheadings", "--raw", "--mountpoint", esp,
                    "--output", "TARGET,FSTYPE").decode().strip()
    check(mount == f"{esp} vfat", "The EFI partition must be mounted at /boot for this update.")
    available = os.statvfs(esp)
    free = available.f_bavail * available.f_frsize
    history_copy = max(21 * 1024**2, root_path(active_initramfs, file=True).stat().st_size)
    check(free >= 100 * 1024**2 + history_copy,
          "Not enough room on the boot partition for this update, bro. Your system packages haven't changed. "
          "Free up space on /boot (or ask whoever set up your BrOS) and run bro update again.")


def stock_checkpoint_ready(number, *, esp=Path("/boot"), machine_identity=Path("/etc/machine-id"),
                           mutex=Path("/run/lock/boot-partition.lock")):
    root_path(esp)
    machine = root_path(machine_identity, file=True).read_text().strip()
    check(re.fullmatch(r"[0-9a-f]{32}", machine), "Can't identify the installed boot files.")
    active = esp / machine / "linux-cachyos/initramfs"
    check_esp_space(esp, active)
    history = esp / machine / "limine_history/snapshots.json"
    until = time.monotonic() + 30
    quiet_since = None
    while time.monotonic() < until:
        jobs = command("/usr/bin/systemctl", "list-units", "--no-legend", "--plain",
                       "--state=active,activating,reloading,deactivating",
                       "limine-snapper-add-*.service", "limine-snapper-modify-*.service",
                       "limine-snapper-delete-*.service", "snapper-cleanup.service")
        ready = False
        if not jobs.strip() and history.exists() and mutex.exists():
            fd = os.open(mutex, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
            try:
                info = os.fstat(fd)
                check(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
                      "The boot partition lock is unsafe.")
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    pass
                else:
                    data = json.loads(root_path(history, file=True).read_bytes())
                    ready = (data["lastSnapshotID"] == int(number) and
                             any(entry["snapperID"]["snapshotID"] == int(number)
                                 for entry in data["snapshotEntries"]))
                    if ready and quiet_since is not None and time.monotonic() - quiet_since >= 1:
                        check_esp_space(esp, active)
                        return
            finally:
                os.close(fd)
        # Stock modify/deletion synchronizations debounce for 800 ms.
        if ready:
            quiet_since = time.monotonic() if quiet_since is None else quiet_since
        else:
            quiet_since = None
        time.sleep(1)
    raise ValueError("The boot history hasn't finished recording the update checkpoint. "
                     "Keep using your current BrOS release and ask for help before trying this update again.")


def verify_snapper_plugin():
    directory = root_path(SNAPPER_PLUGINS)
    check({item.name for item in directory.iterdir()} == {LIMINE_PLUGIN},
          "The Snapper hooks differ from the BrOS factory installation.")
    plugin = root_path(directory / LIMINE_PLUGIN, file=True)
    info = plugin.stat()
    check(info.st_gid == 0 and stat.S_IMODE(info.st_mode) == 0o755,
          "The Limine Snapper hook has unexpected permissions.")
    with plugin.open("rb") as stream:
        check(hashlib.file_digest(stream, "sha256").hexdigest() == LIMINE_PLUGIN_SHA256,
              "The Limine Snapper hook differs from the BrOS factory installation.")


def mark_stock_checkpoint(number):
    check(re.fullmatch(r"[1-9][0-9]*", number), "Invalid Snapper checkpoint number.")
    verify_snapper_plugin()
    namespace = os.readlink("/proc/self/ns/mnt")
    # Exactly one factory plugin is present. Hide it within a private mount
    # namespace for this metadata-only, local Snapper operation.
    command("/usr/bin/unshare", "--mount", "--propagation", "private", "/usr/bin/bash", "-ec", """
        test "$(/usr/bin/readlink /proc/self/ns/mnt)" != "$1"
        test "$(/usr/bin/findmnt -nro PROPAGATION -M /)" = private
        /usr/bin/mount -t tmpfs -o ro,nosuid,nodev,noexec tmpfs /usr/lib/snapper/plugins
        exec /usr/bin/snapper --no-dbus -c root modify --userdata bros-update=fixed-release "$2"
    """, "bros-protect-checkpoint", namespace, number)
    verify_snapper_plugin()
    output = command("/usr/bin/snapper", "--no-dbus", "-c", "root", "--jsonout", "list",
                     "--type", "single", "--columns", "number,userdata")
    rows = [row for row in json.loads(output)["root"] if row["number"] == int(number)]
    check(len(rows) == 1 and rows[0]["userdata"] == {"bros-update": "fixed-release"},
          "Snapper did not protect the update checkpoint.")


def protect_stock_checkpoint(userdata, number, boot_evidence, previous_boot=None):
    stock_checkpoint_ready(number)
    boot = boot_evidence(Path("/"))
    if previous_boot is not None:
        check(boot == previous_boot, "Boot or EFI evidence changed between attempts.")
    # Historical snapshots with no cleanup algorithm need no metadata write.
    # Protect the explicit public pending marker before its old controller can
    # convert it to an ordinary cleanup candidate.
    if userdata == {"bros-update": "pending"}:
        mark_stock_checkpoint(number)
        stock_checkpoint_ready(number)
        check(boot_evidence(Path("/")) == boot, "Marking the checkpoint unexpectedly changed boot files.")
    return boot


def process(pid):
    try:
        raw = (Path("/proc") / str(pid) / "stat").read_text()
    except (FileNotFoundError, ProcessLookupError):
        return None
    fields = raw[raw.rfind(")") + 2:].split()
    return (int(fields[1]), fields[19])


def legacy_controller(uid):
    pid = os.getppid()
    while pid > 1:
        details = process(pid)
        if details is None:
            break
        base = Path("/proc") / str(pid)
        if base.stat().st_uid == uid:
            args = (base / "cmdline").read_bytes().split(b"\0")
            if any(arg.endswith(b"/core/lib/update.py") for arg in args[1:]):
                return [pid, details[1]]
        pid = details[0]
    raise ValueError("The legacy update controller is no longer running.")


def legacy_complete(context, auth):
    account = pwd.getpwuid(context["uid"])
    try:
        state = json.loads(user_read(Path(context["record"]), account, 256 * 1024))
        current = state.get("current", {})
        previous = state.get("previous", {})
        active = command("/usr/bin/readlink", "--", context["active"], **child(account)).strip()
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return not state.get("pending") and current.get("commit") == auth["commit"] and (
        current.get("tag") == auth["tag"] and previous.get("commit") == context["predecessor"]
        and active == auth["commit"].encode())


@contextmanager
def activation_lock():
    """Serialize the final root process with recovery after its controller exits."""
    fd = os.open(STATE / "legacy-activate.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def enable_boot_recovery(atomic):
    units = root_path(Path("/etc/systemd/system"))
    atomic(units / LEGACY_UNIT, LEGACY_BOOT, mode=0o644)
    command("/usr/bin/systemctl", "enable", LEGACY_UNIT)


def provision_directories(state, repositories, runtime_parent):
    # The root hook uses umask 077 for its private bootstrap workspace.
    previous_mask = os.umask(0o022)
    try:
        for folder, mode in ((state, 0o700), (repositories, 0o755), (runtime_parent, 0o755)):
            root_path(folder.parent)
            folder.mkdir(mode=mode, exist_ok=True)
            root_path(folder)
    finally:
        os.umask(previous_mask)


def legacy_action(action):
    root_path(INSTALL)
    root_path(Path(__file__), file=True)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(INSTALL))
    from fixed_release_apply import atomic, exclusive, record
    from fixed_release_recovery import boot_evidence, no_package_process, read, recover, snapshot_tree

    context_path = STATE / "legacy-controller.json"
    if not context_path.exists():
        check(action != "--activate-legacy", "No authenticated package transition was prepared.")
        return
    context = read(context_path)
    if context.get("complete"):
        if action in {"--prepare-legacy", "--activate-legacy"}:
            with exclusive(STATE):
                journal = STATE / "journal.json"
                check(journal.exists() and read(journal)["phase"] == "active",
                      "You undid the package lock-in, so this update won't apply it again. "
                      "Your machine is fine on this release. Keep using it until the next signed BrOS update.")
        return
    auth = read(STATE / "pending.json")
    if "factory" in auth:
        check(auth["predecessor"] == context["predecessor"] and auth["factory"] == context["factory"],
              "The protected authorization differs from the recorded factory predecessor.")
    if action == "--prepare-legacy":
        uid = int(os.environ["SUDO_UID"])
        check(uid == context["uid"], "This staged transition belongs to another administrator.")
        account = pwd.getpwuid(uid)
        state = json.loads(user_read(Path(context["record"]), account, 256 * 1024))
        pending = state.get("pending")
        if not pending:
            return
        controller = legacy_controller(uid)
        if controller == context["controller"]:
            return
        old = pending["old"]
        config = json.loads(user_read(Path(context["config"]), account, 65536))
        chosen = local_git(context["repo"], "rev-parse", "--verify", REF, account=account).strip()
        active = command("/usr/bin/readlink", "--", context["active"], **child(account)).strip()
        check(chosen == context["tag_object"].encode() and not pending.get("user_only")
              and config.get("channel", "stable") == "stable" and old["commit"] == context["predecessor"]
              and active == old["id"].encode(), "Resume with the same signed stable transition.")
        with activation_lock(), exclusive(STATE):
            check(not (STATE / "journal.json").exists(),
                  "Use the recorded recovery procedure before another package transition.")
            number = pending["snapshot"]
            userdata = snapshot_identity(number, context["predecessor_version"], old["commit"])
            snapshot_tree(Path("/"), number)
            protect_stock_checkpoint(userdata, number, boot_evidence, context["boot"])
            plan = read(STATE / "recovery-plan.json")
            record(STATE / "recovery-plan.json", plan | {"snapshot": number})
            record(context_path, context | {"controller": controller, "snapshot": number})
            enable_boot_recovery(atomic)
        return
    if action == "--activate-legacy":
        uid = int(os.environ["SUDO_UID"])
        check(uid == context["uid"] and legacy_controller(uid) == context["controller"],
              "Only the in-progress legacy update may finish this package transition.")
        stock_checkpoint_ready(context["snapshot"])
        check(boot_evidence(Path("/")) == context["boot"],
              "Boot or EFI evidence changed during the desktop refresh.")
        no_package_process()
        active = command("/usr/bin/readlink", "--", context["active"], **child(pwd.getpwuid(uid)))
        check(active.strip() == auth["commit"].encode(),
              "The signed desktop must be active before committing the fixed packages.")
        with activation_lock():
            command("/usr/bin/systemctl", "is-enabled", LEGACY_UNIT)
            command("/usr/bin/systemd-run", "--no-block", "--unit=bros-fixed-release-legacy-monitor",
                    "/usr/lib/bros/fixed-release/bro-fixed-release-bootstrap.py", "--monitor-legacy")
            result = subprocess.run([INSTALL / "bro-fixed-release.py", STATE / "legacy-stage"],
                                    env=ENV | {"SUDO_UID": str(uid)})
            if result.returncode:
                sys.exit(1)
            with exclusive(STATE):
                journal_path = STATE / "journal.json"
                journal = read(journal_path) if journal_path.exists() else {}
                check(journal.get("phase") == "active" and journal.get("authorization") == auth,
                      "The package transition did not leave a matching active journal.")
        return
    if action == "--monitor-legacy":
        pid, started = context["controller"]
        while (details := process(pid)) is not None and details[1] == started:
            time.sleep(1)
    # At boot all processes from the update are gone. A clean completion is
    # identifiable from the original controller's exact current/previous record.
    with activation_lock():
        if not (STATE / "journal.json").exists():
            return
        if not legacy_complete(context, auth):
            recover(context["snapshot"], 0)
            return
        with exclusive(STATE):
            journal = read(STATE / "journal.json")
            check(journal["phase"] == "active" and journal["authorization"] == auth,
                  "The legacy desktop completed without a matching active package transaction.")
            record(context_path, context | {"complete": True})
        shutil.rmtree(STATE / "legacy-stage", ignore_errors=True)


def transition(args):
    work, tree, updates, config, release = map(Path, args)
    root_path(work)
    check(work.stat().st_mode & 0o077 == 0, "Bootstrap workspace must be private.")
    uid = int(os.environ["SUDO_UID"])
    check(uid > 0, "Start migration with a stable update from the installed desktop.")
    account = pwd.getpwuid(uid)
    record_path = updates / "updates/releases.json"
    if not os.path.lexists(record_path):
        return
    state = json.loads(user_read(record_path, account, 256 * 1024))
    pending = state.get("pending")
    if not pending:
        return
    configuration = json.loads(user_read(config / "updates/config.json", account, 65536))
    check(configuration.get("channel", "stable") == "stable" and not pending.get("user_only"),
          "Switch to the stable update channel to migrate this system.")
    marker = user_read(tree / ".hyprbro-release", account, 4096).decode()
    fields = dict(row.split("=", 1) for row in marker.splitlines())
    commit, repo = fields["commit"], Path(fields["from"])
    old = pending["old"]
    check(OID.fullmatch(commit) and repo.is_absolute() and OID.fullmatch(old["commit"])
          and tree == release / "release" / commit and re.fullmatch(r"[0-9a-f]{12,40}", old["id"])
          and old["commit"].startswith(old["id"])
          and command("/usr/bin/readlink", "--", release / "release/current",
                      **child(account)).strip() == old["id"].encode(),
          "The installed predecessor and staged candidate do not match the pending update.")
    if commit == old["commit"]:
        return
    controller = legacy_controller(uid)
    tag_object = local_git(repo, "rev-parse", "--verify", REF, account=account).decode().strip()
    check(OID.fullmatch(tag_object), "The legacy controller did not retain an annotated tag.")
    size = int(local_git(repo, "cat-file", "-s", tag_object, account=account))
    check(0 < size <= 65536, "Invalid candidate tag size.")
    details = local_git(repo, "cat-file", "tag", tag_object, account=account)
    headers = details.split(b"\n", 3)
    check(len(headers) == 4, "Invalid candidate tag headers.")
    tag = headers[2].removeprefix(b"tag ").decode()
    check(TAG.fullmatch(tag) and headers[:2] == [b"object " + commit.encode(), b"type commit"],
          "The legacy controller did not select a signed stable candidate.")
    anchor(ANCHOR, work, FINGERPRINT)
    private = authenticate(work, repo, account, commit, tag, tag_object)
    for name in ("core/hooks/install-root", "core/libexec/bro-fixed-release-bootstrap.py"):
        check((work / Path(name).name).read_bytes() ==
              signed_blob(private, commit, name, 65536, executable=True),
              f"The launched bootstrap differs from the signed release: {name}")
    policy = json.loads(signed_blob(private, commit, PREDECESSORS, 65536))
    old_version = predecessor(policy, old, tag)
    userdata = snapshot_identity(pending["snapshot"], old_version, old["commit"])

    runtime = work / "runtime"
    runtime.mkdir(mode=0o700)
    for name, mode in RUNTIME.items():
        path = runtime / Path(name).name
        path.write_bytes(signed_blob(private, commit, name, 1024**2, executable=mode == 0o755))
        path.chmod(mode)
    sys.path.insert(0, str(runtime))
    sys.dont_write_bytecode = True
    from fixed_release import (PROFILE_FORMAT, PUBLIC_PREDECESSORS, directory, inspect_payload, make_generation,
                               match_profile, profile_db_path, read_manifest)
    from fixed_release_adopter import inventory, load_json, ProfileMismatch
    from fixed_release_alpm import Transaction
    from fixed_release_apply import atomic, digest, exclusive, mismatch_report, owned, record, sync_dir
    from fixed_release_recovery import boot_evidence, snapshot_tree

    manifest = load_json(signed_blob(private, commit, MANIFEST, 65536))
    check(manifest["format"] == PROFILE_FORMAT and type(manifest["sequence"]) is int
          and manifest["sequence"] > 0, "Use a signed profile-matrix transition.")
    stage = work / "stage"
    stage.mkdir(mode=0o700)
    (work / "release.bundle").rename(stage / "release.bundle")
    for name, limit in (("lock.json", 8 * 1024**2), ("bros-qoopa.pkg.tar.zst", QOOPA_LIMIT)):
        (stage / name).write_bytes(signed_blob(private, commit, f"{DATA}/{name}", limit))
    pin = manifest["lock"]
    lock_path = stage / "lock.json"
    check(digest(lock_path) == pin["sha256"] and lock_path.stat().st_size == pin["size"],
          "The copied package lock differs from the signed release.")
    lock = load_json(lock_path.read_bytes())
    db = root_path(Path("/var/lib/pacman"))
    actual = inventory(Transaction(Path("/"), db, work / "inventory.log").installed_from_disk())
    factory = None
    if old["commit"] in PUBLIC_PREDECESSORS:
        check(old_version == PUBLIC_PREDECESSORS[old["commit"]], "Signed public predecessor version differs.")
        factory = retained_factory(FACTORY_MEDIA)
    try:
        variant = match_profile(manifest, lock, factory, actual)
    except ProfileMismatch as error:
        raise ValueError(mismatch_report(STATE, error.differences)) from error
    selected = variant["selected"]
    for origin in variant["databases"]:
        check(origin in {"bros", "core", "extra", "multilib", "cachyos"}, "Invalid frozen database origin.")
        name = f"{origin}.db"
        (stage / name).write_bytes(signed_blob(private, commit, f"{DATA}/{profile_db_path(variant, origin)}",
                                               16 * 1024**2))
    checkpoint = pending["snapshot"]
    authorization = {"channel": "stable", "tag": tag, "commit": commit, "selected": selected,
                     "sequence": manifest["sequence"], "recovery": secrets.token_hex(32),
                     "pacman_conf_sha256": digest(root_path(Path("/etc/pacman.conf"), file=True))}
    if factory is not None:
        authorization.update(predecessor=old["commit"], factory=factory)
    with directory(stage) as inputs:
        lock, archive = read_manifest(variant, authorization, inputs, work)
        preview = work / "verified"
        preview_config = make_generation(inputs, variant, lock, preview, preview)
        try:
            inspect_payload(archive, variant["qoopa"], preview / "verified-bros.db")
        finally:
            preview_config.parent.chmod(0o700)
    snapshot_tree(Path("/"), checkpoint)
    checkpoint_state = STATE
    repositories = Path("/var/lib/bros-fixed-repos")
    install = INSTALL
    provision_directories(checkpoint_state, repositories, install.parent)
    owned(checkpoint_state, private=True)
    with exclusive(checkpoint_state):
        check(not install.exists() and not (checkpoint_state / "journal.json").exists()
              and not (checkpoint_state / "policy.json").exists(),
              "The first migration has already been authorized. Use the recorded recovery procedure.")
        boot = protect_stock_checkpoint(userdata, checkpoint, boot_evidence)
        record(checkpoint_state / "policy.json", {"minimum_sequence": 1})
        record(checkpoint_state / "pending.json", authorization)
        record(checkpoint_state / "recovery-plan.json",
               {"recovery": authorization["recovery"], "snapshot": checkpoint, "uid": uid,
                "predecessor": old["commit"]})
        record(checkpoint_state / "legacy-controller.json",
               {"controller": controller, "uid": uid, "snapshot": checkpoint,
                "predecessor": old["commit"], "predecessor_version": old_version, "factory": factory,
                "tag_object": tag_object, "repo": str(repo), "record": str(record_path),
                "config": str(config / "updates/config.json"), "active": str(release / "release/current"), "boot": boot})
        protected_stage = checkpoint_state / "legacy-stage"
        shutil.copytree(stage, protected_stage)
        subprocess.run(["/usr/bin/sync", "-f", protected_stage], env=ENV, check=True)
        with tempfile.TemporaryDirectory(prefix=".fixed-release-", dir=install.parent) as scratch:
            staged = Path(scratch) / "runtime"
            shutil.copytree(runtime, staged)
            staged.chmod(0o755)
            subprocess.run(["/usr/bin/sync", "-f", staged], env=ENV, check=True)
            staged.rename(install)
            sync_dir(install.parent)
    enable_boot_recovery(atomic)


if __name__ == "__main__":
    try:
        check(sys.flags.isolated and os.geteuid() == 0, "Run the isolated bootstrap as root.")
        if len(sys.argv) == 2 and sys.argv[1] in {"--prepare-legacy", "--activate-legacy",
                                                 "--monitor-legacy", "--recover-legacy"}:
            check(Path(__file__) == INSTALL / "bro-fixed-release-bootstrap.py",
                  "Use the independently installed transition executable.")
            legacy_action(sys.argv[1])
        else:
            check(len(sys.argv) == 6, "Run the isolated bootstrap from the legacy root hook.")
            transition(sys.argv[1:])
    except (OSError, KeyError, ValueError, TypeError, subprocess.SubprocessError) as error:
        sys.exit(str(error) or "BrOS update interrupted.")
