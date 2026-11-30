"""Use a throwaway SSH signer and a real libalpm solver, lock and package DB."""
from contextlib import redirect_stdout
import base64
import copy
import hashlib
import io
import json
import os
from pathlib import Path
from functools import partial
import shutil
import stat
import subprocess
import sys
import tarfile
from unittest.mock import patch

sys.path.insert(0, sys.argv[1])
from fixed_release import FORMAT, REVISION, copy_input, digest, directory
from fixed_release_alpm import Transaction
from fixed_release_adopter import package_differences
from fixed_release_apply import apply, atomic, exclusive, mismatch_report, record
from fixed_release_recovery import TOKEN, boot_evidence, boot_evidence_matches, protect, recover, restore_shell, tree

BASE = Path("/run/fixed-test")
STAGE = BASE / "stage"
SIGNER = BASE / "signer"
SOURCE = BASE / "source"
ANCHOR = ""
TAG = "v2026.12.1"
SUCCESS = ("Locked in. Your system packages now stay on the set BrOS tested, until the next BrOS release. "
           "Changed your mind? bro update undo")
PROGRESS = "Locking in the tested BrOS package set…\n"


def cmd(*args, cwd=BASE, data=None, ok=True):
    result = subprocess.run(args, cwd=cwd, input=data, capture_output=True)
    if ok and result.returncode:
        raise AssertionError(result.stderr.decode())
    return result


def tar_member(archive, name, data):
    entry = tarfile.TarInfo(name)
    entry.mode = 0o644
    entry.size = len(data)
    archive.addfile(entry, io.BytesIO(data))


def package(name, version, arch, path, metadata=(), stage=STAGE):
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w") as tar:
        fields = [f"pkgname = {name}", f"pkgver = {version}", f"arch = {arch}",
                  "pkgdesc = Fixed release fixture", "size = 27", *metadata]
        tar_member(tar, ".PKGINFO", ("\n".join(fields) + "\n").encode())
        tar_member(tar, path, (version + "\n").encode())
        if path.startswith("boot/"):
            tar_member(tar, "usr/bin/noctalia", version.encode())
    destination = stage / f"{name}.pkg.tar.zst"
    destination.write_bytes(cmd("zstd", "-q", "-c", data=archive.getvalue()).stdout)
    return destination


def database(path, packages):
    with tarfile.open(path, mode="w:gz") as tar:
        for row, metadata in packages:
            fields = {field: [str(row[key])] for field, key in (
                ("NAME", "name"), ("VERSION", "version"), ("ARCH", "arch"), ("FILENAME", "filename"),
                ("CSIZE", "size"), ("SHA256SUM", "sha256"))}
            fields.update(metadata)
            if row.get("signature"):
                fields["PGPSIG"] = [row["signature"]["base64"]]
            text = "\n\n".join(f"%{key}%\n" + "\n".join(values) for key, values in fields.items())
            tar_member(tar, f"{row['name']}-{row['version']}/desc", (text + "\n").encode())


def pin(path):
    return {"sha256": digest(path), "size": path.stat().st_size}


def upstream(path, name, version, arch="any"):
    signature = b"fake signature for solver fixture"
    return {"name": name, "version": version, "arch": arch, "origin": "core",
            "filename": f"{name}-{version}-{arch}.pkg.tar.zst", **pin(path),
            "signature": {"base64": base64.b64encode(signature).decode(),
                          "sha256": hashlib.sha256(signature).hexdigest()}}


def submit(manifest, key=SIGNER):
    record(SOURCE / "core/update/fixed-release.json", manifest)
    cmd("git", "add", "core/update/fixed-release.json", cwd=SOURCE)
    cmd("git", "commit", "--allow-empty", "-qm", "Fixture release", cwd=SOURCE)
    commit = cmd("git", "rev-parse", "HEAD", cwd=SOURCE).stdout.decode().strip()
    cmd("git", "-c", "gpg.format=ssh", "-c", f"user.signingkey={key}",
        "tag", "-sf", TAG, "-m", "Fixture release", cwd=SOURCE)
    (STAGE / "release.bundle").unlink(missing_ok=True)
    cmd("git", "bundle", "create", STAGE / "release.bundle", f"refs/tags/{TAG}", cwd=SOURCE)
    return commit


