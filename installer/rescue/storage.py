"""Btrfs snapshots and read-only checks of the BrOS startup partition."""
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil

from . import boot, checkpoint, identity, media, trial, transition
from .worker import Record, require

SERVICE = """[Unit]
Description=Finish BrOS repair after desktop login
ConditionKernelCommandLine=bros.repair
After=local-fs.target display-manager.service
[Service]
Type=simple
PrivateMounts=yes
ExecStart=/usr/bin/python3 -IB /usr/local/lib/bros-keep-trial.py
[Install]
WantedBy=graphical.target
"""


def install_gate(root, previous=None):
    base = trial.secure(root / "etc/systemd/system")
    wants = base / "graphical.target.wants"
    wants.mkdir(exist_ok=True)
    trial.secure(wants)
    program = root / "usr/local/lib/bros-keep-trial.py"
    trial.secure(program.parent)
    unit = base / trial.UNIT
    link = wants / trial.UNIT
    error = "The repair login service changed. Check the previous installation before trying again."
    require(not os.path.lexists(unit) or (trial.secure(unit).is_file() and unit.read_bytes() == SERVICE.encode()), error)
    linked = link.is_symlink() and link.readlink() == Path("..") / trial.UNIT
    require(not os.path.lexists(link) or linked, error)
    payload = Path(trial.__file__).read_bytes()
    if os.path.lexists(program):
        require(trial.secure(program).is_file(), error)
        # Receipts from the first gate predate the program digest.
        original = "9704f3526b6f94ac2a3e815eba401eec2871a477dd2dc60fada0ce658e6cc511"
        require(program.read_bytes() == payload or (linked and unit.exists() and
                media.sha(program) in (original, previous)), error)
    trial.write(program, payload, 0o644)
    trial.write(unit, SERVICE.encode(), 0o644)
    if not os.path.lexists(link):
        link.symlink_to("../" + trial.UNIT)
        trial.sync(wants)
    require(link.is_symlink() and link.readlink() == Path("..") / trial.UNIT, "Check the repair login service.")


def copy_system(source, root, listing, *, compare=False):
    args = ["rsync", "-aHAXc", "--numeric-ids", "--from0", f"--files-from={listing}"]
    if compare:
        args += ["--dry-run", "--itemize-changes", "--out-format=%i"]
    result = identity.run(*args, "--", f"{source}/", f"{root}/")
    require(not compare or not result, "Some system files could not be verified. Retry with the same stick.")


