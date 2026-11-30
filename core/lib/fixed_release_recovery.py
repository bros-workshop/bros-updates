"""Bounded recovery for the first freeze. The caller can select only its checkpoint."""
from contextlib import contextmanager
import errno
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile

from fixed_release import OID, TAG, digest, directory, require
from fixed_release_adopter import inventory, load_json, package_differences
from fixed_release_alpm import Transaction
from fixed_release_apply import exclusive, flush_packages, mismatch_report, owned, owned_tree, record, sync_dir

STATE = Path("/var/lib/bros-fixed-release")
DB = "var/lib/pacman"
CONFIG = "etc/pacman.conf"
TOKEN = ".bros-recovery-lock"
BOOT_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
EFI_SEED = "loader/random-seed"
ENV = {"PATH": "/usr/bin", "LC_ALL": "C"}


def read(path):
    return load_json(owned(path, private=True, file=True).read_bytes())


def snapshot_tree(root, number):
    path = owned_tree(root / ".snapshots" / number / "snapshot")
    result = subprocess.check_output(
        ["/usr/bin/btrfs", "property", "get", "-ts", path, "ro"], env=ENV)
    require(result.strip() == b"ro=true", "The recorded Snapper subvolume must be read-only.")
    return path


def retain_snapshot(number):
    command = ["/usr/bin/snapper", "--no-dbus", "-c", "root"]
    columns = "number,default,active,user,type,cleanup,userdata,read-only,description"
    result = subprocess.check_output(
        [*command, "--jsonout", "list", "--type", "single", "--columns", columns], env=ENV)
    rows = [row for row in load_json(result)["root"] if row["number"] == int(number)]
    marker = {"bros-update": "fixed-release"}
    require(len(rows) == 1 and rows[0]["user"] == "root" and rows[0]["cleanup"] == ""
            and rows[0]["read-only"] is True and rows[0]["type"] == "single"
            and rows[0]["active"] is False and rows[0]["default"] is False
            and (rows[0]["userdata"] == marker or
                 rows[0]["userdata"] in (None, {}) and
                 re.fullmatch(r"BrOS before update \((?:v[0-9]+\.[0-9]+\.[0-9]+|[0-9a-f]{12,40})\)",
                              rows[0]["description"])),
            "The checkpoint is not a protected pre-update Snapper snapshot.")


def mount_points():
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        field = line.split()[4]
        yield Path(re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), field))


def verify_database_mounts(database):
    allowed = {database, database / "local", database / "sync"}
    require(not any(path.is_relative_to(database) and path not in allowed for path in mount_points()),
            "Nested mounts inside pacman database entries are unsupported.")


