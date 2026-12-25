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
BUNDLE_LIMIT = 4 * 1024**3 - 1
SPACE_MARGIN = 256 * 1024**2
QOOPA_LIMIT = 128 * 1024**2
INSTALL = Path("/usr/lib/bros/fixed-release")
STATE = Path("/var/lib/bros-fixed-release")
SNAPPER_PLUGINS = Path("/usr/lib/snapper/plugins")
LIMINE_PLUGIN = "10-limine-snapper-sync"
LIMINE_PLUGIN_SHA256 = "e7b138de7ae83c42e1f75ec59fa75eb0b536751bdc8bfbacb1ce0f0121e1540c"
LEGACY_UNIT = "bros-fixed-release-legacy-recovery.service"
# legacy-stage exists from the start of the move until legacy_action records it as complete.
LEGACY_BOOT = b"""[Unit]
Description=Recover an interrupted BrOS fixed-release migration
After=local-fs.target
Before=display-manager.service
ConditionPathExists=/var/lib/bros-fixed-release/legacy-stage

[Service]
Type=oneshot
TimeoutStartSec=10min
ExecStart=/usr/lib/bros/fixed-release/bro-fixed-release-bootstrap.py --recover-legacy

[Install]
WantedBy=multi-user.target
"""
RUNTIME = {
    **{f"core/lib/{name}.py": 0o644 for name in (
        "fixed_release", "fixed_release_adopter", "fixed_release_alpm", "fixed_release_trust",
        "fixed_release_apply", "fixed_release_recovery", "promotion_recovery", "roles", "boot_identity")},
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


RECORD_LIMIT = 8 * 1024**2


def record_read(path, account):
    """Read the desktop update record. Too large is a refusal, never an answer."""
    data = command("/usr/bin/head", "-c", str(RECORD_LIMIT + 1), "--", path, **child(account))
    if len(data) > RECORD_LIMIT:
        raise RuntimeError("BrOS couldn't read the desktop update record because it is too large. "
                           "Nothing was changed.")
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
                    # The untrusted account supplies a stream with no reliable
                    # length. Leave room for the private Git import as it grows.
                    check(shutil.disk_usage(destination.parent).free >= stream.tell() + 2 * len(chunk) + SPACE_MARGIN,
                          "There isn't enough space to prepare the update. Free up some space and try again.")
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


def stock_systemctl(until, *args):
    remaining = until - time.monotonic()
    if remaining <= 0:
        return None
    try:
        return subprocess.check_output(
            ("/usr/bin/systemctl", "--no-pager", "--full", *args),
            env=ENV, timeout=min(3, remaining), stderr=subprocess.PIPE, text=True,
        )
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None


def stock_watcher_idle(control_group, main_pid):
    group = Path(control_group)
    if (not group.is_absolute() or ".." in group.parts or
            group.name not in {"limine-snapper-sync.service", "limine-snapper-watcher.service"}):
        return False
    cgroup = Path("/sys/fs/cgroup").joinpath(*group.parts[1:])
    try:
        # The stock unit protects its cgroup. Its subprocesses inherit this cgroup.
        pids = set((cgroup / "cgroup.procs").read_text().split())
        if main_pid not in pids or len(pids) != 3 or not all(pid.isdecimal() for pid in pids):
            return False
        proc = Path("/proc")
        main = (proc / main_pid / "cmdline").read_bytes()
        children = [(proc / pid / "cmdline").read_bytes() for pid in pids - {main_pid}]
    except (OSError, ValueError):
        # A service transition or a departing child calls for a new sample.
        return False
    # The read-loop subshell inherits the watcher's argv. The other child
    # monitors /.snapshots. Any extra process is work, including debounce.
    if not main or main not in children:
        return False
    children.remove(main)
    observer = children[0].rstrip(b"\0").split(b"\0")
    return (observer[0].rsplit(b"/", 1)[-1] == b"inotifywait"
            and b"-m" in observer and observer[-1] == b"/.snapshots")


def stock_checkpoint_work(until):
    watchers = ("limine-snapper-sync.service", "limine-snapper-watcher.service")
    cleanup = "snapper-cleanup.service"
    transient = re.compile(r"limine-snapper-(?:add|modify|delete)-[0-9]+-[0-9]+\.service")
    jobs = stock_systemctl(until, "list-jobs", "--no-legend")
    if jobs is None:
        return "stock service jobs could not be read"
    for line in jobs.splitlines():
        fields = line.split()
        if len(fields) >= 2:
            unit = fields[1]
            if unit in (*watchers, cleanup) or transient.fullmatch(unit):
                return f"{unit} has a queued job"
    units = stock_systemctl(
        until, "list-units", "--no-legend", "--plain", "--all",
        "limine-snapper-add-*.service", "limine-snapper-modify-*.service",
        "limine-snapper-delete-*.service", cleanup, *watchers,
    )
    if units is None:
        return "stock service state could not be read"
    for line in units.splitlines():
        fields = line.split()
        if len(fields) < 3 or fields[2] in {"inactive", "failed"}:
            continue
        unit = fields[0]
        if unit == cleanup or transient.fullmatch(unit):
            return f"{unit} is still running"
        if unit in watchers:
            output = stock_systemctl(until, "show", "--all", "--property=ActiveState,ControlGroup,MainPID", unit)
            if output is None:
                return f"{unit} state could not be read"
            props = dict(line.split("=", 1) for line in output.splitlines() if "=" in line)
            if props.get("ActiveState") != "active" or not stock_watcher_idle(
                    props.get("ControlGroup", ""), props.get("MainPID", "")):
                return f"{unit} has work in its watcher cgroup or is changing state"
    for marker, operation in (("/run/limine-snapper-cleanup.lock", "cleanup"),
                              ("/dev/shm/limine-snapper-debounce.lock", "debounce")):
        try:
            info = Path(marker).lstat()
        except FileNotFoundError:
            continue
        except OSError:
            return f"the stock {operation} marker could not be inspected"
        if info.st_uid == 0 and stat.S_ISREG(info.st_mode):
            return f"the stock {operation} marker is present"
    return None


def stock_checkpoint_sample(history, menu, expected):
    try:
        menu_bytes = root_path(menu, file=True).read_bytes()
    except FileNotFoundError:
        return None, "the Limine menu is missing"
    if not menu_bytes.strip():
        return None, "the Limine menu is empty"
    try:
        manifest = root_path(history, file=True).read_bytes()
    except FileNotFoundError:
        return (None, menu_bytes), "the snapshot manifest is missing"
    except ValueError:
        return None, "the snapshot manifest could not be safely inspected"
    sample = (manifest, menu_bytes)
    try:
        data = json.loads(manifest)
        high_water = data["lastSnapshotID"]
        ids = [entry["snapperID"]["snapshotID"] for entry in data["snapshotEntries"]]
    except (ValueError, KeyError, TypeError, RecursionError):
        return sample, "the snapshot manifest is incomplete"
    if type(high_water) is not int:
        return sample, "the snapshot manifest has an invalid lastSnapshotID"
    matches = sum(type(snapshot_id) is int and snapshot_id == expected for snapshot_id in ids)
    if high_water < expected or matches != 1:
        return sample, (f"snapshot {expected} has {matches} matching history rows "
                        f"with lastSnapshotID {high_water}")
    return sample, None


def stock_checkpoint_lock_identity(mutex):
    try:
        root_path(mutex.parent)
        info = mutex.lstat()
    except FileNotFoundError:
        return None, None
    except ValueError:
        return None, "the boot partition lock path is unsafe"
    except OSError:
        return None, "the boot partition lock could not be inspected"
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        return None, "the boot partition lock is unsafe"
    return (info.st_dev, info.st_ino), None


@contextmanager
def stock_checkpoint_lock(mutex):
    identity, waiting = stock_checkpoint_lock_identity(mutex)
    if identity is None:
        yield None, waiting
        return
    try:
        fd = os.open(mutex, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    except OSError:
        yield None, "the boot partition lock could not be opened"
        return
    try:
        try:
            info = os.fstat(fd)
            opened = (info.st_dev, info.st_ino)
            if opened == identity:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield None, "a writer holds the boot partition lock"
            return
        except OSError:
            yield None, "the boot partition lock could not be acquired"
            return
        if opened != identity or stock_checkpoint_lock_identity(mutex) != (identity, None):
            yield None, "the boot partition lock changed"
            return
        yield identity, None
    finally:
        os.close(fd)


def stock_checkpoint_ready(number, *, esp=Path("/boot"), machine_identity=Path("/etc/machine-id"),
                           mutex=Path("/run/lock/boot-partition.lock"), capture=None):
    """Give stock sync time to finish before capturing boot evidence."""
    root_path(esp)
    machine = root_path(machine_identity, file=True).read_text().strip()
    check(re.fullmatch(r"[0-9a-f]{32}", machine), "Can't identify the installed boot files.")
    active = esp / machine / "linux-cachyos/initramfs"
    check_esp_space(esp, active)
    history = esp / machine / "limine_history/snapshots.json"
    menu = esp / "limine.conf"
    expected = int(number)
    until = time.monotonic() + 120
    previous = None
    quiet_since = until
    waiting = None
    while time.monotonic() < until:
        with stock_checkpoint_lock(mutex) as (identity, lock_wait):
            sample = None
            waiting = lock_wait or stock_checkpoint_work(until)
            if waiting is None:
                sample, waiting = stock_checkpoint_sample(history, menu, expected)
                if sample is not None:
                    sample = (identity, *sample)
                if waiting is None and identity is None:
                    waiting = "the boot partition lock is missing"
            now = time.monotonic()
            if sample != previous:
                quiet_since = now
            quiet_period = 1 if waiting is None else 3
            if sample is not None and now - quiet_since >= quiet_period:
                check_esp_space(esp, active)
                work = stock_checkpoint_work(until)
                current_lock = stock_checkpoint_lock_identity(mutex)
                if work is None and current_lock == (identity, None):
                    if time.monotonic() < until:
                        if capture is None:
                            return None
                        return capture() if waiting is None else capture(waiting)
                else:
                    waiting = work or "the boot partition lock changed"
                    sample = None
        # Leave the lock open to writers between samples. Stock debounce is 800 ms.
        previous = sample
        remaining = until - time.monotonic()
        if remaining > 0:
            time.sleep(min(0.5, remaining))
    with stock_checkpoint_lock(mutex):
        check_esp_space(esp, active)
        if capture is not None:
            return capture(waiting or "the manifest and menu were settling")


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
    # Historical snapshots with no cleanup algorithm need no metadata write.
    # Protect the explicit public pending marker before its old controller can
    # convert it to an ordinary cleanup candidate.
    if userdata == {"bros-update": "pending"}:
        mark_stock_checkpoint(number)

    def capture(unsettled=None):
        boot = boot_evidence(Path("/"))
        if previous_boot is not None:
            check(boot == previous_boot, "Boot or EFI evidence changed between attempts.")
        return boot, unsettled

    return stock_checkpoint_ready(number, capture=capture)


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
        state = json.loads(record_read(Path(context["record"]), account))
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


def legacy_action(action, staged=()):
    root_path(INSTALL)
    root_path(Path(__file__), file=True)
    journal_path = STATE / "journal.json"
    context_path = STATE / "legacy-controller.json"
    if action == "--prepare-legacy" and staged:
        phase = None
        if journal_path.exists():
            phase = json.loads(root_path(journal_path, file=True).read_bytes())["phase"]
        if phase == "restored" or phase is None and context_path.exists():
            # The signed release rechecks the protected journal under its lock.
            # Do not import the installed apply policy to start a new release.
            with tempfile.TemporaryDirectory(prefix="bros-fixed-refreeze-", dir="/run") as work:
                transition([work, *staged], installed=True)
            return
    if action == "--activate-legacy":
        context = json.loads(root_path(context_path, file=True).read_bytes())
        if not context.get("complete"):
            result = subprocess.run([INSTALL / "bro-fixed-release.py", STATE / "legacy-stage"],
                                    env=ENV | {"SUDO_UID": os.environ["SUDO_UID"]})
            if result.returncode:
                sys.exit(result.returncode)
            return
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(INSTALL))
    from fixed_release_apply import atomic, exclusive, record
    from fixed_release_recovery import boot_evidence, read, recover, snapshot_tree

    if not context_path.exists():
        check(action != "--activate-legacy", "No authenticated package transition was prepared.")
        return
    context = read(context_path)
    if context.get("complete"):
        if action == "--recover-legacy":
            journal_path = STATE / "journal.json"
            if journal_path.exists():
                journal = read(journal_path)
                if "previous" in journal:
                    from fixed_release_apply import checkpoint_dir
                    auth = journal["authorization"]
                    checkpoint = checkpoint_dir(STATE, auth)
                    saved = read(checkpoint / "recovery.json")
                    account = pwd.getpwuid(saved["uid"])
                    desktop = json.loads(record_read(Path(context["record"]), account))
                    request = desktop.get("pending", {}).get("generation_request")
                    if journal["phase"] != "active" or request == {"tag": auth["tag"], "commit": auth["commit"]}:
                        recover(saved["snapshot"], 0)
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
        state = json.loads(record_read(Path(context["record"]), account))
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
            _, unsettled = protect_stock_checkpoint(userdata, number, boot_evidence, context["boot"])
            plan = read(STATE / "recovery-plan.json")
            record(STATE / "recovery-plan.json", plan | {"snapshot": number})
            context.update(controller=controller, snapshot=number)
            if unsettled:
                context["stock_sync_unsettled"] = unsettled
            record(context_path, context)
            enable_boot_recovery(atomic)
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


def activate_verified_legacy(uid, tag, commit, apply, boot_verifier=None):
    from fixed_release_apply import exclusive, record
    from fixed_release_recovery import boot_evidence, no_package_process, read, reconcile_stock_boot

    with activation_lock():
        context = read(STATE / "legacy-controller.json")
        auth = read(STATE / "pending.json")
        check((auth["tag"], auth["commit"]) == (tag, commit) and not context.get("complete")
              and uid == context["uid"] and legacy_controller(uid) == context["controller"],
              "Only the in-progress signed update may finish this transition.")
        if "factory" in auth:
            check(auth["predecessor"] == context["predecessor"] and auth["factory"] == context["factory"],
                  "The protected authorization differs from the recorded factory predecessor.")
        def verify_stock_refresh(unsettled=None):
            observed = boot_evidence(Path("/"))
            changes = reconcile_stock_boot(Path("/"), context["boot"], observed, context.get("stock_boot"),
                                           boot_verifier)
            if changes:
                context.update(boot=observed, stock_refresh=changes)
            if unsettled:
                context["stock_sync_unsettled"] = unsettled
            if changes or unsettled:
                record(STATE / "legacy-controller.json", context)

        stock_checkpoint_ready(context["snapshot"], capture=verify_stock_refresh)
        no_package_process()
        active = command("/usr/bin/readlink", "--", context["active"], **child(pwd.getpwuid(uid)))
        check(active.strip() == commit.encode(), "The signed desktop must be active before applying the system update.")
        command("/usr/bin/systemctl", "is-enabled", LEGACY_UNIT)
        command("/usr/bin/systemd-run", "--no-block", "--unit=bros-fixed-release-legacy-monitor",
                "/usr/lib/bros/fixed-release/bro-fixed-release-bootstrap.py", "--monitor-legacy")
        apply()
        with exclusive(STATE):
            journal = read(STATE / "journal.json")
            check(journal.get("phase") == "active" and journal.get("authorization") == auth,
                  "The package transition did not leave a matching active journal.")


def transition(args, *, installed=False):
    work, tree, updates, config, release = map(Path, args)
    root_path(work)
    check(work.stat().st_mode & 0o077 == 0, "Bootstrap workspace must be private.")
    uid = int(os.environ["SUDO_UID"])
    check(uid > 0, "Start migration with a stable update from the installed desktop.")
    account = pwd.getpwuid(uid)
    record_path = updates / "updates/releases.json"
    if not os.path.lexists(record_path):
        return
    state = json.loads(record_read(record_path, account))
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
    if not installed:
        for name in ("core/hooks/install-root", "core/libexec/bro-fixed-release-bootstrap.py"):
            check((work / Path(name).name).read_bytes() ==
                  signed_blob(private, commit, name, 65536, executable=True),
                  f"The launched bootstrap differs from the signed release: {name}")
    handoff = {
        "active": str(release / "release/current"), "commit": commit,
        "config": str(config / "updates/config.json"), "controller": controller,
        "installed": installed, "old": old, "record": str(record_path),
        "repo": str(repo), "snapshot": pending["snapshot"], "tag": tag,
        "tag_object": tag_object, "uid": uid,
    }
    (work / "handoff.json").write_text(json.dumps(handoff))
    # After restoring a factory desktop, this controller belongs to an older
    # release. The new release must own all of the apply policy from here on.
    bootstrap = work / "apply-legacy.py"
    bootstrap.write_bytes(signed_blob(private, commit, "core/libexec/bro-fixed-release-bootstrap.py",
                                      65536, executable=True))
    result = subprocess.run(["/usr/bin/python3", "-IB", bootstrap, "--authenticated-prepare", work], env=ENV)
    if result.returncode:
        sys.exit(result.returncode)


def prepare_authenticated(work):
    root_path(work)
    check(work.stat().st_mode & 0o077 == 0 and Path(__file__) == work / "apply-legacy.py",
          "Use the private authenticated BrOS migration workspace.")
    handoff = json.loads(root_path(work / "handoff.json", file=True).read_bytes())
    private = root_path(work / "candidate.git")
    commit, tag, old = (handoff[key] for key in ("commit", "tag", "old"))
    policy = json.loads(signed_blob(private, commit, PREDECESSORS, 65536))
    old_version = predecessor(policy, old, tag)
    checkpoint = handoff["snapshot"]
    userdata = snapshot_identity(checkpoint, old_version, old["commit"])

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
    from fixed_release_apply import admit_generation, atomic, digest, exclusive, mismatch_report, owned, record, sync_dir
    from fixed_release_recovery import boot_evidence, snapshot_tree, stock_boot_checkpoint

    from boot_identity import bind
    bind()
    manifest = load_json(signed_blob(private, commit, MANIFEST, 65536))
    check(manifest["format"] == PROFILE_FORMAT and type(manifest["sequence"]) is int
          and manifest["sequence"] > 0 and ("minimum_base" not in manifest or manifest.get("root_hooks") is True),
          "This release does not have the system packages for this BrOS installation.")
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
    factory = None
    if old["commit"] in PUBLIC_PREDECESSORS:
        check(old_version == PUBLIC_PREDECESSORS[old["commit"]], "Signed public predecessor version differs.")
        factory = retained_factory(FACTORY_MEDIA)
    try:
        with Transaction(Path("/"), db, work / "inventory.log") as transaction:
            actual = inventory(transaction.installed())
            variant = match_profile(manifest, lock, factory, actual, transaction=transaction)
    except ProfileMismatch as error:
        raise ValueError(mismatch_report(STATE, error.differences)) from error
    selected = variant["selected"]
    for origin in variant["databases"]:
        check(origin in {"bros", "core", "extra", "multilib", "cachyos"}, "Invalid frozen database origin.")
        name = f"{origin}.db"
        (stage / name).write_bytes(signed_blob(private, commit, f"{DATA}/{profile_db_path(variant, origin)}",
                                               16 * 1024**2))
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
    with activation_lock(), exclusive(checkpoint_state):
        journal_path = checkpoint_state / "journal.json"
        old_journal = None
        if handoff["installed"] and journal_path.exists():
            from fixed_release_recovery import read
            old_journal = read(journal_path)
            earlier = old_journal["authorization"]
            floor = earlier["sequence"]
            check("previous" not in old_journal and old_journal["phase"] == "restored"
                  and (authorization["sequence"] > floor or
                       (authorization["sequence"], authorization["tag"], authorization["commit"]) ==
                       (floor, earlier["tag"], earlier["commit"])),
                  "This signed system release is older than one BrOS already installed.")
        elif handoff["installed"]:
            from fixed_release_recovery import read
            earlier = read(STATE / "legacy-controller.json")
            check(not earlier.get("complete") and handoff["uid"] == earlier["uid"],
                  "The pending BrOS transition belongs to another installation.")
        else:
            check(not install.exists() and not journal_path.exists() and not (checkpoint_state / "policy.json").exists(),
                  "The first migration has already been authorized. Use the recorded recovery procedure.")
        admit_generation(checkpoint_state, authorization)
        def capture_boot(root):
            return {"boot": boot_evidence(root), "stock_boot": stock_boot_checkpoint(root)}

        boot, unsettled = protect_stock_checkpoint(userdata, checkpoint, capture_boot)
        if unsettled:
            boot["stock_sync_unsettled"] = unsettled
        record(checkpoint_state / "policy.json", {"minimum_sequence": 1})
        record(checkpoint_state / "pending.json", authorization)
        record(checkpoint_state / "recovery-plan.json",
               {"recovery": authorization["recovery"], "snapshot": checkpoint, "uid": handoff["uid"],
                "predecessor": old["commit"]})
        record(checkpoint_state / "legacy-controller.json",
               {"controller": handoff["controller"], "uid": handoff["uid"], "snapshot": checkpoint,
                "predecessor": old["commit"], "predecessor_version": old_version, "factory": factory,
                "tag_object": handoff["tag_object"], "repo": handoff["repo"], "record": handoff["record"],
                "config": handoff["config"], "active": handoff["active"], **boot})
        protected_stage = checkpoint_state / "legacy-stage"
        if handoff["installed"]:
            if protected_stage.exists():
                shutil.rmtree(protected_stage)
        if old_journal is not None:
            archive = checkpoint_state / ("restored-" + old_journal["authorization"]["recovery"])
            archive.mkdir(mode=0o700, exist_ok=True)
            record(archive / "journal.json", old_journal)
        shutil.copytree(stage, protected_stage)
        subprocess.run(["/usr/bin/sync", "-f", protected_stage], env=ENV, check=True)
        if handoff["installed"]:
            journal_path.unlink(missing_ok=True)
            sync_dir(checkpoint_state)
        else:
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
        if len(sys.argv) == 3 and sys.argv[1] == "--authenticated-prepare":
            prepare_authenticated(Path(sys.argv[2]))
        elif (len(sys.argv) == 6 and sys.argv[1] == "--prepare-legacy") or (
                len(sys.argv) == 2 and sys.argv[1] in {"--prepare-legacy", "--activate-legacy",
                                                       "--monitor-legacy", "--recover-legacy"}):
            check(Path(__file__) == INSTALL / "bro-fixed-release-bootstrap.py",
                  "Use the independently installed transition executable.")
            legacy_action(sys.argv[1], sys.argv[2:])
        else:
            check(len(sys.argv) == 6, "Run the isolated bootstrap from the legacy root hook.")
            transition(sys.argv[1:])
    except (OSError, KeyError, ValueError, TypeError, subprocess.SubprocessError) as error:
        sys.exit(str(error) or "BrOS update interrupted.")
