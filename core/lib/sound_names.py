"""What people call the things that make sound: one name for each app, game, and part of BrOS.

The audio service knows a program by whatever it calls itself: "BigBroVoice", "discord", "WEBRTC VoiceEngine", "NovaDrift.exe".
The Mixer, `bro` and Big Bro all read the name from here. Names of ordinary programs come from the app menu, then from the
list of programs Big Bro explains (bigbro/processes.toml).
"""
from functools import lru_cache
import os
from pathlib import Path
import re
import sys

from product_names import NAMES

REPO = Path(__file__).resolve().parents[2]
BIG_BRO = "bros.bigbro"          # the application.id of everything he says, so it all shares one volume
OURS = {BIG_BRO: NAMES["investigator"], "bigbrovoice": NAMES["investigator"], "bigbroinbox": NAMES["investigator"],
        "bigbroears": NAMES["investigator"], "speakeasyears": NAMES["voice_typing"],
        "boombox": NAMES["sounds"], "hyprbro-arcade": NAMES["game_settings"], "hypr-player": "Video player",
        "noctalia": NAMES["desktop_bar"], "noctalia spectrum": NAMES["desktop_bar"],
        "wallpaper32.exe": "Wallpaper Engine", "wallpaper64.exe": "Wallpaper Engine", "wallpaperui.exe": "Wallpaper Engine",
        "wallpaperengine-audioprocessing": "Wallpaper Engine"}
ICONS = {NAMES["investigator"]: "glyph:diamond", NAMES["sounds"]: "glyph:music", NAMES["game_settings"]: "glyph:device-gamepad-2",
         NAMES["desktop_bar"]: "glyph:layout-navbar", "Video player": "glyph:player-play"}     # drawn by the Mixer panel
RETIRED = {"bigbrovoice", "bigbroinbox"}      # nothing plays under these any more, so what is remembered for them is over
# A part inside many programs, and what to call its saved volume when no program is there to ask.
ENGINES = {"webrtc voiceengine": "Voice calls", "chromium": "Web apps", "chromium input": "Web apps", "electron": "Web apps",
           "fmod audio": "Some games", "sdl application": "Some games", "audiostream": "Some games", "openal soft": "Some games"}
RUNTIMES = re.compile(r"(?:electron\d*|wine(?:64)?(?:-preloader)?|python[\d.]*|java|node|mono|bwrap|proton)$")
PLAIN = re.compile(r"[a-z0-9._+-]+$|.*\.exe$", re.S)      # reads like the name of a file


def pretty(name):
    """ "NovaDrift.exe" -> "Nova Drift". Anything else stays as it is."""
    if not name.casefold().endswith(".exe"):
        return name
    words = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[a-z]{3})(?=\d$)", " ", name[:-4].replace("_", " "))
    return re.sub(r"[ -](?:Win64|Win32)[ -]Shipping$", "", words).strip() or name


@lru_cache(maxsize=None)
def app_menu():
    """{program or entry: the name in the app menu}, read once."""
    sys.path.append(str(REPO / "fit/lib"))
    import launchers
    names = {}
    for ident, paths in launchers.scan().items():
        try:
            data = Path(paths[0]).read_bytes()
        except OSError:
            continue
        name, runs = (b"\n" + data).partition(b"\nName=")[2], (b"\n" + data).partition(b"\nExec=")[2]
        name, runs = (part[:part.find(b"\n")].decode(errors="replace").strip() for part in (name + b"\n", runs + b"\n"))
        runs = runs.split()
        ident = ident.removesuffix(".desktop").casefold()
        for word in (os.path.basename(runs[0]).casefold() if runs else "", ident, ident.rsplit(".", 1)[-1]):
            if word and name:
                names.setdefault(word, name)
    return names


def launcher(word):
    """The name on a program's entry in the app menu."""
    return app_menu().get(word.casefold())


@lru_cache(maxsize=None)
def program(word):
    """That name, or the one Big Bro explains the program by. None when neither knows it."""
    if (name := launcher(word)) or word.casefold().endswith(".exe"):
        return name
    sys.path.append(str(REPO / "bigbro"))
    from process_catalog import catalog
    found = catalog().match(word.casefold())
    return found.name if found else None


def running(pid, binary):
    """The process behind a sound. None when that number means another process here, as it does for a sandboxed app."""
    try:
        folder = Path("/proc") / str(int(pid))
        names = {Path(os.readlink(folder / "exe").removesuffix(" (deleted)")).name, (folder / "comm").read_text().strip()}
    except (OSError, TypeError, ValueError):
        return None
    return folder if any(n and (n == binary or len(n) == 15 and (binary or "").startswith(n)) for n in names) else None


@lru_cache(maxsize=None)
def steam_game(folder):
    """A Steam game's (name, app number), from where its files are."""
    try:
        told = dict(line.split("=", 1) for line in (folder / "environ").read_bytes().decode(errors="replace").split("\0") if "=" in line)
        path = told.get("STEAM_COMPAT_INSTALL_PATH") or os.readlink(folder / "exe")
    except OSError:
        return None
    found = re.match(r"(.*/steamapps)/common/([^/]+)", path)
    if not found:
        return None
    ident = told.get("SteamAppId") or told.get("SteamGameId") or ""
    try:
        manifest = (Path(found[1]) / f"appmanifest_{int(ident)}.acf").read_text(errors="replace")
        return re.search(r"\"name\"\s+\"([^\"]+)\"", manifest)[1], ident
    except (OSError, ValueError, TypeError):
        return found[2], ident


def game_icon(pid, binary):
    folder = pid and running(pid, binary)
    game = folder and steam_game(folder)
    return f"steam_icon_{game[1]}" if game else None


def common(name, binary=None, pid=None, *, look=True):
    """The name people know. `look`: False reads nothing from the disk, "menu" only the app menu."""
    inner = re.fullmatch(r"ALSA plug-in \[(.+)\]", name)
    if inner:
        name = binary = inner[1]
    key = name.casefold()
    if key in OURS:
        return OURS[key]
    engine = key in ENGINES or RUNTIMES.fullmatch(key)
    if not engine and not PLAIN.fullmatch(name):
        return name
    if not look:
        return pretty(name)
    if look == "menu" and not engine:
        return launcher(name) or pretty(name)
    if pid and (folder := running(pid, binary)):
        if game := steam_game(folder):
            return game[0]
        if RUNTIMES.fullmatch(binary.casefold()) and (app := owner(folder)):
            return app
    if engine:
        if binary and not RUNTIMES.fullmatch(binary.casefold()):
            return program(binary) or pretty(binary)
        # The browser itself, if it is installed. A saved volume can't say which program it was.
        return (launcher(name) if key == "chromium" and not binary else None) or ENGINES.get(key, name)
    return program(name) or (binary and binary.casefold() != key and not RUNTIMES.fullmatch(binary.casefold()) and program(binary)) or pretty(name)


def owner(folder):
    """The app that runs inside Electron, Python and the like, the way Big Bro's list of processes finds it."""
    sys.path += [str(REPO / "bigbro"), str(REPO / "lingo/lib")]
    import app_names
    found = app_names.describe(folder, (folder / "comm").read_text().strip())
    return found.name if found.group.startswith(("desktop:", "catalog:", "component:")) else None