def world(name, commit, minimum=4, selected=None, extra=""):
    top = BASE / name
    root = top / "root"
    state = top / "state"
    repos = top / "repos"
    db = root / "var/lib/pacman"
    (db / "sync").mkdir(parents=True)
    (root / "etc").mkdir()
    (root / "cache").mkdir()
    state.mkdir(mode=0o700)
    repos.mkdir()
    config = root / "etc/pacman.conf"
    config.write_text(f"[options]\nSigLevel = Never\n{extra}\n[live]\nServer = {LIVE.as_uri()}\n")
    record(state / "pending.json", {"channel": "stable", "tag": TAG, "commit": commit, "sequence": 4,
                                   "selected": selected or [], "pacman_conf_sha256": digest(config),
                                   "recovery": "disposable fixture snapshot"})
    record(state / "policy.json", {"minimum_sequence": minimum})
    cmd("pacman", "--config", config, "--root", root, "--dbpath", db,
        "--logfile", state / "fixture.log", "--noconfirm", "-U",
        INPUTS / "noctalia.pkg.tar.zst", INPUTS / "consumer.pkg.tar.zst", INPUTS / "library.pkg.tar.zst")
    return root, state, repos


def go(paths, stage=STAGE, **kwargs):
    root, state, repos = paths
    with redirect_stdout(io.StringIO()) as stdout:
        message = apply(stage, root=root, state=state, repos=repos, anchor=ANCHOR, **kwargs)
    return message, stdout.getvalue()


def reject(paths, message):
    root, state, _ = paths
    old = digest(root / "etc/pacman.conf")
    try:
        go(paths)
    except (OSError, ValueError) as error:
        assert message in str(error), str(error)
    else:
        raise AssertionError(f"Expected rejection: {message}")
    assert digest(root / "etc/pacman.conf") == old
    assert not (state / "journal.json").exists()
    assert (root / "usr/bin/noctalia").read_text().strip() == "5.6.0-1"


STAGE.mkdir()
SOURCE.mkdir()
INPUTS = BASE / "inputs"
INPUTS.mkdir()
LIVE = BASE / "live"
LIVE.mkdir()
(SOURCE / "core/update").mkdir(parents=True)
cmd("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", SIGNER)
ROGUE = BASE / "rogue"
cmd("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", ROGUE)
ANCHOR = 'bros namespaces="git" ' + SIGNER.with_suffix(".pub").read_text()
cmd("git", "init", "-q", cwd=SOURCE)
cmd("git", "config", "user.name", "Fixture", cwd=SOURCE)
cmd("git", "config", "user.email", "fixture@invalid", cwd=SOURCE)
stock = upstream(package("noctalia", "5.6.0-1", "x86_64", "usr/bin/noctalia", stage=INPUTS),
                 "noctalia", "5.6.0-1", "x86_64")
consumer = upstream(package("consumer", "2:1-1", "any", "usr/share/consumer",
                            ["depend = noctalia>=5.6.0"], stage=INPUTS), "consumer", "2:1-1")
consumer["origin"] = "cachyos"
library = upstream(package("library", "1-1", "any", "usr/share/library", stage=INPUTS),
                   "library", "1-1")
future = upstream(package("consumer", "3:1-1", "any", "usr/share/consumer", stage=LIVE),
                  "consumer", "3:1-1")
database(LIVE / "live.db", [(future, {}), (stock, {})])
database(STAGE / "core.db", [(library, {})])
database(STAGE / "cachyos.db", [(consumer, {"DEPENDS": ["noctalia>=5.6.0"]})])
record(STAGE / "lock.json", {
    "format": "bros-fixed-release-oz5-v1", "revision": REVISION,
    "replacement": {"remove": "noctalia", "add": "bros-qoopa"}, "preserve": {},
    "groups": {"base": {row["name"]: row["sha256"] for row in (stock, consumer, library)},
               "nvidia": {}, "steam": {}, "welcome": {}},
    "packages": {row["sha256"]: row for row in (stock, consumer, library)},
})


