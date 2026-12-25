"""Reopen supported windows from a private snapshot. Runs inside the Notices event loop."""
import asyncio
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core/lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import firefox
from places import Placement, displays, placements
from work import atomic, choose, locked, mode, runtime, state

FILES = "org.kde.dolphin"
TERM = "kitty"
STUDIO = "bro-studio"
T3 = "com.t3tools.T3Code"
WEB = "firefox"
NAMES = {FILES: "Files", TERM: "Terminal", STUDIO: "Studio", T3: "T3 Code", WEB: "Firefox"}
ERRORS = (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, subprocess.SubprocessError)
EVENTS = (b"openwindow", b"closewindow", b"movewindow", b"activewindow", b"changefloatingmode",
          b"fullscreen", b"monitoradded", b"monitorremoved", b"moveworkspace", b"configreloaded",
          b"windowtitle", b"brosresize", b"workspace")


def output(*args):
    return subprocess.check_output(args, stderr=subprocess.DEVNULL, timeout=2, text=True).strip()


def query(name):
    return json.loads(output("hyprctl", "-j", name))


def dispatch(action):
    if output("hyprctl", "dispatch", "hl.dsp." + action) != "ok":
        raise ValueError("Dispatcher refused")


class Entry:
    """One installed app, read the way GLib reads it. GLib itself would stay loaded all day."""

    def __init__(self, path):
        self.values = values = {}
        group = None
        for line in path.read_text(errors="replace").splitlines():
            line = line.strip()
            if line.startswith("["):
                group = line
            elif group == "[Desktop Entry]" and line[:1] != "#" and "=" in line:
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip()
        self.executable = ""
        if command := values.get("Exec"):
            self.executable = shutil.which(shlex.split(command)[0]) or ""
        if (values.get("Type") != "Application" or command and not self.executable
                or values.get("TryExec") and not shutil.which(values["TryExec"])):
            raise ValueError("Unavailable")

    def get_categories(self):
        return self.values.get("Categories")

    def get_executable(self):
        return self.executable

    def get_name(self):
        language = next(filter(None, map(os.environ.get, ("LC_ALL", "LC_MESSAGES", "LANG"))), "").partition(".")[0]
        names = (f"Name[{language}]", f"Name[{language.partition('_')[0]}]", "Name")
        return next((self.values[key] for key in names if key in self.values), "another app")


