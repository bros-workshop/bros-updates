"""Apply the first freeze and retain the recovery handoff under root ownership."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess
import tempfile

from fixed_release import (ANCHOR, LEXAR, PUBLIC_PREDECESSORS, REVISION, authenticate, check_desktop_candidate, closure, desktop_projection, digest, directory, inspect_payload,
                           make_generation, profile_name, read_manifest, require, select_manifest)
from fixed_release_adopter import (check_transaction, expected, inventory, load_json, match,
                                   package_differences, SHA, shape)
from fixed_release_alpm import Transaction


def owned(path, *, private=False, file=False):
    metadata = path.lstat()
    wanted = stat.S_ISREG if file else stat.S_ISDIR
    require(wanted(metadata.st_mode) and metadata.st_uid == 0 and
            not metadata.st_mode & (0o077 if private else 0o022), f"Unsafe root path: {path}")
    return path


def owned_tree(path):
    for parent in reversed((path, *path.parents)):
        owned(parent)
    return path


def sync_dir(path):
    with directory(path) as fd:
        os.fsync(fd)


def atomic(path, content, mode=0o600):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".fixed-", delete=False) as stream:
        scratch = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.fchmod(stream.fileno(), mode)
            os.fsync(stream.fileno())
            scratch.replace(path)
            sync_dir(path.parent)
        finally:
            scratch.unlink(missing_ok=True)


def record(path, data):
    atomic(path, (json.dumps(data, sort_keys=True, indent=2) + "\n").encode())


def mismatch_report(state, differences, *, undo=False):
    """Write the complete diff separately from the signed transition and recovery records."""
    owned_tree(state.parent)
    state.mkdir(mode=0o700, exist_ok=True)
    owned(state, private=True)
    path = state / ("undo-package-mismatch.txt" if undo else "package-mismatch.txt")
    complete = []
    examples = []
    for name, tested, installed in differences:
        if tested is None:
            version, arch = installed
            complete.append(f"{name} {version} ({arch}): extra")
            examples.append(f"{name}: extra, not in the tested set")
        elif installed is None:
            version, arch = tested
            complete.append(f"{name}: missing (expected {version} ({arch}))")
            examples.append(f"{name}: missing (BrOS expects {version})")
        else:
            version, arch = installed
            expected_version, expected_arch = tested
            complete.append(f"{name} {version} ({arch}): expected {expected_version} ({expected_arch})")
            if arch != expected_arch:
                examples.append(f"{name} {version} ({arch}): BrOS tested {expected_version} ({expected_arch})")
            else:
                examples.append(f"{name} {version}: BrOS tested {expected_version}")
    atomic(path, ("\n".join(complete) + "\n").encode())
    count = len(differences)
    if undo:
        summary = ("1 package changed" if count == 1 else f"{count} packages changed")
        return f"Can't roll back yet: {summary} after the update, so nothing was rolled back. See them: sudo cat {path}"
    summary = ("1 installed package doesn't match" if count == 1
               else f"{count} installed packages don't match")
    preview = "\n".join(f"  {example}" for example in examples[:3])
    return (f"Hold up, bro. {summary} what BrOS tested. Your system packages haven't changed."
            f"\n{preview}\nSee the full list: sudo cat {path}\n"
            "Send it to whoever set up your BrOS, or run bro doctor.")


@contextmanager
def exclusive(state):
    fd = os.open(state / "apply.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def rows(by_name):
    return [{"name": name, "version": version, "arch": arch}
            for name, (version, arch) in sorted(by_name.items())]


def original_policy(config, approved, work):
    owned(config, file=True)
    require(digest(config) == approved, "pacman.conf changed since root transition approval.")
    old = config.read_bytes()
    # Keep only the rollback copy of BrOS's optional Include. Any other
    # effective restriction or path override fails prior to package preparation.
    lines = old.decode().splitlines(keepends=True)
    without_hold = "".join(line for line in lines if
                           line.split("#", 1)[0].strip() != "Include = /etc/pacman.d/hyprbro-hold.conf")
    check = work / "old-policy.conf"
    check.write_text(without_hold)
    for directive, wanted in (
            ("IgnorePkg", ""), ("IgnoreGroup", ""), ("NoUpgrade", ""), ("NoExtract", ""),
            ("RootDir", "/"), ("DBPath", "/var/lib/pacman/"),
            ("GPGDir", "/etc/pacman.d/gnupg/"), ("HookDir", "/etc/pacman.d/hooks/"),
            ("HoldPkg", "pacman\nglibc")):
        result = subprocess.run(["/usr/bin/pacman-conf", "--config", str(check), directive],
                                env={"PATH": "/usr/bin", "LC_ALL": "C"},
                                capture_output=True, text=True, timeout=15, check=True)
        value = result.stdout.strip()
        require(not result.stderr and (value == wanted or directive == "HoldPkg" and not value),
                f"Unsupported effective pacman setting: {directive} = {value}")
    return old


def state_policy(state):
    policy_path = owned(state / "policy.json", private=True, file=True)
    pending_path = owned(state / "pending.json", private=True, file=True)
    policy = load_json(policy_path.read_bytes())
    pending = load_json(pending_path.read_bytes())
    shape(policy, {"minimum_sequence"}, "fixed-release root policy")
    optional = set()
    if "factory" in pending:
        optional = {"factory", "predecessor"}
        require(pending["factory"] in {REVISION, LEXAR} and pending.get("predecessor") in PUBLIC_PREDECESSORS,
                "Invalid factory provenance in root authorization.")
    shape(pending, {"channel", "tag", "commit", "sequence", "selected", "pacman_conf_sha256",
                    "recovery"} | optional, "root transition authorization")
    require(type(policy["minimum_sequence"]) is int and policy["minimum_sequence"] > 0
            and type(pending["sequence"]) is int and pending["sequence"] >= policy["minimum_sequence"]
            and pending["channel"] == "stable" and match(SHA, pending["pacman_conf_sha256"])
            and isinstance(pending["recovery"], str) and 0 < len(pending["recovery"]) <= 256,
            "No eligible stable transition and recovery record are authorized.")
    return pending


def verify_generation(generation, files, config, sync):
    require(set(p.name for p in owned(generation).iterdir()) == set(files),
            "Frozen generation contents differ from the journal.")
    for name, sha256 in files.items():
        require(digest(owned(generation / name, file=True)) == sha256, "Frozen generation changed.")
        active = config if name == "pacman.conf" else sync / name
        require(digest(owned(active, file=True)) == sha256, f"Active generation changed: {active}")


def preview_frozen_upgrade(work, source, frozen, payload, qoopa, after, repository_rows):
    # Simulate only the local DB write, then ask libalpm for a standard -Su
    # proposal over those projected records and the exact frozen DB bytes.
    root = work / "preview-root"
    database = root / "db"
    (database / "sync").mkdir(parents=True)
    shutil.copytree(owned(source / "local"), database / "local", symlinks=True)
    with Transaction(root, database, work / "preview.log", db_only=True) as preview:
        preview.prepare(payload, qoopa)
        preview.apply()
        require(inventory(preview.installed_from_disk()) == after, "Simulated local DB differs from the solver plan.")
    repos = []
    for db in sorted(frozen.glob("*.db")):
        shutil.copyfile(db, database / "sync" / db.name)
        origin = db.stem.rsplit("-", 1)[1]
        expected = {row["name"]: (row["version"], row["arch"])
                    for row in repository_rows.values() if row["origin"] == origin}
        repos.append((db.stem, expected))
    with Transaction(root, database, work / "preview.log", frozen_repos=repos) as preview:
        preview.check_frozen_upgrade()


def flush_packages(root, database):
    # Ensure a completed journal cannot outlive writes on separate /usr and DB filesystems.
    for path in (root / "usr", root / "etc", database):
        subprocess.run(["/usr/bin/sync", "-f", str(path)], check=True,
                       env={"PATH": "/usr/bin", "LC_ALL": "C"})


DESKTOP_SNAPSHOT = re.compile(r"[1-9][0-9]{0,9}")
DESKTOP_MARKER = {"bros-update": "fixed-desktop"}


def desktop_snapshot(tag, previous, *, runner=subprocess.run):
    command = ("/usr/bin/snapper", "--no-dbus", "-c", "root")

    def snapper(*args):
        return runner([*command, *args], env={"PATH": "/usr/bin", "LC_ALL": "C"},
                      check=True, capture_output=True, text=True).stdout.strip()

    require(previous == "-" or DESKTOP_SNAPSHOT.fullmatch(previous), "Invalid previous desktop checkpoint.")
    number = snapper("create", "--print-number", "--read-only", "--userdata", "bros-update=fixed-desktop",
                     "--description", f"BrOS before desktop update to {tag}")
    require(DESKTOP_SNAPSHOT.fullmatch(number), "Snapper did not return a desktop checkpoint number.")

    # The old freeze checkpoint has its own marker and stays protected.
    # Keep three desktop checkpoints including the last successful one,
    # even if newer attempts failed before committing their desktop files.
    try:
        rows = load_json(snapper("--jsonout", "list", "--type", "single", "--columns",
                                 "number,default,active,user,type,cleanup,userdata,read-only"))["root"]
        eligible = {row["number"] for row in rows if type(row["number"]) is int and row["number"] > 0
                    and row["default"] is False and row["active"] is False and row["user"] == "root"
                    and row["read-only"] is True and row["type"] == "single" and row["cleanup"] == ""
                    and row["userdata"] == DESKTOP_MARKER}
        # Incomplete snapshot output must never authorize deletions.
        if int(number) in eligible:
            keep = {int(number)}
            if previous != "-" and int(previous) in eligible:
                keep.add(int(previous))
            keep.update(sorted(eligible - keep, reverse=True)[:3 - len(keep)])
            remove = sorted(eligible - keep)
            if remove:
                snapper("delete", *(str(item) for item in remove))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        # A retention failure cannot make the new checkpoint unsafe.
        pass
    return number


def authorize_desktop(stage, tag, commit, previous, *, state=Path("/var/lib/bros-fixed-release"),
                      anchor=ANCHOR):
    state = owned(owned_tree(state), private=True)
    with (exclusive(state), directory(stage) as inputs,
          tempfile.TemporaryDirectory(dir=state) as temporary):
        journal = load_json(owned(state / "journal.json", private=True, file=True).read_bytes())
        check_desktop_candidate(Path(temporary), inputs, {"tag": tag, "commit": commit}, journal, anchor)
        return desktop_snapshot(tag, previous)


def apply(stage, *, root=Path("/"), state=Path("/var/lib/bros-fixed-release"),
          repos=Path("/var/lib/bros-fixed-repos"), anchor=ANCHOR, protect=None):
    """Production CLI supplies only stage. Other parameters isolate test worlds."""
    require(os.geteuid() == 0 and platform.machine() == "x86_64", "Run as root on x86_64.")
    state = owned(owned_tree(state), private=True)
    repos = owned_tree(repos)
    database = owned_tree(root / "var/lib/pacman")
    sync = owned_tree(database / "sync")
    config = owned_tree(root / "etc") / "pacman.conf"
    journal = state / "journal.json"
    if protect is not None:
        from fixed_release_recovery import active_evidence, verify_boot
    with exclusive(state):
        pending = state_policy(state)
        if journal.exists():
            previous = load_json(owned(journal, private=True, file=True).read_bytes())
            require(previous["phase"] == "active",
                    "Fixed release was interrupted. Restore the recorded snapshot, database and config.")
            require(previous["authorization"] == pending, "A different fixed-release sequence already ran.")
            with Transaction(root, database, state / "alpm.log") as current:
                require(inventory(current.installed()) == inventory(previous["after"]),
                        "Active installed packages differ from the fixed-release journal.")
                if protect is not None:
                    verify_boot(root, state)
                verify_generation(repos / previous["generation"], previous["files"], config, sync)
            return "Your BrOS system packages are already locked in."

        with (directory(stage) as inputs, tempfile.TemporaryDirectory(dir=state) as temporary,
              tempfile.TemporaryDirectory(dir=repos) as staging):
            work = Path(temporary)
            manifest, manifest_hash = authenticate(work, inputs, pending, anchor)
            manifest = select_manifest(manifest, pending["selected"], pending.get("factory"))
            lock, payload = read_manifest(manifest, pending, inputs, work)
            profile = profile_name(pending["selected"]).replace("+", "-")
            if "lexar_welcome" in manifest:
                profile = f"lexar-{profile}"
            generation = f"bros-fixed-{pending['sequence']}-{manifest_hash[:16]}-{profile}"
            destination = repos / generation
            frozen = make_generation(inputs, manifest, lock, Path(staging) / generation, destination)
            inspect_payload(payload, manifest["qoopa"], frozen.parent / f"{generation}-bros.db")

            with Transaction(root, database, state / "alpm.log") as transaction:
                old = original_policy(config, pending["pacman_conf_sha256"], work)
                before = inventory(transaction.installed())
                wanted = expected(lock, pending["selected"])
                if before != wanted:
                    raise ValueError(mismatch_report(state, package_differences(wanted, before)))
                qoopa = {key: value for key, value in manifest["qoopa"].items() if key != "size"}
                additions, removals = transaction.prepare(payload, qoopa)
                after = before.copy()
                for name in removals:
                    del after[name]
                after.update(inventory(additions))
                identity = {key: qoopa[key] for key in ("name", "version", "arch")}
                require(additions == [identity], "Solver added packages outside the authorized transaction.")
                concrete = [qoopa]
                errors = check_transaction(lock, pending["selected"], rows(before), qoopa,
                                           rows(after), concrete, removals)
                require(not errors, "\n".join(errors))
                preview_frozen_upgrade(work, database, frozen.parent, payload, qoopa, after, closure(lock, manifest))
                require(not destination.exists() and
                        all(not (sync / db.name).exists() for db in frozen.parent.glob("*.db")),
                        "Fixed generation paths are occupied.")
                files = {path.name: digest(path) for path in frozen.parent.iterdir()}
                data = {"phase": "prepared", "authorization": pending, "generation": generation,
                        "manifest_sha256": manifest_hash, "desktop_projection": desktop_projection(work, pending["commit"]),
                        "files": files, "before": rows(before),
                        "after": rows(after), "additions": concrete, "removals": removals}
                if protect is not None:
                    protect(root, state, data, transaction.outgoing_paths, transaction.incoming_paths)
                atomic(state / "pacman.conf.before", old)
                record(journal, data)
                print("Locking in the tested BrOS package set…", flush=True)

                require(digest(payload) == qoopa["sha256"] and
                        payload.stat().st_size == manifest["qoopa"]["size"],
                        "Private Qoopa archive changed after preparation.")
                transaction.apply()
                require(inventory(transaction.installed_from_disk()) == after, "Installed set differs from the solver plan.")
                flush_packages(root, database)
                data["phase"] = "packages-applied"
                record(journal, data)

                # Publish the generation and seed new-name sync DBs before
                # replacing pacman.conf. Existing names are never reused.
                for path in frozen.parent.iterdir():
                    with path.open("rb") as stream:
                        os.fsync(stream.fileno())
                sync_dir(frozen.parent)
                # Rename across directories requires write permission on the
                # moved directory. All ancestors remain root-controlled.
                frozen.parent.chmod(0o755)
                frozen.parent.rename(destination)
                destination.chmod(0o555)
                sync_dir(destination)
                sync_dir(repos)
                for db in destination.glob("*.db"):
                    atomic(sync / db.name, db.read_bytes(), 0o644)
                atomic(config, (destination / "pacman.conf").read_bytes(), 0o644)
                verify_generation(destination, files, config, sync)
                if protect is not None:
                    verify_boot(root, state)
                    data["active_evidence"] = active_evidence(root)
                data["phase"] = "active"
                record(journal, data)
                return ("Locked in. Your system packages now stay on the set BrOS tested, until the next BrOS release. "
                        "Changed your mind? bro update undo")
