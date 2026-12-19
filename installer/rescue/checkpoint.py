"""Find the last *paired* release of an interrupted signed system update."""
from dataclasses import dataclass
import os
from pathlib import Path
import re

from . import identity, transition, trial
from .worker import require

STATE = transition.STATE
BAD = ("BrOS could not match the saved system and desktop. Restart with the original drive connected "
       "to finish automatic recovery, then try the installer again.")


@dataclass(frozen=True)
class Checkpoint:
    root: Path
    unique: str
    owner: tuple
    request: dict
    change: transition.Change

    def verify(self):
        require(identity.volume(self.root)[1] == self.unique and
                identity.run("btrfs", "property", "get", "-ts", self.root, "ro") == "ro=true", BAD)


def root_record(root, name, limit=128 << 20):
    trial.secure(identity.checked(root, STATE + name))
    return identity.read_json(root, STATE + name, limit)


def match(marker, journal, prior, desktop, receipt):
    """A Snapper number or a desktop record by itself never selects a root."""
    number, uid = marker["snapshot"], marker["uid"]
    before, attempted = marker["predecessor"], marker["commit"]
    require(marker["undo"] is False and type(uid) is int and 1000 <= uid < 65534 and
            isinstance(number, str) and re.fullmatch(r"[1-9][0-9]{0,9}", number) and
            all(re.fullmatch("[a-f0-9]{40}", value) for value in (before, attempted)) and
            marker["system_before"] == before != attempted, BAD)
    base = prior["authorization"]
    require(prior["phase"] == "active" and base["channel"] == "stable" and base["commit"] == before
            and transition.version(base["tag"]) < transition.version(marker["tag"]), BAD)
    pending = desktop["pending"]
    previous = pending["old"]
    require(desktop["current"]["commit"] == previous["commit"] == before and
            previous["id"] == desktop["current"]["id"] and re.fullmatch("[a-f0-9]{12,40}", previous["id"])
            and before.startswith(previous["id"]) and pending.get("snapshot") in (None, number)
            and pending.get("checkout_commit", before) == before and not pending.get("fixed_undo")
            and not pending.get("local_edge") and not pending.get("user_only")
            and pending["generation_request"] == {"commit": attempted, "tag": marker["tag"]}, BAD)
    auth = journal["authorization"]
    if auth["commit"] == before:
        # Either the system transaction never began or boot recovery has
        # already restored it. The desktop can still be pending.
        require(journal["phase"] == "active" and auth == base and receipt is None, BAD)
    else:
        require(journal["phase"] in ("prepared", "packages-applied", "active", "restoring")
                and auth["commit"] == attempted and auth["tag"] == marker["tag"]
                and auth["channel"] == "stable" and auth["predecessor"] == before
                and auth["sequence"] > base["sequence"] and journal["previous"] == prior
                and receipt and receipt["snapshot"] == number and receipt["uid"] == uid
                and receipt["predecessor"] == before and receipt["recovery"] == auth["recovery"], BAD)
    return dict(number=number, attempted=attempted, tag=marker["tag"], old_id=previous["id"])


def select(prior, request, factory, proof):
    base = prior["authorization"]
    require(factory.payload and type(base["sequence"]) is int and base["sequence"] > 0, BAD)
    if factory.sequence > base["sequence"]:
        change = transition.choose(prior, base["commit"], factory)
        require(change is not None, BAD)
        if factory.version == request["tag"]:
            require(factory.commit == request["attempted"], BAD)
        target = change.new
    else:
        require((factory.sequence == base["sequence"] and factory.commit == base["commit"] and
                 factory.version == base["tag"]) or
                (factory.sequence < base["sequence"] and
                 transition.version(factory.version) < transition.version(base["tag"])), BAD)
        target = base["tag"]
    return transition.Change(base["tag"], target, base["sequence"], base["commit"],
                             identity.digest([proof, request, factory.commit, factory.payload.proof]))


def desktop_record(home, user, uid):
    record = identity.read_json(home, user + "/.local/state/hyprbro/updates/releases.json", 8 << 20)
    require(identity.checked(home, user).stat().st_uid == uid, BAD)
    return record


def find(root, home, factory):
    path = root / STATE / "promotion.json"
    if not os.path.lexists(path):
        return None
    marker = root_record(root, "promotion.json", 8192)
    journal = root_record(root, "journal.json")
    number, uid = marker["snapshot"], marker["uid"]
    require(type(uid) is int and 1000 <= uid < 65534 and isinstance(number, str) and
            re.fullmatch(r"[1-9][0-9]{0,9}", number), BAD)
    users = [fields[0] for line in identity.checked(root, "etc/passwd").read_text().splitlines()
             if len(fields := line.split(":")) == 7 and fields[2] == str(uid) and fields[5] == "/home/" + fields[0]]
    require(len(users) == 1 and re.fullmatch("[a-z_][a-z0-9_-]*", users[0]), BAD)
    user = users[0]
    desktop = desktop_record(home, user, uid)
    if not desktop.get("pending"):
        # A completed promotion can lose power just before removing the marker.
        auth = journal["authorization"]
        require(journal["phase"] == "active" and auth["commit"] == desktop["current"]["commit"]
                and auth["commit"] in (marker["predecessor"], marker["commit"]), BAD)
        return None
    snapshot = trial.secure(identity.checked(root, f".snapshots/{number}/snapshot"))
    _, unique, parent = identity.volume(snapshot)
    require(parent == identity.volume(root)[1] and not os.path.lexists(snapshot / STATE / "promotion.json"), BAD)
    prior = root_record(snapshot, "journal.json")
    auth = journal["authorization"]
    receipt = None
    if auth["commit"] != marker["predecessor"]:
        key = auth["recovery"]
        require(re.fullmatch("[a-f0-9]{64}", key), BAD)
        receipt = root_record(root, f"generations/{key}/recovery.json")
    request = match(marker, journal, prior, desktop, receipt)
    release = identity.checked(home, user + "/.local/lib/hyprbro/release")
    actual = (release / "current").readlink().as_posix()
    require(actual in (request["old_id"], request["attempted"]) and
            identity.checked(release, request["old_id"]).is_dir(), BAD)
    for name in ("etc/machine-id", "etc/fstab", "etc/passwd", "etc/group", "etc/shadow", "etc/gshadow"):
        require(identity.checked(root, name).read_bytes() == identity.checked(snapshot, name).read_bytes(), BAD)
    change = select(prior, request, factory, [unique, identity.digest(desktop), identity.digest(marker),
                                             identity.digest(journal), identity.digest(prior), actual])
    result = Checkpoint(snapshot, unique, (user, uid, change.commit, identity.digest(desktop)), request, change)
    result.verify()
    return result
