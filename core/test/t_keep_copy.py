#!/usr/bin/env python3
"""Keep this copy without a visible terminal: the real worker, with stand-ins for sudo and the restore tool."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from datetime import datetime
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "session"))
import keep_copy

# Asks like sudo on its terminal, and like limine-snapper-sync 1.32 around its restore.
SUDO = r"""#!/usr/bin/env bash
echo "$*" >>"$HOME/ran"
case "$1 ${2:-}" in
    "-v ") for try in 1 2 3; do
               printf '%s' "$SUDO_PROMPT" >/dev/tty; read -rs answer </dev/tty; echo
               [[ $answer = "sésame 1" ]] && exit 0
               echo "Sorry, try again."
           done; exit 1 ;;
    *"/limine-snapper-sync --restore")
        [[ -t 0 ]] || exit 9
        [[ ! -f $HOME/refused ]] || { echo "Aborting limine-snapper-restore: pre hook failed"; exit 2; }
        [[ ! -f $HOME/strange ]] || { printf ' [s] Select another snapshot\nChoice [s/r/c]: '; read -r _; exit 3; }
        printf '\n Restore snapshot 21 (method: replace)?\n [r] restore | [l] list | [c] cancel\n\n\e[33mChoice [r/l/c]: \e[0m'
        read -r answer; [[ $answer = r ]] || exit 4
        printf '\nDescription for backup subvolume @: '; read -r answer; [[ -z $answer ]] || exit 5
        printf 'Mounting Btrfs...\nSuccess: → done\n\nRestore complete. Reboot now? [Y/n]: '
        read -r answer; [[ $answer = n ]] || echo "REBOOT" >>"$HOME/ran" ;;
esac
"""


class KeepCopy(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.home / "bin").mkdir()
        (self.home / "bin/sudo").write_text(SUDO)
        (self.home / "bin/sudo").chmod(0o755)
        self.enterContext(patch.dict(os.environ, HOME=str(self.home), HYPRBRO_STATE=str(self.home),
                                     PATH=f"{self.home}/bin:/usr/bin"))
        self.seen = []

    def keep(self, *passwords, quiet=30):
        given = iter(passwords)

        def password(again):
            self.seen.append("wrong" if again else "asked")
            return next(given)
        return keep_copy.keep(password, lambda: self.seen.append("working"), quiet)

    def ran(self):
        return (self.home / "ran").read_text().splitlines()

    def test_one_yes_and_the_password(self):
        self.assertTrue(self.keep("sésame 1"))
        self.assertEqual(self.seen, ["asked", "working"])
        self.assertIn("/usr/bin/limine-snapper-sync --restore --no-mutex", self.ran())
        self.assertTrue(self.ran()[-1].endswith("signin_check.py kept"))
        self.assertNotIn("REBOOT", self.ran())
        self.assertNotIn("sésame", (self.home / "keep-copy.log").read_text())

    def test_a_wrong_password_is_asked_again(self):
        self.assertTrue(self.keep("no", "sésame 1"))
        self.assertEqual(self.seen, ["asked", "wrong", "working"])

    def test_not_now_at_the_password_changes_nothing(self):
        with self.assertRaises(keep_copy.Canceled):
            self.keep(None)
        self.assertEqual((self.ran(), self.seen), (["-v"], ["asked"]))

    def test_what_does_not_work_says_so(self):
        for trouble in ("refused", "strange"):
            (self.home / trouble).touch()
            self.assertFalse(self.keep("sésame 1", quiet=1), trouble)
            self.assertFalse(self.ran()[-1].endswith("kept"))
            (self.home / trouble).unlink()

    def test_the_copy_is_named_by_version_and_day(self):
        release, entry = self.home / "identity", self.home / "entry"
        release.write_text("# BrOS identity\nBROS_VERSION=2026.12.4\n")
        with patch.multiple(keep_copy, RELEASE=release, STARTED=entry):
            self.assertEqual(keep_copy.name(), "BrOS 12.4")
            real = Path.read_text
            line = "root=UUID=1 rootflags=subvol=/@/.snapshots/21/snapshot rw"
            with patch.object(Path, "read_text", lambda path: line if str(path) == "/proc/cmdline" else real(path)):
                for name, made in (("BrOS.Snapshots.21-----2026-12-21-20-14-36.BrOS", datetime(2026, 12, 21, 20, 14, 36)),
                                   ("BrOS.Snapshots.20-----2026-12-20-20-14-36.BrOS", None), ("BrOS.BrOS", None)):
                    entry.write_bytes(b"\6\0\0\0" + name.encode("utf-16-le") + b"\0\0")
                    self.assertEqual(keep_copy.started_from(), made)
                entry.write_bytes(b"\6\0\0\0" + "BrOS.Snapshots.21-----2026-12-25-03-58-32.BrOS".encode("utf-16-le"))
                self.assertEqual(keep_copy.name(), "BrOS 12.4, from Friday, December 25, 3:58 AM")


if __name__ == "__main__":
    unittest.main()