def desktop(app):
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", app):
        return None
    folders = [os.environ.get("XDG_DATA_HOME") or str(Path.home()/".local/share"),
               *(os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")]
    for folder in folders:
        try:
            entry = Entry(Path(folder)/"applications"/(app + ".desktop"))
        except (OSError, ValueError):
            continue
        return None if entry.values.get("Hidden") == "true" else entry
    return None


def identity(window):
    app = window["class"]
    if app == "org.quickshell":
        # Many unrelated surfaces share the same class.
        args = Path(f"/proc/{int(window['pid'])}/cmdline").read_bytes().split(b"\0")
        studio = (ROOT/"studio/launch.qml", ROOT/"studio/ui/shell.qml")
        if len(args) < 3 or args[1:2] != [b"-p"] or Path(os.fsdecode(args[2])).resolve() not in studio:
            return
        app = STUDIO
    entry = desktop(app)
    if not entry or "WebBrowser" in (entry.get_categories() or "").split(";"):
        return
    return app


def folder(app, pid):
    proc = Path("/proc") / str(int(pid))
    if app == TERM:
        # The shell owns the folder. Never inspect its history or command line.
        children = (proc / "task" / proc.name / "children").read_text().split()
        shells = []
        for child in children:
            try:
                path = Path("/proc") / child
                if (path/"exe").readlink().name in ("bash", "fish", "zsh", "sh", "dash", "nu"):
                    shells.append((path/"cwd").readlink())
            except OSError:
                continue
        if len(shells) == 1 and shells[0].is_dir():
            return str(shells[0])
    if app == FILES:
        # Only keep a local launch directory if Dolphin confirms it's still open.
        args = (proc/"cmdline").read_bytes().split(b"\0")[1:]
        paths = [Path(os.fsdecode(arg)) for arg in args if arg.startswith(b"/")]
        for path in paths or [Path.home()]:
            if path.is_dir() and output("busctl", "--user", "--auto-start=no", "call",
                    f"org.kde.dolphin-{pid}", "/dolphin/Dolphin_1", "org.kde.dolphin.MainWindow",
                    "isUrlOpen", "s", path.as_uri()) == "b true":
                return str(path)


def dimensions(monitor):
    w, h = monitor["width"], monitor["height"]
    if monitor.get("transform", 0) % 2:
        w, h = h, w
    return w / monitor["scale"], h / monitor["scale"]


def snapshot(since=0):
    monitors = query("monitors")
    screens = displays(monitors)
    places = {p.workspace: p for p in placements(screens, query("workspaces"))}
    by_key = {s.key: next(m for m in monitors if m["name"] == s.port) for s in screens}
    windows = query("clients")
    counts = Counter(w["pid"] for w in windows)
    rows = []
    for window in windows:
        place = places.get(window["workspace"]["id"])
        if not place or not window["mapped"] or window["hidden"]:
            continue
        if window["class"] == WEB:
            if not any(r["app"] == WEB for r in rows) and desktop(WEB):
                try:
                    if firefox.ordinary(window["pid"], since):
                        rows.append({"app": WEB})
                except ERRORS:
                    pass
            continue
        try:
            app = identity(window)
        except ERRORS:
            continue
        if not app:
            continue
        monitor = by_key[place.display]
        width, height = dimensions(monitor)
        x, y = window["at"]
        w, h = window["size"]
        row = dict(app=app, place=place.record(), box=[(x-monitor["x"])/width, (y-monitor["y"])/height,
                                                        w/width, h/height], floating=window["floating"])
        if app in (FILES, TERM) and counts[window["pid"]] == 1:
            try:
                if path := folder(app, window["pid"]):
                    row["folder"] = path
            except ERRORS:
                pass
        rows.append(row)
    return sorted(rows, key=lambda row: (row.get("place", {}).get("workspace", 0), row.get("box", [])[:2]))


def shutting_down():
    # Non-menu restarts also pass through logind. Check only when a changed
    # snapshot would replace a previous one, never on an idle timer.
    try:
        return output("busctl", "--system", "--auto-start=no", "--timeout=0.3", "get-property", "org.freedesktop.login1",
                      "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "PreparingForShutdown") == "b true"
    except (OSError, subprocess.SubprocessError):
        return False


def save(since=0):
    if mode() == "fresh" or frozen():
        return
    data = json.dumps(snapshot(since), separators=(",", ":")).encode()
    with locked() as directory:
        path = directory/"windows"
        if path.exists() and (path.read_bytes() == data or shutting_down()):
            return
        if not frozen() and mode() != "fresh":
            atomic(path, data)


def frozen():
    return (runtime()/".bros-frozen").exists()


def launch(row):
    app = row["app"]
    entry = desktop(app)
    if not entry or app not in NAMES:
        raise ValueError("Unavailable")
    path = Path(row.get("folder", str(Path.home())))
    if not path.is_absolute() or not path.is_dir():
        raise ValueError("Missing folder")
    # No Exec template, shell, URLs, arguments or commands from the record.
    if app == TERM:
        return ["/usr/bin/kitty", "--directory", str(path)]
    if app == FILES:
        return ["/usr/bin/dolphin", "--new-window", str(path)]
    if app == STUDIO:
        return [str(ROOT/"studio/bin/bro-studio")]
    if app == WEB:
        return ["/usr/bin/firefox"]
    exe = Path(entry.get_executable())
    if not exe.is_absolute() or not exe.is_file() or not os.access(exe, os.X_OK):
        raise ValueError("Missing T3 executable")
    return [str(exe)]


def name(app):
    if app in NAMES:
        return NAMES[app]
    entry = desktop(app)
    return entry.get_name()[:32] if entry else "another app"


def summary(names):
    names = list(dict.fromkeys(names))
    if len(names) > 5:
        return ", ".join(names[:4]) + f" and {len(names)-4} more"
    return ", ".join(names)


def claim():
    with locked() as directory:
        stamp = runtime()/".bros-reopened"
        if stamp.exists() or frozen():
            return None
        stamp.touch(mode=0o600, exist_ok=False)
        if (directory/"opening").exists():
            atomic(directory/"windows", b"[]")
            (directory/"opening").unlink()
            return "crash"
        path = directory/"windows"
        return json.loads(path.read_bytes()) if mode() != "fresh" and path.exists() else []


class Session:
    def __init__(self, report):
        self.report = report
        self.change = asyncio.Event()
        self.mapped = asyncio.Event()
        self.browser_windows = set()
        self.folders = set()
        self.closed_at = time.time_ns()
        self.checkpoint = None

    def feed(self, lines):
        for line in lines:
            event = line.partition(b">>")[0]
            if event == b"openwindow":
                fields = line.partition(b">>")[2].split(b",", 3)
                if len(fields) == 4 and fields[2] in (b"kitty", b"org.kde.dolphin"):
                    self.folders.add(fields[0])
                if len(fields) == 4 and fields[2] == b"firefox":
                    self.browser_windows.add(fields[0])
                    self.after_checkpoint()
            elif event == b"closewindow":
                address = line.partition(b">>")[2]
                self.folders.discard(address)
                if address in self.browser_windows:
                    self.browser_windows.remove(address)
                    self.closed_at = time.time_ns()
                    self.after_checkpoint()
            if event == b"windowtitle" and line.partition(b">>")[2] not in self.folders:
                continue
            if event in EVENTS:
                self.change.set()
                if event == b"openwindow":
                    self.mapped.set()

    def after_checkpoint(self):
        # One trailing snapshot after Firefox's delayed session write. No recurring timer.
        if self.checkpoint:
            self.checkpoint.cancel()
        if self.browser_windows:
            self.checkpoint = asyncio.get_running_loop().call_later(20, self.change.set)

    async def run(self):
        try:
            rows = await asyncio.to_thread(claim)
            if rows == "crash":
                await self.report("Reopening was interrupted. BrOS started fresh this time.")
            elif rows:
                if not any(row["app"] in NAMES for row in rows):
                    rows = []  # nothing to offer, so nothing to ask or to apologize for
                elif mode() == "ask":
                    apps = summary(name(row["app"]) for row in rows if row["app"] in NAMES)
                    env = dict(os.environ, BROS_RETURN=apps)
                    card = await asyncio.create_subprocess_exec("qs", "-p", str(Path(__file__).with_suffix(".qml")),
                                                               env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    try:
                        answer = await card.wait()
                    finally:
                        if card.returncode is None:
                            card.terminate()
                    if answer in (12, 13):
                        await asyncio.to_thread(choose, "always" if answer == 13 else "fresh")
                    if answer not in (11, 13):
                        rows = []
                if rows and mode() != "fresh" and not frozen():
                    await self.restore(rows)
        except ERRORS:
            await self.report("BrOS couldn’t reopen your work. Open your apps from the launcher.")
        self.change.set()
        while True:
            await self.change.wait()
            self.change.clear()
            await asyncio.sleep(.8)
            if not self.change.is_set():
                try:
                    await asyncio.to_thread(save, self.closed_at)
                except ERRORS:
                    pass

    async def open(self, row):
        before = await asyncio.to_thread(query, "clients")
        app = row["app"]
        if app in (T3, STUDIO, WEB) and any((w["class"] == WEB if app == WEB else identity(w) == app) for w in before):
            raise ValueError("Already running")
        known = {w["address"] for w in before}
        argv = launch(row)
        self.mapped.clear()
        child = await asyncio.create_subprocess_exec(*argv, stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                    env=firefox.restore_env() if app == WEB else None)
        async with asyncio.timeout(12):
            while True:
                await self.mapped.wait()
                self.mapped.clear()
                for w in await asyncio.to_thread(query, "clients"):
                    if w["address"] in known or not w["mapped"]:
                        continue
                    if app in (TERM, FILES) and w["pid"] != child.pid:
                        continue
                    if (w["class"] == WEB if app == WEB else identity(w) == app):
                        if re.fullmatch("0x[0-9a-f]+", w["address"]):
                            return w["address"], w["workspace"]["id"]

    async def restore(self, rows):
        monitors = await asyncio.to_thread(query, "monitors")
        screens = {s.key: s.port for s in displays(monitors)}
        original = next((m["activeWorkspace"]["id"] for m in monitors if m["focused"]), 0)
        grouped = defaultdict(list)
        seen = set()
        missing, back = [], []
        for row in rows:
            if row["app"] not in NAMES:
                continue  # BrOS does not reopen this app, so it cannot fail to
            if row["app"] in (STUDIO, T3):
                if row["app"] in seen:
                    continue
                seen.add(row["app"])
            if row["app"] == WEB:
                grouped[None] = [row]
                continue
            try:
                place = Placement.parse(row["place"])
                if place.display not in screens:
                    raise ValueError("Missing display")
                grouped[place].append(row)
            except ERRORS:
                missing.append(name(row["app"]))
        marker = state()/"opening"
        try:
            with locked():
                atomic(marker, b"1")
            await self.restore_groups(grouped, screens, original, missing, back)
        finally:
            marker.unlink(missing_ok=True)

    async def restore_groups(self, grouped, screens, original, missing, back):
        layout_failed = False
        # Launch Firefox last so it cannot disturb a split as it is being fitted.
        reserved = {p.workspace for p in grouped if p}
        for place in sorted(grouped, key=lambda p: p is None):
            group = grouped[place]
            opened = []
            for row in group:
                if frozen() or mode() == "fresh":
                    return
                try:
                    target = original
                    if place:
                        target = place.workspace
                        port = screens[place.display]
                        await asyncio.to_thread(dispatch, f'focus({{ monitor = "{port}" }})')
                    elif original <= 0 or original in reserved:
                        # Keep browser locations private. Choose a free workspace
                        # instead of splitting another app's restored layout.
                        live = await asyncio.to_thread(query, "clients")
                        used = reserved | {w["workspace"]["id"] for w in live}
                        target = next(i for i in range(1, len(used)+2) if i not in used)
                    await asyncio.to_thread(dispatch, f'focus({{ workspace = {target} }})')
                    address, workspace = await self.open(row)
                    if workspace != target:
                        await asyncio.to_thread(dispatch, f'window.move({{ window = "address:{address}", '
                                                f'workspace = {target}, follow = false }})')
                    if place:
                        opened.append((address, row))
                    back.append(name(row["app"]))
                except ERRORS:
                    missing.append(name(row["app"]))
            if opened:
                await asyncio.sleep(.35)
                try:
                    await asyncio.to_thread(fit, place, port, opened)
                except ERRORS:
                    layout_failed = True
        if original > 0:
            try:
                await asyncio.to_thread(dispatch, f"focus({{ workspace = {original} }})")
            except ERRORS:
                layout_failed = True
        await asyncio.sleep(.8)
        await asyncio.to_thread(query, "monitors")
        line = ("Back: " + summary(back) + ". " if back else "")
        if missing:
            line += "Couldn’t reopen " + summary(missing) + "."
        if layout_failed:
            line += " Some windows moved."
        await self.report(line.strip())


def fit(place, port, opened):
    monitor = next((m for m in query("monitors") if m["name"] == port), None)
    if not monitor:
        return
    width, height = dimensions(monitor)
    clients = {w["address"]: w for w in query("clients") if w["workspace"]["id"] == place.workspace}
    if clients.keys() != {addr for addr, _ in opened}:
        raise ValueError("Workspace changed")
    if clients and next(iter(clients.values()))["monitor"] != monitor["id"]:
        dispatch(f'workspace.move({{ workspace = {place.workspace}, monitor = "{port}" }})')
    tiles = [(a, r) for a, r in opened if a in clients and not clients[a]["floating"]]
    if len(tiles) == 2:
        p, q = (row["box"] for _, row in tiles)
        axis = int(abs(p[1]-q[1]) > abs(p[0]-q[0]))
        (a, first), (b, second) = sorted(tiles, key=lambda item: item[1]["box"][axis])
        dispatch(f'focus({{ window = "address:{a}" }})')
        if clients[a]["at"][axis] == clients[b]["at"][axis]:
            dispatch('layout("togglesplit")')
            clients = {w["address"]: w for w in query("clients")}
        if clients[a]["at"][axis] > clients[b]["at"][axis]:
            dispatch('window.swap({ direction = "' + ("u" if axis else "l") + '" })')
    for addr, row in opened:
        if addr not in clients or (len(tiles) <= 1 and not clients[addr]["floating"]):
            continue
        x, y, w, h = row["box"]
        if not (0 < w <= 1 and 0 < h <= 1 and -1 <= x <= 1 and -1 <= y <= 1):
            continue
        target = f'window = "address:{addr}"'
        dispatch(f'window.resize({{ {target}, x = {round(width*w)}, y = {round(height*h)} }})')
        if clients[addr]["floating"]:
            dispatch(f'window.move({{ {target}, x = {monitor["x"]+round(width*x)}, y = {monitor["y"]+round(height*y)} }})')
