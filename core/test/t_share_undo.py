"""Legacy core hook behavior when Undo meets personal screen sharing files."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core/lib"))
import update


class LegacyPicker(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.old = home / "old/hypr/xdph.conf"
        self.old.parent.mkdir(parents=True)
        self.old.write_text("screencopy {\n    allow_token_by_default = true\n}")
        self.policy = home / "config/hypr/xdph.conf"
        self.policy.parent.mkdir(parents=True)
        self.offer = self.policy.with_name("xdph.conf.hyprbro-new")
        self.target = home / "personal"
        self.target.write_text("custom_picker_binary = my-picker\n")
        state = home / "state/hyprbro"
        self.enterContext(patch.multiple(update, HOME=home, STATE=state / "updates", RELEASE=home))
        self.enterContext(patch.dict(os.environ, HOME=str(home), HYPRBRO_ROOT=str(ROOT),
                                     HYPRBRO_COMPONENT="core", HYPRBRO_STATE=str(state),
                                     HYPRBRO_CONFIG=str(home / "config/hyprbro"),
                                     HYPRBRO_HYPR=str(self.policy.parent), HYPRBRO_NO_LIVE="1"))
        self.enterContext(patch.object(update, "shell", side_effect=self.legacy))

    def hook(self, command):
        subprocess.run(["bash", "-ec", '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; ' + command,
                        "hook", self.old, self.policy], check=True, timeout=5)

    def legacy(self, tree, *args, **kwargs):
        self.assertEqual(tree, self.old.parents[1])
        # The previous install hook unconditionally passed this path
        # through the common copy helper.
        self.hook('bro_put "$1" "$2"')

    def install(self):
        update.install("old", ["core"])

    def test_interrupted_offer(self):
        self.policy.symlink_to(self.target)
        self.offer.symlink_to("missing")
        with patch.object(update, "restore_picker_offer"):
            self.install()
        self.assertEqual(self.offer.read_bytes(), self.old.read_bytes())
        update.restore_picker_offer()
        update.restore_picker_offer()
        self.install()
        self.hook("bro_unput_all")
        self.assertEqual(self.policy.readlink(), self.target)
        self.assertEqual(self.target.read_text(), "custom_picker_binary = my-picker\n")
        self.assertEqual(self.offer.readlink(), Path("missing"))

    def test_directory_and_edits(self):
        self.hook('bro_put "$1" "$2"')
        self.policy.write_text("personal")
        self.offer.mkdir()
        file = self.offer / "xdph.conf"
        file.write_text("second personal file")
        self.install()
        self.assertEqual(self.policy.read_text(), "personal")
        self.assertEqual(file.read_text(), "second personal file")

    def test_private_copy_of_default(self):
        self.policy.write_bytes(self.old.read_bytes())
        self.policy.chmod(0o600)
        self.install()
        self.hook("bro_unput_all")
        self.assertEqual(self.policy.read_bytes(), self.old.read_bytes())
        self.assertEqual(self.policy.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
