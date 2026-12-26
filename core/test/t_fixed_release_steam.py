"""Steam's parts come to every PC with one update, and one step back takes them away again."""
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
import fixed_release_apply
from fixed_release import FORMAT, REVISION, closure, digest, generation_delta
from fixed_release_adopter import inventory
from fixed_release_apply import apply, record
from fixed_release_recovery import protect, read, recover

TOOLS = run_path(str(CORE / "tools/fixed-release-stage.py"))
ROUTES = run_path(str(CORE.parent / "installer/apps/release-app-routes"))
LAUNCHER, ENTRY, LINKS = (ROUTES[name] for name in ("STEAM_WRAPPER", "STEAM_ENTRY", "STEAM_LINKS"))
SIGNATURE = b"fixture signature"
GLIBC, DRIVER = "2.44-1", "620.73.04-1"
# name: version, repository, dependencies, files (a pair is a link and where it points)
PACKAGES = {
    "glibc": (GLIBC, "core", (), ("usr/lib/libc.so.6",)),
    "nvidia-utils": (DRIVER, "cachyos", (), ("usr/lib/libGLX_nvidia.so.0",)),
    "lib32-glibc": (GLIBC, "core", (f"glibc={GLIBC}",),
                    ("usr/lib32/libc.so.6", ("usr/lib/ld-linux.so.2", "../lib32/ld-linux.so.2"),
                     "usr/lib32/ld-linux.so.2", "etc/ld.so.conf.d/lib32-glibc.conf",
                     "usr/share/libalpm/hooks/12-lib32-glibc-iconvconfig.hook")),
    "lib32-nvidia-utils": (DRIVER, "cachyos", ("nvidia-utils=" + DRIVER.partition("-")[0],),
                           ("usr/lib32/libGLX_nvidia.so.0",)),
    "lib32-mesa": ("26.3-1", "cachyos", ("lib32-glibc",), ("usr/lib32/libEGL_mesa.so.0",)),
    "lib32-fontconfig": ("2.18-1", "multilib", ("lib32-glibc",),
                         ("usr/lib32/libfontconfig.so.1.0", ("usr/lib32/libfontconfig.so.1", "libfontconfig.so.1.0"),
                          "usr/share/libalpm/hooks/fontconfig-32.hook", ".INSTALL")),
    "lsof": ("4.99-1", "extra", (), ("usr/bin/lsof",)),
    "steam": ("1.0.0.87-3", "multilib", ("lib32-mesa", "lsof"), ("usr/bin/steam", "usr/lib/steam/bin_steam.sh")),
}
SHARED = ("lib32-glibc", "lib32-mesa")
GROUPS = {"base": ("noctalia", "glibc"), "nvidia": ("nvidia-utils", "lib32-nvidia-utils", *SHARED),
          "steam": ("steam", "lib32-fontconfig", "lsof", *SHARED), "welcome": ()}
NEW = {"lib32-fontconfig", "lsof"}
CACHE = Path("/var/cache/pacman/pkg")


def desc(fields):
    return "".join(f"%{key}%\n" + "\n".join(values) + "\n\n" for key, values in fields.items() if values).encode()


