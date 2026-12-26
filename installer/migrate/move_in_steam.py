"""Inventory of complete Windows Steam games in setup's private views."""
from contextlib import ExitStack
from dataclasses import dataclass
import os
from pathlib import Path, PureWindowsPath
import re
import stat

import move_in as m
from move_in import io
import steam_migrate as steam

DEFAULT = ("Program Files (x86)", "Steam")
CLIENTS = (Path("/usr/local/bin/steam"), Path("/usr/bin/steam"))  # BrOS's, or the distribution's
NATIVE = Path(steam.NATIVE).parts
FLATHUB = Path(steam.FLATPAK).parts
NO_STEAM = "Steam games · Get Steam in Apps and open it once. Then start Move In again."
BAD = "Steam couldn’t confirm the game files."
BUSY = "Finish the download or update in Windows first."
CLASH = "Already in BrOS or shares a game folder."
MISSING = "Game folder missing or empty."
APP = re.compile(r"appmanifest_([1-9][0-9]{0,9})\.acf", re.I)


@dataclass
class Game(m.Folder):
    app: str
    install: str
    saves: list


def library(home, clients=CLIENTS):
    """The folder this PC's Steam reads. Games join the ones somebody still has in Flathub's Steam. They come along
    when BrOS's Steam takes that folder over (apps/lib/steam_move.py)."""
    here, theirs = (home.joinpath(*folder, "steamapps").is_dir() for folder in (NATIVE, FLATHUB))
    if theirs and not here:
        return FLATHUB
    return NATIVE if any(client.exists() for client in clients) else FLATHUB if theirs else None


def safe(name):
    return (isinstance(name, str) and name not in ("", ".", "..") and not m.steam_private(name)
            and not re.search(r'[<>:"/\\|?*\x00-\x1f\ud800-\udfff\u202a-\u202e\u2066-\u2069]', name)
            and name == name.rstrip(" .") and len(name.encode()) <= 255)


def match(parent, part):
    io.require(safe(part), BAD)
    found = [n for n in os.listdir(parent) if n.casefold() == part.casefold()]
    if not found:
        raise FileNotFoundError(part)
    io.require(len(found) == 1, BAD)
    return found[0]


def directory(stack, drives, letter, parts, *, exact_prefix=0):
    root = drives.letters[letter] if letter else drives.windows
    fd = m.pin(stack, root, m.DIR)
    actual = []
    for index, part in enumerate(parts):
        actual.append(match(fd, part))
        if index < exact_prefix:
            io.require(actual[-1] == part, BAD)
        fd = m.descend(stack, fd, actual[-1:], flags=drives.flags)
    return fd, tuple(actual)


def metadata(stack, drives, parent, name):
    fd = m.pin(stack, match(parent, name), m.READ, parent)
    stamp = m.inspect_file(drives, fd)
    io.require(stamp[1] <= 4 << 20, BAD)
    data = os.pread(fd, stamp[1], 0)
    io.require(len(data) == stamp[1] and stamp == m.inspect_file(drives, fd), BAD)
    fields = steam.keyvalues(data, strict=True)
    if name.casefold().endswith(".acf"):
        # ACFs are published byte-for-byte, so reject mixed client/account
        # metadata, including comments and duplicate or nested login keys.
        root = "appworkshop" if name.casefold().startswith("appworkshop_") else "appstate"
        io.require(set(fields) == {root} and not re.search(
            rb'"(?:[^"]*(?:token|password|steamlogin|ssfn|loginusers|steamguard|cookie|authticket)[^"]*)"\s*["{]',
            data, re.I), BAD)
    return fields, stamp


