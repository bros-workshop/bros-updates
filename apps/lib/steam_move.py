"""Use the Steam in BrOS: bring over what the Steam from Flathub has, on the same drive.

Flathub's Steam lives in a home of its own, ~/.var/app/com.valvesoftware.Steam, and calls it by the same names as the
real one. So its folders keep their names when they move, and Steam's own lists stay right. Everything here is a rename:
no game is copied or downloaded, nothing is written over, and what is in BrOS's place already stays there.

  other()    the Steam from Flathub that still has games or a sign-in here, or None
  move(say)  bring it over. Saves first and Steam's folder last, so a run that was cut off goes on where it stopped

Afterwards both would open the same folder (share()), so whoever keeps the other app, or goes back to a BrOS without
Steam, still has one library.
"""
import errno
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "installer/migrate"))
from steam_migrate import FLATPAK, NATIVE, keyvalues

APP = "com.valvesoftware.Steam"
MANIFEST = re.compile(r"appmanifest_([0-9]+)\.acf")
RUNNING = {"steam", "steamwebhelper"}
# What programs make again, and places where a file could start something by itself. The rest may be a game's save.
LEFT = {".cache", ".steam", ".pki", ".nv", ".var", ".ssh", ".gnupg", "cache", "config", "data", ".local/bin", ".local/lib",
        ".local/state", *(".local/share/" + name for name in (
            "Steam", "Trash", "applications", "flatpak", "icons", "mime", "recently-used.xbel", "systemd", "vulkan")),
        *(".config/" + name for name in (
            "autostart", "dconf", "environment.d", "fish", "fontconfig", "gtk-3.0", "gtk-4.0", "mimeapps.list", "pulse",
            "systemd", "user-dirs.dirs", "user-dirs.locale"))}
CLOSE = "Close Steam and its games first, then try again."
DRIVE = "Your games are on a different drive from the Steam in BrOS, so the quick move can’t take them."


class Problem(Exception):
    pass


def theirs():
    return Path.home() / FLATPAK


def ours():
    link = Path.home() / ".steam/steam"
    return link.resolve() if link.is_dir() else Path.home() / NATIVE


def home_of(steam):
    """The home that goes with the other Steam's folder."""
    return steam.parents[2]


def games(steam):
    """{app: its folder's name} for every game in this Steam folder."""
    found = {}
    for path in (steam / "steamapps").glob("appmanifest_*.acf"):
        if match := MANIFEST.fullmatch(path.name):
            try:
                state = next(iter(keyvalues(path.read_bytes()).values()))
                found[match[1]] = Path(state["installdir"]).name
            except (OSError, ValueError, KeyError, StopIteration, TypeError, AttributeError):
                found[match[1]] = ""
    return found


def signed_in(steam):
    try:
        return b'"AccountName"' in (steam / "config/loginusers.vdf").read_bytes()
    except OSError:
        return False


def used(steam):
    return signed_in(steam) or bool(games(steam))


def other():
    old, new = theirs(), ours()
    if not old.is_dir() or old.resolve() == new.resolve():
        return None
    return old if games(old).keys() - games(new).keys() or signed_in(old) and not used(new) else None


def running(proc=Path("/proc")):
    """Is a Steam open, whichever one? BrOS's launcher has the same name and can be who asks."""
    asking, pid = set(), os.getpid()
    while pid > 1:
        asking.add(str(pid))
        try:
            pid = int((proc / str(pid) / "stat").read_text().rpartition(")")[2].split()[1])
        except (OSError, ValueError, IndexError):
            break
    for path in proc.glob("[0-9]*"):
        try:
            if (path.name not in asking and path.stat().st_uid == os.getuid()
                    and (path / "comm").read_text().strip() in RUNNING):
                return True
        except OSError:
            pass
    return False


def rename(old, new):
    """Move OLD to NEW unless something is there. True when it moved."""
    if not os.path.lexists(old) or os.path.lexists(new):
        return False
    new.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(old, new)
    except OSError as problem:
        if problem.errno == errno.EXDEV:
            raise Problem(DRIVE) from problem
        raise
    return True


def merge(old, new, *, skip=(), name=""):
    """Move what NEW doesn't have. A file that is in both places stays where it is."""
    for path in sorted(old.iterdir()):
        relative = f"{name}/{path.name}" if name else path.name
        if relative in skip or skip and not name and not path.is_dir():
            continue
        target = new / path.name
        whole = not any(entry.startswith(relative + "/") for entry in skip)
        if whole and rename(path, target):
            continue
        if path.is_dir() and not path.is_symlink() and (target.is_dir() or not os.path.lexists(target)):
            target.mkdir(exist_ok=True)
            merge(path, target, skip=skip, name=relative)


