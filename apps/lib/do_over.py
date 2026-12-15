"""Prepare the protected Do Over trial. Startup enrollment is a separate step."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from uuid import uuid4

from curated import OPTIONS, install_in_trial
from do_over_boot import trial_entry, trial_fstab
from fixed_release_adopter import SHA, load_json, match, shape
from fixed_release_apply import atomic, exclusive, owned, owned_tree, record
from fixed_release_recovery import DB, mount_points, read, root_hook_checkpoint, snapshot_tree
from fixed_release_trust import ANCHOR, authenticate_tag, copy_input, directory, write_blob
from release_durability import flush


ROOT = Path("/")
RELEASE_STATE = ROOT / "var/lib/bros-fixed-release"
STORE = ROOT / "var/lib/bros-do-over"
SNAPPER = ("/usr/bin/snapper", "--no-dbus", "-c", "root")
ENV = {"PATH": "/usr/bin", "LC_ALL": "C", "HOME": "/"}
NUMBER = re.compile(r"[1-9][0-9]*")
COMMIT = re.compile(r"[a-f0-9]{40}")
TRIAL_ID = re.compile(r"trial-[a-f0-9]{32}")
CATALOG = "apps/curated-packages.json"
CATALOG_LIMIT = 64 * 1024
PACKAGE_LIMIT = 64 * 1024**2


def command(*argv):
    return subprocess.check_output(argv, env=ENV, text=True, timeout=120).strip()


def mount_info(path):
    result = json.loads(command("/usr/bin/findmnt", "--json", "--list",
                                "--output=TARGET,FSTYPE,FSROOT,UUID", "--target", path))
    rows = result["filesystems"]
    if len(rows) != 1:
        raise ValueError(f"Could not identify the filesystem at {path}.")
    return rows[0]


def layout(store):
    root = mount_info(ROOT)
    if root["fstype"] != "btrfs" or not root["uuid"] or root["fsroot"] == "/":
        raise ValueError("Do Over needs the supported Btrfs root layout.")
    shared = mount_info(store)
    if (shared["target"] != str(store) or shared["fstype"] != "btrfs"
            or shared["uuid"] != root["uuid"] or shared["fsroot"] in ("/", root["fsroot"])
            or shared["fsroot"].startswith(root["fsroot"].rstrip("/") + "/")):
        raise ValueError("Do Over needs protected storage shared by both boot roots.")
    if mount_info(ROOT / "home")["target"] != "/home":
        raise ValueError("Do Over needs personal files on a separate home mount.")
    database = ROOT / DB
    if mount_info(database) != root or any(path.is_relative_to(database) for path in mount_points()):
        raise ValueError("Do Over cannot snapshot a separate package database on this layout.")
    if shutil.disk_usage(store).free < 2 * 1024**3:
        raise ValueError("Do Over needs more free storage before it can save a restore point.")
    return root["fsroot"], shared["fsroot"]


def checkpoint(app):
    number = command(*SNAPPER, "create", "--type", "single", "--read-only", "--print-number",
                     "--description", f"Do Over before {app}", "--userdata", "bros-apps=do-over")
    if not NUMBER.fullmatch(number):
        raise ValueError("Snapper did not return a restore point number.")
    evidence = json.loads(command(*SNAPPER, "--jsonout", "list", "--type", "single",
                                  "--columns", "number,user,active,default,cleanup,read-only,userdata"))
    rows = [row for row in evidence["root"] if row["number"] == int(number)]
    if (len(rows) != 1 or rows[0]["user"] != "root" or rows[0]["cleanup"] != ""
            or rows[0]["active"] or rows[0]["default"] or rows[0]["read-only"] is not True
            or rows[0]["userdata"] != {"bros-apps": "do-over"}):
        raise ValueError("Do Over could not verify the restore point's protection.")
    return number, snapshot_tree(ROOT, number)


def prepare_from_release(app, stage, *, store=STORE, release_state=RELEASE_STATE, anchor=ANCHOR):
    """Authenticate the installed release's curated catalog before opening its staging path."""
    if os.geteuid() != 0 or app not in OPTIONS:
        raise ValueError("This is not a curated native app.")
    store = owned(owned_tree(store), private=True)
    release_state = owned(owned_tree(release_state), private=True)
    active = read(release_state / "journal.json")
    authorization = active["authorization"]
    release = authorization["commit"]
    with directory(stage) as inputs, tempfile.TemporaryDirectory(prefix=".verify-", dir=store) as temp:
        private = Path(temp)
        authenticate_tag(private, inputs, authorization, anchor)
        catalog = load_json(write_blob(private, release, CATALOG, private / "catalog.json", CATALOG_LIMIT).read_bytes())
        shape(catalog, ("format", "apps"), "curated app catalog")
        if catalog["format"] != "bros-curated-apps-v1" or not isinstance(catalog["apps"], dict):
            raise ValueError("The signed release has no supported curated app catalog.")
        if set(catalog["apps"]) - OPTIONS.keys():
            raise ValueError("The signed release names an unknown curated app.")
        packages = catalog["apps"].get(app)
        if not isinstance(packages, list) or not packages:
            raise ValueError("This app is unavailable for the installed BrOS release.")
        objects = private / "objects"
        objects.mkdir(mode=0o700)
        closure = []
        for item in packages:
            shape(item, ("name", "version", "arch", "sha256", "size"), "curated archive")
            digest = item["sha256"]
            if not match(SHA, digest) or type(item["size"]) is not int or not 0 < item["size"] <= PACKAGE_LIMIT:
                raise ValueError("The release gave this curated archive an invalid identity or size.")
            filename = digest + ".pkg.tar.zst"
            copy_input(inputs, filename, objects / filename, limit=PACKAGE_LIMIT, sha256=digest, size=item["size"])
            closure.append({name: value for name, value in item.items() if name != "size"})
        return prepare(app, release, closure, objects, store=store, release_state=release_state)