def libraries(drives, notes):
    with ExitStack() as stack:
        try:
            apps, path = directory(stack, drives, "", DEFAULT + ("steamapps",))
        except FileNotFoundError:
            return
        yield "", path
        try:
            fields, _ = metadata(stack, drives, apps, "libraryfolders.vdf")
            paths = steam.library_entries(fields)
        except FileNotFoundError:
            return
        except (OSError, ValueError):
            notes.append("Steam’s list of other libraries couldn’t be read.")
            return
    seen = {(drives.windows, path)}
    for raw in paths:
        try:
            io.require(isinstance(raw, str), BAD)
            win = PureWindowsPath(raw)
            letter = win.drive[:1].upper()
            io.require(win.is_absolute() and re.fullmatch("[A-Za-z]:", win.drive)
                       and letter in drives.letters, BAD)
            with ExitStack() as stack:
                _, parts = directory(stack, drives, letter, (*win.parts[1:], "steamapps"))
            key = (drives.letters[letter], parts)
            if key not in seen:
                seen.add(key)
                yield letter, parts
        except (OSError, ValueError):
            notes.append(f"Couldn’t find the Steam library at {raw or 'an unknown location'}.")


def saves(drives, name, install):
    # Bind the same profile as personal files before matching game names.
    # These are hints only. Nothing here joins the Steam payload.
    found = []
    if not m.allowed(drives.profile):
        return []
    profile = ("Users", drives.profile)
    for base in ("Saved Games", "Documents/My Games", "Documents",
                 "AppData/Local", "AppData/LocalLow", "AppData/Roaming"):
        for title in dict.fromkeys((name, install)):
            try:
                with ExitStack() as stack:
                    path = (*profile, *base.split("/"), title)
                    _, parts = directory(stack, drives, "", path, exact_prefix=len(profile))
                    found.append("/".join(parts[len(profile):]))
            except (OSError, ValueError):
                continue
    return sorted(set(found))


def payload(drives, app, letter, source, target, *, optional=False):
    files = []

    def walk(parent, tail):
        seen = set()
        for name in sorted(os.listdir(parent)):
            io.require(safe(name) and name.casefold() not in seen, BAD)
            seen.add(name.casefold())
            mode = os.stat(name, dir_fd=parent, follow_symlinks=False).st_mode
            relative = tail + (name,)
            with ExitStack() as child:
                if stat.S_ISDIR(mode):
                    walk(m.descend(child, parent, (name,), flags=drives.flags), relative)
                else:
                    io.require(stat.S_ISREG(mode), BAD)
                    fd = m.pin(child, name, m.READ, parent)
                    files.append(dict(app=app, view=letter, path="/".join(actual + relative),
                                      steam="/".join(target + relative), stamp=m.inspect_file(drives, fd)))

    with ExitStack() as stack:
        try:
            parent, actual = directory(stack, drives, letter, source)
        except FileNotFoundError:
            if optional:
                return []
            raise ValueError(MISSING) from None
        walk(parent, ())
    io.require(optional or files, MISSING)
    return files


def vacant(drives, parts):
    """Case-insensitive, including untracked folders, partial downloads and links."""
    path = drives.steam_library + parts
    with ExitStack() as stack:
        fd = m.pin(stack, drives.home, m.DIR)
        for i, part in enumerate(path):
            try:
                actual = match(fd, part)
            except FileNotFoundError:
                return
            io.require(actual == part and i + 1 < len(path), CLASH)
            fd = m.pin(stack, part, m.DIR, fd)


def registered(drives):
    """Respect apps indexed in *other* Steam libraries on this PC too.

    Never resolve or open a path obtained from the target library list.
    """
    with ExitStack() as stack:
        try:
            fd = m.descend(stack, m.pin(stack, drives.home, m.DIR), drives.steam_library + ("steamapps",))
            vdf = m.pin(stack, match(fd, "libraryfolders.vdf"), m.READ, fd)
        except FileNotFoundError:
            return set()
        info = os.fstat(vdf)
        io.require(stat.S_ISREG(info.st_mode) and info.st_size <= 4 << 20, BAD)
        data = os.pread(vdf, info.st_size, 0)
        libraries = steam.keyvalues(data, strict=True).get("libraryfolders")
        io.require(isinstance(libraries, dict), BAD)
        return {app for lib in libraries.values() if isinstance(lib, dict)
                and isinstance(lib.get("apps"), dict) for app in lib["apps"]}


