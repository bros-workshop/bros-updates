"""Opening a Windows program says what works, and never runs it."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps/lib"))
import windows_program as program


class Card:
    def __init__(self, answer):
        self.answer, self.said = answer, []

    def __call__(self, source, title, prompt, **buttons):
        self.title = title
        return self

    def __enter__(self):
        return self

    def __exit__(self, *problem):
        pass

    def say(self, prompt, **change):
        self.said.append(prompt)

    def pressed(self, seconds):
        return self.answer


class WindowsProgram(unittest.TestCase):
    def test_the_name_to_look_for(self):
        for file, name in (("DiscordSetup.exe", "Discord"), ("Firefox Installer.exe", "Firefox"), ("vlc-3.0.21-win64.exe", "vlc"),
                           ("Obsidian-1.7.7.exe", "Obsidian"), ("SpotifySetup (1).exe", "Spotify"), ("setup.exe", ""),
                           ("OBS-Studio-31.0-Windows-x64-Installer.exe", "OBS Studio"), ("7z2409-x64.exe", ""),
                           ("EpicGamesLauncherInstaller.msi", "EpicGames")):
            self.assertEqual(program.app_name(file), name, file)

    def test_the_card(self):
        for windows, answer in ((True, "accept"), (False, "cancel")):
            card = Card(answer)
            with patch.object(program.pipeup, "Wait", card), patch.object(program, "runner", lambda path: None), \
                    patch.object(program.move_in_offer, "here", lambda: windows), patch.object(program.subprocess, "Popen") as opened:
                self.assertEqual(program.main("/home/person/Downloads/DiscordSetup.exe"), 0)
            self.assertEqual(card.title, "DiscordSetup.exe is for Windows")
            self.assertEqual("startup menu" in card.said[0], windows)
            self.assertEqual(opened.called, answer == "accept")
            if opened.called:
                self.assertEqual(opened.call_args.kwargs["env"]["HYPRBRO_APPS_QUERY"], "Discord")

    def test_the_file_types_and_an_app_that_runs_them(self):
        with tempfile.TemporaryDirectory() as folder:
            share = Path(folder, "share/applications")
            share.mkdir(parents=True)
            file = Path(folder, "Setup.exe")
            file.write_bytes(b"MZ" + bytes(58) + (64).to_bytes(4, "little") + b"PE\0\0" + bytes(400))
            entry = (ROOT / "apps/share" / program.OURS).read_text().replace("Exec=bro ", "Exec=/bin/true ")
            (share / program.OURS).write_text(entry)
            ask = ("import sys; sys.path.insert(0, sys.argv[1]); import windows_program as p; from gi.repository import Gio;"
                   "kind = Gio.File.new_for_path(sys.argv[2]).query_info('standard::content-type', 0).get_content_type();"
                   "app = p.runner(sys.argv[2]);"
                   "print(Gio.AppInfo.get_default_for_type(kind, False).get_id(), app and app.get_id())")

            def found():
                subprocess.run(["update-desktop-database", share], check=True)
                env = {"HOME": folder, "PATH": "/usr/bin", "XDG_DATA_HOME": folder + "/share", "XDG_DATA_DIRS": "/usr/share"}
                return subprocess.run([sys.executable, "-IB", "-c", ask, ROOT / "apps/lib", file], env=env, text=True,
                                      capture_output=True, check=True).stdout.split()
            self.assertEqual(found(), [program.OURS, "None"])
            (share / "bottles.desktop").write_text("[Desktop Entry]\nType=Application\nName=Bottles\nExec=/bin/true %f\n"
                                                   "MimeType=application/vnd.microsoft.portable-executable;application/x-msdownload;\n")
            self.assertEqual(found()[1], "bottles.desktop")


if __name__ == "__main__":
    unittest.main()
