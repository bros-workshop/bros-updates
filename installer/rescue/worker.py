"""Offline Keep my files transaction. No device access or live entry point.

Only the trusted media verifier and installed-system reader may supply facts.
A release is a matched system, desktop and boot manifest. Never deserialize
a Plan from the stick as authority. Reconstruct it from the verified inputs.
"""
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from math import ceil
from typing import Protocol


def require(condition, message):
    if not condition:
        raise ValueError(message)


@dataclass(frozen=True)
class Target:
    model: str
    size: int
    disk_guid: str
    esp_guid: str
    fat_uuid: str
    root_guid: str
    btrfs_uuid: str
    luks_uuid: str | None
    machine_id: str
    signing_cert: str | None
    # Pin subvolume identities, never hashes of mutable personal files.
    home_uuid: str
    extra_volumes: tuple[str, ...]


@dataclass(frozen=True)
class Personal:
    # Digests of normalized inventories. Keep secrets out of the journal.
    accounts: str  # uid, gid, memberships, password hashes and ownership
    settings: str  # machine keys, networking, mounts and app databases
    flatpaks: str
    native_apps: tuple[str, ...]


@dataclass(frozen=True)
class Release:
    sequence: int
    commit: str
    root: str
    desktop: str
    boot: str


@dataclass(frozen=True)
class Recovery:
    """An independently verified bootable checkpoint of all three artifacts."""
    release: Release
    snapshot: str
    desktop_snapshot: str
    boot_backup: str


@dataclass(frozen=True)
class Installed:
    target: Target
    personal: Personal
    system_commit: str
    desktop_commit: str
    # A pending promotion pins its predecessor, never its half-written trial.
    pending_predecessor: str | None
    fallback: Recovery
    root_free: int
    esp_free: int


@dataclass(frozen=True)
class Source:
    """Complete verified factory payload or verified local recovery cache.

    Each hop is (signed predecessor commit, verified next release).
    Budgets include both generations, workspace, and a filesystem reserve.
    """
    base: Release
    hops: tuple[tuple[str, Release], ...]
    root_bytes: int
    esp_bytes: int
    compatible_apps: tuple[str, ...]
    certificate: str | None

    @property
    def result(self):
        return self.hops[-1][1] if self.hops else self.base


@dataclass(frozen=True)
class Plan:
    target: Target
    personal: Personal
    fallback: Recovery
    source: Source
    origin: str
    system_commit: str
    desktop_commit: str
    pending_predecessor: str | None

    # Repeating an identical repair must never reuse a retained snapshot.
    previous: str | None = None

    @property
    def token(self):
        fields = asdict(self)
        if self.previous is None:
            fields.pop("previous")  # Keep existing in-flight authorizations valid.
        return sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()

    def steps(self, *, read_bps, write_bps, startup_seconds):
        """Estimated seconds from measured throughput and boot timing."""
        require(min(read_bps, write_bps, startup_seconds) > 0, "Measure the drive and startup speeds first.")
        root, boot = self.source.root_bytes, self.source.esp_bytes
        return (
            ("Check the restore point and keep your files, settings and apps", ceil(root / read_bps)),
            ("Reinstall BrOS alongside your old system", ceil(root / read_bps + root / write_bps)),
            ("Prepare startup and check the new files", ceil(boot / write_bps + (root + boot) / read_bps)),
            ("Restart once and check your desktop and apps", ceil(startup_seconds)),
        )


@dataclass(frozen=True)
class Record:
    token: str
    phase: str


PARTS = ("root", "desktop", "boot")


def plan(installed: Installed, media: Source, local: Source | None = None, *, resume: Record | None = None,
         previous: str | None = None) -> Plan:
    """Pure review. A signed update bundle without a root is not a Source."""
    target = installed.target
    require(target.size > 0 and target.esp_guid != target.root_guid and
            all((target.model, target.disk_guid, target.esp_guid, target.fat_uuid, target.root_guid,
                 target.btrfs_uuid, target.machine_id, target.home_uuid)),
            "BrOS needs the system, startup and home identities before it can continue.")
    before = installed.fallback.release
    if installed.pending_predecessor is not None:
        require(installed.pending_predecessor == before.commit,
                "Connect the drive with the restore point from before the interrupted update.")
    else:
        require(installed.system_commit == installed.desktop_commit == before.commit,
                "BrOS needs a matching system and desktop restore point.")
    require(all((installed.fallback.snapshot, installed.fallback.desktop_snapshot, installed.fallback.boot_backup)),
            "Connect the drive with the complete BrOS restore point.")
    source, origin = media, "USB"
    if media.result.sequence < before.sequence:
        require(local is not None and local.result == before,
                "Use a BrOS stick at least as new as this computer.")
        source, origin = local, "local"
    current = source.base
    require(current == before or (not source.hops and (current.sequence > before.sequence or
            (current.sequence == before.sequence and current.commit == before.commit and
             current.desktop == before.desktop and current.boot == before.boot))),
            "BrOS needs a matching release or a newer complete system.")
    for predecessor, successor in source.hops:
        require(predecessor == current.commit and successor.sequence > current.sequence,
                "Use a stick containing all the updates for this system.")
        current = successor
    require(source.certificate == installed.target.signing_cert,
            "Unlock the installed computer's startup signing key.")
    missing = set(installed.personal.native_apps) - set(source.compatible_apps)
    require(not missing, "Bring the offline versions of " + ", ".join(sorted(missing)) + ".")
    approved = Plan(target, installed.personal, installed.fallback, source, origin,
                    installed.system_commit, installed.desktop_commit, installed.pending_predecessor, previous)
    if resume is None:
        require(0 < source.root_bytes <= installed.root_free, "BrOS needs more room for the new system.")
        require(0 <= source.esp_bytes <= installed.esp_free, "BrOS needs room to keep both startup choices.")
    else:
        # Completed stages already occupy part of the original budget. The
        # adapter checks the space still needed before each exclusive write.
        require(resume.token == approved.token and resume.phase in (*PARTS, "trial"),
                "Reconnect the original drive and stick to resume this rescue.")
    return approved