class SteamForEveryPC(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir="/run/fixed-test")
        self.addCleanup(scratch.cleanup)
        self.world = Path(scratch.name)
        self.root = self.world / "root"
        self.local = self.root / "var/lib/pacman/local"
        self.local.mkdir(parents=True)
        (self.local / "ALPM_DB_VERSION").write_text("9\n")
        (self.local.parent / "sync").mkdir()
        (self.root / "etc").mkdir()
        self.config = self.root / "etc/pacman.conf"
        self.config.write_text("[options]\n")
        self.stage, self.repos, self.state, self.archives = (self.world / name for name in
                                                             ("stage", "repos", "state", "archives"))
        for path in (self.stage, self.repos, self.state, self.archives):
            path.mkdir(mode=0o700)
        (self.stage / "release.bundle").touch()
        rows = {name: self.package(name) for name in PACKAGES}
        rows["noctalia"] = {"name": "noctalia", "version": "5.6.0-1", "arch": "x86_64", "origin": "extra", "size": 1,
                            "sha256": hashlib.sha256(b"noctalia").hexdigest(),
                            "filename": "noctalia-5.6.0-1-x86_64.pkg.tar.zst"}
        self.lock = {"format": "bros-fixed-release-oz5-v1", "revision": REVISION, "preserve": {},
                     "replacement": {"remove": "noctalia", "add": "bros-qoopa"},
                     "groups": {group: {name: rows[name]["sha256"] for name in names} for group, names in GROUPS.items()},
                     "packages": {row["sha256"]: row for row in rows.values()}}
        self.rows = rows
        record(self.stage / "lock.json", self.lock)
        payload = self.stage / "bros-qoopa.pkg.tar.zst"
        self.write(payload, "bros-qoopa", "6.0-1", (), ("usr/bin/noctalia",),
                   "provides = noctalia=6.0-1\nconflict = noctalia\nreplaces = noctalia\n")
        self.qoopa = {"name": "bros-qoopa", "version": "6.0-1", "arch": "x86_64"} | TOOLS["pin"](payload)

    @staticmethod
    def write(path, name, version, depends, files, extra=""):
        info = f"pkgname = {name}\npkgver = {version}\narch = x86_64\n{extra}" + "".join(f"depend = {d}\n" for d in depends)
        with tarfile.open(path, "w:zst") as archive:
            for item in (".PKGINFO", *files):
                target = item[1] if isinstance(item, tuple) else None
                entry = tarfile.TarInfo(item[0] if target else item)
                if target:
                    entry.type, entry.linkname = tarfile.SYMTYPE, target
                    archive.addfile(entry)
                    continue
                data = (info if item == ".PKGINFO" else "post_install() { exit 1; }\n" if item == ".INSTALL"
                        else "new " + name).encode()
                entry.size = len(data)
                archive.addfile(entry, io.BytesIO(data))

    def package(self, name):
        version, origin, depends, files = PACKAGES[name]
        filename = f"{name}-{version}-x86_64.pkg.tar.zst"
        self.write(self.archives / filename, name, version, depends, files)
        return {"name": name, "version": version, "arch": "x86_64", "origin": origin, "filename": filename,
                "signature": {"base64": base64.b64encode(SIGNATURE).decode(),
                              "sha256": hashlib.sha256(SIGNATURE).hexdigest()}} | TOOLS["pin"](self.archives / filename)

    def pc(self, selected):
        """A PC as BrOS 12.5 left it, and the update that is offered to it."""
        for name in dict.fromkeys(name for group in ("base", *selected) for name in GROUPS[group]):
            version, _, depends, files = PACKAGES.get(name, ("5.6.0-1", "", (), ("usr/bin/noctalia",)))
            folder = self.local / f"{name}-{version}"
            folder.mkdir()
            (folder / "desc").write_bytes(desc({"NAME": [name], "VERSION": [version], "ARCH": ["x86_64"],
                                                "DEPENDS": list(depends)}))
            paths = [item[0] if isinstance(item, tuple) else item for item in files if item != ".INSTALL"]
            (folder / "files").write_bytes(desc({"FILES": paths}))
            if ".INSTALL" in files:
                (folder / "install").write_text("post_install() { exit 1; }\n")
            for path in paths:
                target = self.root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("old " + name)
        self.auth = {"channel": "stable", "tag": "v2026.12.6", "sequence": 2, "commit": "1" * 40, "selected": selected,
                     "recovery": "a" * 64, "pacman_conf_sha256": digest(self.config)}
        self.manifest = {"format": FORMAT, "sequence": 2, "revision": REVISION, "selected": selected, "root_hooks": True,
                         "included_groups": ["steam"], "lock": TOOLS["pin"](self.stage / "lock.json"),
                         "qoopa": self.qoopa, "databases": {}}
        rows = closure(self.lock, self.manifest)
        for origin in {row["origin"] for row in rows.values()}:
            entries = {}
            for name, row in rows.items():
                if row["origin"] == origin:
                    fields = {"NAME": [name], "VERSION": [row["version"]], "ARCH": ["x86_64"], "FILENAME": [row["filename"]],
                              "CSIZE": [str(row["size"])], "SHA256SUM": [row["sha256"]]}
                    fields |= ({"PROVIDES": ["noctalia=6.0-1"], "CONFLICTS": ["noctalia"], "REPLACES": ["noctalia"]}
                               if origin == "bros" else {"DEPENDS": list(PACKAGES[name][2]),
                                                         "PGPSIG": [row["signature"]["base64"]]})
                    entries[f"{name}-{row['version']}"] = desc(fields)
            path = self.stage / f"{origin}.db"
            TOOLS["write_db"](path, entries)
            self.manifest["databases"][origin] = TOOLS["pin"](path) | {"cache": []}
        record(self.state / "pending.json", self.auth)
        record(self.state / "policy.json", {"minimum_sequence": 1})
        record(self.state / "recovery-plan.json", {"snapshot": "12", "uid": 1000, "predecessor": "2" * 40,
                                                   "recovery": self.auth["recovery"]})
        self.snapshot = self.world / "snapshot"
        shutil.copytree(self.root, self.snapshot, symlinks=True)

    def update(self):
        def in_release(_, *args):
            return b"100644 blob" if any(name in args[-1] for name in NEW) else b""

        def from_release(_, commit, source, target, size):
            shutil.copyfile(self.archives / Path(source).name, target)
            return target

        with (patch("fixed_release_apply.authenticate", return_value=(self.manifest, "3" * 64)),
              patch("fixed_release_apply.desktop_projection", return_value={}),
              patch("fixed_release_apply.original_policy", return_value=self.config.read_bytes()),
              patch("fixed_release_apply.signed_app_routes", return_value=ROUTES),
              patch("fixed_release_apply.verify_arch_package"),
              patch("fixed_release_apply.git", in_release), patch("fixed_release_apply.write_blob", from_release)):
            apply(self.stage, root=self.root, state=self.state, repos=self.repos,
                  protect=partial(protect, snapshot=lambda *_: self.snapshot, retain=lambda _: None))
        return read(self.state / "journal.json")

    def undo(self):
        return recover("12", 1000, root=self.root, state=self.state, snapshot=lambda *_: self.snapshot,
                       check_processes=lambda: None)

    def test_a_pc_with_nvidia_gets_only_what_it_lacks(self):
        self.pc(["nvidia"])
        journal = self.update()
        self.assertEqual({row["name"] for row in journal["additions"]}, {"bros-qoopa"} | NEW)
        self.assertEqual(journal["included_groups"], ["steam"])
        self.assertEqual((self.root / "usr/lib32/libfontconfig.so.1").readlink(), Path("libfontconfig.so.1.0"))
        self.assertEqual((self.root / "usr/lib32/libGLX_nvidia.so.0").read_text(), "old lib32-nvidia-utils")
        self.assertEqual((self.root / LAUNCHER).read_bytes(), (CORE.parent / "installer/apps/steam").read_bytes())
        self.assertTrue(all((self.root / path).is_file() for path in (ROUTES["STEAM_PROFILE"], ENTRY, LINKS)))
        self.assertTrue(self.undo())
        for path in (LAUNCHER, ENTRY, LINKS, ROUTES["STEAM_PROFILE"], "usr/lib32/libfontconfig.so.1.0", "usr/bin/lsof"):
            self.assertFalse(os_exists(self.root / path), path)
        self.assertEqual((self.root / "usr/lib32/libEGL_mesa.so.0").read_text(), "old lib32-mesa")

    def test_a_pc_with_the_packaged_steam_keeps_it_until_the_launcher_is_there_and_gets_it_back(self):
        self.pc(["steam"])
        journal = self.update()
        self.assertEqual({row["name"] for row in journal["additions"]}, {"bros-qoopa"})
        self.assertEqual(set(journal["removals"]), {"noctalia", "steam"})
        self.assertFalse((self.root / "usr/bin/steam").exists())
        self.assertTrue((self.root / LAUNCHER).is_file())
        self.assertTrue(self.undo())
        self.assertEqual((self.root / "usr/bin/steam").read_text(), "old steam")
        self.assertFalse((self.root / LAUNCHER).exists())
        self.assertIn("steam-1.0.0.87-3", {path.name for path in self.local.iterdir()})

    def test_a_pc_without_nvidia_takes_the_rest_from_the_package_cache(self):
        self.pc([])
        CACHE.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, CACHE)
        with patch.dict("os.environ", BROS_FIXED_RELEASE_OFFLINE="1"):
            with self.assertRaisesRegex(ValueError, "missing the signed archive for lib32-"):
                self.update()
            self.assertFalse((self.root / "usr/lib32").exists())
            for name in SHARED:
                shutil.copyfile(self.archives / self.rows[name]["filename"], CACHE / self.rows[name]["filename"])
            journal = self.update()
        self.assertEqual({row["name"] for row in journal["additions"]}, {"bros-qoopa", *NEW, *SHARED})
        self.assertNotIn("lib32-nvidia-utils", inventory(journal["after"]))
        self.assertEqual((self.root / "usr/lib/ld-linux.so.2").readlink(), Path("../lib32/ld-linux.so.2"))
        self.assertTrue(self.undo())
        self.assertFalse(os_exists(self.root / "usr/lib/ld-linux.so.2"))
        self.assertFalse((self.root / "etc/ld.so.conf.d/lib32-glibc.conf").exists())

    def test_an_nvidia_driver_never_comes_without_its_32_bit_twin(self):
        self.pc(["nvidia"])
        old = self.rows["lib32-nvidia-utils"]
        for change in ({}, {"version": "610.1-1", "filename": "lib32-nvidia-utils-610.1-1-x86_64.pkg.tar.zst"}):
            lock = self.lock | {"groups": self.lock["groups"] | {"nvidia": dict(self.lock["groups"]["nvidia"])},
                                "packages": dict(self.lock["packages"])}
            del lock["groups"]["nvidia"][old["name"]]
            if change:
                row = old | change | {"sha256": "c" * 64}
                lock["groups"]["nvidia"][old["name"]] = row["sha256"]
                lock["packages"][row["sha256"]] = row
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "same driver version"):
                closure(lock, self.manifest)

    def test_the_32_bit_c_library_only_arrives_as_the_twin_of_the_one_here(self):
        here = {"glibc": (GLIBC, "x86_64")}
        both = here | {"lib32-glibc": (GLIBC, "x86_64")}
        self.assertEqual(generation_delta(here, both), ({"lib32-glibc": (GLIBC, "x86_64")}, []))
        for before, after in ((here, here | {"lib32-glibc": ("2.43-1", "x86_64")}), (both, here),
                              (here | {"lib32-glibc": ("2.43-1", "x86_64")}, both)):
            with self.subTest(before=before, after=after), self.assertRaises(ValueError):
                generation_delta(before, after)


def os_exists(path):
    return path.exists() or path.is_symlink()


if __name__ == "__main__":
    unittest.main()
