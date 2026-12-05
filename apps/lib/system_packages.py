#!/usr/bin/python3 -IB
"""Native app boundary. Only a release-provisioned app repository is eligible."""
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

# This file and the two core bindings are installed together in a root-owned
# directory. Isolated Python deliberately excludes the caller's import paths.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixed_release_alpm import (
    FROZEN_SIGLEVEL, I, Link, NOHOOKS, NOSCRIPTLET, P, QuestionCallback, S, Transaction, linked,
)

DB = Path("/var/lib/pacman")
RELEASE = Path("/etc/hyprbro/apps-snapshot.json")
RECEIPTS = Path("/var/lib/hyprbro/apps")
NAME = re.compile(r"[a-zA-Z0-9@_+.][a-zA-Z0-9@_+.-]*")
REPO = re.compile(r"bros-apps-[a-z0-9-]+")
INSTALL_ONLY = 1 << 2
NATIVE_APPS_ENABLED = False


def snapshot():
    if not RELEASE.exists():
        return None, {}
    if RELEASE.is_symlink() or RELEASE.stat().st_uid != 0 or RELEASE.stat().st_mode & 0o022:
        raise ValueError("Unsafe app repository configuration.")
    raw = RELEASE.read_bytes()
    repos = json.loads(raw)
    if not isinstance(repos, dict) or not repos:
        raise ValueError("Invalid app repository configuration.")
    for name, server in repos.items():
        if not REPO.fullmatch(name) or not isinstance(server, str) or not server.startswith(("https://", "file:///")):
            raise ValueError("Invalid app repository configuration.")
    return hashlib.sha256(raw).hexdigest(), repos


def fingerprint(db, row):
    desc = db / "local" / f"{row['name']}-{row['version']}" / "desc"
    info = desc.stat()
    return [row["version"], info.st_dev, info.st_ino, info.st_ctime_ns]


class AppTransaction(Transaction):
    def __init__(self, db, *, root=Path("/"), repos=None, log=Path("/var/log/pacman.log"), cache=None):
        super().__init__(root, db, log)
        self.repos = repos or {}
        self.cache = cache or Path("/var/cache/pacman/pkg")
        library = C.CDLL("/usr/lib/libalpm.so.16")
        for name, result, args in (
            ("db_get_pkg", P, (P, S)), ("db_add_server", I, (P, S)),
            ("db_set_usage", I, (P, I)), ("pkg_get_desc", S, (P,)),
            ("remove_pkg", I, (P, P)),
        ):
            operation = getattr(library, f"alpm_{name}")
            operation.restype, operation.argtypes = result, args
            setattr(self, name, operation)

    def open_handle(self):
        error = I()
        self.handle = self.initialize(bytes(self.root), bytes(self.db), C.byref(error))
        if not self.handle:
            raise ValueError(self.strerror(error.value).decode())

    def __enter__(self):
        self.open_handle()
        try:
            self.checked(self.option_add_architecture, b"x86_64")
            self.checked(self.option_add_cachedir, bytes(self.cache))
            self.checked(self.option_set_logfile, bytes(self.logfile))
            self.checked(self.option_set_checkspace, 1)
            self.callback = QuestionCallback(self.answer)
            self.checked(self.option_set_questioncb, self.callback, None)
            self.sources = self.register_sources(self.repos)
            self.checked(self.trans_init, NOHOOKS | NOSCRIPTLET)
        except BaseException:
            self.release(self.handle)
            raise
        return self

    def answer(self, _, question):
        # No removal, replacement, signature exception, or policy override.
        question.contents.answer = 0

    def register_sources(self, repos):
        sources = []
        for name, server in repos.items():
            database = self.register_syncdb(self.handle, name.encode(), FROZEN_SIGLEVEL)
            if not database:
                raise ValueError(self.strerror(self.errno(self.handle)).decode())
            if self.db_set_usage(database, INSTALL_ONLY) or self.db_add_server(database, server.encode()):
                raise ValueError("Could not configure an app repository.")
            sources.append(database)
        return sources

    def candidate(self, sources, name):
        for source in sources:
            if not self.db_get_pkgcache(source):
                raise ValueError("App repository metadata is unavailable.")
            if package := self.db_get_pkg(source, name.encode()):
                return package
        return None

    def peek(self, repos, name):
        self.open_handle()
        try:
            sources = self.register_sources(repos)
            local = self.get_localdb(self.handle)
            if not self.db_get_pkg(local, name.encode()) and (package := self.candidate(sources, name)):
                return self.app_row(package, False)
        finally:
            self.release(self.handle)
        return None

    def app_row(self, package, installed):
        name = self.pkg_get_name(package).decode()
        description = (self.pkg_get_desc(package) or b"").decode(errors="replace")
        return app_row(name, description, installed)

    def plan(self, name, package, local, *, removing):
        self.checked(self.remove_pkg if removing else self.add_pkg, package)
        self.checked(self.trans_prepare, C.byref(Link()))
        additions = [self.pkg_get_name(pkg).decode() for pkg in linked(self.trans_get_add(self.handle))]
        removals = [self.pkg_get_name(pkg).decode() for pkg in linked(self.trans_get_remove(self.handle))]
        return safe_plan(name, additions, removals,
                         lambda target: self.db_get_pkg(local, target.encode()), removing=removing)