def manifests(drives, apps, notes):
    # A second app (even a paused update) may share the same source
    # directory. Retiring that tree for either one would break the other.
    entries, seen, shared = [], set(), set()
    for name in sorted(os.listdir(apps)):
        if not (entry := APP.fullmatch(name)):
            continue
        app = entry[1]
        try:
            with ExitStack() as stack:
                fields, stamp = metadata(stack, drives, apps, name)
            state = fields.get("appstate")
            io.require(isinstance(state, dict) and state.get("appid") == app, BAD)
            install = state.get("installdir")
            io.require(safe(install), BAD)
            if install.casefold() in seen:
                shared.add(install.casefold())
            seen.add(install.casefold())
            entries.append((name, app, state, stamp))
        except (OSError, ValueError):
            notes.append(f"Steam game {app} · {BAD}")
    for name, app, state, stamp in entries:
        if state["installdir"].casefold() in shared:
            notes.append(f"{state.get('name', app)} · Shares a Windows game folder.")
        else:
            yield name, app, state, stamp


def game(drives, letter, path, taken, manifest, app, state, stamp):
    title = f"Steam game {app}"
    try:
        name = state.get("name")
        if isinstance(name, str) and name.strip():
            title = re.sub(r"[\x00-\x1f\u202a-\u202e\u2066-\u2069]", "", name)[:200]
        install = state["installdir"]
        io.require(state.get("stateflags") == "4" and not state.get("stageddepots"), BUSY)
        for total, done in (("bytestodownload", "bytesdownloaded"), ("bytestostage", "bytesstaged")):
            io.require(state.get(total, "0") in ("0", state.get(done)), BUSY)
        for folder in ("downloading", "temp", "workshop/downloads"):
            try:
                with ExitStack() as stack:
                    fd, _ = directory(stack, drives, letter, path + (*folder.split("/"), app))
                    io.require(not os.listdir(fd), BUSY)
            except FileNotFoundError:
                pass
        account = drives.steam_account
        io.require(not account or re.fullmatch("[1-9][0-9]{0,9}", account), BAD)
        manifest_path = ("steamapps", f"appmanifest_{app}.acf")
        common = ("steamapps", "common", install)
        content = ("steamapps", "workshop", "content", app)
        workshop_path = ("steamapps", "workshop", f"appworkshop_{app}.acf")
        claims = [manifest_path, common, content, workshop_path, ("steamapps", "downloading", app)]
        if account:
            userdata = ("userdata", account, app)
            claims.append(userdata)
        for claim in claims:
            io.require("/".join(claim).casefold() not in taken, CLASH)
            vacant(drives, claim)
        files = payload(drives, app, letter, path + common[1:], common)
        files += payload(drives, app, letter, path + content[1:], content, optional=True)
        try:
            with ExitStack() as stack:
                wk, actual = directory(stack, drives, letter, path + ("workshop",))
                acf = match(wk, workshop_path[-1])
                workshop, ws = metadata(stack, drives, wk, acf)
                data = workshop.get("appworkshop")
                io.require(isinstance(data, dict) and data.get("appid") == app, BAD)
                io.require(data.get("needsdownload", "0") == "0" and data.get("needsupdate", "0") == "0", BUSY)
                files.append(dict(app=app, view=letter, path="/".join(actual + (acf,)),
                                  steam="/".join(workshop_path), stamp=ws))
        except FileNotFoundError:
            pass
        if account:
            files += payload(drives, app, "", DEFAULT + userdata, userdata, optional=True)
        files.append(dict(app=app, view=letter, path="/".join(path + (manifest,)),
                          steam="/".join(manifest_path), stamp=stamp, manifest=install))
        taken.update("/".join(c).casefold() for c in claims)
        return Game(title, files, [], app, install, saves(drives, title, install))
    except (ValueError, OSError) as error:
        reason = str(error) if str(error) in (BUSY, CLASH, MISSING) else BAD
        raise ValueError(f"{title} · {reason}") from error


