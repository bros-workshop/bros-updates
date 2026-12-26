import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "hardware/print"))
sys.path.insert(0, str(ROOT / "core/lib"))
import build
import sources
from fixed_release import house_rows

UPSTREAM = b"upstream source bytes\n"


def tar(path, files, mode="w:gz"):
    with tarfile.open(path, mode) as archive:
        for name, data in files.items():
            member = tarfile.TarInfo(name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))


class Sources(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.store = self.tmp / "store"
        self.packages = self.tmp / "packages"
        self.packages.mkdir()
        checksum = hashlib.sha256(UPSTREAM).hexdigest()
        srcinfo = ("pkgbase = demo\n\tpkgver = 1.0\n"
                   "\tsource = https://example.org/demo-1.0.tar.gz\n"
                   "\tsource = https://example.org/demo-1.0.tar.gz.sig\n"
                   "\tsource = fix.patch\n"
                   f"\tsha256sums = {checksum}\n\tsha256sums = SKIP\n\tsha256sums = {'0' * 64}\n").encode()
        (self.store / "recipe-demo").mkdir(parents=True)
        tar(self.store / "recipe-demo/recipe-demo-2-1.0-1.tar.gz",
            {"demo-2-1.0-1/.SRCINFO": srcinfo, "demo-2-1.0-1/PKGBUILD": b"pkgname=demo\n",
             "demo-2-1.0-1/fix.patch": b"patch\n"})
        package = self.packages / "bros-demo-2:1.0-1-x86_64.pkg.tar.zst"
        tar(package, {".PKGINFO": b"pkgname = bros-demo\nbuilddate = 1790000000\n"}, "w:zst")
        body = package.read_bytes()
        (self.packages / "packages.json").write_text(json.dumps({"demo": {
            "name": "bros-demo", "version": "2:1.0-1", "arch": "x86_64", "filename": package.name,
            "origin": "bros", "size": len(body), "sha256": hashlib.sha256(body).hexdigest()}}))
        self.pins = {"demo": {"filename": "demo-2:1.0-1-x86_64.pkg.tar.zst", "sha256": "1" * 64,
                              "version": "2:1.0-1", "source": "https://example.org/recipe"}}

    def test_missing_upstream_is_named_and_nothing_is_written(self):
        self.assertEqual(list(sources.plan(self.store, self.pins)["demo"][0].split()[:1]),
                         ["source-demo/demo-1.0.tar.gz"])
        made, missing = sources.assemble(self.store, self.packages, self.tmp / "out", "a" * 40, True, self.pins)
        self.assertEqual(made, {})
        self.assertIn("demo", missing)
        self.assertFalse((self.tmp / "out").exists())

    def test_checksum_mismatch_is_refused(self):
        (self.store / "source-demo").mkdir()
        (self.store / "source-demo/demo-1.0.tar.gz").write_bytes(b"tampered")
        self.assertIn("checksum differs", sources.plan(self.store, self.pins)["demo"][0])

    def test_git_source_is_checked_as_the_uncompressed_git_archive(self):
        import gzip
        tarball = b"tar stream from git archive"
        commit = "c" * 40
        info = {"source": [f"git+https://example.org/up/lib#commit={commit}"],
                "sha256sums": [hashlib.sha256(tarball).hexdigest()]}
        [(name, _, algorithm, checksum)] = sources.upstream(info)
        self.assertEqual(name, f"lib-{commit}.tar.gz")
        self.assertEqual(sources.digest(gzip.compress(tarball), algorithm), checksum)
        with self.assertRaises(ValueError):
            sources.upstream({"source": ["git+https://example.org/lib#branch=main"], "sha256sums": ["SKIP"]})

    def test_archive_is_repeatable_and_receipt_fits_the_signed_house_rows(self):
        (self.store / "source-demo").mkdir()
        (self.store / "source-demo/demo-1.0.tar.gz").write_bytes(UPSTREAM)
        self.assertEqual(sources.plan(self.store, self.pins), {})
        first, _ = sources.assemble(self.store, self.packages, self.tmp / "a", "a" * 40, True, self.pins)
        second, _ = sources.assemble(self.store, self.packages, self.tmp / "b", "a" * 40, True, self.pins)
        self.assertEqual(first, second)
        archive = self.tmp / "a" / first["demo"]["name"]
        with tarfile.open(archive) as bundle:
            names = set(bundle.getnames())
            sums = bundle.extractfile("SHA256SUMS").read().decode()
        self.assertTrue({"recipe/PKGBUILD", "recipe/fix.patch", "upstream/demo-1.0.tar.gz",
                         "bros/build.py", "SOURCE.md", "SHA256SUMS"} <= names)
        self.assertIn(hashlib.sha256(UPSTREAM).hexdigest() + "  upstream/demo-1.0.tar.gz", sums)
        receipt = json.loads((self.tmp / "a/bros-demo.house-build.json").read_text())
        self.assertEqual(receipt["source_date_epoch"], 1790000000)
        self.assertTrue((self.tmp / "a" / receipt["ship"]).is_file())
        pkg = json.loads((self.packages / "packages.json").read_text())["demo"]
        entry = {key: receipt[key] for key in ("fork_commit", "builder_sha256", "source_date_epoch", "source")}
        entry["package"] = {key: pkg[key] for key in ("name", "version", "arch", "filename", "sha256", "size")}
        entry["package"]["origin"] = "bros"
        self.assertEqual(list(house_rows({"root_hooks": True, "house_packages": {"demo": entry}})), ["demo"])

    def test_drivers_bring_their_source_without_programs_that_have_none(self):
        (self.store / "source-demo").mkdir()
        (self.store / "source-demo/demo-1.0.tar.gz").write_bytes(UPSTREAM)
        (self.store / "source-list").mkdir()
        (self.store / "source-list/list.pkg.tar.zst").write_bytes(b"database")
        for name in ("source-ink", "recipe-ink"):
            (self.store / name).mkdir()
        archive = self.store / "source-ink/ink-3.tar.gz"
        tar(archive, {"ink-3/filter.cpp": b"int main() {}\n", "ink-3/plugins/closed.so": b"\x7fELF closed"})
        checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
        tar(self.store / "recipe-ink/recipe-ink-3-1.tar.gz", {"ink-3-1/PKGBUILD": b"pkgname=ink\n", "ink-3-1/.SRCINFO": (
            f"pkgbase = ink\n\tsource = https://example.org/ink-3.tar.gz\n\tsha256sums = {checksum}\n").encode()})
        held = {"list": {"filename": "list.pkg.tar.zst", "sha256": hashlib.sha256(b"database").hexdigest(), "is_source": True},
                "ink": {"filename": "ink.pkg.tar.zst", "version": "3-1", "recipe": "https://example.org/r", "leave_out": ["plugins/*.so"]}}
        rows = json.loads((self.packages / "packages.json").read_text())
        package = self.packages / rows["demo"]["filename"]
        tar(package, {".PKGINFO": b"builddate = 1790000000\n",
                      "usr/share/bros-print/pack/sources.json": json.dumps(held).encode()}, "w:zst")
        rows["demo"]["sha256"] = hashlib.sha256(package.read_bytes()).hexdigest()
        (self.packages / "packages.json").write_text(json.dumps(rows))
        made, _ = sources.assemble(self.store, self.packages, self.tmp / "out", "a" * 40, True, self.pins)
        with tarfile.open(self.tmp / "out" / made["demo"]["name"]) as bundle:
            self.assertTrue({"drivers/list/list.pkg.tar.zst", "drivers/ink/recipe/PKGBUILD", "bros/hardware/print/pack.py",
                             "bros/hardware/lib/print_pack.py"} <= set(bundle.getnames()))
            self.assertIn("`plugins/closed.so`", bundle.extractfile("SOURCE.md").read().decode())
            with tarfile.open(fileobj=bundle.extractfile("drivers/ink/upstream/ink-3-trimmed.tar.gz")) as trimmed:
                self.assertEqual(trimmed.getnames(), ["ink-3/filter.cpp"])
        with self.assertRaisesRegex(ValueError, "ready-built"):
            sources.without(archive.read_bytes(), [])
        archive.unlink()
        self.assertIn("source-ink/ink-3.tar.gz", sources.assemble(
            self.store, self.packages, self.tmp / "none", "a" * 40, True, self.pins)[1]["demo"][0])

    def test_the_drivers_come_as_a_newer_package(self):
        old, new = self.tmp / "old.pkg.tar.zst", self.tmp / "new.pkg.tar.zst"
        tar(old, {".PKGINFO": b"pkgname = cups-filters\npkgver = 2.0.1-3\nsize = 5\n", "usr/lib/cups/filter/pdftopdf": b"x"}, "w:zst")
        pack = self.tmp / "pack"
        pack.mkdir()
        (pack / "sources.json").write_text(json.dumps({"list": {"licenses": ["MIT"]}}))
        build.repack(old, new, "cups-filters", "2.0.1-3", pack, build.PACKED)
        with tarfile.open(new) as archive:
            said = archive.extractfile(".PKGINFO").read().decode().splitlines()
        self.assertTrue({f"pkgver = {build.PACKED}", "provides = cups-filters=2.0.1-3", "license = MIT"} <= set(said))
        self.assertNotIn("pkgver = 2.0.1-3", said)


if __name__ == "__main__":
    unittest.main()