def safe_plan(name, additions, removals, installed, *, removing):
    if removing:
        return not additions and removals == [name]
    return not removals and name in additions and not any(installed(target) for target in additions)


def app_row(name, description, installed):
    return {"name": name, "description": " ".join(description.split()), "id": name,
            "ref": name, "branch": "", "scope": "native", "source": "BrOS repository", "installed": installed}


def receipt_live(record):
    try:
        return record["identity"] == fingerprint(DB, record)
    except (FileNotFoundError, KeyError):
        return False


def receipts():
    for path in sorted(RECEIPTS.glob("*.json")):
        record = json.loads(path.read_bytes())
        if receipt_live(record):
            yield record


def write_receipt(path, record):
    with tempfile.NamedTemporaryFile(dir=RECEIPTS, delete=False) as file:
        temp = Path(file.name)
        try:
            file.write(json.dumps(record).encode())
            file.flush()
            os.fchmod(file.fileno(), 0o644)
            os.fsync(file.fileno())
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def verify_db_path():
    policy = subprocess.run(["/usr/bin/pacman-conf", "--verbose", "RootDir", "DBPath"], check=True, capture_output=True,
                            env={"PATH": "/usr/bin", "LC_ALL": "C"}, text=True, timeout=10)
    by_name = dict(line.split(" = ", 1) for line in policy.stdout.splitlines())
    if set(by_name) != {"RootDir", "DBPath"} or Path(by_name["RootDir"]) != Path("/") or Path(by_name["DBPath"]) != DB:
        raise ValueError("Unsupported system package database path.")


def mutate(action, name):
    if os.geteuid() != 0:
        return 4
    generation, repos = snapshot()
    if not repos:
        return 4
    verify_db_path()
    with AppTransaction(DB, repos=repos if action == "add" else {}) as tx:
        # Recheck configuration and read package state under db.lck.
        verify_db_path()
        if snapshot()[0] != generation:
            return 4
        local = tx.get_localdb(tx.handle)
        old = tx.db_get_pkg(local, name.encode())
        path = RECEIPTS / f"{name}.json"
        if action == "remove":
            if not old or not path.is_file():
                return 4
            record = json.loads(path.read_bytes())
            if record["snapshot"] != generation or not receipt_live(record):
                return 4
            package = old
        else:
            if old:
                return 4
            package = tx.candidate(tx.sources, name)
            if not package:
                return 4
        removing = action == "remove"
        if not tx.plan(name, package, local, removing=removing):
            return 4
        if not removing:
            RECEIPTS.mkdir(mode=0o755, exist_ok=True)
            row = {**tx.row(package), "description": tx.app_row(package, False)["description"]}
        print("Removing the app package…" if removing else "Downloading and installing the app package…", flush=True)
        tx.apply()
        if removing:
            path.unlink()
        else:
            write_receipt(path, {**row, "identity": fingerprint(DB, row), "snapshot": generation})
    return 0


def main(action, name=""):
    if not NATIVE_APPS_ENABLED:
        return 4
    if action == "list" and not name:
        for row in receipts():
            print(json.dumps(app_row(row["name"], row["description"], True)))
        return 0
    if action == "find":
        name = "-".join(name.lower().split())
        if not NAME.fullmatch(name):
            return 0
        _, repos = snapshot()
        if repos and (row := AppTransaction(DB).peek(repos, name)):
            print(json.dumps(row))
        return 0
    if action in {"add", "remove"} and NAME.fullmatch(name):
        return mutate(action, name)
    return 4


if __name__ == "__main__":
    try:
        sys.exit(main(*sys.argv[1:]) if 1 <= len(sys.argv[1:]) <= 2 else 4)
    except (OSError, ValueError, subprocess.SubprocessError):
        sys.exit(4 if sys.argv[1:2] in (["add"], ["remove"]) else 1)