def bring_games(old, new):
    """Each game with its saves, for a BrOS Steam somebody uses already. One that is in both stays in both."""
    here = games(new)
    for app, folder in games(old).items():
        both = all(os.path.lexists(steam / "steamapps/common" / folder) for steam in (old, new))
        if app in here or not folder or both:
            continue
        for part in (f"compatdata/{app}", f"shadercache/{app}", f"workshop/content/{app}", f"workshop/appworkshop_{app}.acf",
                     f"common/{folder}", f"appmanifest_{app}.acf"):
            rename(old / "steamapps" / part, new / "steamapps" / part)
    if (old / "userdata").is_dir():
        merge(old / "userdata", new / "userdata")


def share():
    """The other app opens the same folder from now on, also when it is installed again later."""
    if os.environ.get("HYPRBRO_NO_LIVE") != "1":
        subprocess.run(["flatpak", "override", "--user", "--filesystem=xdg-data/Steam", APP], capture_output=True)


def take_over(old, new):
    """The whole folder takes the place of one nobody used. That one only has Valve's own files."""
    aside = Path(tempfile.mkdtemp(prefix="Steam-unused-", dir=old.parent)) / "Steam" if os.path.lexists(new) else None
    if aside:
        os.rename(new, aside)
    before = games(old).keys()
    try:
        rename(old, new)
        if not before <= games(new).keys():     # a link that only worked from there
            os.rename(new, old)
            raise Problem("Your games didn’t turn up after the move, so they’re back where they were.")
    except (OSError, Problem):
        if aside and not os.path.lexists(new):
            os.rename(aside, new)
            aside.parent.rmdir()
        raise


def rename_libraries(steam, sandbox, home):
    """Steam's list of libraries can name the other app's home. Those folders have moved to the real one."""
    for path in (steam / "steamapps/libraryfolders.vdf", steam / "config/libraryfolders.vdf"):
        try:
            data = path.read_bytes()
        except OSError:
            continue
        changed = data.replace(b'"' + os.fsencode(sandbox) + b"/", b'"' + os.fsencode(home) + b"/")
        if changed != data:
            new = path.with_name(path.name + ".bros")
            new.write_bytes(changed)
            os.replace(new, path)


def bring_sign_in(old, new, steam):
    """Who is signed in stands in a second place, next to the link to Steam's folder."""
    new.mkdir(exist_ok=True)
    link, registry = new / "steam", new / "registry.vdf"
    if link.is_symlink():
        link.unlink()
    if not os.path.lexists(link):
        link.symlink_to(steam)
    if os.path.lexists(old / registry.name) and os.path.lexists(registry):
        registry.replace(new / "registry-unused.vdf")
    rename(old / registry.name, registry)


def move(say=lambda text: None):
    """Bring the other Steam's games, saves and sign-in here. Returns how many games BrOS's Steam has afterwards."""
    old, new, home = theirs(), ours(), Path.home()
    if not other():
        return len(games(new))
    if running():
        raise Problem(CLOSE)
    sandbox, share_folder = home_of(old), home / ".local/share"
    share_folder.mkdir(parents=True, exist_ok=True)
    if sandbox.stat().st_dev != share_folder.stat().st_dev:
        raise Problem(DRIVE)
    say("Bringing your games to the Steam in BrOS…")
    try:
        merge(sandbox, home, skip=LEFT)         # with it any second library in the other app's own home
        if used(new):
            bring_games(old, new)
        else:
            new = home / NATIVE
            take_over(old, new)
            rename_libraries(new, sandbox, home)
            bring_sign_in(sandbox / ".steam", home / ".steam", new)
    except OSError as problem:
        raise Problem(f"Your games couldn’t be moved: {problem.strerror or problem}. Try again.") from problem
    share()
    here = games(new)
    if left := games(old).keys() - here.keys():
        raise Problem(f"{len(left)} of your games stayed in the other Steam, because the Steam in BrOS already has a folder with "
                      "the same name.")
    return len(here)


def moved(count):
    return (f"Your {count} games are in the Steam in BrOS." if count > 1 else
            "Your game is in the Steam in BrOS." if count else "The Steam in BrOS has your sign-in.")


def removable():
    """The other app, when it is one this account can remove. Its data folder stays either way."""
    found = subprocess.run(["flatpak", "info", "--user", APP], capture_output=True)
    return found.returncode == 0


def remove():
    subprocess.run(["flatpak", "uninstall", "--user", "--noninteractive", APP], capture_output=True)
