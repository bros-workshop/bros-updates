"""Signed release selection and the private handoff to the one-shot system."""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import tempfile

from . import identity, media, trial
from .worker import require

STATE = "var/lib/bros-fixed-release/"
NOTE = "Use a BrOS stick that supports this installed version."
CLEANUP_GATE = """[Unit]
Description=Release the saved BrOS home after a healthy restart
After=local-fs.target display-manager.service
ConditionKernelCommandLine=!bros.repair
ConditionPathExists=/var/lib/bros-keep-release/cleanup
[Service]
Type=simple
PrivateMounts=yes
ExecStart=/usr/bin/python3 -IB /usr/local/lib/bros-keep-trial.py cleanup
"""
BOOT_GATE = """[Unit]
Description=Finish the BrOS release in the trial system
After=local-fs.target systemd-user-sessions.service
Before=display-manager.service plymouth-quit.service
ConditionPathExists=/etc/systemd/system/home.mount.d/90-bros-keep.conf
FailureAction=reboot
[Service]
Type=oneshot
TimeoutStartSec=45min
PrivateMounts=yes
PrivateNetwork=yes
ProtectKernelTunables=yes
Environment=BROS_FIXED_RELEASE_OFFLINE=1
ExecStart=/usr/bin/python3 -IB /usr/local/lib/bros-keep-trial.py prepare
"""


@dataclass(frozen=True)
class Change:
    old: str
    new: str
    sequence: int
    commit: str
    proof: str


def version(tag):
    require(isinstance(tag, str) and re.fullmatch(r"v[0-9]{4}\.[0-9]{1,2}\.[0-9]{1,6}", tag), NOTE)
    return tuple(map(int, tag[1:].split(".")))


def choose(journal, desktop, factory):
    before = journal["authorization"]
    commit, sequence, tag = before["commit"], before["sequence"], before["tag"]
    require(journal["phase"] == "active" and type(sequence) is int and sequence > 0 and
            re.fullmatch("[a-f0-9]{40}", commit) and commit == desktop, NOTE)
    if (commit, sequence, tag) == (factory.commit, factory.sequence, factory.version):
        return None
    require(before.get("channel") == "stable" and type(factory.minimum) is int and
            1 <= factory.minimum <= sequence < factory.sequence and version(tag) < version(factory.version)
            and commit != factory.commit and factory.payload is not None and factory.payload.keep_boot,
            f"Use the BrOS {tag} installer or a newer stick that supports this release.")
    proof = identity.digest([factory.commit, factory.sequence, factory.version, factory.payload.proof])
    return Change(tag, factory.version, sequence, commit, proof)


def preflight(home):
    # Btrfs snapshots omit nested subvolumes. Never present such a snapshot
    # as the person's complete home.
    require(not identity.run("btrfs", "subvolume", "list", "-o", home),
            "This home has separate storage inside it. Use the matching BrOS stick to repair it in place.")


def copy_verified(source, path, digest):
    trial.secure(path.parent)
    if os.path.lexists(path):
        require(trial.secure(path).is_file() and media.sha(path) == digest, "Reconnect the original installer.")
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        tmp = Path(output.name)
        try:
            with source.open("rb") as stream:
                shutil.copyfileobj(stream, output, 1 << 20)
            output.flush()
            os.fchmod(output.fileno(), 0o644)
            os.fsync(output.fileno())
            require(media.sha(tmp) == digest, "The installer copy failed. Check the stick and try again.")
            os.link(tmp, path)
            trial.sync(path.parent)
        finally:
            tmp.unlink(missing_ok=True)


def handoff(top, root, state, factory, *, verify=False):
    payload = factory.payload
    local = state.get("recover") and factory.sequence <= identity.read_json(
        root, STATE + "journal.json", 128 << 20)["authorization"]["sequence"]
    target = state["commit"] if local else factory.commit
    home = top / trial.home_slot(state)
    if not verify and "baseline" not in state:
        require(not os.path.lexists(home), NOTE)
        identity.run("sync", "-f", top)
        state = state | {"baseline": trial.generation(top / "@home")}
        trial.save(top, state)
    if not verify and not os.path.lexists(home):
        require("new_home" not in state, NOTE)
        identity.run("btrfs", "subvolume", "snapshot", top / "@home", home)
        identity.run("sync", "-f", top)
        state = state | {"baseline": trial.generation(top / "@home")}
        trial.save(top, state)
    number, unique, parent = identity.volume(home)
    require(state["baseline"] == trial.generation(top / "@home"), NOTE)
    require(parent == state["home"] and state.get("new_home", unique) == unique and
            state.get("home_number", number) == number and unique != parent, NOTE)
    location = root / trial.PAYLOAD
    system = trial.secure(root / "etc/systemd/system")
    override = system / trial.OVERRIDE
    unit = system / "bros-keep-advance.service"
    link = system / "display-manager.service.requires" / unit.name
    cleanup = system / "bros-keep-cleanup.service"
    cleanup_link = system / "graphical.target.wants" / cleanup.name
    options = trial.home_override(number, (root / "etc/fstab").read_text())
    if not verify:
        state = state | dict(new_home=unique, home_number=number, proof=payload.proof,
                             advancing=target, media_commit=factory.commit, tag=factory.version, tag_object=payload.tag_object,
                             target_pointer=state["desktop"] if local else factory.commit)
        trial.save(top, state)
        for folder in (location, override.parent, link.parent):
            trial.secure(folder.parent)
            folder.mkdir(mode=0o755, exist_ok=True)
            trial.secure(folder)
        for name, (path, digest) in payload.files.items():
            copy_verified(path, location / name, digest)
        for path, data in ((unit, BOOT_GATE.encode()), (override, options), (cleanup, CLEANUP_GATE.encode()),
                           (location / "cleanup", state["token"].encode())):
            require(not os.path.lexists(path) or trial.secure(path).read_bytes() == data, NOTE)
            trial.write(path, data, 0o644)
        for entry in (link, cleanup_link):
            trial.secure(entry.parent)
            if not os.path.lexists(entry):
                entry.symlink_to("../" + entry.name)
                trial.sync(entry.parent)
        identity.run("sync", "-f", root)
    require(cleanup_link.is_symlink() and cleanup_link.readlink() == Path("..") / cleanup.name
            and trial.secure(cleanup).read_bytes() == CLEANUP_GATE.encode()
            and trial.secure(location / "cleanup").read_text() == state["token"]
            and state.get("proof") == payload.proof and state["new_home"] == unique and
            state["advancing"] == target and state["media_commit"] == factory.commit and
            state["tag_object"] == payload.tag_object and
            trial.secure(override).read_bytes() == options and trial.secure(unit).read_bytes() == BOOT_GATE.encode()
            and link.is_symlink() and link.readlink() == Path("..") / unit.name and
            all(media.sha(trial.secure(location / name)) == digest for name, (_, digest) in payload.files.items()),
            "Reconnect the installer to finish preparing the new desktop.")