def scan(drives):
    games, notes, taken = [], [], None
    try:
        for letter, path in libraries(drives, notes):
            if drives.steam_library is None:
                # Nothing here could play a game that left Windows.
                with ExitStack() as stack:
                    apps, _ = directory(stack, drives, letter, path)
                    if any(map(APP.fullmatch, os.listdir(apps))):
                        return [], [NO_STEAM]
                continue
            if taken is None:
                taken = {f"steamapps/appmanifest_{app}.acf" for app in registered(drives)}
            with ExitStack() as stack:
                apps, _ = directory(stack, drives, letter, path)
                for entry in manifests(drives, apps, notes):
                    try:
                        games.append(game(drives, letter, path, taken, *entry))
                    except ValueError as error:
                        notes.append(str(error))
    except (OSError, ValueError):
        notes.append("Steam’s game folders couldn’t be checked.")
    return games, notes


def route(drives, item):
    """Derive the only paths a Steam entry may address."""
    io.require(drives.steam_library, NO_STEAM)
    app = item["app"]
    source, target = tuple(item["path"].split("/")), tuple(item["steam"].split("/"))
    io.require(re.fullmatch("[1-9][0-9]{0,9}", app) and all(map(safe, source + target)), m.CHANGED)
    if "manifest" in item:
        valid = target == ("steamapps", f"appmanifest_{app}.acf") and safe(item["manifest"])
    else:
        valid = (target[:2] == ("steamapps", "common") and len(target) >= 4
                 or target[:4] == ("steamapps", "workshop", "content", app) and len(target) >= 5
                 or target == ("steamapps", "workshop", f"appworkshop_{app}.acf")
                 or target[:3] == ("userdata", drives.steam_account, app) and len(target) >= 4)
    suffix = tuple(p.casefold() for p in source[-len(target):])
    prefix = source[:-len(target)]
    io.require(valid and suffix == tuple(p.casefold() for p in target), m.CHANGED)
    if not item["view"] or target[0] == "userdata":
        io.require(not item["view"] and tuple(p.casefold() for p in prefix) ==
                   tuple(p.casefold() for p in DEFAULT), m.CHANGED)
    return source, drives.steam_library + target


def validate(drives, files):
    # Refuse partial selections, stale listings and made-up paths before
    # anything enters the journal. Resume uses only that approved inventory.
    current = {g.app: g.files for g in scan(drives)[0]}
    for app, group in files.items():
        io.require(current.get(app) == group, m.CHANGED)


def check_payload(home, library, group, job):
    # The cursor only retains the current file. Recheck earlier publications
    # even after a cold boot, before a manifest can name a missing install.
    for item in group[:-1]:
        with ExitStack() as stack:
            parts = item["steam"].split("/")
            parent = m.descend(stack, home, library + tuple(parts[:-1]))
            fd = m.pin(stack, parts[-1], m.READ, parent)
            info = os.fstat(fd)
            io.require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                       and [info.st_size, info.st_mtime_ns] == item["stamp"][1:3]
                       and os.getxattr(fd, m.MARK) == marker(job, item).encode(), m.CHANGED)


def marker(job, item):
    return io.key([job, item["steam"], item["stamp"]])


def register(home, drives):
    """Seed the default library once. Never rewrite an existing client list."""
    with ExitStack() as stack:
        apps = m.descend(stack, home, drives.steam_library + ("steamapps",))
        name = "libraryfolders.vdf"
        try:
            match(apps, name)
        except FileNotFoundError:
            pass
        else:
            os.fsync(apps)
            return
        ids = sorted(entry[1] for n in os.listdir(apps) if (entry := APP.fullmatch(n)))
        data = steam.steam_vdf(dict(home=str(drives.home.joinpath(*drives.steam_library[:-len(NATIVE)])), primary="native",
                                    libraries=[dict(id="native", apps=ids)]))
        fd = os.open(".", os.O_TMPFILE | os.O_RDWR, 0o600, dir_fd=apps)
        stack.callback(os.close, fd)
        io.require(os.write(fd, data) == len(data), m.CHANGED)
        os.fsync(fd)
        io.require(os.pread(fd, len(data), 0) == data, m.CHANGED)
        os.link(f"/proc/self/fd/{fd}", name, dst_dir_fd=apps, follow_symlinks=True)
        os.fsync(fd)
        os.fsync(apps)