def prepare(app, release, closure, objects, *, store=STORE, release_state=RELEASE_STATE):
    """Stage a release-authenticated closure without selecting a boot entry.

    Callers must already have verified the signed catalog and downloaded the
    exact closure to private storage. A later boot handoff owns activation or
    deletion of the trial. The active root is left running throughout.
    """
    if os.geteuid() != 0 or app not in OPTIONS or not COMMIT.fullmatch(release):
        raise ValueError("Do Over needs an authorized native option from the installed release.")
    store = owned(owned_tree(store), private=True)
    release_state = owned(owned_tree(release_state), private=True)
    with exclusive(release_state):
        active = read(release_state / "journal.json")
        if (active["authorization"]["commit"] != release or active.get("phase") != "active"
                or (release_state / "promotion.json").exists()):
            raise ValueError("Finish the current BrOS update before preparing this app.")
        base_root, shared_root = layout(store)
        if (store / "pending.json").exists():
            raise ValueError("Finish the current Do Over trial before preparing another app.")
        token = uuid4().hex
        trial_dir = store / f"trial-{token}"
        trial_fsroot = shared_root.rstrip("/") + "/" + trial_dir.name
        base_entry, trial_config = trial_entry((ROOT / "boot/limine.conf").read_text(),
                                               os.uname().release, base_root, trial_fsroot)
        fstab = owned(ROOT / "etc/fstab", file=True)
        new_fstab = trial_fstab(fstab.read_text(), base_root, trial_fsroot)
        snapshot, protected_root = checkpoint(app)
        receipt = {
            "version": 1,
            "release": release,
            "app": app,
            "base_root": base_root,
            "base_snapshot": snapshot,
            "base_entry": base_entry,
            "trial_root": trial_fsroot,
            "trial_config": trial_config,
            "phase": "checkpointed",
        }
        # Leave a recoverable witness before the package transaction can start.
        pending = store / "pending.json"
        record(pending, receipt)
        backup = store / f"boot-{token}"
        backup.mkdir(mode=0o700)
        receipt["boot"] = root_hook_checkpoint(ROOT, backup, protected_root)
        record(pending, receipt)
        command("/usr/bin/btrfs", "subvolume", "snapshot", protected_root, trial_dir)
        atomic(owned(trial_dir / "etc/fstab", file=True), new_fstab.encode(), fstab.stat().st_mode & 0o777)
        added = install_in_trial(trial_dir, app, closure, objects)
        flush(trial_dir)
        receipt.update(phase="staged", added=added)
        record(pending, receipt)
        return receipt


def discard_before_boot(*, store=STORE, release_state=RELEASE_STATE):
    """Cancel an interrupted or staged install before any trial boot."""
    if os.geteuid() != 0:
        raise ValueError("Do Over needs permission to remove the staged trial.")
    store = owned(owned_tree(store), private=True)
    release_state = owned(owned_tree(release_state), private=True)
    with exclusive(release_state):
        pending = store / "pending.json"
        if not pending.exists():
            return False
        receipt = read(pending)
        root, shared = layout(store)
        trial_name = receipt["trial_root"].removeprefix(shared.rstrip("/") + "/")
        if (receipt["phase"] not in {"checkpointed", "staged", "discarding"}
                or receipt["base_root"] != root or not TRIAL_ID.fullmatch(trial_name)):
            raise ValueError("The recorded trial may already have booted. Use Do Over recovery.")
        trial = store / trial_name
        record(pending, {**receipt, "phase": "discarding"})
        if trial.exists():
            owned(trial)
            if mount_info(trial)["target"] != str(store):
                raise ValueError("Do Over cannot discard a mounted trial root.")
            command("/usr/bin/btrfs", "subvolume", "delete", "--commit-after", trial)
        backup = store / trial_name.replace("trial-", "boot-", 1)
        if backup.exists():
            shutil.rmtree(owned(backup, private=True))
        pending.unlink()
        flush(store)
        return True
