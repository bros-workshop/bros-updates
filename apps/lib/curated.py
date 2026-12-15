"""Install a release-authorized add-only app closure in a private trial root."""

import hashlib
from pathlib import Path
import re
import stat
import tarfile

from fixed_release_adopter import inventory, shape
from fixed_release_alpm import QUESTION_CONFLICT, Transaction


OPTIONS = {
    "mangohud": frozenset(("mangohud", "lib32-mangohud")),
    "gamescope": frozenset(("gamescope",)),
}
SHA256 = re.compile(r"[a-f0-9]{64}")


def package_archive(objects, digest):
    if not isinstance(digest, str) or not SHA256.fullmatch(digest):
        raise ValueError("The curated app has an invalid package checksum.")
    archive = objects / (digest + ".pkg.tar.zst")
    info = archive.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != objects.stat().st_uid or info.st_mode & 0o022:
        raise ValueError("The curated app archive is outside protected storage.")
    with archive.open("rb") as content:
        if hashlib.file_digest(content, "sha256").hexdigest() != digest:
            raise ValueError("The curated app archive differs from its release checksum.")
    return archive


def verify_archive(archive):
    # libalpm checks installed file conflicts. Also reject features that could
    # grant privilege or change the meaning of the file list before it does so.
    seen = set()
    with tarfile.open(archive, "r|zst") as source:
        for member in source:
            name = member.name.removeprefix("./").rstrip("/")
            if not name and member.isdir():
                continue
            if (name in seen or any(part in {"", ".", ".."} for part in name.split("/"))
                    or member.mode & 0o6000 or not (member.isfile() or member.isdir() or member.issym())
                    or any(key.endswith("security.capability") for key in member.pax_headers)):
                raise ValueError(f"Unsupported path or privileges in curated package: {member.name}")
            seen.add(name)


class CuratedTransaction(Transaction):
    def check_paths(self, package, *, incoming, archive=None, retiring=False):
        return super().check_paths(package, incoming=incoming, archive=archive,
                                   retiring=retiring, allow_lib32=True)

    def answer(self, _, question):
        request = question.contents
        request.answer = 0
        if request.type == QUESTION_CONFLICT:
            conflict = request.conflict.contents
            for candidate in (conflict.first, conflict.second):
                self.blocked_conflicts.add(self.row(candidate)["name"])


def install_in_trial(root, app, closure, objects):
    """Apply archives authorized by the signed release to an unmanaged snapshot clone.

    The caller owns the release lock, performs the checkpoint and must discard
    any trial root on failure. No installed base root or ESP is modified here.
    """
    if app not in OPTIONS:
        raise ValueError("This is not a curated native app.")
    root = root.resolve(strict=True)
    database = root / "var/lib/pacman"
    live_database = Path("/var/lib/pacman")
    if (root == Path("/") or root.samefile("/")
            or database.resolve(strict=True) != database
            or (live_database.exists() and database.samefile(live_database))):
        raise ValueError("Curated packages require a separate trial root and package database.")
    objects = objects.resolve(strict=True)
    if not isinstance(closure, list):
        raise ValueError("The release has no curated package closure.")
    for row in closure:
        shape(row, ("name", "version", "arch", "sha256"), "curated package")
    expected = inventory([{key: row[key] for key in ("name", "version", "arch")} for row in closure])
    if not OPTIONS[app] <= expected.keys():
        raise ValueError("The curated app is missing required packages for this release.")

    with CuratedTransaction(root, database, database / "bros-do-over.log") as tx:
        before = inventory(tx.installed())
        changed = {name for name in before.keys() & expected.keys() if before[name] != expected[name]}
        if changed:
            names = ", ".join(sorted(changed))
            raise ValueError(f"This app would change installed packages: {names}. BrOS left them alone.")
        additions_expected = {name: identity for name, identity in expected.items() if name not in before}
        if not additions_expected:
            return {}
        payloads = []
        for record in closure:
            if record["name"] in before:
                continue
            archive = package_archive(objects, record["sha256"])
            verify_archive(archive)
            payloads.append((archive, {**record, "compatibility_archive": True}))
        additions, removals = tx.prepare_batch(payloads, [])
        if removals or inventory(additions) != additions_expected:
            raise ValueError("The curated app's dependency plan differs from its release authorization.")
        tx.apply()
        if inventory(tx.installed_from_disk()) != before | additions_expected:
            raise ValueError("The trial package inventory differs from the installed release and app plan.")
    return additions_expected
