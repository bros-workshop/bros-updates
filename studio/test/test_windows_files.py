#!/usr/bin/env python3
"""Exercise the installed Windows access owner through Studio's model commands."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[2]
PARTITION = "f088df79-2749-4b31-9bde-249fdf63b94b"


class StudioFixture:
    def __init__(self, root):
        self.tree = root / "release"
        self.studio = self.tree / "studio"
        self.home = root / "home"
        self.machine = root / "machine"
        self.machine.mkdir(mode=0o700)
        self.registration = self.machine / "windows-coexist.json"
        self.control = self.home / "config/hyprbro/windows-files.json"
        self.page = self.studio / "share/windows-files.json"
        self.remnant = self.home / "data/hyprbro/customize/windows-files.json"
        self.remnant.parent.mkdir(parents=True)
        self.studio.mkdir(parents=True)
        # Everything beside Studio is the real release, so a new helper is never missing here.
        for part in REPO.iterdir():
            if part.is_dir() and part.name not in ("studio", ".git"):
                (self.tree / part.name).symlink_to(part)
        shutil.copytree(REPO / "studio/share", self.studio / "share")
        for part in (REPO / "studio").glob("*.py"):
            shutil.copy(part, self.studio)
        source = (REPO / "studio/windows_files.py").read_text()
        # Replace only the machine-owned file location and owner for this user-owned fixture.
        source = source.replace('Path("/etc/hyprbro/windows-coexist.json")', f"Path({str(self.registration)!r})")
        source = source.replace("REGISTRATION_OWNER = 0", "REGISTRATION_OWNER = os.getuid()")
        (self.studio / "windows_files.py").write_text(source)
        self.env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin", "HYPRBRO_NO_LIVE": "1",
                    "HYPRBRO_ROOT": str(self.tree), "STUDIO_BRO": "/usr/bin/false"}
        for key in ("CONFIG", "CACHE", "DATA", "STATE"):
            self.env[f"XDG_{key}_HOME"] = str(self.home / key.lower())

    def register(self, **fields):
        record = {"version": 1, "windows_partuuid": PARTITION, "owner_uid": os.getuid(),
                  "initial_preferred": "ro", **fields}
        self.registration.write_text(json.dumps(record))
        self.registration.chmod(0o644)

    def command(self, *args):
        process = subprocess.run([sys.executable, "-IB", self.studio / "model.py", *args], env=self.env,
                                 capture_output=True, text=True, timeout=5)
        if not process.stdout:
            raise AssertionError(process.stderr)
        return process.returncode, json.loads(process.stdout)


class WindowsFiles(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory(prefix="studio-windows.")
        self.addCleanup(fixture.cleanup)
        self.fx = StudioFixture(Path(fixture.name))

    def request(self, *args, ok=True):
        code, result = self.fx.command(*args)
        self.assertIs(result["ok"], ok, (code, result))
        self.assertEqual(code, 0 if ok else 1)
        return result

    def pages(self):
        return {page["id"]: page for page in self.request("model", "--structure")["pages"]}

    def access(self, mode, pending):
        values = self.request("facts", "windows-files")["values"]
        self.assertEqual(values["preferred"]["current"], mode)
        self.assertEqual(values["effective"]["current"], "None")
        self.assertEqual("Pending." in values["effective"]["notice"], pending)

    def test_discovery_requires_a_valid_machine_registration_and_shipped_page(self):
        baseline = self.pages()
        self.assertNotIn("windows-files", baseline)
        self.fx.remnant.write_text(json.dumps({"contract": 1, "sections": self.fx_page()["sections"], "store": {}}))
        self.assertEqual(self.pages(), baseline)
        self.fx.register(owner_uid=os.getuid() + 1)
        self.assertEqual(self.pages(), baseline)
        self.fx.register()
        self.fx.registration.chmod(0o666)
        self.assertEqual(self.pages(), baseline)
        self.fx.register()
        self.assertEqual(set(self.pages()), {*baseline, "windows-files"})
        self.fx.page.unlink()
        self.assertEqual(self.pages(), baseline)
        self.request("set", "windows-files", "preferred", '"rw"', ok=False)
        self.assertFalse(self.fx.control.exists())

    def fx_page(self):
        return json.loads(self.fx.page.read_text())

    def test_all_modes_persist_in_the_normal_studio_route(self):
        self.fx.register()
        section = self.pages()["windows-files"]["sections"][0]
        self.assertEqual(section["options"][0]["default"], "ro")
        self.assertTrue(all(Path(choice["preview"]["image"]).is_file()
                            for choice in section["options"][0]["choices"]))
        self.access("ro", True)
        self.assertFalse(self.fx.control.exists())
        for mode in ("rw", "none", "ro", "none"):
            with self.subTest(mode=mode):
                self.request("set", "windows-files", "preferred", json.dumps(mode))
                self.access(mode, mode != "none")
                record = json.loads(self.fx.control.read_text())
                self.assertEqual(record, {"version": 1, "windows_partuuid": PARTITION, "preferred": mode})
                self.assertEqual(stat.S_IMODE(self.fx.control.stat().st_mode), 0o600)
        self.request("set", "windows-files", "preferred", '"other"', ok=False)
        self.access("none", False)
        self.request("unset", "windows-files", "preferred")
        self.access("ro", True)
        self.request("set", "windows-files", "preferred", '"rw"')
        self.request("defaults", "windows-files")
        self.access("ro", True)

    def test_stale_or_linked_preference_cannot_select_access(self):
        self.fx.register()
        self.request("set", "windows-files", "preferred", '"rw"')
        self.fx.register(windows_partuuid="f99bc064-9168-4a77-97e8-5bbe10f7c77d")
        self.access("none", False)
        self.fx.control.unlink()
        other = self.fx.home / "other.json"
        other.write_text('{"canary": true}\n')
        self.fx.control.symlink_to(other)
        self.access("none", False)
        self.request("set", "windows-files", "preferred", '"none"')
        self.assertEqual(other.read_text(), '{"canary": true}\n')

    def test_owner_rechecks_registration_before_writing(self):
        self.fx.register()
        argv = self.pages()["windows-files"]["store"]["set"]
        self.fx.registration.unlink()
        process = subprocess.run([*argv[:-1], "rw"], env=self.fx.env, capture_output=True, text=True, timeout=5)
        self.assertNotEqual(process.returncode, 0)
        self.assertFalse(self.fx.control.exists())


if __name__ == "__main__":
    unittest.main()