def fixture(path="usr/bin/noctalia", deps=(), arch="x86_64", recorded_arch=None):
    metadata = ["provides = noctalia=1:5.6.0-1.5", "conflict = noctalia", "replaces = noctalia",
                *(f"depend = {dep}" for dep in deps)]
    qoopa = package("bros-qoopa", "1:5.6.0-1.5", arch, path, metadata)
    signed = {"name": "bros-qoopa", "version": "1:5.6.0-1.5", "arch": recorded_arch or arch, **pin(qoopa)}
    database(STAGE / "bros.db", [(signed | {"filename": "bros-qoopa-1:5.6.0-1.5-x86_64.pkg.tar.zst"},
                                  {"PROVIDES": ["noctalia=1:5.6.0-1.5"], "CONFLICTS": ["noctalia"],
                                   "REPLACES": ["noctalia"], **({"DEPENDS": deps} if deps else {})})])
    return {"format": FORMAT, "sequence": 4, "revision": REVISION, "selected": [],
            "lock": pin(STAGE / "lock.json"), "qoopa": signed,
            "databases": {origin: pin(STAGE / f"{origin}.db") | {"cache": []}
                          for origin in ("core", "cachyos", "bros")}}


manifest = fixture()
reject(world("wrong-signer", submit(manifest, ROGUE)), "verify-tag")
commit = submit(manifest)
reject(world("wrong-commit", "0" * 40), "name or commit")
reject(world("old-sequence", commit, minimum=5), "No eligible stable transition")
reject(world("wrong-selection", commit, selected=["steam"]), "does not match")
reject(world("admin-hold", commit, extra="IgnorePkg = consumer"), "IgnorePkg")
for filename in ("core.db", "lock.json", "bros-qoopa.pkg.tar.zst"):
    path = STAGE / filename
    saved = path.read_bytes()
    path.write_bytes(bytes(len(saved)))
    reject(world("tampered-" + filename, commit), "differs from the signed release")
    path.write_bytes(saved)
path = STAGE / "core.db"
saved = path.read_bytes()
path.unlink()
path.symlink_to(LIVE / "live.db")
reject(world("symlink", commit), "Invalid staged file")
path.unlink()
path.write_bytes(saved)

# A directory swap cannot replace the already-open stage, and mutating the
# source after each verified copy cannot change any private bytes.
private = BASE / "copied"
private.mkdir()
with directory(STAGE) as fd:
    STAGE.rename(BASE / "renamed-stage")
    STAGE.mkdir()
    (STAGE / "core.db").write_bytes(b"wrong stage")
    copy_input(fd, "core.db", private / "core.db", limit=len(saved), sha256=manifest["databases"]["core"]["sha256"], size=len(saved))
    STAGE.joinpath("core.db").unlink()
    STAGE.rmdir()
    (BASE / "renamed-stage").rename(STAGE)

boot = fixture("boot/vmlinuz-fixture")
reject(world("boot", submit(boot)), "outside the authorized footprint")
bad_dep = fixture(deps=["consumer>=3:1"])
reject(world("missing-dependency", submit(bad_dep)), "could not satisfy dependencies")
bad_arch = fixture(arch="aarch64", recorded_arch="x86_64")
reject(world("bad-arch", submit(bad_arch)), "identity differs in arch")
manifest = fixture()
saved = (STAGE / "core.db").read_bytes()
database(STAGE / "core.db", [(library, {}), (stock, {})])
bad_db = copy.deepcopy(manifest)
bad_db["databases"]["core"].update(pin(STAGE / "core.db"))
reject(world("signed-extra-db", submit(bad_db)), "Unexpected core package: noctalia")
(STAGE / "core.db").write_bytes(saved)
saved_cache = (STAGE / "cachyos.db").read_bytes()
database(STAGE / "cachyos.db", [(consumer, {"REPLACES": ["library"]})])
bad_db = copy.deepcopy(manifest)
bad_db["databases"]["cachyos"].update(pin(STAGE / "cachyos.db"))
reject(world("signed-frozen-replacement", submit(bad_db)), "unapproved system upgrade or replacement")
(STAGE / "cachyos.db").write_bytes(saved_cache)
commit = submit(manifest)
(STAGE / "extra.pkg.tar.zst").write_text("unexpected file")
reject(world("extra", commit), "only the authenticated transition inputs")
(STAGE / "extra.pkg.tar.zst").unlink()

