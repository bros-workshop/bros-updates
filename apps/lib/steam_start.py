"""Steam's first start. Valve's starter comes from Valve and goes into the person's own folder.

    python3 steam_start.py setup [what Steam was asked to do]

installer/apps/steam runs this when there is no Steam in the person's folder yet, and starts Steam when it returns 0.
BrOS passes on no file of Valve's (docs/IN-HOUSE-FORKS.md), so this one is fetched: exactly the file whose SHA-256
stands here, and nothing is unpacked before that is checked. The starter then updates itself to Valve's current client.
A start with -silent shows no card. Two starts share one download, and a download that was cut goes on where it stopped.
"""
import errno
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib import error, request
from urllib.parse import urlsplit

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2] / "pipeup/lib")]
import pipeup
import steam_move

STARTER = "bootstraplinux_ubuntu12_32.tar.xz"
SIZE = 20_285_684
SHA256 = "fba17e3c7550bfcd35bc7f60e04a0f7ba4dad21ce8c8a5704d257c37ce1c9c36"
# Valve keeps each version at its own address. The last one is Arch's package of the same version, in an archive that
# keeps everything. It holds the same file, so Steam still starts the day Valve takes this version away.
SOURCES = (
    "https://repo.steampowered.com/steam/archive/stable/steam_1.0.0.87.tar.gz",
    "https://repo.steampowered.com/steam/pool/steam/s/steam/steam_1.0.0.87.tar.gz",
    "https://archive.archlinux.org/packages/s/steam/steam-1.0.0.87-3-x86_64.pkg.tar.zst",
)
LIMIT = 32 * 1024**2
PACKAGED = Path("/usr/lib/steam") / STARTER
TITLE = "Setting up Steam"
GETTING = "BrOS is getting Steam’s first files from Valve. This happens once, and Steam opens by itself when it’s done."
OFFLINE = "Steam needs the internet once, for its own files from Valve. It carries on by itself as soon as you’re connected."
BROKEN = "Valve isn’t sending Steam’s files right now. BrOS keeps trying."
MOVE = ("They’re in the Steam you got from Apps. Moving takes a moment and brings your saves and your sign-in along. "
        "Everything stays on this drive, and nothing is downloaded again.")
MOVING = "Moving your games, saves and sign-in…"
STAY = "Open the other Steam"
NO_SPACE = (errno.ENOSPC, errno.EDQUOT)
FULL = "The disk is too full for Steam. Free some space, then try again."


class Unreachable(Exception):
    """No answer from any source, so waiting for the network can help."""


class Refused(Exception):
    """The sources answered, but not with the file."""


class Closed(Exception):
    """The person closed the card."""


def folder():
    """Where Steam's files are, or where Steam puts them on a first start."""
    link = Path.home() / ".steam/steam"
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return link.resolve() if link.is_dir() else data / "Steam"


def ready(steam):
    return os.access(steam / "steam.sh", os.X_OK)


def right(path):
    try:
        with path.open("rb") as stream:
            return path.stat().st_size == SIZE and hashlib.file_digest(stream, "sha256").hexdigest() == SHA256
    except OSError:
        return False


def at_hand(steam):
    """A starter that is here already: the one Steam kept, or the distribution's package."""
    if right(steam / "bootstrap.tar.xz"):
        return steam / "bootstrap.tar.xz"
    try:
        return PACKAGED if PACKAGED.stat().st_uid == 0 else None
    except OSError:
        return None


class SameHost(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl)[:2] != urlsplit(req.full_url)[:2]:
            raise error.HTTPError(newurl, code, "Moved to another server", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url, part, tell):
    """Fetch URL into PART, from where an earlier try stopped."""
    start = part.stat().st_size if part.exists() else 0
    headers = {"User-Agent": "BrOS"} | ({"Range": f"bytes={start}-"} if start else {})
    try:
        answer = request.build_opener(SameHost()).open(request.Request(url, headers=headers), timeout=20)
    except error.HTTPError as problem:
        problem.close()
        if problem.code == 416:         # the earlier try had all of it
            return
        raise Refused(url) from problem
    with answer, part.open("ab" if answer.status == 206 else "wb") as stream:
        total = stream.tell() + int(answer.headers.get("Content-Length") or 0)
        if total > LIMIT:
            raise Refused(url)
        while piece := answer.read(256 * 1024):
            stream.write(piece)
            if stream.tell() > LIMIT:
                raise Refused(url)
            tell(stream.tell(), total)
        if stream.tell() < total:
            raise ConnectionResetError("The download was cut.")


