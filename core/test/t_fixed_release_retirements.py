"""Exercise native retirements with libalpm inside the disposable test namespace."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from contextlib import nullcontext
from functools import partial
import hashlib
import io
import json
from pathlib import Path
from runpy import run_path
import shutil
import stat
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))
from fixed_release import (FACTORY_STAMPS, FORMAT, NATIVE_RETIREMENTS, PROFILE_FORMAT, REVISION, closure, digest,
                           match_profile, profiles, profile_name, select_manifest, verify_database)
from fixed_release_adopter import inventory
from fixed_release_alpm import HEADER_TREE, Transaction
from fixed_release_apply import apply, record
from fixed_release_recovery import protect, read, recover

TOOLS = run_path(str(CORE / "tools/fixed-release-stage.py"))
TAG = "v2026.12.1"
PARU_CONF = "etc/paru.conf"
HELLO_AUTOSTART = "etc/skel/.config/autostart/cachyos-hello.desktop"


class Retirements(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory(dir="/run/fixed-test")
        self.addCleanup(self.scratch.cleanup)
        self.world = Path(self.scratch.name)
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
        lock_rows = {name: self.stock_row(name) for name in NATIVE_RETIREMENTS | {"noctalia"}}
        self.lock = {
            "format": "bros-fixed-release-oz5-v1", "revision": REVISION, "preserve": {},
            "replacement": {"remove": "noctalia", "add": "bros-qoopa"},
            "groups": {"base": {name: row["sha256"] for name, row in lock_rows.items()},
                       "nvidia": {}, "steam": {}, "welcome": {}},
            "packages": {row["sha256"]: row for row in lock_rows.values()},
        }
        lock_file = self.stage / "lock.json"
        lock_file.write_text(json.dumps(self.lock))
        payload = self.stage / "bros-qoopa.pkg.tar.zst"
        self.fields = {"PROVIDES": ["noctalia=6.0-1"], "CONFLICTS": ["noctalia"], "REPLACES": ["noctalia"]}
        pkginfo = ("pkgname = bros-qoopa\npkgver = 6.0-1\narch = x86_64\n"
                   "provides = noctalia=6.0-1\nconflict = noctalia\nreplaces = noctalia\n")
        with tarfile.open(payload, "w:zst") as archive:
            for name, content in ((".PKGINFO", pkginfo), ("usr/bin/noctalia", "new shell")):
                entry = tarfile.TarInfo(name)
                data = content.encode()
                entry.size = len(data)
                archive.addfile(entry, io.BytesIO(data))
        self.manifest = {
            "format": FORMAT, "sequence": 2, "revision": REVISION, "selected": [],
            "lock": TOOLS["pin"](lock_file),
            "qoopa": {"name": "bros-qoopa", "version": "6.0-1", "arch": "x86_64"} | TOOLS["pin"](payload),
            "root_hooks": True, "retirements": sorted(NATIVE_RETIREMENTS), "databases": {},
        }
        row = closure(self.lock, self.manifest)["bros-qoopa"]
        fields = {field: [str(row[key])] for field, key in (
            ("NAME", "name"), ("VERSION", "version"), ("ARCH", "arch"), ("FILENAME", "filename"),
            ("CSIZE", "size"), ("SHA256SUM", "sha256"))}
        desc = "\n\n".join(f"%{key}%\n" + "\n".join(values) for key, values in (fields | self.fields).items())
        db = self.stage / "bros.db"
        TOOLS["write_db"](db, {"bros-qoopa-6.0-1": (desc + "\n").encode()})
        self.manifest["databases"]["bros"] = TOOLS["pin"](db) | {"cache": []}
        self.auth = {"channel": "stable", "tag": TAG, "sequence": 2, "commit": "1" * 40, "selected": [],
                     "recovery": "a" * 64, "pacman_conf_sha256": digest(self.config)}
        self.plan = {"snapshot": "12", "uid": 1000, "predecessor": "2" * 40, "recovery": self.auth["recovery"]}
        record(self.state / "pending.json", self.auth)
        record(self.state / "policy.json", {"minimum_sequence": 1})
        record(self.state / "recovery-plan.json", self.plan)
        self.snapshot = self.world / "snapshot"
        self.install("noctalia", "usr/bin/noctalia")

    @staticmethod
    def stock_row(name):
        version = "5.6.0-1" if name == "noctalia" else "1-1"
        return {"name": name, "version": version, "arch": "x86_64", "origin": "cachyos", "size": 1,
                "sha256": hashlib.sha256(name.encode()).hexdigest(),
                "filename": f"{name}-{version}-x86_64.pkg.tar.zst"}

    def install(self, name, path, *, version=None, depends=None, backup=None):
        version = version or self.stock_row(name)["version"]
        package = self.local / f"{name}-{version}"
        package.mkdir()
        desc = f"%NAME%\n{name}\n\n%VERSION%\n{version}\n\n%ARCH%\nx86_64\n\n"
        if name in FACTORY_STAMPS:
            date, reason = FACTORY_STAMPS[name]
            desc += f"%INSTALLDATE%\n{date}\n\n%REASON%\n{reason}\n\n"
        if depends:
            desc += f"%DEPENDS%\n{depends}\n\n"
        (package / "desc").write_text(desc)
        files = f"%FILES%\n{path}\n\n"
        if backup:
            files += f"%BACKUP%\n{backup}\t{hashlib.md5(b'factory', usedforsecurity=False).hexdigest()}\n\n"
        (package / "files").write_text(files)
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("installed " + name)
        return target

    def take_snapshot(self):
        shutil.copytree(self.root, self.snapshot, symlinks=True,
                        ignore=shutil.ignore_patterns(".bros-recovery-lock"))

    def run_apply(self, successor=None, routes=None):
        protect_fixture = partial(protect, snapshot=lambda *_: self.snapshot, retain=lambda _: None)
        with (patch("fixed_release_apply.authenticate", return_value=(self.manifest, str(self.auth["sequence"]) * 64)),
              patch("fixed_release_apply.desktop_projection", return_value={}),
              patch("fixed_release_apply.signed_app_routes", return_value=routes),
              patch("fixed_release_apply.original_policy", return_value=self.config.read_bytes())):
            apply(self.stage, root=self.root, state=self.state, repos=self.repos,
                  protect=protect_fixture, successor=successor)
        return read(self.state / "journal.json")

    def undo(self):
        return recover("12", 1000, root=self.root, state=self.state, snapshot=lambda *_: self.snapshot,
                       check_processes=lambda: None)

    def test_printing_scripts_require_exact_outgoing_replacement(self):
        payload = self.stage / "script.pkg.tar.zst"
        with tarfile.open(payload, "w:zst") as archive:
            for path, body in ((".PKGINFO", b"pkgname = bros-cups\npkgver = 2:2.4.20-1\narch = x86_64\n"),
                               (".INSTALL", b"post_install() { exit 1; }\n")):
                info = tarfile.TarInfo(path)
                info.size = len(body)
                archive.addfile(info, io.BytesIO(body))
        with Transaction(self.root, self.db, self.world / "test.log") as transaction:
            with self.assertRaisesRegex(ValueError, "unsupported package script"):
                transaction.prepare_batch([(payload, {"name": "bros-cups", "version": "2:2.4.20-1",
                                                       "arch": "x86_64"})], [])
        for name, version in (("viewer", "1-1"), ("cups", "2:2.4.20-1"), ("ipp-usb", "99-1")):
            self.install(name, "usr/bin/" + name, version=version)
            (self.local / f"{name}-{version}" / "install").write_text("pre_remove() { exit 1; }\n")
            with Transaction(self.root, self.db, self.world / "test.log") as tx:
                old = tx.db_get_pkg(tx.get_localdb(tx.handle), name.encode())
                with self.assertRaisesRegex(ValueError, "unsupported package script"):
                    tx.check_paths(old, incoming=False)
                with self.assertRaisesRegex(ValueError, "unsupported package script" if name == "viewer" else name):
                    tx.check_paths(old, incoming=False, replacements={"bros-" + name})

    def test_manifest_and_frozen_inventory(self):
        row = self.stock_row("steam")
        self.lock["groups"]["steam"]["steam"] = row["sha256"]
        self.lock["packages"][row["sha256"]] = row
        matrix = {key: value for key, value in self.manifest.items() if key not in ("databases", "selected")}
        matrix.update(format=PROFILE_FORMAT, profiles={profile_name(groups): {} for groups in profiles()})
        variant = select_manifest(matrix, [], REVISION)
        self.assertEqual(set(closure(self.lock, variant)), {"bros-qoopa"})
        actual = {"noctalia": ("5.6.0-1", "x86_64"), "viewer": ("1-1", "x86_64")}
        # Give every optional group a distinct identity for first-hop profile detection.
        for group in ("nvidia", "welcome"):
            row = self.stock_row(group)
            self.lock["packages"][row["sha256"]] = row
            self.lock["groups"][group][group] = row["sha256"]
        self.assertEqual(match_profile(matrix, self.lock, REVISION, actual)["selected"], [])
        broken = self.stage / "bad.db"
        TOOLS["write_db"](broken, {"octopi-1-1": b"%NAME%\noctopi\n"})
        with self.assertRaisesRegex(ValueError, "Unexpected cachyos package: octopi"):
            verify_database(broken, "cachyos", closure(self.lock, variant))
        for change in ({"retirements": ["pacman"]}, {"retirements": ["paru", "paru"]},
                       {"retirements": [None]}, {"retirements": "paru"}, {"root_hooks": False},
                       {"additions": ["paru"]}, {"restore_catalog": {"paru": self.stock_row("paru")}}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                closure(self.lock, variant | change)

    def test_apply_undo_and_rotated_pacsaves(self):
        paru = self.install("paru", PARU_CONF, backup=PARU_CONF)
        hello = self.install("cachyos-hello", HELLO_AUTOSTART)
        viewer = self.install("viewer", "usr/bin/viewer")
        older = paru.with_name("paru.conf.pacsave")
        numbered = paru.with_name("paru.conf.pacsave.3")
        older.write_text("older")
        numbered.write_text("numbered")
        manual = older.with_suffix(".pacsave.bak")
        manual.write_text("manual copy")
        self.take_snapshot()
        journal = self.run_apply()
        self.assertEqual(inventory(journal["after"]).keys(), {"bros-qoopa", "viewer"})
        self.assertEqual(set(journal["removals"]), {"noctalia", "paru", "cachyos-hello"})
        self.assertEqual(journal["retirement_absent"], sorted(NATIVE_RETIREMENTS))
        self.assertEqual(journal["carried_packages"], ["viewer"])
        self.assertTrue(viewer.read_text().startswith("installed"))
        self.assertFalse(hello.exists())
        self.assertEqual(older.read_text(), "installed paru")
        self.assertEqual(older.with_suffix(".pacsave.1").read_text(), "older")
        self.assertFalse(numbered.exists())
        self.assertEqual(numbered.with_suffix(".4").read_text(), "numbered")
        self.assertEqual(manual.read_text(), "manual copy")
        older.write_text("edited after update")
        with self.assertRaisesRegex(ValueError, "Saved package configuration changed"):
            self.undo()
        older.write_text("installed paru")
        self.assertTrue(self.undo())
        self.assertEqual(paru.read_text(), "installed paru")
        self.assertEqual(older.read_text(), "older")
        self.assertEqual(numbered.read_text(), "numbered")
        self.assertFalse(numbered.with_suffix(".4").exists())
        self.assertTrue(hello.exists())

    def test_factory_paru_config_needs_no_pacsave(self):
        paru = self.install("paru", PARU_CONF, backup=PARU_CONF)
        paru.write_text("factory")
        self.take_snapshot()
        journal = self.run_apply()
        self.assertNotIn("post_retirement_pacsaves", journal)
        self.assertFalse(paru.with_suffix(".conf.pacsave").exists())
        self.assertTrue(self.undo())
        self.assertEqual(paru.read_text(), "factory")

    def test_interrupted_commit_preserves_recovery(self):
        paru = self.install("paru", PARU_CONF, backup=PARU_CONF)
        self.take_snapshot()
        commit = Transaction.apply

        def interrupt(transaction):
            commit(transaction)
            if transaction.root == self.root:
                raise KeyboardInterrupt

        with patch.object(Transaction, "apply", interrupt), self.assertRaises(KeyboardInterrupt):
            self.run_apply()
        self.assertEqual(read(self.state / "journal.json")["phase"], "prepared")
        self.assertTrue(paru.with_suffix(".conf.pacsave").exists())
        self.assertTrue(self.undo())
        self.assertEqual(paru.read_text(), "installed paru")
        self.assertFalse(paru.with_suffix(".conf.pacsave").exists())

    def test_retired_app_routes_share_the_package_checkpoint(self):
        worker = Path("usr/lib/bros-install/install-app")
        queue = worker.with_name("app-queue")
        policy = Path("etc/polkit-1/rules.d/49-bros-install-app.rules")
        for name in (worker, queue, policy):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("old " + name.name)
        self.take_snapshot()

        def quiesce(root):
            self.assertEqual(read(self.state / "journal.json")["phase"], "prepared")
            (root / worker).unlink()
            (root / policy).unlink()
            return ["discord"]

        def activate(root, steam):
            self.assertFalse(steam)
            self.assertFalse((root / worker).exists())
            (root / queue).write_text("Craft only")

        routes = {"PATHS": (worker, queue, policy), "legacy_guard": lambda _: nullcontext(),
                  "quiesce": quiesce, "activate": activate}
        journal = self.run_apply(routes=routes)
        self.assertEqual(journal["cancelled_app_installs"], ["discord"])
        self.assertFalse((self.root / policy).exists())
        self.assertEqual((self.root / queue).read_text(), "Craft only")
        self.assertTrue(self.undo())
        for name in (worker, queue, policy):
            self.assertEqual((self.root / name).read_text(), "old " + name.name)

    def test_stock_steam_wrapper_shares_the_package_checkpoint(self):
        routes = run_path(str(CORE.parent / "installer/apps/release-app-routes"))
        relative = routes["STEAM_WRAPPER"]
        wrapper = self.root / relative
        wrapper.parent.mkdir(parents=True)
        original = routes["FACTORY_STEAM_WRAPPER"]
        wrapper.write_bytes(original)
        wrapper.chmod(0o755)
        previous = wrapper.stat()
        self.take_snapshot()
        journal = self.run_apply(routes=routes)
        self.assertIn(str(relative), journal["app_route_paths"])
        saved = read(self.state / "recovery.json")["package_paths"][str(relative)]
        self.assertEqual(saved, ["file", 0o755, previous.st_uid, previous.st_gid,
                                 hashlib.sha256(original).hexdigest()])
        self.assertEqual(wrapper.read_bytes(), routes["HYBRID_STEAM_WRAPPER"])
        self.assertTrue(self.undo())
        self.assertEqual(wrapper.read_bytes(), original)
        restored = wrapper.stat()
        self.assertEqual(stat.S_IMODE(restored.st_mode), stat.S_IMODE(previous.st_mode))
        self.assertEqual((restored.st_uid, restored.st_gid), (previous.st_uid, previous.st_gid))

    def test_steam_stopgap_returns_to_the_same_symlink_on_undo(self):
        routes = run_path(str(CORE.parent / "installer/apps/release-app-routes"))
        wrapper = self.root / routes["STEAM_WRAPPER"]
        wrapper.parent.mkdir(parents=True)
        backup = wrapper.with_suffix(".off")
        backup.write_bytes(routes["FACTORY_STEAM_WRAPPER"])
        backup.chmod(0o755)
        wrapper.symlink_to("/usr/bin/steam")
        previous = wrapper.lstat()
        self.take_snapshot()
        journal = self.run_apply(routes=routes)
        relative = str(routes["STEAM_WRAPPER"])
        self.assertIn(relative, journal["app_route_paths"])
        saved = read(self.state / "recovery.json")["package_paths"][relative]
        self.assertEqual(saved, ["link", "/usr/bin/steam", previous.st_uid, previous.st_gid])
        self.assertFalse(wrapper.is_symlink())
        self.assertEqual(wrapper.read_bytes(), routes["HYBRID_STEAM_WRAPPER"])
        self.assertTrue(self.undo())
        self.assertEqual(wrapper.readlink(), Path("/usr/bin/steam"))
        self.assertEqual(backup.read_bytes(), routes["FACTORY_STEAM_WRAPPER"])

    def test_reinstalled_extra_survives_successor(self):
        self.take_snapshot()
        previous = self.run_apply()
        self.install("paru", PARU_CONF, backup=PARU_CONF)
        shutil.rmtree(self.snapshot)
        self.take_snapshot()
        self.auth.update(tag="v2026.12.2", sequence=3, commit="3" * 40, recovery="b" * 64)
        self.manifest.update(sequence=3, minimum_base=2)
        self.plan.update(predecessor=previous["authorization"]["commit"], recovery=self.auth["recovery"])
        journal = self.run_apply({"authorization": self.auth, "base": previous["authorization"], "plan": self.plan})
        self.assertEqual(journal["carried_packages"], ["paru"])
        self.assertIn("paru", inventory(journal["after"]))
        self.assertEqual(journal["removals"], [])
        self.assertNotIn("paru", journal["retirement_absent"])

    def test_keep_manual_installs_and_their_dependencies(self):
        self.install("nodejs", "usr/bin/node", depends="ada")
        self.install("ada", "usr/lib/libada.so")
        desc = self.local / "nodejs-1-1/desc"
        desc.write_text(desc.read_text().replace(str(FACTORY_STAMPS["nodejs"][0]), "1800000000"))
        self.install("c-ares", "usr/lib/libcares.so")
        desc = self.local / "c-ares-1-1/desc"
        desc.write_text(desc.read_text().replace("%REASON%\n1", "%REASON%\n0"))
        self.take_snapshot()
        self.assertEqual(self.run_apply()["carried_packages"], ["ada", "c-ares", "nodejs"])

    def test_undo_restores_headers_without_treating_drivers_as_headers(self):
        header = self.install("linux-cachyos-headers", HEADER_TREE + "build/example.h")
        module = self.root / HEADER_TREE / "updates/bros/nvidia.ko.zst"
        module.parent.mkdir(parents=True)
        module.write_bytes(b"driver")
        self.take_snapshot()
        self.run_apply()
        self.assertFalse(header.exists())
        module.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Boot or EFI evidence changed"):
            self.undo()
        module.write_bytes(b"driver")
        self.assertTrue(self.undo())
        self.assertEqual(header.read_text(), "installed linux-cachyos-headers")

    def test_dkms_keeps_the_matching_build_tree(self):
        self.install("linux-cachyos-headers", "usr/src/linux-cachyos")
        for name in ("clang", "clang-libs", "compiler-rt", "lld", "llvm", "llvm-lit", "pahole"):
            self.install(name, f"usr/bin/{name}")
        self.install("display-dkms", "usr/src/display-1/dkms.conf")
        self.take_snapshot()
        journal = self.run_apply()
        self.assertEqual(journal["removals"], ["noctalia"])
        self.assertIn("linux-cachyos-headers", journal["carried_packages"])

    def test_required_dependency_blocks_retirement(self):
        self.install("octopi", "usr/bin/octopi")
        self.install("viewer", "usr/bin/viewer", depends="octopi")
        self.take_snapshot()
        self.assertEqual(self.run_apply()["carried_packages"], ["octopi", "viewer"])
        self.assertTrue((self.root / "usr/bin/octopi").exists())

    def test_retirements_cannot_remove_an_unrelated_etc_path(self):
        self.install("cachyos-hello", "etc/shadow")
        with self.assertRaisesRegex(ValueError, "outside the authorized footprint: etc/shadow"):
            self.run_apply()
        self.assertTrue((self.root / "etc/shadow").exists())

    def test_pacsave_symlink_is_refused_before_checkpoint(self):
        paru = self.install("paru", PARU_CONF, backup=PARU_CONF)
        paru.with_suffix(".conf.pacsave").symlink_to("pacman.conf")
        with self.assertRaisesRegex(ValueError, "Unsafe package configuration backup rotation"):
            self.run_apply()
        self.assertFalse((self.state / "journal.json").exists())
        self.assertEqual(self.config.read_text(), "[options]\n")


if __name__ == "__main__":
    unittest.main()
