"""Fixture for the legacy controller's disposable shallow Git handoff."""
import importlib.util
from pathlib import Path
import pwd
import subprocess
import sys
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
    assert boot.snapshot_identity("4", "v2026.11.0", boot.FIELD) == ("/usr/bin/snapper", "--no-dbus", "-c", "root")
    assert snapper.call_args.args[:7] == ("/usr/bin/snapper", "--no-dbus", "-c", "root", "--jsonout", "list", "--type")
    for changes in ({"userdata": {"bros-update": "foreign"}}, {"user": "oz"}, {"read-only": False}):
        snapper.return_value = boot.json.dumps({"root": [observed_snapshot | changes]})
        rejected(lambda: boot.snapshot_identity("4", "v2026.11.0", boot.FIELD), ValueError,
                 "The recorded Snapper checkpoint does not match this update.")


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
      patch.object(boot, "snapshot_identity", return_value=("/fixture/snapper",)),
      patch.object(fixed_release_recovery, "boot_evidence", return_value={}),
      patch.object(fixed_release_recovery, "snapshot_tree"),
      patch.object(boot, "enable_boot_recovery") as enable,
      patch.object(boot, "command", side_effect=command)):
    rejected(lambda: boot.legacy_action("--prepare-legacy"), ValueError, "recorded recovery procedure")
    journal.unlink()
    boot.legacy_action("--prepare-legacy")
    enable.assert_called_once()
assert boot.json.loads(plan.read_bytes())["snapshot"] == "18"
assert boot.json.loads(controller.read_bytes())["controller"] == [124, "458"]
print("fixed release bootstrap: pre-transaction retry reuses authenticated inputs and a fresh checkpoint")