def unwrap(package, target):
    """Take the one file out of Valve's archive and check it."""
    try:
        with tarfile.open(package) as archive:
            for member in archive:
                if member.isfile() and member.size == SIZE and Path(member.name).name == STARTER:
                    with archive.extractfile(member) as inside, target.open("wb") as stream:
                        shutil.copyfileobj(inside, stream)
                    return right(target)
    except (tarfile.TarError, EOFError, ValueError):
        pass
    return False


def fetch(work, tell):
    """The checked starter, from the first source that has it."""
    unreachable = 0
    for number, url in enumerate(SOURCES):
        part = work / f"download-{number}"
        try:
            download(url, part, tell)
        except Refused:
            part.unlink(missing_ok=True)
            continue
        except (error.URLError, OSError, http.client.HTTPException) as problem:
            if getattr(problem, "errno", None) in NO_SPACE:
                raise
            unreachable += 1
            continue
        starter = work / "bootstrap.tar.xz"
        good = unwrap(part, starter)
        part.unlink()
        if good:
            return starter
        starter.unlink(missing_ok=True)
    raise Unreachable() if unreachable else Refused()


def unpack(starter, steam):
    """Put the starter's files in place. steam.sh comes last, because having it is what makes Steam ready."""
    steam.mkdir(parents=True, exist_ok=True)
    tar = ["/usr/bin/tar", "-xJf", starter, "-C"]
    with tempfile.TemporaryDirectory(dir=steam, prefix=".bros-start-") as last:
        for place in ([steam, "--exclude=steam.sh"], [last, "steam.sh"]):
            done = subprocess.run([*tar, *place], stderr=subprocess.PIPE, text=True, env={"LC_ALL": "C"})
            if done.returncode:
                raise OSError(errno.ENOSPC if "No space left" in done.stderr else errno.EIO,
                              (done.stderr.strip().splitlines() or ["tar stopped"])[0])
        kept = steam / "bootstrap.tar.xz"
        if starter != kept:             # Steam mends itself from this copy
            shutil.copyfile(starter, Path(last) / kept.name)
            os.replace(Path(last) / kept.name, kept)
        os.replace(Path(last) / "steam.sh", steam / "steam.sh")
    link = Path.home() / ".steam/steam"
    link.parent.mkdir(mode=0o755, exist_ok=True)
    if link.resolve() != steam.resolve():
        link.unlink(missing_ok=True)
        link.symlink_to(steam)


def connected():
    for family in ("-4", "-6"):
        found = subprocess.run(["ip", family, "-j", "route", "show", "default"], capture_output=True, text=True)
        if found.returncode == 0 and json.loads(found.stdout or "[]"):
            return True
    return False


def megabytes(done, total):
    return f"{done / 1e6:.0f} of {total / 1e6:.0f} MB" if total else f"{done / 1e6:.0f} MB"


def wait(card, check, problem):
    """Say what's in the way, and come back when it's worth another try."""
    here = connected()
    space = isinstance(problem, OSError) and problem.errno in NO_SPACE
    card.say(OFFLINE if isinstance(problem, Unreachable) else BROKEN if isinstance(problem, Refused) else
             FULL if space else f"Steam couldn’t be set up: {problem.strerror or problem}.", detail="", accept="Try again")
    for waited in range(2, 24 * 3600, 2):
        if check(2) == "accept":
            break
        if isinstance(problem, Unreachable) and connected() and (not here or waited >= 6):
            break
        if isinstance(problem, Refused) and waited >= 30:
            break
    card.say(GETTING, progress=-1, accept="")