# First preflight can refuse before a state directory or a recovery journal exists.
preflight_state = BASE / "refused-state"
differences = package_differences({"arch": ("1-1", "any"), "missing": ("2-1", "any")},
                                  {"arch": ("1-1", "x86_64"), "extra": ("3-1", "any"),
                                   "other": ("4-1", "any")})
message = mismatch_report(preflight_state, differences)
report = preflight_state / "package-mismatch.txt"
assert message.splitlines() == [
    "Hold up, bro. 4 installed packages don't match what BrOS tested. Your system packages haven't changed.",
    "  arch 1-1 (x86_64): BrOS tested 1-1 (any)",
    "  extra: extra, not in the tested set",
    "  missing: missing (BrOS expects 2-1)",
    f"See the full list: sudo cat {report}",
    "Send it to whoever set up your BrOS, or run bro doctor.",
]
assert preflight_state.stat().st_mode & 0o777 == 0o700
assert report.stat().st_uid == 0 and report.stat().st_mode & 0o777 == 0o600
assert len(report.read_text().splitlines()) == 4 and "other 4-1 (any): extra" in report.read_text()
assert not (preflight_state / "journal.json").exists()
# Atomic replacement must never follow a report symlink into recovery evidence.
sentinel = preflight_state / "pending.json"
sentinel.write_text("preserve authorization")
report.unlink()
report.symlink_to(sentinel)
mismatch_report(preflight_state, differences[:1])
assert not report.is_symlink() and sentinel.read_text() == "preserve authorization"
assert report.read_text() == "arch 1-1 (x86_64): expected 1-1 (any)\n"
assert report.stat().st_mode & 0o777 == 0o600

mismatch = world("before-mismatch", commit)
real_installed = Transaction.installed


def changed_inventory(transaction):
    return [row | {"arch": "x86_64"} if row["name"] == "library" else row
            for row in real_installed(transaction)]


with patch.object(Transaction, "installed", changed_inventory):
    reject(mismatch, "1 installed package doesn't match what BrOS tested. Your system packages haven't changed.")
assert (mismatch[1] / "package-mismatch.txt").read_text() == "library 1-1 (x86_64): expected 1-1 (any)\n"
assert go(mismatch) == (SUCCESS, PROGRESS)

paths = world("success", commit)
root, state, repos = paths
boot = root / "boot"
boot.mkdir()
boot_asset = boot / "vmlinuz-fixture"
boot_asset.write_bytes(b"known-good kernel")
hooks = root / "etc/pacman.d/hooks"
hooks.mkdir(parents=True)
(hooks / "10-boot-fixture.hook").write_text(
    "[Trigger]\nType = Package\nOperation = Install\nTarget = bros-qoopa\n"
    "[Action]\nWhen = PreTransaction\nExec = /usr/bin/false\nAbortOnFail\n")
with exclusive(state):
    reject(paths, "temporarily unavailable")
with Transaction(root, root / "var/lib/pacman", state / "alpm.log"):
    reject(paths, "unable to lock database")
# Mutate the user input after verification, before either real or simulated solve.
real_prepare = Transaction.prepare
source = STAGE / "bros-qoopa.pkg.tar.zst"
source_bytes = source.read_bytes()


def mutate_stage(transaction, payload, artifact):
    source.write_bytes(b"changed after the root copy")
    return real_prepare(transaction, payload, artifact)


with patch.object(Transaction, "prepare", mutate_stage):
    message, output = go(paths)
