"""Fixture for the legacy controller's disposable shallow Git handoff."""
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
    for changes in ({"userdata": {"bros-update": "foreign"}}, {"user": "oz"}, {"read-only": False}):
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
history.write_text(boot.json.dumps({"lastSnapshotID": 4,
                                    "snapshotEntries": [{"snapperID": {"snapshotID": 4}}]}))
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
samples = iter((b"limine-snapper-add-4.service loaded active running", b"", b""))

def clock_sleep(seconds):
    global clock
    clock += seconds

with (patch.object(boot, "command", side_effect=lambda *args: next(samples)),
      patch.object(boot, "check_esp_space") as space,
      patch.object(boot.time, "monotonic", side_effect=lambda: clock),
      patch.object(boot.time, "sleep", side_effect=clock_sleep)):
    boot.stock_checkpoint_ready("4", esp=esp, machine_identity=machine_identity, mutex=mutex)
    assert space.call_count == 2 and clock == 2

with (patch.object(boot, "stock_checkpoint_ready") as ready,
      patch.object(boot, "mark_stock_checkpoint") as metadata):
    assert boot.protect_stock_checkpoint(None, "4", lambda _: {}) == {}
    metadata.assert_not_called()
    ready.assert_called_once_with("4")
    before_and_after = iter(({"boot": "original"}, {"boot": "unexpected change"}))
    rejected(lambda: boot.protect_stock_checkpoint({"bros-update": "pending"},
                                                    "4", lambda _: next(before_and_after)),
             ValueError, "Marking the checkpoint unexpectedly changed boot files.")
    assert ready.call_count == 3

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
      patch.object(boot, "stock_checkpoint_ready") as ready,
      patch.object(boot, "enable_boot_recovery") as enable,
      patch.object(boot, "command", side_effect=command)):
    rejected(lambda: boot.legacy_action("--prepare-legacy"), ValueError, "recorded recovery procedure")
    journal.unlink()
    boot.legacy_action("--prepare-legacy")
    assert ready.call_count == 2
    metadata.assert_called_once_with("18")
    enable.assert_called_once()
assert boot.json.loads(plan.read_bytes())["snapshot"] == "18"
assert boot.json.loads(controller.read_bytes())["controller"] == [124, "458"]
print("fixed release bootstrap: pre-transaction retry reuses authenticated inputs and a fresh checkpoint")
