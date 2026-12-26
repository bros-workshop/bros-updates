"""An update's new NVIDIA driver brings the matching graphics files for Flathub apps. Made-up driver versions in a
made-up Flathub on this disk, read by the real flatpak."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import app_graphics as g

OLD, NEW, LATER = "620.73.04", "630.10.01", "640.05"
GL = "org.freedesktop.Platform.GL"
EXTENSION = """
[Extension {id}]
version=1.4
directory=lib/{place}
subdirectories=true
no-autodownload=true
download-if=active-gl-driver
enable-if=active-gl-driver
"""


def files(version):
    return {(f"{GL}{bits}.nvidia-", version.replace(".", "-"), "x86_64", "1.4") for bits in ("", "32")}


class Rule(unittest.TestCase):
    def test_every_kind_in_use_is_needed_for_the_new_driver(self):
        self.assertEqual(g.missing(files(OLD), NEW), [f"{GL}.nvidia-630-10-01/x86_64/1.4", f"{GL}32.nvidia-630-10-01/x86_64/1.4"])
        self.assertEqual(g.missing(files(OLD) | files(NEW), NEW), [])
        half = {row for row in files(NEW) if "GL32" in row[0]}
        self.assertEqual(g.missing(files(OLD) | half, NEW), [f"{GL}.nvidia-630-10-01/x86_64/1.4"])
        self.assertEqual(g.missing(set(), NEW), [])

    def test_the_driver_comes_from_the_package_version(self):
        for package, driver in (("620.73.04-2", OLD), ("1:640.05-1.1", LATER), ("640.05", LATER), ("strange", "")):
            self.assertEqual(g.release_driver(package), driver)

    def test_the_driver_comes_from_the_release_on_offer(self):
        lock = json.dumps({"packages": {"a": {"name": "lib32-nvidia-utils", "version": "1-1"},
                                        "b": {"name": "nvidia-utils", "version": NEW + "-1"}}})
        git = lambda *args, check=True: types.SimpleNamespace(returncode=0, stdout=str(len(lock)) if args[0] == "cat-file" else lock)
        self.assertEqual(g.locked_driver(git, "0" * 40), NEW)


@unittest.skipUnless(shutil.which("flatpak"), "flatpak")
class Flathub(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = Path(cls.enterClassContext(tempfile.TemporaryDirectory(prefix="bros-flathub-")))
        cls.export("org.freedesktop.Platform", "24.08", "[Runtime]\nname=org.freedesktop.Platform\n"
                   + EXTENSION.format(id=GL, place="GL"), "usr")
        for version in (OLD, NEW):
            for start, number, _, branch in files(version):
                cls.export(start + number, branch, f"[Runtime]\nname={start}{number}\n\n[ExtensionOf]\n"
                           "ref=runtime/org.freedesktop.Platform/x86_64/24.08\n", "files")
        cls.export(g.STEAM, "stable", f"[Application]\nname={g.STEAM}\nruntime=org.freedesktop.Platform/x86_64/24.08\n"
                   "command=x\n" + EXTENSION.format(id=GL + "32", place="GL32"), "files", app=True)
        subprocess.run(["flatpak", "build-update-repo", cls.repo / "repo"], check=True, capture_output=True)
        env = os.environ | {"HOME": str(cls.repo), "XDG_DATA_HOME": str(cls.repo / "data"), "FLATPAK_GL_DRIVERS": "nvidia-620-73-04"}
        for args in (["remote-add", "--user", "--no-gpg-verify", "flathub", f"file://{cls.repo}/repo"],
                     ["install", "--user", "--noninteractive", "flathub", g.STEAM]):
            subprocess.run(["flatpak", *args], check=True, capture_output=True, env=env)

    @classmethod
    def export(cls, name, branch, metadata, inside, app=False):
        tree = cls.repo / name
        (tree / inside).mkdir(parents=True)
        (tree / "files").mkdir(exist_ok=True)
        (tree / "export").mkdir()
        (tree / inside / "data").write_bytes(os.urandom(400_000))
        (tree / "metadata").write_text(metadata)
        kind = [] if app else ["--runtime", "--files=" + inside]
        subprocess.run(["flatpak", "build-export", "--arch=x86_64", *kind, cls.repo / "repo", tree, branch],
                       check=True, capture_output=True)

    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="bros-home-")))
        self.said, stubs, self.running = home / "said", home / "stubs", home / "version"
        stubs.mkdir()
        self.package = home / "package"
        for name, script in (("pacman", f'echo "nvidia-utils $(cat {self.package})"'),
                             ("notify-send", f'printf "%s\\n" "$*" >>{self.said}; case "$*" in *get=*) echo get;; esac')):
            (stubs / name).write_text("#!/bin/sh\n" + script + "\n")
            (stubs / name).chmod(0o755)
        self.enterContext(mock.patch.dict(os.environ, {
            "HOME": str(home), "XDG_DATA_HOME": str(home / "data"), "XDG_RUNTIME_DIR": str(home),
            "PATH": f"{stubs}:{os.environ['PATH']}"}))
        self.enterContext(mock.patch.object(g, "RUNNING", self.running))
        self.driver(OLD, OLD)
        shutil.copytree(self.repo / "data", home / "data", symlinks=True)
        self.assertEqual(g.installed(), files(OLD))

    def flatpak(self, *args):
        subprocess.run(["flatpak", *args], check=True, capture_output=True, stdin=subprocess.DEVNULL)

    def driver(self, runs, on_disk):
        self.running.write_text(runs + "\n")
        self.package.write_text(on_disk + "-1")

    def offer(self, driver):
        with mock.patch.object(g, "locked_driver", return_value=driver):
            return g.offer(None, "commit")

    def after_update(self):
        with contextlib.redirect_stdout(io.StringIO()) as said:
            g.after_update()
        return said.getvalue()

    def test_an_update_brings_them_and_says_their_size(self):
        self.assertIsNone(self.offer(OLD))
        offer = self.offer(NEW)
        self.assertGreater(offer["bytes"], 700_000)
        self.assertEqual(offer["note"], "Includes new graphics files for Steam, about 1 MB.")
        self.assertEqual(self.after_update(), "")
        self.driver(OLD, NEW)
        self.assertEqual(self.after_update(), "Downloading graphics files for Steam…\nSteam is ready for the new driver.\n")
        self.assertEqual(g.installed(), files(OLD) | files(NEW), "the old ones stay, for going back")
        pins = subprocess.run(["flatpak", "pin", "--user"], capture_output=True, text=True).stdout
        self.assertNotIn("630-10-01", pins)
        self.driver(NEW, NEW)
        g.signin()
        self.assertFalse(self.said.exists(), "nothing is missing, so sign-in says nothing")

    def test_offline_the_update_still_finishes_and_sign_in_asks(self):
        self.flatpak("remote-modify", "--user", f"--url=file://{self.repo}/gone", "flathub")
        self.assertEqual(self.offer(NEW), {"bytes": 0, "note": "Includes new graphics files for Steam."})
        self.driver(OLD, NEW)
        self.assertIn("BrOS offers them again when you sign in.", self.after_update())
        self.assertEqual(g.installed(), files(OLD))
        self.flatpak("remote-modify", "--user", f"--url=file://{self.repo}/repo", "flathub")
        self.driver(NEW, NEW)
        g.signin()
        self.assertEqual(g.installed(), files(OLD) | files(NEW))
        self.assertIn("Steam is ready.", self.said.read_text())

    def test_a_driver_flathub_does_not_have_yet_is_named_before_the_update(self):
        offer = self.offer(LATER)
        self.assertEqual(offer["bytes"], 0)
        self.assertIn("Flathub doesn’t have it for Steam yet", offer["note"])


if __name__ == "__main__":
    unittest.main()