def setup(card=None):
    """Make Steam ready. `card` is a pipeup.Wait, or None when nobody is watching."""
    steam = folder()
    work = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "hyprbro/steam-start"
    work.mkdir(parents=True, exist_ok=True)

    def check(seconds=0):
        chosen = card.pressed(seconds) if card else (time.sleep(seconds) if seconds else None)
        if chosen == "cancel":
            raise Closed()
        return chosen

    def tell(done, total):
        check()
        if card:
            card.say(GETTING, progress=done / total if total else -1, detail=megabytes(done, total))

    with (work / "lock").open("w") as lock:
        while True:                     # another start is getting it: watch that one
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if card:
                    parts = [path.stat().st_size for path in work.glob("download-*") if path.exists()]
                    card.say(progress=-1, detail=megabytes(max(parts), 0) if parts else "")
                check(0.5)
        while not ready(steam):
            try:
                starter = at_hand(steam) or fetch(work, tell)
                if card:
                    card.say(GETTING, progress=-1, detail="Unpacking")
                unpack(starter, steam)
            except (Unreachable, Refused, OSError) as problem:
                if not card:
                    raise
                wait(card, check, problem)
        for left in ("bootstrap.tar.xz", *(f"download-{number}" for number in range(len(SOURCES)))):
            (work / left).unlink(missing_ok=True)


def choose(card, text, **buttons):
    """Show TEXT with its two buttons and wait for one of them."""
    card.say(text, progress=-1, detail="", **buttons)
    while not (chosen := card.pressed(3600)):
        pass
    return chosen == "accept"


def bring(argv):
    """Somebody who has games in Flathub's Steam opens this one: move them over, or open the one they have."""
    with pipeup.Wait("Steam", "Bring your games to the Steam in BrOS?", MOVE, cancel=STAY) as card:
        text = MOVE
        while choose(card, text, accept="Move them here", cancel=STAY):
            card.say(MOVING, progress=-1, accept="", cancel="")
            try:
                done = steam_move.moved(steam_move.move())
            except steam_move.Problem as problem:
                text = str(problem)
                continue
            if steam_move.removable() and choose(card, done + " Remove the other Steam? Nothing you need is left in it.",
                                                 accept="Remove it", cancel="Keep it"):
                card.say("Removing the other Steam…", progress=-1, accept="", cancel="")
                steam_move.remove()
            return True
    subprocess.Popen(["flatpak", "run", steam_move.APP, *argv], start_new_session=True)
    return False


def icon():
    """Fit draws Steam's icon from Steam's own files. They arrive a few minutes after the first start."""
    picture = folder() / "public/steam_tray.ico"
    if not picture.exists() and os.environ.get("HYPRBRO_NO_LIVE") != "1":
        subprocess.run(["systemd-run", "--user", "--quiet", "--collect", "--unit=bros-steam-icon",
                        f"--path-property=PathExists={picture}", "/bin/sh", "-c",
                        'systemctl --user stop bros-steam-icon.path; exec "$HOME/.local/bin/bro" fit icons'],
                       capture_output=True)


def steam_window():
    try:
        found = subprocess.run(["hyprctl", "clients", "-j"], capture_output=True, text=True)
        return any(str(row.get("class", "")).lower() in ("steam", "steamwebhelper") for row in json.loads(found.stdout))
    except (OSError, ValueError, AttributeError):
        return True


def quietly():
    try:
        setup()
        icon()
        return 0
    except (Unreachable, Refused):
        print(OFFLINE, file=sys.stderr)
    except OSError as problem:
        print(f"Steam couldn’t be set up: {problem}.", file=sys.stderr)
    return 1


def main(argv):
    if not argv or argv[0] != "setup":
        sys.exit("usage: steam_start.py setup [what Steam was asked to do]")
    os.umask(0o077)
    here = steam_move.other() and not ready(folder())
    if "-silent" in argv:
        return 1 if here else quietly()
    try:
        if here and not bring(argv[1:]):
            return 1
        if ready(folder()):
            return 0
        with pipeup.Wait("Steam", TITLE, GETTING) as card:
            setup(card)
            icon()
            card.say("Opening Steam…", progress=-1, detail="", cancel="")
            if os.fork():               # Steam starts now. The card stays until Steam's own window is there.
                os._exit(0)
            for _ in range(40):
                if card.pressed(0.5) or steam_window():
                    break
        return 0
    except Closed:
        return 1
    except pipeup.Unavailable:          # no desktop to draw on
        return 1 if steam_move.other() and not ready(folder()) else quietly()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
