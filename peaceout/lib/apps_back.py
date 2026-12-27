"""Which app a window belongs to, and how its launcher starts it again.

An app comes back through its own launcher. Two viewers have a separate opt-in for file paths (viewers.py).
What a terminal ran and what a window shows are never stored.
"""
from collections import Counter
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from desk import APP, mark
import viewers

FILES, TERM, KITTY = "org.kde.dolphin", "hyprbro-term", "kitty"
STUDIO, TOGGLES = "bro-studio", "bro-toggles"
OURS = {TERM, STUDIO, TOGGLES}  # BrOS's other windows are moments, not places
SHELLS = {"bash", "fish", "zsh", "sh", "dash", "nu", "elvish", "xonsh"}
SECRET = re.compile(r"passw|keepass|bitwarden|enpass|authenticat|\b(?:otp|totp|2fa)\b|keyring|wallet|seahorse", re.I)
SECRET_WORDS = re.compile(r"password.?manager|authenticator|\b(?:otp|totp|2fa)\b", re.I)
SETUP = re.compile(r"\binstall|setup|snapper|ventoy|etcher|imager|back ?up", re.I)
SKIP = {"PackageManager", "Game", "Screensaver", "Viewer"}  # a viewer without its file is an empty window
PLACES = {"FileManager", "TerminalEmulator", "Monitor", "FileTools"}
UNIT = re.compile(r"/app(?:-[^-/]+)?-([^/]+?)(?:-[0-9a-f]+|@[^/]+)?\.(?:scope|service)")
CHROMIUM = re.compile(r"chrom|brave|vivaldi|edge|opera", re.I)


def folders():
    home = os.environ.get("XDG_DATA_HOME") or str(Path.home()/".local/share")
    dirs = [home, *(os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":"),
            home + "/flatpak/exports/share", "/var/lib/flatpak/exports/share"]
    return [Path(d)/"applications" for d in dict.fromkeys(dirs) if d]


class Entry:
    """One launcher, read the way GLib reads it. GLib itself would stay loaded all day."""

    def __init__(self, path):
        self.id = path.name.removesuffix(".desktop")
        self.values = values = {}
        language = next(filter(None, map(os.environ.get, ("LC_ALL", "LC_MESSAGES", "LANG"))), "").partition(".")[0]
        here = {f"Name[{language}]", f"Name[{language.partition('_')[0]}]"}
        group = None
        for line in path.read_text(errors="replace").splitlines():
            line = line.strip()
            if line.startswith("["):
                group = line
            elif group == "[Desktop Entry]" and line[:1] != "#" and "=" in line:
                key, _, value = line.partition("=")
                if "[" not in key or key.strip() in here:
                    values["Here" if "[" in key else key.strip()] = value.strip()
        self.argv = []
        for word in shlex.split(values.get("Exec", "")):
            if not re.fullmatch("%[a-zA-Z]|@@u?", word):
                self.argv.append(re.sub("%[a-zA-Z]", "", word).replace("%%", "%"))
        self.categories = set(values.get("Categories", "").split(";"))

    def program(self):
        words = list(self.argv)
        while words and (words[0] == "env" or words[0].endswith("/env") or re.match(r"[A-Z_]+=", words[0])):
            words.pop(0)
        return os.path.basename(words[0]) if words else ""

    def returns(self):
        """Whether this app may come back at all."""
        v = self.values
        if (v.get("Type", "Application") != "Application" or "true" in (v.get("Hidden"), v.get("NoDisplay"), v.get("Terminal"))
                or not self.argv or not APP.fullmatch(self.id)):
            return False
        if self.id.startswith(("bro-", "bros-", "hyprbro-")):
            return self.id in OURS
        if self.id in viewers.PROGRAMS:
            return self.argv[0] in (viewers.PROGRAMS[self.id], Path(viewers.PROGRAMS[self.id]).name)
        if self.id == "steam":
            return True
        named, kinds = " ".join((self.id, v.get("Name", ""), v.get("GenericName", ""))), self.categories
        return not (kinds & SKIP or "Player" in kinds and "video/" in v.get("MimeType", "")
                    or "System" in kinds and not kinds & PLACES     # partitions, kernels, packages: these ask for a password
                    or SETUP.search(named) or SECRET.search(named) or SECRET_WORDS.search(v.get("Keywords", "")))

    def runnable(self):
        return all(shutil.which(word) for word in (self.argv[0], self.values.get("TryExec")) if word)

    @property
    def browser(self):
        return "WebBrowser" in self.categories

    def name(self):
        return (self.values.get("Here") or self.values.get("Name") or self.id)[:40]


