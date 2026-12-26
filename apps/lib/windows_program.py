"""Somebody opened a Windows program: say what it is, and the ways that work.

    bro-apps windows FILE

Double-clicking a downloaded .exe did nothing at all. Nothing here runs it. If the person has an app that does run
such files, like Bottles, it gets the file.
"""
import os
from pathlib import Path
import re
import subprocess
import sys

HOUSE = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(HOUSE / "pipeup/lib"), str(HOUSE / "installer/migrate")]
import move_in_offer
import pipeup

OURS = "bros-windows-program.desktop"
WAYS = ("Windows programs don’t open on their own in BrOS. Here’s what works:\n\n"
        "·  If it’s an app: look for it in Apps. Many Windows apps have their own version there.\n"
        "·  If it’s a game: in Steam, choose Games, then Add a Non-Steam Game to My Library, and pick this file. In its "
        "Properties, under Compatibility, choose Proton.")
WINDOWS = "\n·  If it only works on Windows: restart and pick Windows in the startup menu."
NOT_ITS_NAME = {"setup", "install", "installer", "windows", "win", "win32", "win64", "x64", "x86", "x86_64", "amd64",
                "arm64", "32bit", "64bit", "bit", "user", "system", "release", "latest", "stable", "full", "online",
                "offline", "portable", "client", "web", "update", "updater", "launcher", "exe", "msi"}


def app_name(path):
    """What to look for in Apps: Discord from DiscordSetup.exe, Notepad++ from npp.8.6.Installer.x64.exe stays npp."""
    stem = re.sub(r"(?<=[a-z])(?=(?:Setup|Installer|Install|Launcher|Client|Portable|User)(?![a-z]))", " ", Path(path).stem)
    words = [word for word in re.split(r"[\s_.()\[\]-]+", stem) if word]
    name = []
    for word in words:
        if word.lower() in NOT_ITS_NAME or re.fullmatch(r"[vr]?[0-9]+[0-9a-z]*", word.lower()):
            if name:
                break
            continue
        name.append(word)
    return " ".join(name)


def runner(path):
    """An app somebody installed for such files, or None."""
    from gi.repository import Gio
    kind = Gio.File.new_for_path(path).query_info("standard::content-type", 0).get_content_type()
    return next((app for app in Gio.AppInfo.get_all_for_type(kind) if app.get_id() != OURS), None)


def main(path):
    if app := runner(path):
        from gi.repository import Gio
        return 0 if app.launch([Gio.File.new_for_path(path)]) else 1
    name = Path(path).name
    with pipeup.Wait("Apps", f"{name if len(name) < 44 else name[:40] + '…'} is for Windows", "", cancel="Close") as card:
        card.say(WAYS + (WINDOWS if move_in_offer.here() else ""), accept="Look in Apps")
        while not (chosen := card.pressed(3600)):
            pass
    if chosen == "accept":
        subprocess.Popen([str(HOUSE / "apps/bin/bro-apps")], start_new_session=True,
                         env=os.environ | {"HYPRBRO_APPS_QUERY": app_name(path)})
    return 0


if __name__ == "__main__":
    sys.exit(main(os.path.abspath(sys.argv[1])))