source.write_bytes(source_bytes)
assert message == SUCCESS
assert output == PROGRESS
journal_path = state / "journal.json"
assert journal_path.stat().st_mode & 0o777 == 0o600
plan = json.loads(journal_path.read_bytes())
assert plan["phase"] == "active"
assert plan["removals"] == ["noctalia"]
assert {row["name"] for row in plan["after"]} == {"bros-qoopa", "consumer", "library"}
assert len(plan["before"]) == len(plan["after"]) == 3
assert (root / "usr/bin/noctalia").read_text().strip() == "1:5.6.0-1.5"
assert (root / "usr/share/consumer").read_text().strip() == "2:1-1"
assert boot_asset.read_bytes() == b"known-good kernel"
assert go(paths) == ("Your BrOS system packages are already locked in.", "")
assert list(repos.iterdir()) == [repos / plan["generation"]]

conf = root / "etc/pacman.conf"
pacman = ("pacman", "--config", conf, "--logfile", state / "fixture.log", "--root", root,
          "--dbpath", root / "var/lib/pacman", "--cachedir", root / "cache", "--noconfirm")
effective = cmd("pacman-conf", "--config", conf).stdout.decode()
assert LIVE.as_uri() not in effective and "Include" not in effective and "IgnorePkg" not in effective
assert "LocalFileSigLevel = PackageRequired" in effective
known_live = BASE / "known-live.conf"
known_live.write_bytes((state / "pacman.conf.before").read_bytes())
live_plan = list(pacman)
live_plan[2] = known_live
assert b"3:1-1" in cmd(*live_plan, "-Syu", "--print").stdout
sync = root / "var/lib/pacman/sync"
for db in (repos / plan["generation"]).glob("*.db"):
    (sync / db.name).unlink()
assert b"there is nothing to do" in cmd(*pacman, "-Syu").stdout
for db in (repos / plan["generation"]).glob("*.db"):
    assert digest(sync / db.name) == digest(db)
assert cmd(*pacman, "-Si", "noctalia", ok=False).returncode != 0
assert b"1:5.6.0-1.5" in cmd(*pacman, "-Sp", "noctalia").stdout
assert go(paths)[0] == "Your BrOS system packages are already locked in."

interrupted = world("interrupted", commit)
real_commit = Transaction.apply


def fail_real_commit(transaction):
    if transaction.db_only:
        return real_commit(transaction)
    raise OSError("simulated abrupt commit failure")


with patch.object(Transaction, "apply", fail_real_commit):
    try:
        go(interrupted)
    except OSError as error:
        assert "abrupt commit" in str(error)
    else:
        raise AssertionError("Expected injected interruption")
assert json.loads((interrupted[1] / "journal.json").read_text())["phase"] == "prepared"
try:
    go(interrupted)
except ValueError as error:
    assert "Restore the recorded snapshot" in str(error)
else:
    raise AssertionError("Interrupted transactions must require recovery")
interrupted = world("interrupted-activation", commit)


def fail_activation(path, content, mode=0o600):
    if path == interrupted[0] / "etc/pacman.conf":
        raise OSError("simulated interruption before config switch")
    atomic(path, content, mode)


with patch("fixed_release_apply.atomic", fail_activation):
    try:
        go(interrupted)
    except OSError as error:
        assert "before config switch" in str(error)
    else:
        raise AssertionError("Expected injected activation interruption")
journal = json.loads((interrupted[1] / "journal.json").read_text())
assert journal["phase"] == "packages-applied"
assert (interrupted[0] / "etc/pacman.conf").read_bytes() == (interrupted[1] / "pacman.conf.before").read_bytes()
assert (interrupted[0] / "usr/bin/noctalia").read_text().strip() == "1:5.6.0-1.5"
try:
    go(interrupted)
except ValueError as error:
    assert "Restore the recorded snapshot" in str(error)
else:
    raise AssertionError("Partial activation must require recovery")
def expect_failure(call, fragment):
    try:
        call()
    except (ValueError, OSError) as error:
        assert fragment in str(error), str(error)
    else:
        raise AssertionError(f"Expected failure: {fragment}")