class Apps:
    """The launchers, by every name a window may carry. Only names stay in memory, and only until a folder changes."""

    def __init__(self):
        self.stamp = self.names = None
        self.known, self.entries, self.places = {}, {}, {}

    def refresh(self):
        stamp = []
        for folder in folders():
            try:
                stamp.append((str(folder), folder.stat().st_mtime_ns))
            except OSError:
                pass
        if stamp == self.stamp:
            return
        ids, classes, programs, seen = {}, {}, {}, set()
        for folder, _ in stamp:
            for path in sorted(Path(folder).glob("*.desktop")):
                if path.name in seen:
                    continue
                seen.add(path.name)
                try:
                    entry = Entry(path)
                except (OSError, ValueError):
                    continue
                if entry.values.get("Hidden") == "true" or entry.values.get("NoDisplay") == "true":
                    continue
                where = str(path)
                ids[entry.id.casefold()] = where
                if name := entry.values.get("StartupWMClass"):
                    classes.setdefault(name.casefold(), where)
                program = entry.program().casefold()
                programs[program] = None if program in programs else where
        # The launcher's own name first, then the class it says its window has, then its program.
        self.names = {name: path for name, path in {**programs, **classes, **ids}.items() if path}
        self.stamp, self.known, self.entries = stamp, {}, {}

    def entry(self, app):
        """The launcher with this id, if it is still there and may come back."""
        self.refresh()
        if app not in self.entries:
            path = self.names.get(app.casefold())
            try:
                entry = Entry(Path(path)) if path else None
            except (OSError, ValueError):
                entry = None
            self.entries[app] = entry if entry and entry.id == app and entry.returns() else None
        return self.entries[app]

    def of(self, client):
        """The launcher's id for this window, or None if it does not come back."""
        self.refresh()
        key = client["class"], client["initialClass"], client["pid"]
        if key not in self.known:
            if len(self.known) > 200:
                self.known.clear()
            self.known[key] = self.find(*key)
        return self.known[key]

    def find(self, name, first, pid):
        if name == "org.quickshell":
            return ours(pid)
        for each in (name, first, *unit(pid)):
            if path := each and self.names.get(each.casefold()):
                app = Path(path).name.removesuffix(".desktop")
                return app if self.entry(app) else None
        return None

    # -------------------------------------------------------------------------------------- what is known
    def know(self, clients, salt, consent=None):
        """{window address: app, class, process number, folder, mark} for every window that may come back."""
        clients = [c for c in clients if c["mapped"]]
        counts = Counter(c["pid"] for c in clients)
        processes, found = {}, {}
        shells = {}
        for client in clients:
            try:
                app = self.of(client)
                entry = app and self.entry(app)
                if not entry or entry.browser and private(entry, client["title"]):
                    continue
                pid = client["pid"]
                row = {"app": app, "class": client["initialClass"], "proc": processes.setdefault(pid, len(processes))}
                if app in viewers.PROGRAMS:
                    if not consent or counts[pid] != 1 or not (current := viewers.current(app, pid)):
                        continue
                    row.update(current, consent=consent)
                    row["class"] = app  # fixed native class, never a custom name from a launch argument
                elif "TerminalEmulator" in entry.categories:
                    if pid not in shells:
                        shells[pid] = terminals(pid, [c for c in clients if c["pid"] == pid])
                    if client["address"] not in shells[pid]:
                        continue  # it ran one program, an installer say, and not a shell
                    if where := shells[pid][client["address"]]:
                        row["folder"] = where
                elif app == FILES:
                    if where := self.files(client):
                        row["folder"] = where
                elif counts[pid] > 1:
                    row["mark"] = mark(salt, client["title"])
                found[client["address"]] = row
            except (OSError, ValueError, KeyError, TypeError):
                continue
        for client in clients:
            # A terminal hides while the app it started is open. If that app stays closed, the terminal is what was here.
            if client["address"] not in found and client.get("swallowing") in found:
                found[client["address"]] = found.pop(client["swallowing"])
        self.places = {address: seen for address, seen in self.places.items() if address in found}
        return found

    def files(self, client):
        """The folder a Files window shows, if Dolphin says yes to one of our guesses. It has no way to ask outright."""
        title, last = self.places.get(client["address"], ("", None))
        if client["title"] == title:
            return last
        name = client["title"].rpartition(" — ")[0] or client["title"]
        home = Path.home()
        guesses = [Path(os.fsdecode(arg)) for arg in Path(f"/proc/{client['pid']}/cmdline").read_bytes().split(b"\0")[1:]
                   if arg.startswith(b"/")]
        guesses += [Path(last or home)/name, *(p for p in Path(last or home).parents if p.name == name), home/name, home]
        where = None
        for path in dict.fromkeys(guesses):
            if (path.name == name or path == home or str(path) == name) and path.is_dir():
                answer = shows(client["pid"], path)
                if answer is None:
                    return None  # too busy to say. It is asked again at the next change.
                if answer:
                    where = str(path)
                    break
        self.places[client["address"]] = client["title"], where
        return where


