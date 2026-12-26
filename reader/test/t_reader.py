"""The switch that reads the screen aloud, with small packages of the test's own and stand-ins for the download and
the service manager. Nothing else is on the path, so the real ones can't be reached."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SITE = "usr/lib/python%d.%d/site-packages" % sys.version_info[:2]
STAND_IN = f"""#!{sys.executable}
import json, shutil, sys
from pathlib import Path
here = Path(__file__).resolve().parent
name, args = Path(__file__).name, sys.argv[1:]
with (here / "calls").open("a") as log: print(json.dumps([name, *args]), file=log)
switch = here / "enabled"
if name == "curl":
    if (here / "offline").exists(): sys.exit(6)
    for url in args:
        if url.startswith("https://"): shutil.copy(here / "archive" / url.rsplit("/", 1)[1], args[args.index("--output-dir") + 1])
elif name == "systemctl" and args[1] == "is-enabled":
    print("enabled" if switch.exists() else "disabled")
elif name == "systemctl" and args[1] == "enable":
    switch.touch()
elif name == "systemctl" and args[1] == "disable":
    switch.unlink(missing_ok=True)
"""


class Reader(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.bin, self.program = Path(folder.name) / "bin", Path(folder.name) / "reader"
        self.voice = Path(folder.name) / "data/bros-reader"
        (self.bin / "archive").mkdir(parents=True)
        self.program.mkdir()
        for name in ("curl", "systemctl", "systemd-run", "nm-online", "glib-compile-schemas"):
            (self.bin / name).write_text(STAND_IN)
            (self.bin / name).chmod(0o755)
        for name in ("reader.py", "kit.py", "start.py"):
            shutil.copy(ROOT / "reader" / name, self.program)
        self.release("orca-1-1-any.pkg.tar.zst")

    def release(self, file):
        """A release that names this package, and the package on the archive."""
        with tarfile.open(self.bin / "archive" / file, "w:zst") as tar:
            for name in (f"{SITE}/orca/__init__.py", "usr/bin/orca", "usr/bin/other", "etc/speech-dispatcher/kept",
                         "usr/share/locale/en/words", "usr/share/locale/xx/words"):
                part = tarfile.TarInfo(name)
                part.size = len(file)
                tar.addfile(part, io.BytesIO(file.encode()))
        pin = hashlib.sha256((self.bin / "archive" / file).read_bytes()).hexdigest()
        (self.program / "packages").write_text(f"{pin} {file} {SITE}/orca/ usr/bin/orca etc/speech-dispatcher/ usr/share/locale/\n")

    def reader(self, *words, good=True, program="reader.py"):
        run = subprocess.run([sys.executable, "-ISB", self.program / program, *words], text=True, capture_output=True, timeout=60,
                             env={"PATH": str(self.bin), "HOME": os.environ["HOME"], "XDG_DATA_HOME": str(self.voice.parent), "LANG": "C.UTF-8"})
        self.assertEqual(run.returncode == 0, good, run.stdout + run.stderr)
        return run.stdout + run.stderr

    def calls(self, name):
        log = self.bin / "calls"
        return [c[1:] for c in map(json.loads, log.read_text().splitlines() if log.exists() else []) if c[0] == name]

    def test_on_fetches_into_its_own_folder_and_remove_takes_it_away(self):
        self.assertEqual(json.loads(self.reader("get")), {"on": False, "ready": False})
        self.assertIn("isn’t being read", self.reader())
        self.assertFalse(self.calls("curl"))
        self.assertIn("can’t read the bar", self.reader("on"))
        self.assertEqual(self.calls("curl")[0][-1], "https://archive.archlinux.org/packages/o/orca/orca-1-1-any.pkg.tar.zst")
        self.assertTrue((self.voice / "usr/bin/orca").exists() and (self.voice / "usr/share/locale/en/words").exists())
        self.assertFalse((self.voice / "usr/bin/other").exists() or (self.voice / "usr/share/locale/xx").exists(), "more than it needs")
        self.assertEqual(json.loads(self.reader("get")), {"on": True, "ready": True})
        self.assertIn("remove the reading voice", self.reader("off"))
        self.reader("set", "on", "on")
        self.assertEqual(len(self.calls("curl")), 1, "a second start downloaded again")
        self.reader("remove")
        self.assertEqual([p.name for p in self.voice.parent.iterdir()], [])
        self.assertEqual(json.loads(self.reader("get")), {"on": False, "ready": False})

    def test_a_failed_or_wrong_download_leaves_things_as_they_were(self):
        archive = self.bin / "archive/orca-1-1-any.pkg.tar.zst"
        archive.write_bytes(archive.read_bytes() + b"x")
        self.assertIn("Check your connection", self.reader("on", good=False))
        (self.bin / "offline").touch()
        self.assertIn("Check your connection", self.reader("on", good=False))
        self.assertFalse(json.loads(self.reader("get", "on")))
        self.assertEqual([p.name for p in self.voice.parent.iterdir()], [])
        (self.bin / "offline").unlink()
        self.release("orca-1-1-any.pkg.tar.zst")
        self.reader("on")
        self.release("orca-2-1-any.pkg.tar.zst")
        (self.bin / "offline").touch()
        self.reader("on")   # offline after an update: the voice that is here still reads
        self.assertIn("orca-1-1", (self.voice / "usr/bin/orca").read_text())

    def test_a_release_that_moved_on_fetches_the_new_voice_by_itself(self):
        self.reader("on")
        self.release("orca-2-1-any.pkg.tar.zst")
        (self.voice / SITE).rename(self.voice / "usr/lib/old")  # another Python: the old voice can't start
        self.reader(program="start.py")
        asked, = self.calls("systemd-run")      # outside the service, which it starts again
        self.assertEqual(asked[-1], "renew")
        (self.bin / "offline").touch()
        starts = len(self.calls("systemctl"))
        self.reader("renew", good=False)
        self.assertNotIn("restart", [c[1] for c in self.calls("systemctl")[starts:]], "no connection, and it went round again")
        self.assertIn("orca-1-1", (self.voice / "usr/bin/orca").read_text())
        (self.bin / "offline").unlink()
        self.reader("renew")
        self.assertIn("orca-2-1", (self.voice / "usr/bin/orca").read_text())
        self.assertEqual(self.calls("systemctl")[-1][1], "restart")
        self.release("orca-3-1-any.pkg.tar.zst")
        self.reader("off")
        self.reader("renew")
        self.assertIn("orca-2-1", (self.voice / "usr/bin/orca").read_text(), "it downloaded while off")

    def test_the_list_fits_what_bros_ships(self):
        ships = dict(line.split()[:2] for line in (ROOT / "installer/factory/target-packages.txt").read_text().splitlines() if line.strip())
        rows = [line.split() for line in (ROOT / "reader/packages").read_text().splitlines()]
        self.assertFalse({row[1].rsplit("-", 3)[0] for row in rows} & set(ships))
        python = "usr/lib/python" + ".".join(ships["python"].split(".")[:2]) + "/"
        wrong = [part for row in rows for part in row[2:] if part.startswith("usr/lib/python") and not part.startswith(python)]
        self.assertFalse(wrong, "BrOS moved to another Python: make reader/packages again (reader/README.md)")


if __name__ == "__main__":
    unittest.main()