boot_root = BASE / "cold-boot-evidence"
boot_identity = boot_root / "proc/sys/kernel/random/boot_id"
boot_identity.parent.mkdir(parents=True)
boot_identity.write_text("11111111-1111-1111-1111-111111111111")
seed = boot_root / "boot/loader/random-seed"
seed.parent.mkdir(parents=True)
seed.write_bytes(b"a" * 32)
kernel = boot_root / "boot/vmlinuz"
kernel.write_bytes(b"original kernel")
old_boot = boot_evidence(boot_root)
seed.write_bytes(b"b" * 32)
assert not boot_evidence_matches(boot_evidence(boot_root), old_boot)
boot_identity.write_text("22222222-2222-2222-2222-222222222222")
assert boot_evidence_matches(boot_evidence(boot_root), old_boot)
seed.write_bytes(b"b" * 33)
assert not boot_evidence_matches(boot_evidence(boot_root), old_boot)
seed.write_bytes(b"b" * 32)
kernel.write_bytes(b"changed kernel")
assert not boot_evidence_matches(boot_evidence(boot_root), old_boot)


mode_root = BASE / "directory-mode-recovery"
mode_root.mkdir()
mode_target = mode_root / "usr"
mode_target.mkdir(mode=0o700)
unrelated_file = mode_target / "other-package"
unrelated_file.write_bytes(b"keep unrelated contents")
expected_mode = {"usr/": tree(mode_target)["."]}
mode_target.chmod(0o755)  # Mode installed by the actual Qoopa archive.
restore_shell(mode_root, mode_root / "unused", expected_mode)
assert stat.S_IMODE(mode_target.stat().st_mode) == 0o700
assert unrelated_file.read_bytes() == b"keep unrelated contents"
mode_link = mode_root / "redirect"
mode_link.symlink_to(mode_target)
expect_failure(lambda: restore_shell(mode_root, mode_root / "unused",
                                    {"redirect/": expected_mode["usr/"]}), "Unsafe recovery object")
assert unrelated_file.read_bytes() == b"keep unrelated contents"