def describe(path, *, boot=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    mode = info.st_mode
    if boot and stat.S_ISLNK(mode):
        return ["link", os.readlink(path)]
    if not boot:
        require(info.st_uid == 0 and not mode & 0o022, f"Unsafe recovery object: {path}")
    if stat.S_ISREG(mode):
        return ["file", stat.S_IMODE(mode), info.st_uid, info.st_gid, digest(path)]
    require(stat.S_ISDIR(mode), f"Unsupported recovery object: {path}")
    return ["directory", stat.S_IMODE(mode), info.st_uid, info.st_gid]


def tree(path, *, boot=False):
    entries = {}

    def scan(current):
        entry = describe(current, boot=boot)
        if entry is None:
            return
        entries[str(current.relative_to(path))] = entry
        if entry[0] == "directory":
            for child in current.iterdir():
                scan(child)

    scan(path)
    return entries


def boot_evidence(root):
    names = ("boot", "efi", "usr/lib/modules")
    roots = [root / name for name in names]
    for path in roots:
        require(path.resolve() == path, f"Unexpected symlink in boot path: {path}")
    evidence = {name: tree(path, boot=True) for name, path in zip(names, roots)}
    identity = root / "proc/sys/kernel/random/boot_id"
    evidence["boot_id"] = identity.read_text().strip() if identity.exists() else None
    seed = (evidence["boot"] or {}).get(EFI_SEED)
    if seed is not None and seed[0] == "file":
        seed.append((root / "boot" / EFI_SEED).lstat().st_size)
    evidence["mounts"] = sorted(str(path.relative_to(root)) for path in mount_points()
                                if any(path.is_relative_to(base) for base in roots))
    variables = root / "sys/firmware/efi/efivars"
    if variables.is_dir():
        for path in variables.glob("Boot*-*"):
            name = path.name.split("-", 1)[0]
            if re.fullmatch(r"Boot(?:Order|Next|[0-9A-Fa-f]{4})", name):
                evidence[path.name] = describe(path, boot=True)
    return evidence


def boot_evidence_matches(observed, checkpoint):
    if observed == checkpoint:
        return True
    current_id, old_id = observed.get("boot_id"), checkpoint.get("boot_id")
    if not (current_id and old_id and current_id != old_id
            and BOOT_ID.fullmatch(current_id) and BOOT_ID.fullmatch(old_id)):
        return False

    def without_seed(evidence):
        boot = evidence["boot"]
        return {key: value for key, value in evidence.items() if key not in {"boot_id", "boot"}} | {
            "boot": None if boot is None else {key: value for key, value in boot.items() if key != EFI_SEED}
        }

    current_seed = (observed["boot"] or {}).get(EFI_SEED)
    old_seed = (checkpoint["boot"] or {}).get(EFI_SEED)
    # The EFI loader replaces its fixed-size entropy seed during a cold boot.
    # Preserve the root-owned regular file and compare all other boot objects.
    if current_seed != old_seed:
        if not (current_seed and old_seed and len(current_seed) == len(old_seed) == 6
                and current_seed[0] == "file" and current_seed[:4] == old_seed[:4]
                and current_seed[2] == 0 and current_seed[5] == old_seed[5] == 32):
            return False
    return without_seed(observed) == without_seed(checkpoint)


def verify_boot(root, state):
    require(boot_evidence_matches(boot_evidence(root), read(state / "recovery.json")["boot"]),
            "Boot or EFI evidence changed since the pre-update checkpoint.")


def shell_evidence(root, paths):
    evidence = {}
    for name in paths:
        path = root / name.rstrip("/")
        # Directory entries can be absent during replay, but existing ancestors must be safe.
        for parent in reversed(path.parents):
            if parent.is_relative_to(root) and os.path.lexists(parent):
                owned(parent)
        evidence[name] = describe(path)
    return evidence


def copy(source, dest):
    subprocess.run(["/usr/bin/cp", "-a", "--", source, dest], env=ENV, check=True)


def replace_file(source, dest):
    with tempfile.TemporaryDirectory(prefix=".bros-recovery-", dir=dest.parent) as temporary:
        staged = Path(temporary) / "file"
        copy(source, staged)
        with staged.open("rb") as stream:
            os.fsync(stream.fileno())
        staged.replace(dest)
        sync_dir(dest.parent)


def protect(root, state, journal, old_paths, new_paths, *, snapshot=snapshot_tree, retain=retain_snapshot):
    plan = read(state / "recovery-plan.json")
    auth = journal["authorization"]
    require(set(plan) == {"recovery", "snapshot", "uid", "predecessor"}
            and plan["recovery"] == auth["recovery"]
            and OID.fullmatch(plan["predecessor"]) and plan["predecessor"] != auth["commit"]
            and auth.get("predecessor", plan["predecessor"]) == plan["predecessor"]
            and isinstance(plan["snapshot"], str) and re.fullmatch(r"[1-9][0-9]*", plan["snapshot"])
            and type(plan["uid"]) is int and plan["uid"] >= 0,
            "Missing root authorization for the recovery checkpoint.")
    before = snapshot(root, plan["snapshot"])
    retain(plan["snapshot"])
    paths = sorted(set(old_paths) | set(new_paths))
    expected = shell_evidence(before, paths)
    require(expected == shell_evidence(root, paths), "Shell files differ from the recorded snapshot.")
    require(all(expected[name] is not None for name in old_paths), "Snapshot lacks old shell files.")
    require(all(expected[name] is None or name in old_paths or name.endswith("/") for name in new_paths),
            "Incoming shell package would overwrite an unrelated file.")

    database = owned_tree(root / DB)
    verify_database_mounts(database)
    token = database / TOKEN
    # Pin this transaction's lock inode even if libalpm later unlinks db.lck.
    token.unlink(missing_ok=True)
    os.link(database / "db.lck", token, follow_symlinks=False)
    sync_dir(database)
    evidence = {name: tree(database / name) for name in ("local", "sync")}
    require(all(evidence.values()), "Pacman database directories are missing.")
    backup = state / "recovery-db"
    if backup.exists():
        shutil.rmtree(backup)
    backup.mkdir(mode=0o700)
    for name, expected_db in evidence.items():
        copy(database / name, backup / name)
        require(tree(backup / name) == expected_db, "Protected database copy failed verification.")
    subprocess.run(["/usr/bin/sync", "-f", backup], env=ENV, check=True)
    config = describe(root / CONFIG)
    require(config is not None and config[0] == "file", "Missing old pacman.conf.")
    record(state / "recovery.json", plan | {"package_paths": expected, "database": evidence,
                                            "config": config,
                                            "boot": boot_evidence(root)})


def no_package_process():
    # The deployment must also quiesce package and mirror services. Check mapped
    # libalpm (including non-pacman clients) before adopting a recorded lock.
    for process in Path("/proc").glob("[0-9]*"):
        if process.name == str(os.getpid()):
            continue
        try:
            with (process / "maps").open(errors="replace") as stream:
                require(not any("/libalpm.so" in line for line in stream),
                        "A package manager is running. Retry once it exits.")
        except (FileNotFoundError, ProcessLookupError):
            continue


@contextmanager
def package_lock(database, *, check_processes=no_package_process):
    lock = database / "db.lck"
    token = owned(database / TOKEN, file=True)
    check_processes()
    try:
        os.link(token, lock, follow_symlinks=False)
    except FileExistsError:
        require(os.path.samestat(lock.lstat(), token.lstat()),
                "Pacman lock belongs to another transaction.")
    sync_dir(database)
    check_processes()
    try:
        yield
    finally:
        require(os.path.samestat(lock.lstat(), token.lstat()), "Recovery lost the pacman lock.")
        lock.unlink()
        sync_dir(database)


def restore_shell(root, snapshot, expected):
    current = shell_evidence(root, expected)
    for name in reversed(expected):
        if expected[name] is None and current[name] is not None:
            path = root / name.rstrip("/")
            if current[name][0] == "directory":
                try:
                    path.rmdir()
                except OSError as error:
                    if error.errno != errno.ENOTEMPTY:
                        raise
            else:
                path.unlink()
            sync_dir(path.parent)
    for name, wanted in expected.items():
        if wanted is None or current[name] == wanted:
            continue
        path = root / name.rstrip("/")
        if wanted[0] == "directory":
            if current[name] is None:
                path.mkdir(mode=wanted[1])
            with directory(path) as fd:
                info = os.fstat(fd)
                require(info.st_uid == 0 and not info.st_mode & 0o022,
                        f"Unsafe recovery directory: {path}")
                os.fchown(fd, wanted[2], wanted[3])
                os.fchmod(fd, wanted[1])
                os.fsync(fd)
            sync_dir(path.parent)
        else:
            replace_file(snapshot / name, path)
    actual = shell_evidence(root, expected)
    require(all(actual[name] == entry or entry is None and name.endswith("/")
                and actual[name][0] == "directory" for name, entry in expected.items()),
            "Restored shell file evidence differs from the checkpoint.")


def restore_database(database, state, evidence):
    backup = owned(state / "recovery-db", private=True)
    for name, expected in evidence.items():
        source = backup / name
        dest = database / name
        require(tree(source) == expected, "Protected database backup changed.")
        if tree(dest) != expected:
            # Keep the DB mount itself in place. Replay from protected bytes
            # even if the previous attempt stopped after removing a DB entry.
            dest.mkdir(exist_ok=True)
            for path in dest.iterdir():
                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink()
            for path in source.iterdir():
                copy(path, dest / path.name)
            info = source.stat()
            os.chown(dest, info.st_uid, info.st_gid)
            dest.chmod(stat.S_IMODE(info.st_mode))
        require(tree(dest) == expected, "Restored database differs from the checkpoint.")


def active_evidence(root):
    return {"local": tree(root / DB / "local"), "config": describe(root / CONFIG)}


def recover(number, uid, *, root=Path("/"), state=STATE, snapshot=snapshot_tree,
            check_processes=no_package_process, failure=False, check_only=False,
            predecessor=None, transition=None):
    discovery = number is None
    require((discovery and check_only and predecessor and transition)
            or (isinstance(number, str) and re.fullmatch(r"[1-9][0-9]*", number)),
            "Invalid recovery snapshot number.")
    if predecessor is not None:
        require(OID.fullmatch(predecessor), "Invalid predecessor commit.")
    if transition is not None:
        commit, tag = transition
        require(OID.fullmatch(commit) and TAG.fullmatch(tag), "Invalid transition commit or tag.")
    if not os.path.lexists(state):
        return False
    owned(owned_tree(state), private=True)
    with exclusive(state):
        journal_path = state / "journal.json"
        if not journal_path.exists():
            return False
        journal = read(journal_path)
        auth = journal["authorization"]
        if transition is not None and (auth["channel"] != "stable" or
                                       (auth["commit"], auth["tag"]) != transition):
            return False
        if discovery and journal["phase"] != "active":
            return False
        saved = read(state / "recovery.json")
        require(saved["recovery"] == auth["recovery"]
                and auth.get("predecessor", saved["predecessor"]) == saved["predecessor"],
                "Recovery authorization differs from journal.")
        if predecessor is not None and saved["predecessor"] != predecessor:
            return False
        if not discovery and saved["snapshot"] != number:
            return False
        require(uid == saved["uid"] or uid == 0 and predecessor is None,
                "This update belongs to another administrator.")
        require(journal["phase"] in {"prepared", "packages-applied", "active", "restoring", "restored"},
                "Unrecognized fixed-release recovery phase.")
        if failure and journal["phase"] == "active":
            return False
        if check_only:
            require(re.fullmatch(r"[1-9][0-9]*", saved["snapshot"]), "Invalid recorded recovery snapshot.")
            return saved["snapshot"]
        database = owned_tree(root / DB)
        verify_database_mounts(database)
        config = owned_tree(root / "etc") / "pacman.conf"
        with package_lock(database, check_processes=check_processes):
            before = snapshot(root, number)
            expected = saved["package_paths"]
            require(shell_evidence(before, expected) == expected, "The recorded shell snapshot changed.")
            verify_boot(root, state)
            old_config = owned(state / "pacman.conf.before", private=True, file=True)
            require(digest(old_config) == journal["authorization"]["pacman_conf_sha256"],
                    "Protected pacman.conf differs from the approved checkpoint.")
            if journal["phase"] == "active":
                transaction = Transaction(root, database, state / "alpm.log")
                differences = package_differences(inventory(journal["after"]),
                                                   inventory(transaction.installed_from_disk()))
                if differences:
                    raise ValueError(mismatch_report(state, differences, undo=True))
                require(active_evidence(root) == journal["active_evidence"],
                        "Pacman configuration or installed package records changed since the freeze.")
            if journal["phase"] != "restored":
                journal["phase"] = "restoring"
                record(journal_path, journal)
                restore_shell(root, before, expected)
                restore_database(database, state, saved["database"])
                # Apply writes the config over the original root-owned file.
                if describe(config) != saved["config"]:
                    replace_file(old_config, config)
                    os.chown(config, saved["config"][2], saved["config"][3])
                    config.chmod(saved["config"][1])
                flush_packages(root, database)
            require(all(tree(database / name) == entries for name, entries in saved["database"].items()),
                    "Current package database differs from the restored checkpoint.")
            transaction = Transaction(root, database, state / "alpm.log")
            require(inventory(transaction.installed_from_disk()) == inventory(journal["before"]),
                    "Restored installed inventory differs from the checkpoint.")
            actual = shell_evidence(root, expected)
            require(all(actual[name] == entry or entry is None and name.endswith("/")
                        and actual[name][0] == "directory" for name, entry in expected.items())
                    and describe(config) == saved["config"],
                    "Restored shell or pacman.conf differs from the checkpoint.")
            verify_boot(root, state)
            if journal["phase"] != "restored":
                journal["phase"] = "restored"
                record(journal_path, journal)
            return True