class Storage:
    def __init__(self, mounts, factory, installed, owner, files, work, *, change=None, saved=None):
        self.change_release, self.saved = change, saved
        self.previous = None
        self.mounts, self.factory, self.installed = mounts, factory, installed
        self.owner, self.files, self.work = owner, files, work
        self.top, self.esp, self.source = mounts.top, mounts.esp, mounts.source
        self.listing = work / "selected"
        self.listing.write_bytes(b"".join(os.fsencode(name) + b"\0" for name in files))

    def inspect(self):
        self.mounts.validate()
        if self.saved:
            self.saved.verify()
        data = trial.record(self.top)
        if data and data.get("new"):
            arrangement = trial.arrangement(self.top, data)
            if data["phase"] in ("root", "desktop", "boot", "trial"):
                require(arrangement == "original", "Restart from the stick to finish recovering both systems.")
        else:
            require(identity.volume(self.top / "@")[1] == self.installed.fallback.snapshot,
                    "The original system changed. Review the drive again.")
        return replace(self.installed, root_free=shutil.disk_usage(self.top).free,
                       esp_free=shutil.disk_usage(self.esp).free)

    def record(self):
        data = trial.record(self.top)
        return Record(data["token"], data["phase"]) if data and data != self.previous else None

    def archive(self, data):
        # Keep the old receipt in place until save() atomically installs the
        # next one. A power cut here can safely retry the same hard link.
        require(trial.record(self.top) == data and trial.arrangement(self.top, data) in ("active", "original"),
                "Check the previous restore point again.")
        folder = trial.secure(self.top / trial.STATE)
        current = folder / "state.json"
        receipt = folder / ("completed-" + data["token"] + ".json")
        if os.path.lexists(receipt):
            require(trial.secure(receipt).samefile(current), "Check the previous repair record.")
        else:
            os.link(current, receipt)
            trial.sync(folder)

    def change(self, plan, expected, new):
        self.inspect()
        require(self.record() == expected and new.token == plan.token, "Refresh the repair plan.")
        data = trial.record(self.top)
        if not data or data == self.previous:
            require(data == self.previous, "The repair history changed. Review this drive again.")
            user, uid, _, _ = self.owner
            current = self.top / "@home" / user / ".local/lib/hyprbro/release/current"
            data = dict(token=plan.token, slot=boot.trial_name(plan.token), old=plan.fallback.snapshot,
                        machine=plan.target.machine_id, home=plan.target.home_uuid, fs=plan.target.btrfs_uuid,
                        fat=plan.target.fat_uuid, partition=plan.target.esp_guid, disk=plan.target.disk_guid,
                        system=plan.target.root_guid, commit=plan.system_commit, uid=uid, user=user,
                        desktop=current.readlink().as_posix(), gate=media.sha(Path(trial.__file__)))
            if self.previous:
                require(plan.previous == self.previous["token"], "Review the previous repair again.")
                data.update(previous=plan.previous, previous_gate=self.previous.get("gate"))
            if self.saved:
                data.update(recover=self.saved.request, desktop=self.saved.request["old_id"],
                            seed=self.saved.unique)
            require(not os.path.lexists(self.top / trial.home_slot(data)) and
                    not os.path.lexists(self.top / data["slot"]), "A previous repair is still present.")
            if self.previous:
                self.archive(self.previous)
        if new.phase == "restored" and data.get("new"):
            trial.exchange(self.top, data, "original")
            return
        trial.save(self.top, data | {"phase": new.phase})

    def stage(self, plan, part):
        print(json.dumps({"stage": part}), flush=True)
        self.inspect()
        state = trial.record(self.top)
        require(self.record() == Record(plan.token, part), "Resume the saved repair first.")
        root = self.top / state["slot"]
        if part == "root":
            if not os.path.lexists(root):
                require(not state.get("new"), "Reconnect the original restore point.")
                seed = self.saved.root if self.saved else self.top / "@"
                identity.run("btrfs", "subvolume", "snapshot", seed, root)
            _, unique, parent = identity.volume(root)
            require(parent == state.get("seed", state["old"]) and state.get("new", unique) == unique,
                    "The new system volume changed. Keep the original system.")
            trial.save(self.top, state | {"new": unique})
            # Nested snapshots stay with the original root. Snapper needs
            # a fresh subvolume in the candidate, never the old directory.
            snapshots = root / ".snapshots"
            if (self.top / "@/.snapshots").is_dir():
                if os.path.lexists(snapshots):
                    require(snapshots.resolve(strict=True) == snapshots and snapshots.is_dir(),
                            "Check the restore point directory before continuing.")
                    if snapshots.stat().st_ino != 256:
                        snapshots.rmdir()  # only the empty Btrfs snapshot stub
                if not snapshots.exists():
                    identity.run("btrfs", "subvolume", "create", snapshots)
                    snapshots.chmod(0o750)
                require(identity.volume(snapshots)[1] != identity.volume(self.top / "@/.snapshots")[1],
                        "The previous restore points must stay with the previous system.")
            media.check_destinations(root, self.files)
            self.inspect()
            copy_system(self.source, root, self.listing)
            identity.run("sync", "-f", root)
        elif part == "desktop":
            install_gate(root, state.get("previous_gate"))
            if self.change_release:
                transition.handoff(self.top, root, state, self.factory)
        elif part == "boot":
            boot.check_loader(identity.checked(self.esp, plan.target.machine_id + "/linux-cachyos/vmlinuz"))
        else:
            raise ValueError("Review the saved repair.")

    def verify(self, plan, part):
        self.inspect()
        root = self.top / boot.trial_name(plan.token)
        if part == "root":
            copy_system(self.source, root, self.listing, compare=True)
            if self.saved:
                require(checkpoint.root_record(root, "journal.json") ==
                        checkpoint.root_record(self.saved.root, "journal.json"), checkpoint.BAD)
                if plan.origin == "local":
                    return self.saved.unique
            return self.factory.digest
        if part == "desktop":
            require((root / "usr/local/lib/bros-keep-trial.py").read_bytes() == Path(trial.__file__).read_bytes(),
                    "Reconnect the installer and try the login check again.")
            if self.change_release:
                state = trial.record(self.top)
                transition.handoff(self.top, root, state, self.factory, verify=True)
                home = self.top / trial.home_slot(state)
                if self.saved:
                    desktop = checkpoint.desktop_record(home, state["user"], state["uid"])
                    require(identity.digest(desktop) == self.owner[3] and state["recover"] == self.saved.request,
                            checkpoint.BAD)
                else:
                    require(identity.generation(root, home, self.factory) == self.owner,
                            "The copied desktop changed. Start from the installer again.")
                return self.change_release.proof
            return identity.generation(root, self.top / "@home", self.factory)[3]
        require(part == "boot", "Check the saved repair.")
        state = trial.record(self.top)
        require(state["token"] == plan.token, "Review the saved repair again.")
        return boot.references(self.esp, plan.target.machine_id, plan.target.btrfs_uuid)

    def preserved(self, plan):
        root = self.top / boot.trial_name(plan.token)
        return identity.personal(root, identity.installed_packages(root))