for name, interrupt_at in (("recovery-before", "prepared"), ("recovery-partial", "partial"),
                           ("recovery-after", "commit"), ("recovery-activation", "activation"),
                           ("split", None)):
    paths = world(name, commit)
    root, state, repos = paths
    database_path = root / "var/lib/pacman"
    if name == "split":
        assert os.path.ismount(database_path) or os.path.samestat(
            database_path.stat(), (BASE / "separate-db").stat())
    boot_file = root / "boot" / "initramfs"
    boot_file.parent.mkdir()
    boot_file.write_bytes(b"exact initramfs")
    esp = root / "efi"
    esp.mkdir()
    (esp / "loader.efi").write_bytes(b"exact ESP loader")
    unrelated = root / "usr/share/consumer"
    home_file = root / "home/games/save"
    home_file.parent.mkdir(parents=True)
    home_file.write_bytes(b"before")
    checkpoint = root.parent / "snapshot"
    # The split DB is intentionally absent from this root snapshot.
    checkpoint.mkdir()
    for component in ("usr", "etc"):
        shutil.copytree(root / component, checkpoint / component)
    predecessor = "9dcf7121cc856a8026316c720321422d7c28119a"
    record(state / "recovery-plan.json", {
        "recovery": "disposable fixture snapshot", "snapshot": "42", "uid": 1000,
        "predecessor": predecessor,
    })
    original_db = {part: tree(database_path / part) for part in ("local", "sync")}
    snapshot_fixture = lambda root, number: checkpoint
    restore = partial(recover, "42", 1000, root=root, state=state,
                      snapshot=snapshot_fixture, check_processes=lambda: None,
                      predecessor=predecessor, transition=(commit, TAG))
    config = root / "etc/pacman.conf"

    def commit_or_interrupt(transaction):
        if transaction.db_only or interrupt_at in {"activation", None}:
            return real_commit(transaction)
        if interrupt_at == "commit":
            real_commit(transaction)
        elif interrupt_at == "partial":
            (root / "usr/bin/noctalia").unlink()
            old_entry, = (database_path / "local").glob("noctalia-*")
            shutil.rmtree(old_entry)
        raise OSError("recovery test interruption")

    def activate_or_interrupt(path, content, mode=0o600):
        atomic(path, content, mode)
        if interrupt_at == "activation" and path == config:
            raise OSError("recovery test interruption")

    invoke = partial(go, paths, protect=partial(protect, snapshot=snapshot_fixture, retain=lambda number: None))
    with patch.object(Transaction, "apply", commit_or_interrupt):
        with patch("fixed_release_apply.atomic", activate_or_interrupt):
            if interrupt_at:
                expect_failure(invoke, "recovery test interruption")
            else:
                assert invoke()[0] == SUCCESS
    if interrupt_at is None:
        assert not recover("42", 1000, root=root, state=state, failure=True)
        journal_path = state / "journal.json"
        active_journal = journal_path.read_bytes()
        real_disk = Transaction.installed_from_disk

        def wrong_arch(transaction):
            return [row | {"arch": "x86_64"} if row["name"] == "library" else row
                    for row in real_disk(transaction)]

        with patch.object(Transaction, "installed_from_disk", wrong_arch):
            report = state / "undo-package-mismatch.txt"
            expect_failure(restore, f"Can't roll back yet: 1 package changed after the update, "
                                    f"so nothing was rolled back. See them: sudo cat {report}")
        assert report.read_text() == "library 1-1 (x86_64): expected 1-1 (any)\n"
        assert report.stat().st_uid == 0 and report.stat().st_mode & 0o777 == 0o600
        assert journal_path.read_bytes() == active_journal
        assert config.read_bytes() != (checkpoint / "etc/pacman.conf").read_bytes()
    unrelated.write_bytes(b"unrelated package file edit")
    home_file.write_bytes(b"new user save")
    assert restore(check_only=True)
    assert not recover("43", 1000, root=root, state=state, check_only=True)
    expect_failure(partial(recover, "42", 1001, root=root, state=state, check_only=True), "another administrator")

    lock = database_path / "db.lck"
    lock.touch()
    expect_failure(restore, "another transaction")
    assert lock.exists()
    lock.unlink()
    os.link(database_path / TOKEN, lock)
    with patch("fixed_release_recovery.restore_database", side_effect=OSError("retry required")):
        expect_failure(restore, "retry required")
    assert json.loads((state / "journal.json").read_bytes())["phase"] == "restoring"
    boot_file.write_bytes(b"changed")
    expect_failure(restore, "Boot or EFI evidence changed")
    boot_file.write_bytes(b"exact initramfs")
    assert restore()
    assert restore()
    assert not lock.exists()
    assert json.loads((state / "journal.json").read_bytes())["phase"] == "restored"
    assert (state / "pending.json").exists()
    assert json.loads((state / "policy.json").read_bytes()) == {"minimum_sequence": 4}
    assert config.read_bytes() == (checkpoint / "etc/pacman.conf").read_bytes()
    assert (root / "usr/bin/noctalia").read_text().strip() == "5.6.0-1"
    assert all(tree(database_path / part) == entries for part, entries in original_db.items())
    assert unrelated.read_bytes() == b"unrelated package file edit"
    assert home_file.read_bytes() == b"new user save"
    assert boot_file.read_bytes() == b"exact initramfs"
    assert (esp / "loader.efi").read_bytes() == b"exact ESP loader"

sync_sources = BASE / "sync-sources"
sync_sources.mkdir()
optional = {}
for group in ("nvidia", "steam", "welcome"):
    name = group + "-fixture"
    path = package(name, "1-1", "any", f"usr/share/{name}", stage=INPUTS)
    optional[group] = (path, upstream(path, name, "1-1"))
database(sync_sources / "core.db", [(library, {}), *((row, {}) for _, row in optional.values())])
shutil.copyfile(STAGE / "cachyos.db", sync_sources / "cachyos.db")
lock = json.loads((STAGE / "lock.json").read_bytes())
for group, (_, row) in optional.items():
    lock["groups"][group][row["name"]] = row["sha256"]
    lock["packages"][row["sha256"]] = row
record(STAGE / "lock.json", lock)
pins = BASE / "database-pins.json"
record(pins, {"revision": REVISION,
              "databases": {db.stem: digest(db) for db in sync_sources.glob("*.db")}})
tool = (sys.executable, "-IB", "/source/tools/fixed-release-stage.py")
common = ("--lock", STAGE / "lock.json", "--qoopa", STAGE / "bros-qoopa.pkg.tar.zst", "--sequence", "4")
matrix = BASE / "matrix"
wrong_date = cmd(*tool, "build", *common, "--sync", sync_sources, "--inputs", pins,
                 "--arch-date", "2026-11-25", matrix, ok=False)