def shows(pid, path):
    """Whether this Dolphin has that folder open. None when it does not answer."""
    call = ["busctl", "--user", "--auto-start=no", "--timeout=1", "call", f"org.kde.dolphin-{int(pid)}",
            "/dolphin/Dolphin_1", "org.kde.dolphin.MainWindow", "isUrlOpen", "s", path.as_uri()]
    try:
        done = subprocess.run(call, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=2)
    except subprocess.TimeoutExpired:
        return None
    return None if done.returncode else done.stdout.strip() == "b true"


def private(entry, title):
    """A browser ends an ordinary window's title with its own name. Private windows say more, in every language."""
    title = title.replace("\u200b", "").rstrip()
    return not title.endswith(entry.values.get("Name", "")) or "InPrivate" in title


def ours(pid):
    """Many BrOS surfaces share one class. Studio and Toggles are the same program told which one to be."""
    try:
        args, environ = (Path(f"/proc/{int(pid)}/{name}").read_bytes().split(b"\0") for name in ("cmdline", "environ"))
    except OSError:
        return None
    if len(args) < 3 or args[1] != b"-p" or Path(os.fsdecode(args[2])).parts[-2:] != ("studio", "launch.qml"):
        return None
    return TOGGLES if b"STUDIO_SURFACE=toggles" in environ else STUDIO


def unit(pid):
    """The name the app was started under, for a window whose class says nothing: app-Hyprland-gimp-1a2b.scope."""
    try:
        found = UNIT.search(Path(f"/proc/{int(pid)}/cgroup").read_text())
    except (OSError, ValueError):
        return ()
    if not found:
        return ()
    name = re.sub(r"\\x([0-9a-f]{2})", lambda m: chr(int(m[1], 16)), found[1])
    return name, name.removeprefix("flatpak-")


def terminals(pid, clients):
    """{window address: folder or None} for the windows of one terminal program that hold a shell."""
    proc = Path("/proc")/str(int(pid))
    shells = []
    for child in (proc/"task"/proc.name/"children").read_text().split():
        path = Path("/proc")/child
        try:
            if (path/"exe").readlink().name not in SHELLS or b"-c" in (path/"cmdline").read_bytes().split(b"\0"):
                continue
            environ = dict(pair.partition(b"=")[::2] for pair in (path/"environ").read_bytes().split(b"\0"))
            where = (path/"cwd").readlink()
            shells.append((int(environ.get(b"KITTY_WINDOW_ID", b"0")), str(where) if where.is_dir() else None))
        except (OSError, ValueError):
            continue
    order = [c["address"] for c in sorted(clients, key=lambda c: int(c.get("stableId", "0"), 16))]
    if len(shells) == len(order):
        return dict(zip(order, (where for _, where in sorted(shells, key=lambda s: s[0]))))
    # Tabs or a program among the windows: say a folder only if it is the same for all of them.
    same = {where for _, where in shells}
    return dict.fromkeys(order, same.pop() if len(same) == 1 else None) if shells else {}


# ------------------------------------------------------------------------------------------------ starting
def command(entry, folder=None):
    """argv, extra environment and the folder to start in. Only from the launcher, never from the record."""
    home = str(Path.home())
    folder = folder if folder and os.path.isabs(folder) and os.path.isdir(folder) else home
    if entry.id == TERM:
        sys.path.insert(0, str(ROOT/"lingo/lib"))
        from lingo import brot
        argv, _ = brot.kitty_argv(None, None)
        argv[argv.index("--directory") + 1] = folder
        return argv, {}, home
    if entry.id == KITTY:
        return [*entry.argv, "--directory", folder], {}, home
    if entry.id == FILES:
        return [entry.argv[0], "--new-window", folder], {}, home
    if entry.browser and CHROMIUM.search(entry.id):
        return [*entry.argv, "--restore-last-session"], {}, home
    if entry.browser:
        # Firefox writes false to this once it has restored. A plain default would lose to that saved false the
        # second time, so it is locked, for this start only. The person's own startup page is not touched.
        once = 'pref("browser.sessionstore.resume_session_once", true, locked);'
        return entry.argv, {"MOZ_DEFAULT_PREFS": (os.environ.get("MOZ_DEFAULT_PREFS", "") + "\n" + once).strip()}, home
    # Most terminals open their shell in the folder they were started from.
    return entry.argv, {}, folder if "TerminalEmulator" in entry.categories else home