def abandoned_mount(root, state):
    """Expose the retained trial home only from the original system."""
    require(trial.valid_uuid(state["fs"]) and type(state["home_number"]) is int
            and state["home_number"] >= 256 and trial.homes(root.parent, state) == "original"
            and identity.volume(root.parent / trial.home_slot(state))[:2] == (state["home_number"], state["new_home"]),
            "Check the saved trial home before restarting.")
    mount = root / "mnt/BrOSRecovered"
    if os.path.lexists(mount):
        require(trial.secure(mount).is_dir() and not any(mount.iterdir()), "Choose a different recovery location.")
    unit = trial.secure(root / "etc/systemd/system") / "mnt-BrOSRecovered.mount"
    contents = f"""[Unit]
Description=Files saved during the BrOS trial
[Mount]
What=/dev/disk/by-uuid/{state['fs']}
Where=/mnt/BrOSRecovered
Type=btrfs
Options=ro,nodev,nosuid,noexec,subvolid={state['home_number']}
""".encode()
    require(not os.path.lexists(unit) or trial.secure(unit).read_bytes() == contents,
            "Open the earlier recovery folder before trying again.")
    trial.write(unit, contents, 0o644)
    wants = unit.parent / "local-fs.target.wants"
    wants.mkdir(exist_ok=True)
    link = trial.secure(wants) / unit.name
    if not os.path.lexists(link):
        link.symlink_to("../" + unit.name)
        trial.sync(link.parent)
    require(link.is_symlink() and link.readlink() == Path("..") / unit.name, "Check the saved recovery folder.")


def return_notice(uid, token, *, paired=False):
    """Run once as the affected account after the previous system starts."""
    require(type(uid) is int and 1000 <= uid < 65534, "Use the original BrOS account to recover this system.")
    boot.trial_name(token)
    name = "bros-keep-return-" + token[:24]
    text = ("Files you saved during the repair are in /mnt/BrOSRecovered. Open your folder there."
            if paired else "The repaired system did not finish starting. You can keep using this desktop.")
    return name, f"""[Unit]
Description=Tell the owner BrOS returned to the previous system
After=user@{uid}.service
PartOf=user@{uid}.service
ConditionPathExists=!/var/lib/{name}/shown
StartLimitIntervalSec=300
StartLimitBurst=30
[Service]
Type=oneshot
User={uid}
StateDirectory={name}
Environment=DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/{uid}/bus
ExecStart=/usr/bin/notify-send --app-name=BrOS --urgency=critical --expire-time=0 "BrOS went back to your previous system" "{text}"
ExecStartPost=/usr/bin/touch /var/lib/{name}/shown
Restart=on-failure
RestartSec=5
NoNewPrivileges=yes
ProtectSystem=strict
""".encode()


def notice(root, uid, token, *, remove=False, state=None):
    paired = bool(state and state.get("new_home"))
    if paired:
        require(not remove and state["token"] == token and trial.uuid(root) == state["old"],
                "Reconnect the previous system.")
        abandoned_mount(root, state)
    name, payload = return_notice(uid, token, paired=paired)
    unit = name + ".service"
    base = trial.secure(root / "etc/systemd/system")
    wants = base / f"user@{uid}.service.wants"
    if not remove:
        wants.mkdir(exist_ok=True)
    if not os.path.lexists(wants) and remove:
        return
    trial.secure(wants)
    path, link = base / unit, wants / unit
    if os.path.lexists(path):
        require(trial.secure(path).is_file() and path.read_bytes() == payload, "Use the previous recovery stick.")
    if os.path.lexists(link):
        require(link.is_symlink() and link.readlink() == Path("..") / unit, "Use the previous recovery stick.")
    if remove:
        link.unlink(missing_ok=True)
        trial.sync(wants)
        path.unlink(missing_ok=True)
        trial.sync(base)
    else:
        trial.write(path, payload, 0o644)
        if not os.path.lexists(link):
            link.symlink_to("../" + unit)
        trial.sync(wants)
        trial.sync(base)