assert wrong_date.returncode and b"Arch archive date differs" in wrong_date.stderr and not matrix.exists()
cmd(*tool, "build", *common, "--sync", sync_sources, "--inputs", pins, "--arch-date", "2026-11-26", matrix)
manifest = json.loads((matrix / "fixed-release.json").read_bytes())
candidate = BASE / "candidate-overlay"
public_previous = "1" * 40
lexar = "3227e9d06a7b4f8fae2c03dbe8c7d67fe9898e6a"
generate = (*tool, "candidate", *common, "--sync", sync_sources, "--inputs", pins, "--arch-date", "2026-11-26")
conflict = cmd(*generate, "--public-predecessor", f"v2026.11.1={lexar}", candidate, ok=False)
assert conflict.returncode and b"Conflicting predecessor versions" in conflict.stderr and not candidate.exists()
cmd(*generate, "--public-predecessor", f"v2026.11.0={lexar}",
    "--public-predecessor", f"v2026.11.3={public_previous}",
    "--public-predecessor", f"v2026.11.3={public_previous}", candidate)
update = candidate / "core/update"
assert json.loads((update / "fixed-release.json").read_bytes()) == manifest
assert json.loads((update / "fixed-release-predecessors.json").read_bytes())["predecessors"] == {
    REVISION: "v2026.11.0", lexar: "v2026.11.0", public_previous: "v2026.11.3"}
default_candidate = BASE / "default-candidate"
cmd(*generate, default_candidate)
assert json.loads((default_candidate / "core/update/fixed-release-predecessors.json").read_bytes())["predecessors"] == {
    REVISION: "v2026.11.0", lexar: "v2026.11.0"}
for profile, databases in manifest["profiles"].items():
    for origin, pin in databases.items():
        assert digest(update / "fixed-release-data" / profile / f"{origin}.db") == pin["sha256"]
    assert databases["core"]["cache"] == ["https://archive.archlinux.org/repos/2026/11/26/core/os/x86_64"]
    assert databases["cachyos"]["cache"] == ["https://archive.cachyos.org/archive/cachyos",
                                             "https://build.cachyos.org/repo/x86_64/cachyos"]
    assert databases["bros"]["cache"] == []
commit = submit(manifest)
anchor_file = BASE / "field-anchor"
anchor_file.write_text(ANCHOR)
assemble = (*tool, "assemble", *common, "--bundle", STAGE / "release.bundle", "--matrix", matrix,
            "--tag", TAG, "--commit", commit, "--anchor", anchor_file)
assert len(manifest["profiles"]) == 8
stages = {}
for profile in manifest["profiles"]:
    selected = profile.split("+") if profile != "base" else []
    stage = BASE / f"offline-{profile}"
    cmd(*assemble, "--profile", profile, stage)
    stages[profile] = stage
    paths = world(f"matrix-{profile}", commit, selected=selected)
    root, state, _ = paths
    if selected:
        cmd("pacman", "--config", root / "etc/pacman.conf", "--root", root,
            "--dbpath", root / "var/lib/pacman", "--logfile", state / "fixture.log", "--noconfirm", "-U",
            *(optional[group][0] for group in selected))
    message, output = go(paths, stage)
    assert message == SUCCESS
    assert output == PROGRESS
    journal = json.loads((state / "journal.json").read_bytes())
    before = {row["name"] for row in journal["before"]}
    after = {row["name"] for row in journal["after"]}
    assert before - after == {"noctalia"} and after - before == {"bros-qoopa"}
    assert {optional[group][1]["name"] for group in selected} <= after

wrong = world("other-profile-media", commit, selected=["steam"])
try:
    go(wrong, stages["base"])
except ValueError as error:
    assert "differs from the signed release: core.db" in str(error)
else:
    raise AssertionError("A signed release does not authorize another profile's media")
assert not (wrong[1] / "journal.json").exists()
print("fixed release: signed apply, frozen -Syu, crash recovery, split DB, manual undo and eight profiles passed")