class Storage(Protocol):
    """Trusted boundary. Hold verified volumes for the whole operation.

    Revalidate target identity and remaining space inside each write. Stage exclusively under
    plan.token and fsync before returning. Preserve home, the old generation,
    Windows, and shared volumes. The trial desktop lives beside the old one.
    The durable selector must settle an interrupted write to old or new
    before returning a record. FAT rename alone cannot supply this contract.
    """
    def inspect(self) -> Installed: ...
    def record(self) -> Record | None: ...
    def change(self, plan: Plan, expected: Record | None, new: Record) -> None: ...
    def stage(self, plan: Plan, part: str) -> None: ...
    def verify(self, plan: Plan, part: str) -> str: ...
    def preserved(self, plan: Plan) -> Personal: ...


class Worker:
    def __init__(self, storage: Storage, approved: Plan):
        self.store, self.plan = storage, approved

    def check(self):
        installed = self.store.inspect()
        require(installed.target == self.plan.target and installed.fallback == self.plan.fallback,
                "Reconnect the original BrOS drive and its restore point.")
        record = self.store.record()
        require(record is None or record.token == self.plan.token, "Resume the existing rescue first.")
        return record

    def change(self, old, phase):
        require(self.check() == old, "The rescue changed. Read its progress again.")
        new = Record(self.plan.token, phase)
        self.store.change(self.plan, old, new)
        require(self.check() == new, "BrOS could not confirm the startup choice.")
        return new

    def verify(self, part):
        require(self.store.verify(self.plan, part) == getattr(self.plan.source.result, part),
                f"BrOS could not verify the new {part}. Reconnect the stick and retry.")

    def verify_all(self):
        for part in PARTS:
            self.verify(part)
        require(self.store.preserved(self.plan) == self.plan.personal,
                "BrOS could not confirm your accounts, settings and apps.")

    def unchanged(self):
        installed = self.store.inspect()
        require(installed.personal == self.plan.personal and
                installed.pending_predecessor == self.plan.pending_predecessor and
                installed.system_commit == self.plan.system_commit and
                installed.desktop_commit == self.plan.desktop_commit,
                "The original installation changed. Review the drive again.")
        return installed

    def prepare(self, consent):
        """Resume only an approved operation. Never rearm a consumed trial."""
        require(consent == self.plan.token, "Review the drive and choose Keep my files.")
        record = self.check()
        if record is None:
            installed = self.unchanged()
            source = self.plan.source
            require(installed.root_free >= source.root_bytes and installed.esp_free >= source.esp_bytes,
                    "The installation changed. Review the drive again.")
            record = self.change(None, PARTS[0])
        if record.phase in ("trial", "testing", "active", "restored"):
            return record.phase
        require(record.phase in PARTS, "BrOS could not read the rescue progress.")
        for index in range(PARTS.index(record.phase), len(PARTS)):
            part = PARTS[index]
            self.unchanged()
            require(self.check() == record, "The rescue changed. Read its progress again.")
            self.store.stage(self.plan, part)
            self.verify(part)
            if index + 1 < len(PARTS):
                record = self.change(record, PARTS[index + 1])
        self.unchanged()
        self.verify_all()
        return self.change(record, "trial").phase

    def startup(self):
        """Consume the one-shot before starting it. A second boot falls back."""
        record = self.check()
        if not record or record.phase in (*PARTS, "restored"):
            return self.plan.fallback.release
        if record.phase == "testing":
            self.change(record, "restored")
            return self.plan.fallback.release
        require(record.phase in ("trial", "active"), "BrOS could not read the startup choice.")
        if record.phase == "trial":
            try:
                self.unchanged()
                self.verify_all()
            except (OSError, ValueError):
                self.change(record, "restored")
                return self.plan.fallback.release
            self.change(record, "testing")
        return self.plan.source.result

    def finish(self, running: Release, *, trial_token: str, signed_in: bool, apps_ready: bool):
        """Called by the trusted login check for the running generation."""
        record = self.check()
        require(record and record.phase == "testing" and running == self.plan.source.result and
                trial_token == self.plan.token and signed_in and apps_ready, "Restart to return to your previous BrOS desktop.")
        self.change(record, "active")

    def undo(self, consent):
        require(consent == self.plan.token, "Confirm the restore point first.")
        record = self.check()
        require(record is not None, "There is no rescue to undo.")
        if record.phase != "restored":
            self.change(record, "restored")
