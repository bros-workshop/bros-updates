"""Use a throwaway SSH signer and a real libalpm solver, lock and package DB."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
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
from fixed_release import (FORMAT, REVISION, ahead_inventory, copy_input, digest, directory, match_profile,
                           generation_delta, profile_differences)
from fixed_release_alpm import Transaction
from fixed_release_adopter import ProfileMismatch, expected, inventory, package_differences
from fixed_release_apply import (apply, atomic, exclusive, flatpak_boot_skip, mismatch_report, prepare_packages,
                                 record, resolve_compatibility)
from fixed_release_recovery import (TOKEN, VERIFIER_RUNTIME, boot_evidence, boot_evidence_matches, protect, recover,
                                    restore_root_hooks, restore_runtime, restore_shell, root_hook_checkpoint, tree,
                                    verify_root_hook_boot)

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


def submit(manifest, key=SIGNER, *, stage=STAGE, tag=TAG):
    record(SOURCE / "core/update/fixed-release.json", manifest)
    (SOURCE / "VERSION").write_text(tag[1:] + " Full Send\n")
    cmd("git", "add", "--", "VERSION", "core/update/fixed-release.json", cwd=SOURCE)
    cmd("git", "commit", "--allow-empty", "-qm", "Fixture release", cwd=SOURCE)
    commit = cmd("git", "rev-parse", "HEAD", cwd=SOURCE).stdout.decode().strip()
    cmd("git", "-c", "gpg.format=ssh", "-c", f"user.signingkey={key}",
        "tag", "-sf", tag, "-m", "Fixture release", cwd=SOURCE)
    (stage / "release.bundle").unlink(missing_ok=True)
    cmd("git", "bundle", "create", stage / "release.bundle", f"refs/tags/{tag}", cwd=SOURCE)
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
reject(world("missing-dependency", submit(bad_dep)), "dependencies for bros-qoopa. The system was left unchanged.")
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

# Exercise the actual pacman trigger against a disposable kernel package.
# Substitute the identity verdict only. pacman chroots before running Exec.
def kernel_preflight():
    # The outer disposable sandbox already unshares the network.
    root, state, _ = world("kernel-preflight", commit, extra="DisableSandboxNetwork")
    config = root / "etc/pacman.conf"
    hooks = root / "etc/pacman.d/hooks"
    hooks.mkdir(parents=True)
    script = Path(__file__).resolve().parents[1] / "hooks/install-root"
    rule = script.read_text().split("<<'ESP_HOOK'\n", 1)[1].split("\nESP_HOOK", 1)[0]
    guard = "/usr/bin/python3 -IB /usr/local/lib/hyprbro/boot_identity.py"
    assert guard in rule
    for program in ("usr/bin/true", "usr/bin/false", "usr/lib/libc.so.6", "lib64/ld-linux-x86-64.so.2"):
        destination = root / program
        destination.parent.mkdir(exist_ok=True, parents=True)
        shutil.copy2("/" + program, destination)
    (root / "dev").mkdir(exist_ok=True)
    (root / "dev/null").touch()
    (root / "lib").symlink_to("usr/lib")
    module = "usr/lib/modules/fixture/modules.builtin"
    kernel = root / "boot/vmlinuz"
    kernel.parent.mkdir()
    kernel.write_text("old")
    for version, verdict in (("1-1", "true"), ("2-1", "false"), ("2-1", "true")):
        (hooks / "00-bros-esp.hook").write_text(rule.replace(guard, "/usr/bin/" + verdict) + "\n")
        pkg = package("kernel-fixture", version, "any", module, stage=state)
        result = cmd("pacman", "--config", config, "--root", root, "--hookdir", hooks,
                     "--dbpath", root / "var/lib/pacman", "--logfile", state / "pacman.log",
                     "--noconfirm", "-U", pkg, ok=False)
        assert b"Checking the BrOS startup drive" in result.stdout, (result.stdout, result.stderr)
        assert (result.returncode == 0) == (verdict == "true"), (result.stdout, result.stderr)
        assert (root / module).read_text().strip() == ("1-1" if verdict == "false" else version)
        assert kernel.read_text() == "old"


kernel_preflight()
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
real_prepare = Transaction.prepare_batch
source = STAGE / "bros-qoopa.pkg.tar.zst"
source_bytes = source.read_bytes()


def mutate_stage(transaction, payloads, removals, *, eligible_extras=(), retirements=()):
    source.write_bytes(b"changed after the root copy")
    return real_prepare(transaction, payloads, removals, eligible_extras=eligible_extras, retirements=retirements)


with patch.object(Transaction, "prepare_batch", mutate_stage):
    message, output = go(paths)
assert source.read_bytes() == b"changed after the root copy"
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


def exercise_batched_restore():
    """One wait for the disk before the files change places and one after. A cut anywhere is finished by a retry."""
    import fixed_release_recovery as recovery

    base = BASE / "batched-restore"
    before, root = base / "before", base / "root"
    (before / "usr/lib/old").mkdir(parents=True)
    names = [f"usr/lib/part-{number}" for number in range(20)] + ["usr/lib/old/tool", "usr/lib/old/link", "usr/lib/helper"]
    for number, name in enumerate(names):
        if name.endswith("link"):
            (before / name).symlink_to("tool")
            continue
        (before / name).write_text(f"before {number}")
        os.utime(before / name, ns=(10**18 + number, 10**18 + number))
    (before / "usr/lib/old/tool").chmod(0o755)
    (before / "usr/lib/helper").chmod(0o4755)
    os.setxattr(before / "usr/lib/helper", "user.fixture", b"kept")
    (before / "usr/lib/old").chmod(0o750)
    names += ["usr/lib/new/", "usr/lib/new/tool", "usr/lib/old/"]
    names.sort()
    expected = recovery.shell_evidence(before, names)

    def newer():
        shutil.rmtree(root, ignore_errors=True)
        shutil.copytree(before, root, symlinks=True)
        for number in range(0, 20, 2):
            (root / f"usr/lib/part-{number}").write_text("newer")
        (root / "usr/lib/helper").unlink()
        shutil.rmtree(root / "usr/lib/old")
        (root / "usr/lib/new").mkdir()
        (root / "usr/lib/new/tool").write_text("newer")
        (root / "usr/lib/unrelated").write_text("someone else's")

    def check_restored():
        assert recovery.shell_evidence(root, names) == expected
        for name in ("usr/lib/helper", "usr/lib/old/tool", "usr/lib/part-2"):
            assert (root / name).stat().st_mtime_ns == (before / name).stat().st_mtime_ns
        assert os.getxattr(root / "usr/lib/helper", "user.fixture") == b"kept"
        assert (root / "usr/lib/unrelated").read_text() == "someone else's"
        assert not (root / recovery.STAGED).exists()

    newer()
    waits = []
    flush = recovery.flush_filesystems
    with patch.object(recovery, "flush_filesystems", lambda paths: (waits.append(1), flush(paths))), \
            patch.object(os, "fsync", side_effect=AssertionError("waited for one file")):
        restore_shell(root, before, expected)
        check_restored()
        assert len(waits) == 2
        restore_shell(root, before, expected)
        assert len(waits) == 3  # Nothing to put back: only the empty staging step.

    # Leave without any cleanup, the way a power cut does.
    replace, stage = Path.replace, recovery.stage
    for step in ("stage", "swap", "remove"):
        for turn in (1, 7):
            newer()
            child = os.fork()
            if not child:
                left = [turn]

                def cut(call):
                    def counted(*args, **kwargs):
                        left[0] -= 1
                        if left[0] < 0:
                            os._exit(7)
                        return call(*args, **kwargs)
                    return counted

                if step == "stage":
                    recovery.stage = cut(stage)
                elif step == "swap":
                    Path.replace = cut(replace)
                else:
                    Path.unlink = cut(Path.unlink)
                    left[0] = 0
                try:
                    restore_shell(root, before, expected)
                finally:
                    os._exit(8)
            assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 7, step
            assert (root / recovery.STAGED).is_dir()
            for number in range(20):
                assert (root / f"usr/lib/part-{number}").read_text() in ("newer", f"before {number}")
            restore_shell(root, before, expected)
            check_restored()


exercise_batched_restore()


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

# A later signed release upgrades Qoopa on the existing frozen package
# inventory. Both generations keep their own recovery evidence.
def signed_generation(label, version, sequence, tag, *, with_root_hooks=False, consumer_version=None):
    stage = BASE / label
    shutil.copytree(STAGE, stage)
    provides = f"noctalia={version}"
    archive = package("bros-qoopa", version, "x86_64", "usr/bin/noctalia",
                      [f"provides = {provides}", "conflict = noctalia", "replaces = noctalia"], stage=stage)
    artifact = {"name": "bros-qoopa", "version": version, "arch": "x86_64", **pin(archive)}
    db = stage / "bros.db"
    database(db, [(artifact | {"filename": f"bros-qoopa-{version}-x86_64.pkg.tar.zst"},
                   {"PROVIDES": [provides], "CONFLICTS": ["noctalia"], "REPLACES": ["noctalia"]})])
    signed = manifest | {"minimum_base": 4, "sequence": sequence, "qoopa": artifact,
                         "databases": manifest["databases"] | {"bros": pin(db) | {"cache": []}}}
    if with_root_hooks:
        signed["root_hooks"] = True
    if consumer_version is not None:
        dependencies = {"DEPENDS": ["noctalia>=5.6.0"]}
        new_consumer = package("consumer", consumer_version, "any", "usr/share/consumer",
                               ["depend = noctalia>=5.6.0"], stage=stage)
        row = upstream(new_consumer, "consumer", consumer_version) | {"origin": "cachyos"}
        lock_path = stage / "lock.json"
        lock = json.loads(lock_path.read_bytes())
        old_digest = lock["groups"]["base"]["consumer"]
        del lock["packages"][old_digest]
        lock["groups"]["base"]["consumer"] = row["sha256"]
        lock["packages"][row["sha256"]] = row
        record(lock_path, lock)
        sync = stage / "cachyos.db"
        database(sync, [(row, dependencies)])
        signed["lock"] = pin(lock_path)
        signed["databases"]["cachyos"] = pin(sync) | {"cache": []}
        git_artifact = SOURCE / "core/update/fixed-release-data/packages" / row["filename"]
        git_artifact.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(new_consumer, git_artifact)
        new_consumer.unlink()
        cmd("git", "add", "--", git_artifact, cwd=SOURCE)
    commit_id = submit(signed, stage=stage, tag=tag)
    return stage, {"commit": commit_id, "tag": tag, "sequence": sequence}, artifact


successor_stage, successor_id, successor_qoopa_pin = signed_generation("successor-stage", "1:5.6.0-1.6", 6, "v2026.12.3")
successor_version = successor_qoopa_pin["version"]
successor_commit, successor_tag = successor_id["commit"], successor_id["tag"]
conflict_stage, conflict_id, _ = signed_generation("conflict-stage", successor_version, 6, successor_tag)
older_stage, older_id, _ = signed_generation("older-stage", "1:5.6.0-1.5", 5, "v2026.12.2")
newer_stage, newer_id, newer_qoopa_pin = signed_generation("newer-stage", "1:5.6.0-1.7", 8, "v2026.12.5")


def exercise_successor(boundary):
    paths = world(f"successor-{boundary}", commit)
    root, state, repos = paths
    database_path = root / "var/lib/pacman"
    config = root / "etc/pacman.conf"
    journal_path = state / "journal.json"
    shell = root / "usr/bin/noctalia"
    checkpoint_numbers = {}
    recovery_options = {"snapshot": lambda _, number: checkpoint_numbers[number], "check_processes": lambda: None}
    protection = partial(protect, snapshot=recovery_options["snapshot"], retain=lambda number: None)

    def snapshot(number):
        checkpoint_numbers[number] = root.parent / f"checkpoint-{number}"
        for component in ("usr", "etc"):
            shutil.copytree(root / component, checkpoint_numbers[number] / component)

    snapshot("42")
    record(state / "recovery-plan.json", {
        "recovery": "disposable fixture snapshot", "snapshot": "42", "uid": 1000, "predecessor": REVISION,
    })
    assert go(paths, protect=protection)[0] == SUCCESS
    frozen = journal_path.read_bytes()
    previous = json.loads(frozen)
    before = {part: tree(database_path / part) for part in ("local", "sync")}
    saved_config = config.read_bytes()
    saved_recovery = (state / "recovery.json").read_bytes()
    def handoff(stage, identity, number):
        snapshot(number)
        token = f"{int(number):064x}"
        auth = previous["authorization"] | identity | {
            "recovery": token, "pacman_conf_sha256": digest(config), "predecessor": commit,
        }
        authorization = {"authorization": auth, "base": previous["authorization"],
                         "plan": {"recovery": token, "snapshot": number, "uid": 1000, "predecessor": commit}}
        invoke = partial(go, paths, stage=stage, protect=protection, successor=authorization)
        restore = partial(recover, number, 1000, root=root, state=state, predecessor=commit,
                          transition=(identity["commit"], identity["tag"]), **recovery_options)
        return invoke, restore, authorization

    invoke, restore, authorization = handoff(successor_stage, successor_id, "43")
    next_auth = authorization["authorization"]
    token = next_auth["recovery"]

    def checkpoint_publication(path, value):
        if path == journal_path and boundary == value["phase"]:
            raise OSError("simulated successor interruption")
        record(path, value)
        if path == journal_path and boundary == "active-published" and value["phase"] == "active":
            raise OSError("simulated successor interruption")

    def commit_packages(transaction):
        if not transaction.db_only and boundary == "package-commit":
            real_commit(transaction)
            raise OSError("simulated successor interruption")
        real_commit(transaction)

    if boundary == "success":
        bad_base = authorization | {"base": previous["authorization"] | {"commit": "0" * 40}}
        expect_failure(partial(go, paths, stage=successor_stage, protect=protection, successor=bad_base),
                       "changed before applying")
        bad_stage = root.parent / "tampered-successor-stage"
        shutil.copytree(successor_stage, bad_stage)
        artifact = bad_stage / "bros-qoopa.pkg.tar.zst"
        artifact.write_bytes(bytes(artifact.stat().st_size))
        expect_failure(partial(go, paths, stage=bad_stage, protect=protection, successor=authorization),
                       "differs from the signed release")
        assert journal_path.read_bytes() == frozen
        assert config.read_bytes() == saved_config
        assert invoke()[0] == SUCCESS
        assert shell.read_text().strip() == successor_version
        active = json.loads(journal_path.read_bytes())
        assert active["phase"] == "active" and active["previous"] == previous
        assert active["authorization"] == next_auth
        assert active["additions"] == [{key: successor_qoopa_pin[key]
                                        for key in ("name", "version", "arch", "sha256")}]
        assert json.loads((state / "generations" / token / "recovery.json").read_bytes())["snapshot"] == "43"
        replay = authorization | {"authorization": previous["authorization"],
                                  "base": active["authorization"]}
        expect_failure(partial(go, paths, stage=STAGE, protect=protection, successor=replay),
                       "does not match your installed BrOS release")
        assert json.loads(journal_path.read_bytes()) == active
        assert shell.read_text().strip() == successor_version
    else:
        with patch("fixed_release_apply.record", checkpoint_publication), patch.object(Transaction, "apply", commit_packages):
            expect_failure(invoke, "simulated successor interruption")

    # Prior generation evidence is still exact, even if the process died
    # after writing a new checkpoint but before publishing the journal.
    assert (state / "recovery.json").read_bytes() == saved_recovery
    assert (repos / previous["generation"]).is_dir()
    if boundary == "prepared":
        assert journal_path.read_bytes() == frozen
        assert not restore(check_only=True)
    else:
        assert restore(check_only=True) == "43"
        # An interrupted caller may never have received the checkpoint number.
        assert recover(None, 1000, root=root, state=state, predecessor=commit,
                       transition=(successor_commit, successor_tag), check_only=True,
                       **recovery_options) == "43"
        if boundary == "active-published":
            assert not restore(failure=True)
        if boundary == "active":
            with patch("fixed_release_recovery.restore_database", side_effect=OSError("interrupted successor undo")):
                expect_failure(partial(restore, failure=True), "interrupted successor undo")
            assert json.loads(journal_path.read_bytes())["phase"] == "restoring"

            def interrupt_rebind(path, value):
                if path == journal_path and value == previous:
                    raise OSError("interrupted checkpoint handoff")
                record(path, value)

            with patch("fixed_release_recovery.record", interrupt_rebind):
                expect_failure(partial(restore, failure=True), "interrupted checkpoint handoff")
            assert shell.read_text().strip() == "1:5.6.0-1.5"
            assert json.loads(journal_path.read_bytes())["phase"] == "restoring"
        assert restore(failure=boundary not in {"success", "active-published"})
        with patch("fixed_release_recovery.restore_shell",
                   side_effect=AssertionError("completed successor rollback repeated writes")):
            assert restore()
        assert not recover("43", 1000, root=root, state=state, predecessor=REVISION,
                           transition=(successor_commit, successor_tag), check_only=True, **recovery_options)
    assert json.loads(journal_path.read_bytes()) == previous
    assert shell.read_text().strip() == "1:5.6.0-1.5"
    assert config.read_bytes() == saved_config
    assert all(tree(database_path / part) == entries for part, entries in before.items())
    if boundary in {"success", "active-published"}:
        assert go(paths, protect=protection) == ("Your BrOS system packages are already locked in.", "")
        refusals = ((conflict_stage, conflict_id, "44", "different release at this system generation"),
                    (older_stage, older_id, "45", "older than one BrOS already installed"))
        for stage, identity, number, message in refusals:
            refused, _, _ = handoff(stage, identity, number)
            expect_failure(refused, message)
            assert json.loads(journal_path.read_bytes()) == previous
            assert config.read_bytes() == saved_config
            assert all(tree(database_path / part) == entries for part, entries in before.items())

        retry, undo_retry, retry_auth = handoff(successor_stage, successor_id, "46")
        assert retry()[0] == SUCCESS
        assert shell.read_text().strip() == successor_version
        assert json.loads(journal_path.read_bytes())["authorization"] == retry_auth["authorization"]
        assert undo_retry()
        assert json.loads(journal_path.read_bytes()) == previous

        advance, undo_advance, advance_auth = handoff(newer_stage, newer_id, "47")
        assert advance()[0] == SUCCESS
        assert shell.read_text().strip() == newer_qoopa_pin["version"]
        assert json.loads(journal_path.read_bytes())["authorization"] == advance_auth["authorization"]
        assert undo_advance()
        assert json.loads(journal_path.read_bytes()) == previous

        known, undo_known, _ = handoff(successor_stage, successor_id, "48")
        assert known()[0] == SUCCESS
        assert shell.read_text().strip() == successor_version
        assert undo_known()
        assert json.loads(journal_path.read_bytes()) == previous
        assert config.read_bytes() == saved_config
        assert all(tree(database_path / part) == entries for part, entries in before.items())
    assert recover("42", 1000, root=root, state=state, predecessor=REVISION, transition=(commit, TAG),
                   check_only=True, **recovery_options) == "42"


for boundary in ("prepared", "package-commit", "packages-applied", "active", "active-published", "success"):
    exercise_successor(boundary)


def exercise_ahead_packages():
    locked = {
        "epoch": ("2:12-4", "any"),
        "lower-epoch": ("2:1-1", "x86_64"),
        "release": ("1.5-1.9", "x86_64"),
        "equal": ("1.5-3", "any"),
        "different-arch": ("1-1", "any"),
        "missing": ("1-1", "any"),
        "hyprland": ("0.57.2-2", "x86_64"),
    }
    installed = {
        "epoch": ("3:1-1", "any"),
        "lower-epoch": ("1:999-9", "x86_64"),
        "release": ("1.5-1.10", "x86_64"),
        "equal": ("0:1.5-3", "any"),
        "different-arch": ("2-1", "x86_64"),
        "unlocked": ("3-1", "any"),
        "hyprland": ("0.58.0-1", "x86_64"),
    }
    assert ahead_inventory(installed, locked) == {
        name: installed[name] for name in ("epoch", "release")
    }

    first = BASE / "ahead-first-stage"
    shutil.copytree(STAGE, first)
    first_commit = submit(manifest | {"root_hooks": True}, stage=first)
    retained_stage, retained_id, _ = signed_generation(
        "ahead-retained-stage", "1:5.6.0-1.8", 9, "v2026.12.6", with_root_hooks=True,
    )
    caught_stage, caught_id, _ = signed_generation(
        "ahead-caught-stage", "1:5.6.0-1.9", 10, "v2026.12.7",
        with_root_hooks=True, consumer_version="4:0-1",
    )
    paths = world("ahead-packages", first_commit)
    root, state, _ = paths
    db = root / "var/lib/pacman"
    config = root / "etc/pacman.conf"
    current = root / "usr/share/consumer"
    journal = state / "journal.json"
    original = "3:0-1"
    archive = package("consumer", original, "any", "usr/share/consumer",
                      ["depend = noctalia>=5.6.0"], stage=root.parent)
    cmd("pacman", "--config", config, "--root", root, "--dbpath", db,
        "--logfile", state / "fixture.log", "--noconfirm", "-U", archive)
    retained = tree(db / "local" / f"consumer-{original}")

    def install_stock_shell(version):
        archive = package("noctalia", version, "x86_64", "usr/bin/noctalia", [], stage=root.parent)
        cmd("pacman", "--config", config, "--root", root, "--dbpath", db,
            "--logfile", state / "fixture.log", "--noconfirm", "-U", archive)

    def snapshot(number):
        path = root.parent / f"checkpoint-{number}"
        for part in ("usr", "etc"):
            shutil.copytree(root / part, path / part)
        return path

    def assert_consumer(version):
        assert current.read_text() == f"{version}\n"
        if version == original:
            assert tree(db / "local" / f"consumer-{version}") == retained

    def assert_ahead(active):
        assert active["ahead_packages"] == [
            {"name": "consumer", "installed_version": original, "locked_version": "2:1-1"}
        ]
        assert inventory(active["after"])["consumer"] == (original, "any")
        assert "consumer" not in {row["name"] for row in active["additions"]} | set(active["removals"])
        assert "consumer" not in active.get("carried_packages", [])
        assert_consumer(original)

    install_stock_shell("1:5.6.1-1")
    fields = ["provides = zlib", "provides = libz.so=1-64", "replaces = zlib"]
    zlib = package("zlib-ng-compat", "2.3.3-2", "x86_64", "usr/lib/libz.so.1", fields, stage=root.parent)
    cmd("pacman", "--config", config, "--root", root, "--dbpath", db,
        "--logfile", state / "fixture.log", "--noconfirm", "-U", zlib)
    with Transaction(root, db, state / "solver.log") as transaction:
        substitutions = transaction.compatible_replacements({"zlib": ("1:1.4-1", "x86_64")})
    assert substitutions == {"zlib": "zlib-ng-compat"}
    assert profile_differences({"zlib": ("1:1.4-1", "x86_64")}, {}, allow_ahead=True,
                               replacements=substitutions) == []
    first_checkpoint = snapshot("49")
    record(state / "recovery-plan.json", {"recovery": "disposable fixture snapshot",
                                          "snapshot": "49", "uid": 1000, "predecessor": REVISION})
    first_protect = partial(protect, snapshot=lambda *_: first_checkpoint, retain=lambda _: None)
    assert go(paths, stage=first, protect=first_protect)[0] == SUCCESS
    baseline = json.loads(journal.read_bytes())
    assert_ahead(baseline)

    def apply_and_undo(stage, identity, number, catches_up):
        checkpoint = snapshot(number)
        predecessors = {"snapshot": lambda *_: checkpoint}
        protection = partial(protect, **predecessors, retain=lambda _: None)
        token = f"{int(number):064x}"
        base = baseline["authorization"]
        authorization = base | identity | {"recovery": token, "predecessor": first_commit,
                                          "pacman_conf_sha256": digest(config)}
        plan = {"recovery": token, "snapshot": number, "uid": 1000, "predecessor": first_commit}
        successor = {"authorization": authorization, "base": base, "plan": plan}
        # The Git tag, archive digest and real libalpm transaction are checked.
        # This synthetic archive has no distribution signing key.
        with patch("fixed_release_apply.verify_arch_package") as checker:
            assert go(paths, stage=stage, protect=protection, successor=successor)[0] == SUCCESS
        active = json.loads(journal.read_bytes())
        assert active["previous"] == baseline
        if catches_up:
            checker.assert_called_once()
            assert not active.get("ahead_packages")
            assert inventory(active["after"])["consumer"] == ("4:0-1", "any")
            assert {row["name"] for row in active["additions"]} == {"bros-qoopa", "consumer"}
            assert_consumer("4:0-1")
        else:
            checker.assert_not_called()
            assert_ahead(active)
        assert recover(number, 1000, root=root, state=state, predecessor=first_commit,
                       transition=(identity["commit"], identity["tag"]),
                       check_processes=lambda: None, **predecessors)
        assert json.loads(journal.read_bytes()) == baseline
        assert_ahead(baseline)

    apply_and_undo(retained_stage, retained_id, "50", catches_up=False)
    apply_and_undo(caught_stage, caught_id, "51", catches_up=True)


exercise_ahead_packages()


def exercise_compatibility_repair():
    root, state, _ = world("compatibility-repair", commit)
    local = root / "var/lib/pacman"
    config = root / "etc/pacman.conf"
    ahead = state / "ahead"
    locked = state / "locked"
    frozen = state / "frozen"
    work = state / "work"
    for directory in (ahead, locked, frozen, work):
        directory.mkdir()

    def builds(tree, version, hypr_version, need):
        return {
            "hyprland": package("hyprland", hypr_version, "x86_64", "usr/bin/hyprland",
                                [f"depend = libhypr-test.so={need}-64"], stage=tree),
            "hypr-test": package("hypr-test", version, "x86_64", "usr/lib/libhypr-test.so",
                                 [f"provides = libhypr-test.so={need}-64"], stage=tree),
            "repair-dependent": package("repair-dependent", version, "x86_64", "usr/bin/repair-dependent",
                                        [f"depend = hypr-test={version}"], stage=tree),
        }

    previous = builds(ahead, "2-1", "0.58.0-1", 2)
    cmd("pacman", "--config", config, "--root", root, "--dbpath", local,
        "--logfile", state / "fixture.log", "--noconfirm", "-U", *previous.values())
    archives = builds(locked, "1-1", "0.57.2-2", 1)
    versions = {"hyprland": "0.57.2-2", "hypr-test": "1-1", "repair-dependent": "1-1"}
    rows = {name: upstream(path, name, versions[name], "x86_64") for name, path in archives.items()}
    database(frozen / "repair-core.db", [
        (rows["hyprland"], {"DEPENDS": ["libhypr-test.so=1-64"]}),
        (rows["hypr-test"], {"PROVIDES": ["libhypr-test.so=1-64"]}),
        (rows["repair-dependent"], {"DEPENDS": ["hypr-test=1-1"]}),
    ])
    with Transaction(root, local, state / "fixture.log") as transaction:
        before = inventory(transaction.installed())
        signed = before | {name: (version, "x86_64") for name, version in versions.items()}
        projected = dict(before)
        repairs = resolve_compatibility(work, local, frozen, before, projected, signed, {"hyprland"}, {}, rows)
        assert repairs == set(archives)
        assert projected == signed
        files = [(archives[name], rows[name]) for name in repairs]
        additions, removals = transaction.prepare_batch(files, [])
        assert inventory(additions) == {name: signed[name] for name in repairs} and not removals
        transaction.apply()
        assert inventory(transaction.installed_from_disk()) == signed

    for name in ("linux-cachyos", "limine", "shim", "mkinitcpio", "nvidia-utils", "mesa", "pacman", "glibc"):
        try:
            generation_delta({name: ("2-1", "x86_64")}, {name: ("1-1", "x86_64")}, repairs={name})
        except ValueError as error:
            assert name in str(error) and "protected" in str(error)
        else:
            raise AssertionError(f"Protected package downgrade was accepted for {name}")


exercise_compatibility_repair()


def exercise_flatpak_boot_scope():
    root = BASE / "flatpak-boot"
    (root / "proc").mkdir(parents=True)
    (root / "etc/mkinitcpio.conf.d").mkdir(parents=True)
    (root / "etc/mkinitcpio.d").mkdir()
    config = root / "etc/mkinitcpio.conf"
    cmdline = root / "proc/cmdline"
    plain = "BrOS skipped Flatpak because this machine boots with OSTree."
    unknown = "BrOS skipped Flatpak because it could not verify this machine’s boot setup."

    def runner(argv, **kwargs):
        script = argv[-1].replace("/etc/", f"{root}/etc/")
        return subprocess.run([*argv[-5:-1], script], **kwargs)

    config.write_text("HOOKS=(base systemd plymouth filesystems)\n")
    cmdline.write_text("root=UUID=fixture rw quiet\n")
    assert flatpak_boot_skip(root, runner=runner) == ""
    cmdline.write_text("root=UUID=fixture ostree=/ostree/boot.1/example\n")
    assert flatpak_boot_skip(root, runner=runner) == plain
    cmdline.write_text("root=UUID=fixture rw quiet\n")
    config.write_text('HOOKS="base systemd ostree filesystems"\n')
    assert flatpak_boot_skip(root, runner=runner) == plain
    config.write_text("HOOKS=(base systemd plymouth filesystems)\n")
    alternate = root / "etc/custom-ostree.conf"
    alternate.write_text("HOOKS=(base systemd ostree filesystems)\n")
    (root / "etc/mkinitcpio.d/example.preset").write_text(f'default_config="{alternate}"\n')
    assert flatpak_boot_skip(root, runner=runner) == plain
    alternate.unlink()
    assert flatpak_boot_skip(root, runner=runner) == unknown

    before = BASE / "flatpak-link-before"
    (before / "usr/lib").mkdir(parents=True)
    (root / "usr/lib").mkdir(parents=True)
    relative = "usr/lib/libfixture.so"
    (before / relative).symlink_to("libfixture.so.1")
    (root / relative).symlink_to("libfixture.so.2")
    from fixed_release_recovery import shell_evidence
    expected = shell_evidence(before, [relative])
    restore_shell(root, before, expected)
    assert (root / relative).readlink().as_posix() == "libfixture.so.1"


exercise_flatpak_boot_scope()


for scenario in ("set-aside", "restore", "required"):
    restore = scenario == "restore"
    package_root, package_state, _ = world(f"package-extras-{scenario}", commit)
    package_db = package_root / "var/lib/pacman"
    work = package_state / "work"
    work.mkdir()
    leaf = package("qa-extra", "1-1", "any", "usr/share/qa-extra",
                   ["conflict = qa-target"], stage=work)
    dependant = package("qa-extra-dependent", "1-1", "any", "usr/share/qa-extra-dependent",
                        ["depend = qa-extra>=1"], stage=work)
    harmless = package("qa-harmless", "1-1", "any", "usr/share/qa-harmless", stage=work)
    cmd("pacman", "--config", package_root / "etc/pacman.conf", "--root", package_root, "--dbpath", package_db,
        "--logfile", package_state / "fixture.log", "--noconfirm", "-U", leaf, dependant, harmless)
    incoming = package("qa-target", "1-1", "any", "usr/share/qa-target", stage=work)
    recovered_dir = work / "compatible"
    recovered_dir.mkdir()
    compatible = package("qa-extra", "2-1", "any", "usr/share/qa-extra", stage=recovered_dir)
    target = (incoming, upstream(incoming, "qa-target", "1-1"))
    restore_inputs = [(compatible, upstream(compatible, "qa-extra", "2-1"))] if restore else []
    with Transaction(package_root, package_db, package_state / "solver.log") as tx:
        before = inventory(tx.installed())
        extras = {name: before[name] for name in ("qa-extra", "qa-extra-dependent", "qa-harmless")}
        expected_db = tree(package_db / "local")
        if scenario == "required":
            del extras["qa-extra-dependent"]
            expect_failure(partial(prepare_packages, tx, work, package_db, [target], [], extras, before, []),
                           "system was left unchanged")
            assert tree(package_db / "local") == expected_db
            assert not (package_root / "usr/share/qa-target").exists()
            continue
        plan, _, restored = prepare_packages(tx, work, package_db, [target], [], extras, before, restore_inputs)
        assert tree(package_db / "local") == expected_db
        additions, removals = plan
        assert set(removals) == (set() if restore else {"qa-extra", "qa-extra-dependent"})
        assert restored == ({"qa-extra": ("2-1", "any")} if restore else {})
        assert inventory(additions) == {"qa-target": ("1-1", "any")} | restored
        tx.apply()
    assert (package_root / "usr/share/qa-harmless").read_text() == "1-1\n"
    assert (package_root / "usr/share/qa-extra-dependent").exists() == restore
print("fixed release extras: actual planner preserves, sets aside and restores extras with exact package boundaries")


# This root is the fixture namespace, and the ESP is a separate test tree.
# No boot tools or real mounts are involved in these recovery checks.
root_hook_world = BASE / "root-hook-checkpoint"
root_hook_world.mkdir()
root_hook_root = root_hook_world / "root"
root_hook_saved = root_hook_world / "recovery"
root_hook_saved.mkdir()
root_hook_snapshot = root_hook_world / "snapshot"
root_hook_config = root_hook_root / "etc/hyprbro/version"
root_hook_config.parent.mkdir(parents=True)
root_hook_config.write_text("old system configuration")
root_hook_config_time = root_hook_config.stat()
machine_id = "1" * 32
(root_hook_root / "etc/machine-id").write_text(machine_id)
root_hook_esp = root_hook_root / "boot"
root_hook_kernel = root_hook_esp / machine_id / "linux-cachyos/vmlinuz"
root_hook_kernel.parent.mkdir(parents=True)
root_hook_kernel.write_text("unchanged kernel")
root_hook_initramfs = root_hook_kernel.with_name("initramfs")
root_hook_initramfs.write_text("old splash")
root_hook_shim = root_hook_esp / "EFI/BOOT/BOOTX64.EFI"
root_hook_shim.parent.mkdir(parents=True)
root_hook_shim.write_text("unchanged shim")
root_hook_loader = root_hook_shim.with_name("grubx64.efi")
root_hook_loader.write_text("pre-update enrollment")
root_hook_menu = root_hook_esp / "limine.conf"
root_hook_menu.write_text("old menu with the same kernel")
shutil.copytree(root_hook_root / "etc", root_hook_snapshot / "etc")
with patch("fixed_release_recovery.mount_points", return_value=[root_hook_esp]), patch("boot_identity.bind"):
    root_hook_evidence = root_hook_checkpoint(root_hook_root, root_hook_saved, root_hook_snapshot)
    root_hook_config.write_text("new system configuration")
    os.utime(root_hook_config, ns=(root_hook_config_time.st_atime_ns, root_hook_config_time.st_mtime_ns))
    added_root_file = root_hook_root / "usr/lib/hyprbro/added"
    added_root_file.parent.mkdir(parents=True)
    added_root_file.write_text("new helper")
    root_hook_initramfs.write_text("new splash")
    root_hook_loader.write_text("new enrollment on same loader")
    root_hook_menu.write_text("new menu with the same kernel")
    wallpaper = root_hook_esp / "hyprbro/dropin-wallpaper.png"
    wallpaper.parent.mkdir()
    wallpaper.write_text("new deck wallpaper")
    # These are dummy EFI bytes. The production verifier runs in the guest.
    with patch("fixed_release_recovery.verify_changed_efi") as signatures:
        verify_root_hook_boot(root_hook_root, root_hook_evidence)
        signatures.assert_called_once_with(root_hook_root, {"EFI/BOOT/grubx64.efi"}, None, checkpoint=None)
        # The drawn menu's pictures come and go with the screen, and nothing else in that folder does.
        look = wallpaper.with_name("look-2560x1600.gz")
        look.write_text("pictures")
        verify_root_hook_boot(root_hook_root, root_hook_evidence)
        with_look = boot_evidence(root_hook_root)
        look.rename(look.with_name("look-800x600.gz"))
        verify_root_hook_boot(root_hook_root, with_look)
        look.with_name("look-800x600.gz").rename(look.with_name("look-800x600.efi"))
        expect_failure(partial(verify_root_hook_boot, root_hook_root, with_look), "protected boot files")
        look.with_name("look-800x600.efi").unlink()
    for untouched_file in (root_hook_kernel, root_hook_shim):
        saved_contents = untouched_file.read_bytes()
        untouched_file.write_bytes(b"unexpected boot change")
        expect_failure(partial(verify_root_hook_boot, root_hook_root, root_hook_evidence), "protected boot files")
        untouched_file.write_bytes(saved_contents)
    restore_root_hooks(root_hook_root, root_hook_saved, root_hook_snapshot, {"boot": root_hook_evidence})
    assert boot_evidence(root_hook_root) == root_hook_evidence
    assert root_hook_config.read_text() == "old system configuration"
    assert not added_root_file.exists()
    assert not wallpaper.exists()
    verifier = root_hook_root / VERIFIER_RUNTIME
    verifier.mkdir(parents=True)
    (verifier / "apply.py").write_text("new runtime")
    restore_runtime(root_hook_root, root_hook_snapshot)
    assert (verifier / "apply.py").read_text() == "new runtime"
    previous_verifier = root_hook_snapshot / VERIFIER_RUNTIME
    previous_verifier.mkdir(parents=True)
    (previous_verifier / "apply.py").write_text("previous runtime")
    restore_runtime(root_hook_root, root_hook_snapshot)
    restore_runtime(root_hook_root, root_hook_snapshot)
    assert tree(verifier) == tree(previous_verifier)
print("fixed release successor: signed batch, refused replay, interruption recovery and root/ESP undo passed")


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
qualified = manifest | {"root_hooks": True}
steam = expected(lock, ["steam"])
newer_consumer = steam | {"consumer": ("3:0-1", "any")}
assert match_profile(qualified, lock, REVISION, newer_consumer)["selected"] == ["steam"]
for incompatible in (("1:999-9", "any"), ("3:0-1", "x86_64")):
    try:
        match_profile(qualified, lock, REVISION, steam | {"consumer": incompatible})
    except ProfileMismatch as error:
        assert ("consumer", ("2:1-1", "any"), incompatible) in error.differences
    else:
        raise AssertionError(f"Factory profile accepted incompatible package identity {incompatible}")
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
