"""Use real local and frozen libalpm metadata to test compatible replacements."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import base64
from functools import partial
import hashlib
import io
from pathlib import Path
from runpy import run_path
import shutil
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))
from fixed_release import (FORMAT, PROFILE_FORMAT, REVISION, compatible_replacements, digest,
                           match_profile, profile_name, profiles)
from fixed_release_adopter import ProfileMismatch, inventory
from fixed_release_alpm import BlockedDependencies, GREETER_DEFAULTS, Transaction
from fixed_release_apply import apply, record
from fixed_release_recovery import protect, read, recover, tree

TOOLS = run_path(str(CORE / "tools/fixed-release-stage.py"))
TAG = "v2026.12.1"
STOCK = "test-library"
PROVIDER = "test-library-compat"
LOCKED = "2:1.5-2"
PROVIDED = "2:1.5-3"


def desc(fields):
    return "".join(f"%{key}%\n" + "\n".join(values) + "\n\n" for key, values in fields.items() if values).encode()


def identity_fields(name, version, arch):
    return {"NAME": [name], "VERSION": [version], "ARCH": [arch]}


def locked_row(name, version="1-1"):
    raw = b"fixture signature bytes"
    return {
        "name": name, "version": version, "arch": "x86_64", "origin": "core", "size": 1,
        "sha256": hashlib.sha256(name.encode()).hexdigest(), "filename": f"{name}-{version}-x86_64.pkg.tar.zst",
        "signature": {"base64": base64.b64encode(raw).decode(), "sha256": hashlib.sha256(raw).hexdigest()},
    }


class CompatibleReplacements(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir="/run/fixed-test")
        self.addCleanup(scratch.cleanup)
        self.world = Path(scratch.name)
        self.root = self.world / "root"
        self.db = self.root / "var/lib/pacman"
        self.local = self.db / "local"
        self.local.mkdir(parents=True)
        (self.local / "ALPM_DB_VERSION").write_text("9\n")
        (self.db / "sync").mkdir()
        (self.root / "etc").mkdir()
        self.config = self.root / "etc/pacman.conf"
        self.config.write_text("[options]\n")
        self.state = self.world / "state"
        self.state.mkdir(mode=0o700)
        self.repos = self.world / "repos"
        self.repos.mkdir()
        self.stage = self.world / "stage"
        self.stage.mkdir()
        (self.stage / "release.bundle").touch()
        self.snapshot = self.world / "snapshot"
        self.shell = self.install("noctalia", "5.6.0-1", path="usr/bin/noctalia")
        self.authorized = {
            "channel": "stable", "tag": TAG, "sequence": 2, "commit": "1" * 40, "selected": [],
            "recovery": "a" * 64, "pacman_conf_sha256": digest(self.config),
        }
        record(self.state / "pending.json", self.authorized)
        record(self.state / "policy.json", {"minimum_sequence": 1})
        record(self.state / "recovery-plan.json", {
            "snapshot": "12", "uid": 1000, "predecessor": "2" * 40, "recovery": self.authorized["recovery"],
        })

    def install(self, name, version="1-1", *, arch="x86_64", path=None, **metadata):
        local = self.local / f"{name}-{version}"
        local.mkdir()
        (local / "desc").write_bytes(desc(identity_fields(name, version, arch) | metadata))
        path = path or f"usr/lib/{name}.so"
        (local / "files").write_bytes(desc({"FILES": [path]}))
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(name)
        return target

    def lock(self):
        rows = {name: locked_row(name, version) for name, version in
                (("noctalia", "5.6.0-1"), (STOCK, LOCKED))}
        return {
            "format": "bros-fixed-release-oz5-v1", "revision": REVISION, "preserve": {},
            "replacement": {"remove": "noctalia", "add": "bros-qoopa"},
            "groups": {"base": {name: row["sha256"] for name, row in rows.items()},
                       "nvidia": {}, "steam": {}, "welcome": {}},
            "packages": {row["sha256"]: row for row in rows.values()},
        }

    def generation(self, dependency, *, stock_metadata=None):
        lock = self.lock()
        lock_path = self.stage / "lock.json"
        record(lock_path, lock)
        version = "6.0-1"
        payload = self.stage / "bros-qoopa.pkg.tar.zst"
        pkginfo = (f"pkgname = bros-qoopa\npkgver = {version}\narch = x86_64\n"
                   f"provides = noctalia={version}\nconflict = noctalia\nreplaces = noctalia\n"
                   f"depend = {dependency}\n")
        with tarfile.open(payload, "w:zst") as archive:
            for name, contents in ((".PKGINFO", pkginfo), ("usr/bin/noctalia", "new shell")):
                data = contents.encode()
                entry = tarfile.TarInfo(name)
                entry.size = len(data)
                archive.addfile(entry, io.BytesIO(data))
        qoopa = {"name": "bros-qoopa", "version": version, "arch": "x86_64"} | TOOLS["pin"](payload)
        metadata = {"PROVIDES": [f"noctalia={version}"], "CONFLICTS": ["noctalia"],
                    "REPLACES": ["noctalia"], "DEPENDS": [dependency]}
        signed = qoopa | {"filename": f"bros-qoopa-{version}-x86_64.pkg.tar.zst"}
        self.write_database("bros", signed, metadata)
        stock = lock["packages"][lock["groups"]["base"][STOCK]]
        self.write_database("core", stock, {"PGPSIG": [stock["signature"]["base64"]]} | (stock_metadata or {}))
        return {
            "format": FORMAT, "sequence": 2, "revision": REVISION, "selected": [], "root_hooks": True,
            "lock": TOOLS["pin"](lock_path), "qoopa": qoopa,
            "databases": {origin: TOOLS["pin"](self.stage / f"{origin}.db") | {"cache": []}
                          for origin in ("bros", "core")},
        }

    def write_database(self, origin, row, metadata):
        fields = identity_fields(row["name"], row["version"], row["arch"])
        fields.update({"FILENAME": [row["filename"]], "CSIZE": [str(row["size"])], "SHA256SUM": [row["sha256"]]})
        TOOLS["write_db"](self.stage / f"{origin}.db", {f"{row['name']}-{row['version']}": desc(fields | metadata)})

    def update(self, manifest):
        protection = partial(protect, snapshot=lambda *_: self.snapshot, retain=lambda _: None)
        with (patch("fixed_release_apply.authenticate", return_value=(manifest, "3" * 64)),
              patch("fixed_release_apply.original_policy", return_value=self.config.read_bytes()),
              patch("fixed_release_apply.desktop_projection", return_value={}),
              patch("fixed_release_apply.signed_app_routes", return_value=None)):
            apply(self.stage, root=self.root, state=self.state, repos=self.repos, protect=protection)
        return read(self.state / "journal.json")

    def assert_refused(self, manifest, error, detail):
        before = tree(self.root)
        with self.assertRaisesRegex(error, detail):
            self.update(manifest)
        self.assertEqual(tree(self.root), before)
        self.assertFalse((self.state / "journal.json").exists())

    def test_toolkit_requires_exact_rollback_and_qt_pins(self):
        version = "6.12.1-1"
        modules = ["qt6-base", "qt6-declarative", "qt6-svg", "qt6-wayland"]
        abi = dict.fromkeys(modules + ["qt6-shadertools"], version)
        lock = self.lock()
        for module in abi:
            row = locked_row(module, version)
            group = "welcome" if module == "qt6-wayland" else "base"
            lock["groups"][group][module] = row["sha256"]
            lock["packages"][row["sha256"]] = row
        lock["groups"]["welcome"]["quickshell"] = "a" * 64
        receipt = {"stock": {"sha256": "a" * 64}, "abi": abi}
        fields = {"depend": [f"{m}={version}" for m in modules], "replaces": ["quickshell"],
                  "makedepend": [f"qt6-shadertools={version}"]}
        check = partial(TOOLS["check_toolkit"], lock, "bros-quickshell")
        check(receipt, fields)
        with self.assertRaisesRegex(ValueError, "rollback"):
            check(receipt | {"stock": {}}, fields)
        with self.assertRaisesRegex(ValueError, "replace"):
            check(receipt, fields | {"replaces": []})
        with self.assertRaisesRegex(ValueError, "qt6-base"):
            check(receipt | {"abi": abi | {"qt6-base": "6.12.0-2"}}, fields)
        with self.assertRaisesRegex(ValueError, "qt6-wayland"):
            check(receipt, fields | {"depend": fields["depend"][:-1]})

    def test_welcome_quickshell_swap_and_offline_undo(self):
        version = "0.3.2-1"
        name = "bros-quickshell"
        self.install(STOCK, LOCKED)
        binary = self.install("quickshell", version, path="usr/bin/quickshell")
        alias = binary.with_name("qs")
        alias.symlink_to("/usr/bin/quickshell")
        (self.local / f"quickshell-{version}/files").write_bytes(
            desc({"FILES": ["usr/bin/qs", "usr/bin/quickshell"]}))
        shutil.copytree(self.root, self.snapshot, symlinks=True)
        before = tree(self.local)
        manifest = self.generation(f"quickshell={version}")
        lock = self.lock()
        stock = locked_row("quickshell", version)
        lock["groups"]["welcome"]["quickshell"] = stock["sha256"]
        lock["packages"][stock["sha256"]] = stock
        record(self.stage / "lock.json", lock)
        manifest["lock"] = TOOLS["pin"](self.stage / "lock.json")
        manifest["selected"] = self.authorized["selected"] = ["welcome"]
        record(self.state / "pending.json", self.authorized)

        archive = self.world / f"{name}-{version}-x86_64.pkg.tar.zst"
        info = (f"pkgname = {name}\npkgver = {version}\narch = x86_64\n"
                f"provides = quickshell={version}\nconflict = quickshell\nreplaces = quickshell\n")
        with tarfile.open(archive, "w:zst") as package:
            for path, contents in ((".PKGINFO", info), ("usr/bin/quickshell", name)):
                entry = tarfile.TarInfo(path)
                entry.size = len(contents)
                package.addfile(entry, io.BytesIO(contents.encode()))
            link = tarfile.TarInfo("usr/bin/qs")
            link.type = tarfile.SYMTYPE
            link.linkname = "/usr/bin/quickshell"
            package.addfile(link)
        row = dict(name=name, version=version, arch="x86_64", origin="bros",
                   filename=archive.name, **TOOLS["pin"](archive))
        manifest["house_packages"] = {"quickshell": {
            "package": row, "source": dict(name="source.tar.gz", sha256="b"*64, size=1),
            "fork_commit": "c"*40, "builder_sha256": "d"*64, "source_date_epoch": 1}}
        db = self.stage / "bros.db"
        with tarfile.open(db) as records:
            rows = {m.name.split("/")[-2]: records.extractfile(m).read() for m in records if m.isfile()}
        rows[f"{name}-{version}"] = TOOLS["package_desc"](row, TOOLS["payload_metadata"](archive, house=True))
        db.unlink()
        TOOLS["write_db"](db, rows)
        manifest["databases"]["bros"] = TOOLS["pin"](db) | {"cache": []}
        with patch("fixed_release_apply.write_blob", return_value=archive):
            journal = self.update(manifest)
        self.assertEqual(journal["house_packages"], {name: row["sha256"]})
        self.assertNotIn("quickshell", inventory(journal["after"]))
        self.assertEqual(binary.read_text(), name)
        self.assertTrue(recover("12", 1000, root=self.root, state=self.state,
                                snapshot=lambda *_: self.snapshot, check_processes=lambda: None))
        self.assertEqual(tree(self.local), before)
        self.assertEqual(binary.read_text(), "quickshell")
        self.assertEqual(str(alias.readlink()), "/usr/bin/quickshell")

    def test_front_door_keeps_live_pam_and_x_scripts(self):
        # Exercise libalpm's actual cross-name backup behavior. An ordinary
        # replacement would move these local policies aside as .pacsave.
        self.install("sddm", "0.21.0-6", path="usr/bin/sddm")
        paths = sorted(GREETER_DEFAULTS)
        old = self.local / "sddm-0.21.0-6/files"
        old.write_bytes(desc({"FILES": sorted(["usr/bin/sddm", *paths]),
                              "BACKUP": [path + "\t" + "0"*32 for path in paths]}))
        for path in paths:
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text("local policy")
        archive = self.world / "bros-sign-in-0.21.0-3-x86_64.pkg.tar.zst"
        pkginfo = ("pkgname = bros-sign-in\npkgver = 0.21.0-3\narch = x86_64\n"
                   "provides = sddm=0.21.0-6\nprovides = display-manager\nconflict = sddm\nreplaces = sddm\n"
                   + "".join(f"backup = {path}\n" for path in paths))
        with tarfile.open(archive, "w:zst") as package:
            for path in [".PKGINFO", "usr/bin/sddm", *paths]:
                data = pkginfo.encode() if path == ".PKGINFO" else b"stock"
                entry = tarfile.TarInfo(path)
                entry.size = len(data)
                package.addfile(entry, io.BytesIO(data))
        row = dict(name="bros-sign-in", version="0.21.0-3", arch="x86_64")
        with patch.dict(GREETER_DEFAULTS, dict.fromkeys(paths, hashlib.sha256(b"stock").hexdigest())):
            with Transaction(self.root, self.db, self.world / "log") as tx:
                self.assertEqual(tx.prepare_batch([(archive, row)], ["sddm"]), ([row], ["sddm"]))
                tx.apply()
        for path in paths:
            self.assertEqual((self.root / path).read_text(), "local policy")
            self.assertFalse((self.root / (path + ".pacsave")).exists())
            self.assertFalse((self.root / (path + ".pacnew")).exists())

    def test_loader_swap_to_house_limine_and_offline_undo(self):
        self.house_swap("limine", "12.11.1-1", "12.11.1-2", "bros-limine", "usr/share/limine/BOOTX64.EFI")

    def test_halfpipe_swap_and_modules_undo_together(self):
        modules = [f"usr/lib/bros-halfpipe/{'c'*40}/hypr-{component}.so" for component in
                   ("bruddy", "drip", "kickflip", "notices", "outline", "pacer", "showoff-mixer")]
        self.house_swap("hyprland", "0.57.2-2", "0.57.2-1", "bros-halfpipe", "usr/bin/Hyprland",
                        extra="provides = wayland-compositor\n", modules=modules)

    def house_swap(self, original, stock_version, version, name, path, *, extra="", modules=()):
        self.install(STOCK, LOCKED)
        binary = self.install(original, stock_version, path=path)
        shutil.copytree(self.root, self.snapshot, symlinks=True)
        before = tree(self.local)
        manifest = self.generation(STOCK)
        lock = self.lock()
        stock = locked_row(original, stock_version)
        lock["groups"]["base"][original] = stock["sha256"]
        lock["packages"][stock["sha256"]] = stock
        record(self.stage / "lock.json", lock)
        manifest["lock"] = TOOLS["pin"](self.stage / "lock.json")

        archive = self.world / f"{name}-{version}-x86_64.pkg.tar.zst"
        info = (f"pkgname = {name}\npkgver = {version}\narch = x86_64\n"
                f"provides = {original}={stock_version}\n{extra}conflict = {original}\nreplaces = {original}\n")
        with tarfile.open(archive, "w:zst") as package:
            for path, contents in ((".PKGINFO", info), (path, name), *((file, name) for file in modules)):
                entry = tarfile.TarInfo(path)
                entry.size = len(contents)
                package.addfile(entry, io.BytesIO(contents.encode()))
        row = dict(name=name, version=version, arch="x86_64", origin="bros",
                   filename=archive.name, **TOOLS["pin"](archive))
        declaration = {"package": row, "source": dict(name="source.tar.gz", sha256="b"*64, size=1),
                       "fork_commit": "c"*40, "builder_sha256": "d"*64, "source_date_epoch": 1}
        db = self.stage / "bros.db"
        with tarfile.open(db) as records:
            rows = {m.name.split("/")[-2]: records.extractfile(m).read() for m in records if m.isfile()}
        rows[f"{name}-{version}"] = TOOLS["package_desc"](row, TOOLS["payload_metadata"](archive, house=True))
        db.unlink()
        TOOLS["write_db"](db, rows)
        manifest["databases"]["bros"] = TOOLS["pin"](db) | {"cache": []}
        # Only the specific house package may replace this stock package.
        manifest["house_packages"] = {original: declaration | {"package": row | {"name": "bros-loader"}}}
        self.assert_refused(manifest, ValueError, "house package identity")
        manifest["house_packages"] = {original: declaration}
        with patch("fixed_release_apply.write_blob", return_value=archive):
            journal = self.update(manifest)
        self.assertEqual(journal["house_packages"], {name: row["sha256"]})
        self.assertIn(original, journal["removals"])
        self.assertNotIn(original, inventory(journal["after"]))
        self.assertEqual(binary.read_text(), name)
        for file in modules:
            self.assertEqual((self.root / file).read_text(), name)
        self.assertTrue(recover("12", 1000, root=self.root, state=self.state,
                                snapshot=lambda *_: self.snapshot, check_processes=lambda: None))
        self.assertEqual(tree(self.local), before)
        self.assertEqual(binary.read_text(), original)
        for file in modules:
            self.assertFalse((self.root / file).exists())

    def test_retained_replacement_and_conflicting_extra_through_undo(self):
        provider = self.install(PROVIDER, PROVIDES=[f"{STOCK}={PROVIDED}", "libfixture.so=1-64"],
                                REPLACES=[f"{STOCK}<2:1.6"])
        conflicting = self.install("extra", CONFLICTS=["bros-qoopa"])
        shutil.copytree(self.root, self.snapshot)
        before = tree(self.local)
        policy = self.config.read_bytes()
        journal = self.update(self.generation("libfixture.so=1-64"))
        self.assertEqual(journal["compatible_replacements"], {STOCK: PROVIDER})
        self.assertEqual(journal["carried_packages"], [PROVIDER])
        self.assertEqual(journal["set_aside_packages"], ["extra"])
        self.assertEqual(set(inventory(journal["after"])), {"bros-qoopa", PROVIDER})
        self.assertEqual(provider.read_text(), PROVIDER)
        self.assertFalse(conflicting.exists())
        self.assertTrue(recover("12", 1000, root=self.root, state=self.state,
                                snapshot=lambda *_: self.snapshot, check_processes=lambda: None))
        self.assertEqual(tree(self.local), before)
        self.assertEqual(self.config.read_bytes(), policy)
        self.assertEqual(self.shell.read_text(), "noctalia")
        self.assertEqual(provider.read_text(), PROVIDER)
        self.assertEqual(conflicting.read_text(), "extra")

    def test_stricter_actual_dependency_blocks_update(self):
        self.install(PROVIDER, PROVIDES=[f"{STOCK}={PROVIDED}", "libfixture.so=1-64"], REPLACES=[STOCK])
        self.assert_refused(self.generation("libfixture.so=2-64"), BlockedDependencies, "bros-qoopa")

    def test_older_virtual_version_cannot_cover_missing_locked_package(self):
        self.install(PROVIDER, "9:9-1", PROVIDES=[f"{STOCK}=1:99-9"], REPLACES=[STOCK])
        self.assert_refused(self.generation(STOCK), ValueError, f"{STOCK}: missing")

    def test_conflicting_provider_blocks_takeover(self):
        self.install(PROVIDER, PROVIDES=[f"{STOCK}={PROVIDED}"], REPLACES=[STOCK], CONFLICTS=["bros-qoopa"])
        self.assert_refused(self.generation(f"{STOCK}>={LOCKED}"), ValueError, "conflicting dependencies")

    def test_frozen_metadata_cannot_replace_retained_provider(self):
        self.install(PROVIDER, PROVIDES=[f"{STOCK}={PROVIDED}"], REPLACES=[STOCK])
        manifest = self.generation(f"{STOCK}>={LOCKED}", stock_metadata={"REPLACES": [PROVIDER]})
        self.assert_refused(manifest, ValueError, "unapproved system upgrade or replacement")

    def test_declarations_architecture_and_protected_names(self):
        locked = {}
        for name, arch, provides, replaces in (
            ("good", "x86_64", ["good=2:1.5-3"], ["good<2:1.6"]),
            ("wrong-arch", "any", ["wrong-arch=2:1.5-3"], ["wrong-arch"]),
            ("old", "x86_64", ["old=1:99-9"], ["old"]),
            ("wrong-range", "x86_64", ["wrong-range=2:1.5-3"], ["wrong-range<2:1.5-1"]),
            ("unversioned", "x86_64", ["unversioned"], ["unversioned"]),
            ("provides-only", "x86_64", ["provides-only=2:1.5-3"], []),
            ("replaces-only", "x86_64", [], ["replaces-only"]),
            ("glibc", "x86_64", ["glibc=2:1.5-3"], ["glibc"]),
            ("pacman", "x86_64", ["pacman=2:1.5-3"], ["pacman"]),
            ("lib32-nvidia-utils", "x86_64", ["lib32-nvidia-utils=2:1.5-3"], ["lib32-nvidia-utils"]),
            ("hyprland", "x86_64", ["hyprland=2:1.5-3"], ["hyprland"]),
        ):
            self.install(name + "-compat", "9:9-1", arch=arch, PROVIDES=provides, REPLACES=replaces)
            locked[name] = (LOCKED, "x86_64")
        self.install("canonical-compat", "9:9-1", PROVIDES=["canonical=2:1.5-3"], REPLACES=["canonical"])
        self.install("canonical", LOCKED)
        locked["canonical"] = (LOCKED, "x86_64")
        with Transaction(self.root, self.db, self.state / "alpm.log") as transaction:
            self.assertEqual(compatible_replacements(transaction, locked), {"good": "good-compat"})

    def test_legacy_zlib_sonames_are_bitness_specific(self):
        for name, abi in (("zlib", "1-64"), ("lib32-zlib", "1-32")):
            self.install(f"{name}-ng-compat", "2.3.3-2", PROVIDES=[name, f"libz.so={abi}"], REPLACES=[name])
        locked = dict.fromkeys(("zlib", "lib32-zlib"), ("1:1.4-1", "x86_64"))
        with Transaction(self.root, self.db, self.state / "alpm.log") as transaction:
            self.assertEqual(compatible_replacements(transaction, locked),
                             {name: f"{name}-ng-compat" for name in locked})
        wrong = self.local / "lib32-zlib-ng-compat-2.3.3-2" / "desc"
        wrong.write_bytes(wrong.read_bytes().replace(b"libz.so=1-32", b"libz.so=1-64"))
        with Transaction(self.root, self.db, self.state / "alpm.log") as transaction:
            self.assertEqual(compatible_replacements(transaction, locked), {"zlib": "zlib-ng-compat"})

    def test_profile_checks_its_locked_names_with_real_provides(self):
        self.install(PROVIDER, PROVIDES=[f"{STOCK}={PROVIDED}"], REPLACES=[STOCK])
        lock = self.lock()
        lock["groups"]["steam"][STOCK] = lock["groups"]["base"].pop(STOCK)
        for group in ("nvidia", "welcome"):
            row = locked_row(group)
            lock["groups"][group][group] = row["sha256"]
            lock["packages"][row["sha256"]] = row
        manifest = self.generation(f"{STOCK}>={LOCKED}")
        matrix = {key: value for key, value in manifest.items() if key not in {"databases", "selected"}}
        matrix.update(format=PROFILE_FORMAT, profiles={profile_name(groups): {} for groups in profiles()})
        with Transaction(self.root, self.db, self.state / "alpm.log") as transaction:
            actual = inventory(transaction.installed())
            self.assertEqual(match_profile(matrix, lock, REVISION, actual, transaction=transaction)["selected"],
                             ["steam"])
            del matrix["root_hooks"]
            with self.assertRaises(ProfileMismatch):
                match_profile(matrix, lock, REVISION, actual, transaction=transaction)


if __name__ == "__main__":
    unittest.main()
