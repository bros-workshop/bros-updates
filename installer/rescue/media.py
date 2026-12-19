"""Read only the factory artifacts used by Keep my files, from the live ISO."""
from dataclasses import dataclass, replace
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from .worker import require


@dataclass(frozen=True)
class Payload:
    tag_object: str
    files: dict
    keep_boot: bool = True

    @property
    def proof(self):
        return {name: digest for name, (_, digest) in self.files.items()}

    @property
    def size(self):
        return sum(path.stat().st_size for path, _ in self.files.values())


@dataclass(frozen=True)
class Factory:
    commit: str
    version: str
    sequence: int
    digest: str
    packages: dict
    minimum: int | None = None
    payload: Payload | None = None
    startup_packages: tuple = ()


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_payload(media, commit, version, manifest, lock_bytes):
    pin = manifest["lock"]
    require(manifest.get("root_hooks") is True and type(manifest["sequence"]) is int
            and manifest["sequence"] > 0 and len(lock_bytes) == pin["size"]
            and hashlib.sha256(lock_bytes).hexdigest() == pin["sha256"],
            "The package list changed. Start from another BrOS stick.")
    lock = json.loads(lock_bytes)
    for name, key in (("target-packages.txt", "stage_inventory_sha256"), ("install-root.sfs", "stage_image_sha256")):
        path = media / name
        require(stat.S_ISREG(path.lstat().st_mode) and path.stat().st_dev == media.stat().st_dev
                and sha(path) == lock[key], "The system on this stick is damaged. Use another BrOS stick.")
    packages = {}
    for line in (media / "target-packages.txt").read_text().splitlines():
        name, release = line.split()
        require(re.fullmatch(r"[A-Za-z0-9@._+-]+", name) and "/" not in release and name not in packages,
                "Use a BrOS stick with a complete package list.")
        packages[name] = release
    require({"systemd", "bash", "linux-cachyos", "glibc"} <= packages.keys(),
            "Use a full BrOS installer stick.")
    # A successor can include a kernel update beyond the sealed image.
    # Check the signed package lock too, before staging a read-only EFI trial.
    startup = tuple(sorted((row["name"], row["version"]) for row in lock.get("packages", {}).values()
                           if row["name"].startswith(("linux-", "limine", "bros-limine", "mkinitcpio"))))
    return Factory(commit, version, manifest["sequence"], lock["stage_image_sha256"], packages,
                   startup_packages=startup)


def read(media: Path, work: Path):
    # candidate verifies the SSH tag, exact commit, bundled signer, revision
    # and first-boot script. Never execute programs from the mounted target.
    import house_packages as house
    from .fixed_release_trust import ANCHOR
    anchor = media / "erase/update-allowed-signers"
    require(anchor.read_bytes() == ANCHOR.encode(), "Start from an official BrOS installer stick.")
    with house.candidate(media, work, anchor) as verified:
        require(verified is not None, "Use a signed BrOS installer stick.")
        git, _, version, commit, tag_object = verified
        policy = json.loads(house.signed_blob(git, commit, house.MANIFEST, 65536))
        lock = house.signed_blob(git, commit, "core/update/fixed-release-data/lock.json", 8 << 20)
        factory = verify_payload(media, commit, version, policy, lock)
        if not policy.get("minimum_base"):
            return factory
        pin = house.signed_blob(git, commit, "showoff/assets.release", 4096).decode()
        lines = [row for row in pin.splitlines() if row.strip() and not row.startswith("#")]
        match = re.fullmatch(r"([a-f0-9]{64})  ([1-9][0-9]*)  \S+/showoff-assets-([a-f0-9]{12})\.tar",
                             lines[0]) if len(lines) == 1 else None
        assets = media / "erase/showoff-assets.tar"
        require(match and match[1][:12] == match[3] and stat.S_ISREG(assets.lstat().st_mode)
                and int(match[2]) == assets.stat().st_size and sha(assets) == match[1],
                "Use a complete stick with the desktop files for this release.")
        bundle = media / "hyprbro.bundle"
        require(stat.S_ISREG(bundle.lstat().st_mode), "Use an original BrOS stick.")
        files = {"release.bundle": (bundle, sha(bundle)), "showoff-assets.tar": (assets, match[1])}
        for name in ("advance.py", "fixed_release_trust.py"):
            path = Path(__file__).with_name(name)
            files[name] = (path, sha(path))
        apply = house.signed_blob(git, commit, "core/lib/fixed_release_apply.py", 1 << 20)
        keep_boot = b"BROS_RESCUE_KEEP_BOOT" in apply and b"keep_boot=False" in apply
        return replace(factory, minimum=policy["minimum_base"], payload=Payload(tag_object, files, keep_boot))


def file_list(path):
    require(path.resolve(strict=True) == path and stat.S_ISREG(path.lstat().st_mode),
            "The system package records changed. Choose an earlier restore point.")
    lines = path.read_text().splitlines()
    if not lines:  # A metapackage may contain no files.
        return set()
    require(lines[0] == "%FILES%", "Use a stick with complete system package records.")
    return set(lines[1:lines.index("") if "" in lines else len(lines)])


def replacement_files(source, root, installed, packages):
    """Use ownership lists from the sealed image, never paths from the target."""
    result = set()
    for package, version in sorted(packages.items()):
        if installed.get(package) != version:
            continue
        folder = package + "-" + version.split(":")[-1]
        listing = source / "var/lib/pacman/local" / folder / "files"
        if not listing.is_file() and ":" in version:
            listing = listing.parent.with_name(package + "-" + version) / "files"
        sealed = file_list(listing)
        owned = file_list(root / listing.relative_to(source))
        for line in sorted(sealed):
            if not line.startswith("usr/") or line.endswith("/") or line.startswith("usr/local/"):
                continue
            require(line in owned and line not in result,
                    "The installed app records disagree with this stick. Choose an earlier restore point.")
            path = source / line
            require(not set(line.split("/")) & {"", ".", ".."} and path.parent.resolve(strict=True) == path.parent,
                    "This system package has an unexpected path. Use another stick.")
            mode = path.lstat().st_mode
            require(stat.S_ISREG(mode) or stat.S_ISLNK(mode), "This package contains an unsupported file.")
            result.add(line)
    require({"usr/bin/bash", "usr/lib/systemd/systemd"} <= result,
            "Use the BrOS stick for this installed system version.")
    return sorted(result)


def check_destinations(root, files):
    """A staged root may still contain local links or nested mounts."""
    device = root.stat().st_dev
    seen = set()
    for relative in files:
        require(relative.startswith("usr/") and not relative.startswith("usr/local/")
                and not set(relative.split("/")) & {"", ".", ".."}, "Unexpected system file.")
        path = root / relative
        if path.parent not in seen:
            require(path.parent.resolve() == path.parent, "A system folder points outside the new system.")
            parent = path.parent
            while not parent.exists():
                parent = parent.parent
            require(parent.stat().st_dev == device, "A system folder belongs to another volume.")
            seen.add(path.parent)
        if os.path.lexists(path):
            mode = path.lstat().st_mode
            require(stat.S_ISREG(mode) or stat.S_ISLNK(mode), "A system file has changed type.")
