"""The one question about the things in Windows: once, after Welcome, on a PC that still has its Windows."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "installer/migrate"))
import move_in_offer as offer


def drive(size, kind="ntfs", tran="nvme", parttype=None):
    part = {"name": "p3", "type": "part", "size": size, "partuuid": "1", "fstype": kind, "rm": False,
            "parttype": parttype or next(iter(offer.move_in_drive.BASIC))}
    return {"blockdevices": [{"name": "d", "type": "disk", "tran": tran, "rm": False, "children": [part]}]}


class Offer(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()), "nevan")
        self.state = self.home / ".local/state/hyprbro"
        (self.state / "welcome").mkdir(parents=True)
        self.account = self.home / "account"
        self.account.write_text("nevan\n")
        self.enterContext(patch.dict(os.environ, {"HOME": str(self.home)}))
        os.environ.pop("XDG_STATE_HOME", None)
        self.enterContext(patch.object(offer, "here", lambda: True))
        self.normal = self.enterContext(patch.object(offer.root_guard, "persistent_root", return_value=True))
        self.welcome(3600)

    def welcome(self, ago, **state):
        path = self.state / "welcome/state.json"
        path.write_text(json.dumps(state))
        then = path.stat().st_mtime - ago
        os.utime(path, (then, then))

    def test_a_pc_that_still_has_windows(self):
        with patch.object(offer, "here", self.__class__.real):
            self.assertTrue(offer.here(drive(400 << 30)))
            self.assertTrue(offer.here(drive(400 << 30, "BitLocker")))
            for other in (drive(1 << 30), drive(400 << 30, "ext4"), drive(400 << 30, tran="usb"), drive(400 << 30, parttype="x"), {}):
                self.assertFalse(offer.here(other))

    def test_it_is_due_once(self):
        self.assertTrue(offer.due(self.account))
        for name in ("move-in-offered", "move-in"):
            (self.state / name).touch()
            self.assertFalse(offer.due(self.account), name)
            (self.state / name).unlink()
        with patch.object(offer, "here", lambda: False):
            self.assertFalse(offer.due(self.account))

    def test_never_over_welcome_or_for_somebody_else(self):
        self.welcome(5)
        self.assertFalse(offer.due(self.account), "Welcome opened in this session")
        self.welcome(3600, show_again=True)
        self.assertFalse(offer.due(self.account), "Welcome opens at every sign-in")
        (self.state / "welcome/state.json").unlink()
        self.assertFalse(offer.due(self.account), "Welcome hasn't been open")
        self.welcome(3600)
        self.account.write_text("someone\n")
        self.assertFalse(offer.due(self.account))
        self.assertFalse(offer.due(self.home / "none"), "BrOS setup didn't make this PC")

    def test_a_saved_copy_leaves_it_to_the_next_normal_start(self):
        self.normal.return_value = False
        self.assertFalse(offer.due(self.account))
        self.assertFalse((self.state / "move-in-offered").exists())
        self.normal.return_value = True
        self.assertTrue(offer.due(self.account))

    def test_opening_move_in_answers_it(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "core/lib").mkdir(parents=True)
            (root / "installer/migrate").mkdir(parents=True)
            (root / "core/lib/hooks.sh").write_text((ROOT / "core/lib/hooks.sh").read_text() + "\nbro_live_ok() { :; }\n")
            (root / "installer/migrate/move_in_screen.py").write_text("")
            env = {"PATH": os.environ["PATH"], "HOME": str(self.home), "HYPRBRO_ROOT": folder, "XDG_RUNTIME_DIR": folder,
                   "WAYLAND_DISPLAY": "none"}
            result = subprocess.run(["bash", ROOT / "core/libexec/bro-movein"], env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.state / "move-in-offered").exists())


Offer.real = staticmethod(offer.here)

if __name__ == "__main__":
    unittest.main()
