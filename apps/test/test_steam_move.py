"""One click brings Flathub's Steam over: games, saves and sign-in, by renames in a made-up home."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps/lib"))
import steam_move as steam
import steam_start as start


class Move(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name) / "home"
        self.sandbox = self.home / ".var/app" / steam.APP
        self.old, self.new = self.home / steam.FLATPAK, self.home / steam.NATIVE
        self.enterContext(patch.dict(os.environ, {"HOME": str(self.home), "HYPRBRO_NO_LIVE": "1"}))
        os.environ.pop("XDG_DATA_HOME", None)
        self.enterContext(patch.object(steam, "running", return_value=False))
        self.put(self.old / "steam.sh", "their client")
        self.put(self.old / "config/loginusers.vdf", '"users"\n{\n"1"\n{\n"AccountName" "somebody"\n}\n}\n')
        self.put(self.sandbox / ".steam/registry.vdf", "their sign-in")
        for app in ("10", "20"):
            self.game(self.old, app)

    @staticmethod
    def put(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def game(self, folder, app, text="game"):
        self.put(folder / f"steamapps/appmanifest_{app}.acf", f'"AppState"\n{{\n"appid" "{app}"\n"installdir" "Game {app}"\n}}\n')
        self.put(folder / f"steamapps/common/Game {app}/play", f"{text} {app}")
        self.put(folder / f"steamapps/compatdata/{app}/save", f"{text} save {app}")

    def files(self, folder):
        return {str(path.relative_to(folder)): path.read_text() for path in folder.rglob("*") if path.is_file()}

    def test_everything_comes_along(self):
        self.put(self.old / "steamapps/libraryfolders.vdf", f'"path" "{self.old}"\n"path" "/drive/Steam"\n')
        before = self.files(self.old) | {"steamapps/libraryfolders.vdf": f'"path" "{self.new}"\n"path" "/drive/Steam"\n'}
        self.put(self.sandbox / ".config/unity3d/Studio/Game/save", "native save")
        self.put(self.sandbox / ".config/unity3d/Studio/prefs", "theirs")
        self.put(self.home / ".config/unity3d/Studio/prefs", "mine")
        self.put(self.sandbox / "Games/steamapps/appmanifest_30.acf", "second library")
        self.put(self.sandbox / ".factorio/save", "dot folder")
        for left in (".bashrc", ".config/autostart/x.desktop", ".cache/x", ".local/share/applications/x.desktop"):
            self.put(self.sandbox / left, "not a save")
        self.assertEqual(steam.move(), 2)
        self.assertEqual(self.files(self.new), before)
        self.assertEqual({name: text for name, text in self.files(self.home).items()
                          if not name.startswith((".var/", steam.NATIVE))},
                         {".steam/registry.vdf": "their sign-in", ".config/unity3d/Studio/Game/save": "native save",
                          ".config/unity3d/Studio/prefs": "mine", "Games/steamapps/appmanifest_30.acf": "second library",
                          ".factorio/save": "dot folder"})
        self.assertEqual((self.sandbox / ".config/unity3d/Studio/prefs").read_text(), "theirs")
        self.assertIsNone(steam.other())

    def test_a_steam_that_was_only_opened_makes_room(self):
        self.put(self.new / "steam.sh", "unused client")
        (self.home / ".steam").mkdir()
        (self.home / ".steam/steam").symlink_to(self.new)
        self.put(self.home / ".steam/registry.vdf", "nobody")
        self.assertEqual(steam.move(), 2)
        self.assertEqual((self.new / "steam.sh").read_text(), "their client")
        self.assertEqual((self.home / ".steam/registry.vdf").read_text(), "their sign-in")
        self.assertEqual([path.read_text() for path in self.sandbox.rglob("steam.sh")], ["unused client"])

    def test_a_steam_in_use_gets_the_games_it_lacks(self):
        self.put(self.new / "steam.sh", "my client")
        self.put(self.new / "config/loginusers.vdf", '"AccountName" "me"')
        self.game(self.new, "10", "mine")
        self.assertEqual(steam.other(), self.old)
        os.rename(self.old / "steamapps/common/Game 20", self.new / "steamapps/common/Game 20")  # an earlier try was cut off
        self.assertEqual(steam.move(), 2)
        self.assertEqual((self.new / "steam.sh").read_text(), "my client")
        self.assertEqual((self.new / "steamapps/compatdata/10/save").read_text(), "mine save 10")
        self.assertEqual((self.new / "steamapps/compatdata/20/save").read_text(), "game save 20")
        self.assertEqual((self.old / "steamapps/compatdata/10/save").read_text(), "game save 10")
        self.assertIsNone(steam.other())

    def test_nothing_moves_while_a_steam_is_open_or_on_another_drive(self):
        before = self.files(self.home)
        with patch.object(steam, "running", return_value=True), self.assertRaisesRegex(steam.Problem, "Close Steam"):
            steam.move()
        with patch.object(steam.os, "rename", side_effect=OSError(18, "Invalid cross-device link")), \
                self.assertRaisesRegex(steam.Problem, "different drive"):
            steam.move()
        self.assertEqual(self.files(self.home), before)
        self.assertEqual(steam.other(), self.old)

    def test_a_folder_that_doesnt_work_elsewhere_goes_back(self):
        self.old.rename(self.home / "elsewhere")
        self.old.symlink_to(os.path.relpath(self.home / "elsewhere", self.old.parent))
        with self.assertRaisesRegex(steam.Problem, "back where they were"):
            steam.move()
        self.assertEqual(steam.other(), self.old)

    def test_the_launcher_of_the_same_name_is_not_a_steam_that_is_open(self):
        script = self.put(self.home / "steam", '#!/bin/sh\n"$@"\n')
        script.chmod(0o755)
        ask = f"import sys; sys.path.insert(0, {str(ROOT / 'apps/lib')!r}); import steam_move; print(steam_move.running())"
        done = subprocess.run([script, sys.executable, "-c", ask], text=True, capture_output=True, check=True)
        self.assertEqual(done.stdout, "False\n")
        with subprocess.Popen([script, "sleep", "30"]) as other:
            try:
                done = subprocess.run([sys.executable, "-c", ask], text=True, capture_output=True, check=True)
                self.assertEqual(done.stdout, "True\n")
            finally:
                subprocess.run(["pkill", "-P", str(other.pid)])

    def test_opening_steam_asks_first(self):
        class Card:
            said = []

            def __init__(self, *_, **__):
                self.answers = list(answers)

            def __enter__(self):
                return self

            def __exit__(self, *_):
                pass

            def say(self, prompt=None, **change):
                self.said.append(prompt)

            def pressed(self, seconds=0):
                return self.answers.pop(0)

        with (patch.object(start.pipeup, "Wait", Card), patch.object(start, "setup") as setup,
              patch.object(start.os, "fork", side_effect=AssertionError("set up a second Steam")),
              patch.object(start.subprocess, "Popen") as opened, patch.object(steam, "removable", return_value=True),
              patch.object(steam, "remove") as remove):
            self.assertEqual(start.main(["setup", "-silent"]), 1)
            answers = ["cancel"]
            self.assertEqual(start.main(["setup", "steam://run/10"]), 1)
            self.assertEqual(opened.call_args.args[0], ["flatpak", "run", steam.APP, "steam://run/10"])
            self.assertTrue(self.old.is_dir())
            (self.old / "steam.sh").chmod(0o755)
            answers = ["accept", "accept"]
            self.assertEqual(start.main(["setup"]), 0)
            remove.assert_called_once_with()
            setup.assert_not_called()
        self.assertIn("Your 2 games are in the Steam in BrOS. Remove the other Steam? Nothing you need is left in it.", Card.said)
        self.assertFalse(self.old.exists())


if __name__ == "__main__":
    unittest.main()
