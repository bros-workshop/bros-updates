"""Fixture for the legacy controller's disposable shallow Git handoff."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
# testguard: not-an-entry-point (runs only inside core/test/t_fixed_release.sh's jail; run that instead)
from contextlib import ExitStack
import importlib.util
from pathlib import Path
import pwd
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import patch

script = Path(__file__).parents[1] / "libexec/bro-fixed-release-bootstrap.py"
spec = importlib.util.spec_from_file_location("bootstrap", script)
boot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(boot)

base = Path("/run/fixed-test/bootstrap")
base.mkdir(mode=0o700)
source = base / "source"
shallow = base / "shallow"
key = base / "signer"
other_key = base / "other-signer"
account = pwd.getpwuid(0)
# The user namespace already runs as the sole mapped fixture user.
boot.child = lambda _account: {}


def run(*args):
    return subprocess.check_output(args, stderr=subprocess.PIPE).decode().strip()


def git(repo, *args):
    return run("/usr/bin/git", "-C", repo, "-c", "user.name=Fixture Owner",
               "-c", "user.email=fixture@example.invalid", "-c", "gpg.format=ssh",
               "-c", f"user.signingKey={key}", *args)


def rejected(call, exception, message):
    try:
        call()
    except exception as error:
        assert message in str(error), str(error)
    else:
        raise AssertionError(f"Expected refusal: {message}")


# Older oz5 Snapper creates a root checkpoint without writing userdata.
observed_snapshot = {
    "number": 4, "default": False, "active": False, "user": "root", "type": "single",
    "cleanup": "", "description": "BrOS before update (v2026.11.0)", "userdata": None,
    "read-only": True,
}
with patch.object(boot, "command", return_value=boot.json.dumps({"root": [observed_snapshot]})) as snapper:
    assert boot.snapshot_identity("4", "v2026.11.0", boot.FIELD) is None
    assert snapper.call_args.args[:7] == ("/usr/bin/snapper", "--no-dbus", "-c", "root", "--jsonout", "list", "--type")
    for changes in ({"userdata": {"bros-update": "foreign"}}, {"user": "qa"}, {"read-only": False}):
        snapper.return_value = boot.json.dumps({"root": [observed_snapshot | changes]})
        rejected(lambda: boot.snapshot_identity("4", "v2026.11.0", boot.FIELD), ValueError,
                 "The recorded Snapper checkpoint does not match this update.")


esp = base / "fixture-esp"
machine_identity = base / "machine-id"
machine = "a" * 32
machine_identity.write_text(machine)
active_image = esp / machine / "linux-cachyos/initramfs"
active_image.parent.mkdir(parents=True)
active_image.write_bytes(b"fixture image")
history = esp / machine / "limine_history/snapshots.json"
history.parent.mkdir()
history.write_text(boot.json.dumps({"lastSnapshotID": 5, "snapshotEntries": [
    {"snapperID": {"snapshotID": 5}}, {"snapperID": {"snapshotID": 4}},
]}))
(esp / "limine.conf").write_text("fixture menu\n")
mutex = base / "stock-boot.lock"
mutex.touch(mode=0o600)
minimum_blocks = 121 * 1024**2 // 4096
statvfs = SimpleNamespace(f_bavail=minimum_blocks, f_frsize=4096)
with (patch.object(boot, "command", return_value=f"{esp} vfat".encode()),
      patch.object(boot.os, "statvfs", return_value=statvfs)):
    boot.check_esp_space(esp, active_image)
    statvfs.f_bavail -= 1
    rejected(lambda: boot.check_esp_space(esp, active_image), ValueError,
             "Not enough room on the boot partition for this update, bro. Your system packages haven't changed. "
             "Free up space on /boot (or ask whoever set up your BrOS) and run bro update again.")
    statvfs.f_bavail += 1
with patch.object(boot, "command", return_value=f"{esp} btrfs".encode()):
    rejected(lambda: boot.check_esp_space(esp, active_image), ValueError, "partition must be mounted")

clock = 0

def clock_sleep(seconds):
    global clock
    clock += seconds


def capture_checkpoint():
    with mutex.open() as other:
        rejected(lambda: boot.fcntl.flock(other, boot.fcntl.LOCK_EX | boot.fcntl.LOCK_NB),
                 BlockingIOError, "temporarily unavailable")
    return "stable"


def wait_for_checkpoint(capture, lock=mutex):
    global clock
    clock = 0
    with (patch.object(boot, "check_esp_space") as space,
          patch.object(boot.time, "monotonic", side_effect=lambda: clock),
          patch.object(boot.time, "sleep", side_effect=clock_sleep)):
        result = boot.stock_checkpoint_ready("4", esp=esp, machine_identity=machine_identity,
                                             mutex=lock, capture=capture)
        assert space.call_count == 2
    return result, clock


samples = ("limine-snapper-add-4.service is still running", None, None, None, None)
with patch.object(boot, "stock_checkpoint_work", side_effect=samples):
    assert wait_for_checkpoint(capture_checkpoint) == ("stable", 1.5)


def capture_locked_reason(unsettled=None):
    capture_checkpoint()
    return unsettled


def watcher_systemctl(_until, command, *_args):
    return {
        "list-jobs": "",
        "list-units": "limine-snapper-sync.service loaded active running\n",
        "show": "ActiveState=active\nControlGroup=/system.slice/limine-snapper-sync.service\nMainPID=12\n",
    }[command]


# An unfamiliar watcher process count stays advisory, even with the expected row present.
with (patch.object(boot, "stock_systemctl", side_effect=watcher_systemctl),
      patch.object(boot, "stock_watcher_idle", return_value=False) as watcher):
    assert wait_for_checkpoint(capture_locked_reason) == (
        "limine-snapper-sync.service has work in its watcher cgroup or is changing state", 120,
    )
    watcher.assert_called_with("/system.slice/limine-snapper-sync.service", "12")

# A failed service probe leaves work uncertain until the deadline.
with patch.object(boot.subprocess, "check_output", side_effect=FileNotFoundError):
    assert wait_for_checkpoint(capture_locked_reason) == ("stock service jobs could not be read", 120)

# With no sync tooling, neither the manifest nor the mutex may exist.
history.unlink()
missing_lock = base / "missing-boot.lock"
with patch.object(boot, "stock_systemctl", return_value=""):
    assert wait_for_checkpoint(lambda unsettled=None: unsettled, missing_lock) == (
        "the snapshot manifest is missing", 3,
    )
    assert not missing_lock.exists()

history.write_text(boot.json.dumps({"lastSnapshotID": 5, "snapshotEntries": [
    {"snapperID": {"snapshotID": 5}},
]}))
with (patch.object(boot, "stock_systemctl", side_effect=watcher_systemctl),
      patch.object(boot, "stock_watcher_idle", return_value=True)):
    assert wait_for_checkpoint(capture_locked_reason) == (
        "snapshot 4 has 0 matching history rows with lastSnapshotID 5", 3,
    )

# A symlink is never locked, even during the final capture.
unsafe_lock = base / "unsafe-boot.lock"
unsafe_lock.symlink_to(mutex)


def capture_unlocked_reason(unsettled=None):
    with mutex.open() as other:
        boot.fcntl.flock(other, boot.fcntl.LOCK_EX | boot.fcntl.LOCK_NB)
    return unsettled


assert wait_for_checkpoint(capture_unlocked_reason, unsafe_lock) == ("the boot partition lock is unsafe", 120)

def settled(_number, *, capture):
    return capture()


with (patch.object(boot, "stock_checkpoint_ready", side_effect=settled) as ready,
      patch.object(boot, "mark_stock_checkpoint") as metadata):
    assert boot.protect_stock_checkpoint(None, "4", lambda _: {}) == ({}, None)
    metadata.assert_not_called()
    assert ready.call_args.args == ("4",)
    assert boot.protect_stock_checkpoint({"bros-update": "pending"}, "4", lambda _: {"boot": "after"}) == (
        {"boot": "after"}, None)
    metadata.assert_called_once_with("4")
    assert ready.call_count == 2

plugin_dir = base / "snapper-plugins"
plugin_dir.mkdir()
plugin = plugin_dir / boot.LIMINE_PLUGIN
plugin.write_text("fixture stock hook")
plugin.chmod(0o755)
with (patch.object(boot, "SNAPPER_PLUGINS", plugin_dir),
      patch.object(boot, "LIMINE_PLUGIN_SHA256", boot.hashlib.sha256(plugin.read_bytes()).hexdigest()),
      patch.object(boot, "command", side_effect=[
          b"", b'{"root":[{"number":4,"userdata":{"bros-update":"fixed-release"}}]}',
      ]) as metadata):
    boot.mark_stock_checkpoint("4")
    command = metadata.call_args_list[0].args
    assert command[:6] == ("/usr/bin/unshare", "--mount", "--propagation", "private", "/usr/bin/bash", "-ec")
    assert "exec /usr/bin/snapper --no-dbus -c root modify" in command[6]
    assert command[-1] == "4" and plugin.read_text() == "fixture stock hook"
    linked = plugin_dir / "20-unknown"
    linked.symlink_to(plugin)
    rejected(lambda: boot.mark_stock_checkpoint("4"), ValueError, "Snapper hooks differ")
    linked.unlink()
    plugin.chmod(0o700)
    rejected(lambda: boot.mark_stock_checkpoint("4"), ValueError, "unexpected permissions")
    plugin.chmod(0o755)
    plugin.write_text("unrecognized hook")
    rejected(lambda: boot.mark_stock_checkpoint("4"), ValueError, "hook differs")
    other_plugin = base / "linked-plugin"
    plugin.rename(other_plugin)
    plugin.symlink_to(other_plugin)
    rejected(lambda: boot.mark_stock_checkpoint("4"), ValueError, "Unsafe root path")

for signer in (key, other_key):
    run("/usr/bin/ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", signer)
fingerprint = run("/usr/bin/ssh-keygen", "-l", "-E", "sha256", "-f", key.with_suffix(".pub")).split()[1].encode()
trust = base / "factory-allowed-signers"
pub = key.with_suffix(".pub").read_text().split()
trust.write_text(f'bros namespaces="git" {pub[0]} {pub[1]}\n')
trust.chmod(0o600)

run("/usr/bin/git", "init", "-q", source)
git(source, "commit", "-qm", "Real predecessor", "--allow-empty")
previous = git(source, "rev-parse", "HEAD")
(source / "VERSION").write_text("2026.12.1 Fixture\n")
(source / "core/update").mkdir(parents=True)
(source / "core/update/protocol").write_text("1\n")
git(source, "add", ".")
git(source, "commit", "-qm", "Candidate")
git(source, "tag", "-sm", "Fixture release", "v2026.12.1")
git(source, "tag", "-am", "Unsigned release", "v2026.12.2")
commit = git(source, "rev-parse", "HEAD")
tag_object = git(source, "rev-parse", "refs/tags/v2026.12.1")
run("/usr/bin/git", "clone", "-q", "--depth=1", source.as_uri(), shallow)
assert git(shallow, "rev-parse", "--is-shallow-repository") == "true"
assert subprocess.run(["/usr/bin/git", "-C", shallow, "cat-file", "-e", previous],
                      stderr=subprocess.DEVNULL).returncode

work = base / "valid"
work.mkdir(mode=0o700)
boot.anchor(trust, work, fingerprint)
private = boot.authenticate(work, shallow, account, commit, "v2026.12.1", tag_object)
assert boot.signed_blob(private, commit, "VERSION", 4096) == b"2026.12.1 Fixture\n"
rejected(lambda: boot.signed_blob(private, commit, "VERSION", 4096, executable=True),
         ValueError, "Missing signed regular file")

bad = base / "fingerprint"
bad.mkdir(mode=0o700)
rejected(lambda: boot.anchor(trust, bad, boot.FINGERPRINT), ValueError, "differs from the oz5 fingerprint")
tampered = base / "alternative"
tampered.mkdir(mode=0o700)
other = other_key.with_suffix(".pub").read_text().split()
wrong_anchor = base / "wrong-anchor"
wrong_anchor.write_text(f'bros namespaces="git" {other[0]} {other[1]}\n')
rejected(lambda: boot.anchor(wrong_anchor, tampered, fingerprint), ValueError, "differs from the oz5 fingerprint")
loose = base / "loose-anchor"
loose.symlink_to(trust)
rejected(lambda: boot.anchor(loose, tampered, fingerprint), ValueError, "Unsafe root path")

bad = base / "unsigned"
bad.mkdir(mode=0o700)
boot.anchor(trust, bad, fingerprint)
unsigned = git(shallow, "rev-parse", "refs/tags/v2026.12.2")
rejected(lambda: boot.authenticate(bad, shallow, account, commit, "v2026.12.2", unsigned),
         subprocess.CalledProcessError, "verify-tag")

policy = {"format": "bros-fixed-release-predecessors-v1",
          "predecessors": {boot.FIELD: "v2026.11.0", boot.LEXAR: "v2026.11.0", previous: "v2026.11.3"}}
assert boot.predecessor(policy, {"commit": boot.FIELD}, "v2026.12.1") == "v2026.11.0"
assert boot.predecessor(policy, {"commit": previous, "tag": "v2026.11.3"}, "v2026.12.1") == "v2026.11.3"
assert boot.predecessor(policy, {"commit": boot.LEXAR, "tag": "v2026.11.0"}, "v2026.12.1") == "v2026.11.0"
rejected(lambda: boot.predecessor(policy, {"commit": commit, "tag": "v2026.11.0"}, "v2026.12.1"),
         ValueError, "outside the signed predecessor list")
rejected(lambda: boot.predecessor(policy, {"commit": previous}, "v2026.11.2"),
         ValueError, "must advance")

missing_lexar = policy | {"predecessors": {boot.FIELD: "v2026.11.0", commit: "v2026.11.0"}}
rejected(lambda: boot.predecessor(missing_lexar, {"commit": boot.FIELD}, "v2026.12.1"),
         ValueError, "Invalid signed predecessor list")

media = base / "retained-media"
media.mkdir()
retained = media / "hyprbro.bundle"
retained.write_bytes(b"known installer")
(media / "revision").write_text(boot.LEXAR + "\n")
(media / "source-revision").write_text(boot.LEXAR + "\n")
known_bundle = (boot.LEXAR, boot.LEXAR, boot.hashlib.sha256(retained.read_bytes()).hexdigest())
with patch.dict(boot.FACTORY_BUNDLES, {retained.stat().st_size: known_bundle}, clear=True):
    assert boot.retained_factory(media) == boot.LEXAR
    (media / "revision").write_text(boot.FIELD + "\n")
    rejected(lambda: boot.retained_factory(media), ValueError, "revision conflicts")
    (media / "revision").write_text(boot.LEXAR + "\n")
    retained.write_bytes(b"fake! installer")
    rejected(lambda: boot.retained_factory(media), ValueError, "differs from the qualified factory media")
    retained.unlink()
    rejected(lambda: boot.retained_factory(media), ValueError, "requires its retained factory installer bundle")

record = base / "desktop.json"
current = base / "current"
current.symlink_to(commit)
context = {"uid": 0, "record": str(record), "active": str(current), "predecessor": previous}
release = {"commit": commit, "tag": "v2026.12.1"}
record.write_text('{"pending": {"snapshot": "1"}}')
assert not boot.legacy_complete(context, release)
record.write_text(boot.json.dumps({"current": release, "previous": {"commit": previous}}))
assert boot.legacy_complete(context, release)
current.unlink()
current.symlink_to(previous)
assert not boot.legacy_complete(context, release)
print("fixed release bootstrap: shallow signed handoff, signer pin, predecessor and legacy completion checks passed")

# Exercise the boot service's root-locked decision without starting systemd.
sys.path.insert(0, str(script.parents[1] / "lib"))
import fixed_release_recovery

# The service starts only while the move's stage is there; finishing the move removes it (below).
assert f"\nConditionPathExists={boot.STATE}/legacy-stage\n".encode() in boot.LEGACY_BOOT
boot.INSTALL = base
boot.STATE = base / "state"
boot.STATE.mkdir(mode=0o700)
controller = boot.STATE / "legacy-controller.json"
journal = boot.STATE / "journal.json"
pending = boot.STATE / "pending.json"
for path, data in ((controller, context | {"snapshot": "17"}),
                   (pending, release),
                   (journal, {"phase": "active", "authorization": release})):
    path.write_text(boot.json.dumps(data))
    path.chmod(0o600)
with patch.object(fixed_release_recovery, "recover") as recover:
    boot.legacy_action("--recover-legacy")
    recover.assert_called_once_with("17", 0)
    assert "complete" not in boot.json.loads(controller.read_bytes())
current.unlink()
current.symlink_to(commit)
(boot.STATE / "legacy-stage").mkdir(mode=0o700)
with patch.object(fixed_release_recovery, "recover") as recover:
    boot.legacy_action("--recover-legacy")
    recover.assert_not_called()
assert boot.json.loads(controller.read_bytes())["complete"]
assert not (boot.STATE / "legacy-stage").exists()
for action in ("--prepare-legacy", "--activate-legacy"):
    boot.legacy_action(action)
journal.write_text(boot.json.dumps({"phase": "restored", "authorization": release}))
undo_message = ("You undid the package lock-in, so this update won't apply it again. "
                "Your machine is fine on this release. Keep using it until the next signed BrOS update.")
for action in ("--prepare-legacy", "--activate-legacy"):
    rejected(lambda: boot.legacy_action(action), ValueError, undo_message)
print("fixed release bootstrap: a completed handoff refuses desktop-only reapplication after undo")
journal.write_text(boot.json.dumps({"phase": "active", "authorization": release}))
print("fixed release bootstrap: restart recovers unfinished legacy handoff and preserves committed packages")

# A desktop failure before the package journal can reuse only its original
# signed stage. The new attempt must attach its fresh protected checkpoint.
config = base / "config.json"
config.write_text('{"channel": "stable"}')
git(shallow, "update-ref", boot.REF, tag_object)
context |= {"snapshot": "17", "controller": [123, "456"],
            "config": str(config), "boot": {}, "repo": str(shallow),
            "tag_object": tag_object, "predecessor_version": "v2026.11.3"}
controller.write_text(boot.json.dumps(context))
current.unlink()
current.symlink_to(previous)
record.write_text(boot.json.dumps({"pending": {"old": {"commit": previous, "id": previous},
                                                "snapshot": "18"}}))
plan = boot.STATE / "recovery-plan.json"
plan.write_text('{"snapshot": "17"}')
plan.chmod(0o600)
old_command = boot.command

def command(*args, **kwargs):
    if args[0] == "/fixture/snapper":
        assert args[1:] == ("modify", "--userdata", "bros-update=fixed-release", "18"), args
        return b""
    return old_command(*args, **kwargs)


with (patch.dict(boot.os.environ, {"SUDO_UID": "0"}),
      patch.object(boot, "legacy_controller", return_value=[124, "458"]),
      patch.object(boot, "snapshot_identity", return_value={"bros-update": "pending"}),
      patch.object(boot, "mark_stock_checkpoint") as metadata,
      patch.object(fixed_release_recovery, "boot_evidence", return_value={}),
      patch.object(fixed_release_recovery, "snapshot_tree"),
      patch.object(boot, "stock_checkpoint_ready", side_effect=settled) as ready,
      patch.object(boot, "enable_boot_recovery") as enable,
      patch.object(boot, "command", side_effect=command)):
    rejected(lambda: boot.legacy_action("--prepare-legacy"), ValueError, "recorded recovery procedure")
    journal.unlink()
    boot.legacy_action("--prepare-legacy")
    assert ready.call_count == 1
    metadata.assert_called_once_with("18")
    enable.assert_called_once()
assert boot.json.loads(plan.read_bytes())["snapshot"] == "18"
assert boot.json.loads(controller.read_bytes())["controller"] == [124, "458"]
print("fixed release bootstrap: pre-transaction retry reuses authenticated inputs and a fresh checkpoint")

# The installed bootstrap may accept a newly authenticated request after the
# first freeze was undone. The fixture runs the actual signed Git handoff and
# record updates. Package solving and the stock checkpoint are stubbed here.
import fixed_release
import fixed_release_alpm

refreeze = base / "refreeze"
refreeze.mkdir(mode=0o700)
refreeze_config = refreeze / "pacman.conf"
refreeze_config.write_text("[options]\n")
refreeze_db = refreeze / "db"
refreeze_db.mkdir()
refreeze_tree = refreeze / "installed"
refreeze_tree.mkdir(mode=0o700)
desktop = refreeze / "desktop"
desktop_updates = desktop / "updates"
desktop_updates.mkdir(parents=True)
desktop_release = desktop / "lib"
release_tree = desktop_release / "release"
release_tree.mkdir(parents=True)
(release_tree / "current").symlink_to(previous)
(desktop_updates / "config.json").write_text('{"channel": "stable"}')
(desktop_updates / "releases.json").write_text(boot.json.dumps({
    "pending": {"snapshot": "19", "old": {"commit": previous, "id": previous, "tag": "v2026.11.3"}},
}))
data_dir = source / boot.DATA
data_dir.mkdir()
(data_dir / "lock.json").write_text("{}")
(data_dir / "bros-qoopa.pkg.tar.zst").write_bytes(b"fixture")
pin = {"sha256": boot.hashlib.sha256(b"{}").hexdigest(), "size": 2}
(source / boot.PREDECESSORS).write_text(boot.json.dumps(policy))
candidate_bootstrap = source / "core/libexec/bro-fixed-release-bootstrap.py"
candidate_bootstrap.parent.mkdir(parents=True)
candidate_hook = source / "core/hooks/install-root"
candidate_hook.parent.mkdir(parents=True)
candidate_hook.write_bytes(b"#!/bin/sh\nexit 0\n")
candidate_hook.chmod(0o755)


def signed_refreeze(sequence, tag):
    (source / "VERSION").write_text(tag[1:] + " Fixture\n")
    candidate_bootstrap.write_text(
        "import json, sys\n"
        "from pathlib import Path\n"
        "_, action, workspace = sys.argv\n"
        "work = Path(workspace)\n"
        "assert action == '--authenticated-prepare' and Path(__file__) == work / 'apply-legacy.py'\n"
        "handoff = json.loads((work / 'handoff.json').read_bytes())\n"
        f"assert handoff['tag'] == {tag!r}\n"
        "(work / 'candidate-ran').write_text(handoff['tag'])\n"
    )
    candidate_bootstrap.chmod(0o755)
    (source / boot.MANIFEST).write_text(boot.json.dumps({
        "format": fixed_release.PROFILE_FORMAT, "sequence": sequence, "lock": pin,
    }))
    git(source, "add", "--", "VERSION", boot.PREDECESSORS, boot.MANIFEST, boot.DATA,
        candidate_bootstrap, candidate_hook)
    git(source, "commit", "-qm", f"Signed refreeze sequence {sequence}")
    git(source, "tag", "-s", "-m", "Fixture refreeze", tag)
    return {"sequence": sequence, "tag": tag, "commit": git(source, "rev-parse", "HEAD")}


def refreeze_inputs(release):
    tag = f"refs/tags/{release['tag']}"
    git(shallow, "fetch", "--depth=1", source.as_uri(), f"{tag}:{tag}")
    git(shallow, "update-ref", boot.REF, git(shallow, "rev-parse", tag))
    tree = release_tree / release["commit"]
    tree.mkdir(exist_ok=True)
    (tree / ".hyprbro-release").write_text(f"commit={release['commit']}\nfrom={shallow}\n")
    return str(tree), str(desktop), str(desktop), str(desktop_release)


refreeze_original = signed_refreeze(4, "v2026.12.13")
refreeze_conflict = signed_refreeze(4, "v2026.12.14")
refreeze_lower = signed_refreeze(3, "v2026.12.12")
refreeze_gap = signed_refreeze(5, "v2026.12.15")
refreeze_newer = signed_refreeze(6, "v2026.12.16")
original_auth = refreeze_original | {"recovery": "original-fixture"}
original_journal = {"phase": "restored", "authorization": original_auth}
stage_at = refreeze / "state"
stage_at.mkdir(mode=0o700)
retry_journal = stage_at / "journal.json"
setup_result = {"selected": [], "databases": {}, "qoopa": {}}
executed_candidates = []
original_run = subprocess.run


def run_candidate(args, **kwargs):
    result = original_run(args, **kwargs)
    if len(args) != 5 or args[3] != "--authenticated-prepare" or result.returncode:
        return result
    work = args[4]
    marker = (work / "candidate-ran").read_text()
    handoff = boot.json.loads((work / "handoff.json").read_bytes())
    assert marker == handoff["tag"]
    executed_candidates.append((marker, handoff["installed"]))
    # The signed fixture emits the marker in a real subprocess. Run the
    # transactional half in this process to keep its system adapters mocked.
    with patch.object(boot, "__file__", str(args[2])):
        boot.prepare_authenticated(work)
    return result


def preview(_inputs, _manifest, _lock, folder, _destination):
    folder.mkdir(mode=0o700)
    return folder / "pacman.conf"


real_root_path = boot.root_path


def root_path_for_retry(path, **kwargs):
    fixture_paths = {Path("/etc/pacman.conf"): refreeze_config, Path("/var/lib/pacman"): refreeze_db}
    return real_root_path(fixture_paths.get(path, path), **kwargs)


def remember_later_generation():
    remembered = {
        str(release["sequence"]): {key: release[key] for key in ("tag", "commit")}
        for release in (refreeze_original, refreeze_newer)
    }
    path = stage_at / "highest-generation.json"
    path.write_text(boot.json.dumps(remembered))
    path.chmod(0o600)


def reset_refreeze():
    for path in stage_at.glob("*"):
        if path.is_dir():
            boot.shutil.rmtree(path)
        else:
            path.unlink()
    retry_journal.write_text(boot.json.dumps(original_journal))
    retry_journal.chmod(0o600)


with ExitStack() as mocks:
    for adapter in (
        patch.object(boot, "INSTALL", refreeze_tree),
        patch.object(boot, "STATE", stage_at),
        patch.object(boot, "ANCHOR", trust),
        patch.object(boot, "FINGERPRINT", fingerprint),
        patch("boot_identity.bind"),
        patch.dict(boot.RUNTIME, {"core/libexec/bro-fixed-release-bootstrap.py": 0o755}, clear=True),
        patch.dict(boot.os.environ, {"SUDO_UID": "1000"}),
        patch.object(boot.pwd, "getpwuid", return_value=account),
        patch.object(boot, "legacy_controller", return_value=[129, "460"]),
        patch.object(boot, "snapshot_identity", return_value=None),
        patch.object(boot, "root_path", side_effect=root_path_for_retry),
        patch.object(boot, "provision_directories"),
        patch.object(fixed_release_alpm.Transaction, "installed_from_disk", return_value=[]),
        patch.object(fixed_release_recovery, "snapshot_tree"),
        patch.object(fixed_release, "match_profile", return_value=setup_result),
        patch.object(fixed_release, "read_manifest", return_value=({}, Path("fixture"))),
        patch.object(fixed_release, "make_generation", side_effect=preview),
        patch.object(fixed_release, "inspect_payload"),
        patch.object(boot.subprocess, "run", side_effect=run_candidate),
    ):
        mocks.enter_context(adapter)
    protection = mocks.enter_context(patch.object(boot, "protect_stock_checkpoint", return_value=({}, None)))
    enabled = mocks.enter_context(patch.object(boot, "enable_boot_recovery"))
    first_install = refreeze / "first-install"
    first_work = refreeze / "first-work"
    first_work.mkdir(mode=0o700)
    staged = refreeze_inputs(refreeze_original)
    hook = first_work / candidate_hook.name
    original_bootstrap = first_work / candidate_bootstrap.name
    bootstrap_blob = git(source, "show", f"{refreeze_original['commit']}:core/libexec/{candidate_bootstrap.name}")
    original_bootstrap.write_text(bootstrap_blob + "\n")
    hook.write_bytes(b"not the signed hook\n")
    with patch.object(boot, "INSTALL", first_install):
        rejected(lambda: boot.transition([first_work, *staged]), ValueError, "differs from the signed release")
        assert executed_candidates == [] and not (stage_at / "pending.json").exists()
        for path in first_work.iterdir():
            if path.is_dir():
                boot.shutil.rmtree(path)
            elif path not in (hook, original_bootstrap):
                path.unlink()
        hook.write_bytes(candidate_hook.read_bytes())
        boot.transition([first_work, *staged])
    assert executed_candidates == [(refreeze_original["tag"], False)]
    assert (first_install / candidate_bootstrap.name).read_bytes() == original_bootstrap.read_bytes()
    assert (stage_at / "legacy-stage/release.bundle").is_file()
    protection.reset_mock()
    enabled.reset_mock()

    installed_bootstrap = refreeze_tree / candidate_bootstrap.name
    installed_bootstrap.write_text("Retain this installed bootstrap.\n")
    for denied in (refreeze_lower, refreeze_conflict):
        reset_refreeze()
        staged = refreeze_inputs(denied)
        rejected(lambda: boot.legacy_action("--prepare-legacy", staged), ValueError,
                 "older than one BrOS already installed")
        assert boot.json.loads(retry_journal.read_bytes()) == original_journal
        assert not (stage_at / "pending.json").exists()
    reset_refreeze()
    remember_later_generation()
    staged = refreeze_inputs(refreeze_gap)
    rejected(lambda: boot.legacy_action("--prepare-legacy", staged), ValueError,
             "older than one BrOS already installed")
    assert boot.json.loads(retry_journal.read_bytes()) == original_journal
    assert not (stage_at / "pending.json").exists()
    protection.assert_not_called()
    enabled.assert_not_called()

    for allowed in (refreeze_original, refreeze_newer):
        reset_refreeze()
        if allowed is refreeze_original:
            remember_later_generation()
        staged = refreeze_inputs(allowed)
        boot.legacy_action("--prepare-legacy", staged)
        assert not retry_journal.exists()
        renewed = boot.json.loads((stage_at / "pending.json").read_bytes())
        assert all(renewed[name] == allowed[name] for name in allowed)
        assert renewed["recovery"] != original_auth["recovery"]
        renewed_plan = boot.json.loads((stage_at / "recovery-plan.json").read_bytes())
        assert renewed_plan == {"recovery": renewed["recovery"], "snapshot": "19",
                                "uid": 1000, "predecessor": previous}
        archived = stage_at / f"restored-{original_auth['recovery']}" / "journal.json"
        assert boot.json.loads(archived.read_bytes()) == original_journal
        assert (stage_at / "legacy-stage/release.bundle").is_file()
    assert enabled.call_count == 2 and protection.call_count == 2

    def interrupt_stage(_source, destination):
        assert destination == stage_at / "legacy-stage"
        destination.mkdir()
        (destination / "incomplete").touch()
        raise OSError("interrupted after protecting the new checkpoint")

    reset_refreeze()
    staged = refreeze_inputs(refreeze_original)
    with patch.object(boot.shutil, "copytree", side_effect=interrupt_stage):
        rejected(lambda: boot.legacy_action("--prepare-legacy", staged), OSError,
                 "interrupted after protecting the new checkpoint")
    assert boot.json.loads(retry_journal.read_bytes()) == original_journal
    assert enabled.call_count == 2
    boot.legacy_action("--prepare-legacy", staged)
    assert not retry_journal.exists() and not (stage_at / "legacy-stage/incomplete").exists()
    assert (stage_at / "legacy-stage/release.bundle").is_file()
    assert enabled.call_count == 3
    assert [tag for tag, installed in executed_candidates if installed] == [
        release["tag"] for release in (refreeze_lower, refreeze_conflict, refreeze_gap,
                                       refreeze_original, refreeze_newer, refreeze_original, refreeze_original)
    ]
    assert installed_bootstrap.read_text() == "Retain this installed bootstrap.\n"
print("fixed release bootstrap: signed candidate runs for first migration and retry; retry admits the restored or a newer identity")
