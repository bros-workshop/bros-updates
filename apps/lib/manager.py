"""Find Flathub apps and manage the signed-in user's Flatpak installation."""
import argparse
import configparser
from contextlib import contextmanager
import fcntl
import gzip
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
import portable
import steam_move

sys.path.append(str(Path(__file__).resolve().parents[2] / "core/lib"))
from quick_args import Parser

MISSING = ("Flatpak is missing. BrOS can’t check which Flatpaks are installed, open them or make changes. "
           "You can still browse and use portable apps in Your apps.")
UNAVAILABLE = "This app is not available on this BrOS release."
OFFLINE = "Flathub is unreachable. Check your internet connection and try again."
FLATHUB = "https://dl.flathub.org/repo/flathub.flatpakrepo"
APP_REF = re.compile(r"(?:app/)?([\w-]+(?:\.[\w-]+){2,})/([\w-]+)/([\w.-]+)", re.ASCII)
REMOTE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*")
CONTROL = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|[\x00-\x1f\x7f]")
ACTIONS = ["browse", "search", "details", "add", "remove", "list", "refresh", "open", "import", "use"]
FEATURED = Path(__file__).resolve().parents[1] / "featured.json"
STEAM = Path("/usr/local/bin/steam")
STEAM_CLIENT = Path("/usr/bin/steam")
STEAM_MARK = b"#!/bin/sh\n# BrOS starts Steam here."
STEAM_FLATPAK = "com.valvesoftware.Steam"


class AppError(Exception):
    pass


class MissingFlatpak(AppError):
    pass


class Offline(AppError):
    pass


def display(value):
    return " ".join(CONTROL.sub(" ", value).split())


def emitter(as_json):
    def emit(message="", *, rows=None, error=False, progress=False, percent=None, offline=False,
             flatpak_missing=False):
        if as_json:
            print(json.dumps({"message": message, "rows": rows, "error": error,
                              "progress": progress, "percent": percent, "offline": offline,
                              **({"flatpak_missing": True} if flatpak_missing else {})}), flush=True)
        elif rows is not None:
            for row in rows:
                print(row["name"] + (f"  —  {row['description']}" if row["description"] else ""))
                if "access" in row:
                    if not row["installed"]:
                        publisher = row.get("publisher") or "Publisher not listed"
                        verification = " · Flathub verified" if row.get("verified") else ""
                        print(f"  {publisher}{verification}")
                        print("  " + (row["size"] + " app download." if row["size"] else "Download size unavailable."))
                    print("  Declared access · " + row["access"])
            if message:
                print(message)
        elif message:
            print(message, file=sys.stderr if error else sys.stdout, flush=True)
    return emit


def xdg(name, default):
    path = Path(os.environ.get("XDG_" + name + "_HOME") or default)
    return path if path.is_absolute() else Path(default)


def cache_dir():
    return xdg("CACHE", Path.home() / ".cache") / "hyprbro/apps"


def flatpak_tool():
    tool = shutil.which("flatpak")
    if not tool or (os.environ.get("HYPRBRO_NO_LIVE") == "1"
                    and not Path(tool).absolute().is_relative_to(Path.home())):
        raise MissingFlatpak(MISSING)
    return tool


def flatpak(action, *args, scope="user"):
    # System-scope operations read metadata or launch an installed app.
    if scope != "user" and not (scope == "system" and action in {"info", "list", "run"}):
        raise AppError("Apps can only change Flatpaks installed in your account.")
    return [flatpak_tool(), action, "--" + scope, *args]


def tool_env():
    return {**os.environ, "LC_ALL": "C.UTF-8"}


def failure(output, otherwise):
    output = output.casefold()
    if any(marker in output for marker in (
        "could not resolve", "couldn't resolve", "name or service not known", "network is unreachable",
        "not connected", "could not connect", "couldn't connect", "connection refused", "connection timed out",
        "timeout was reached", "failed to connect", "temporary failure in name resolution",
    )):
        return Offline(OFFLINE)
    if any(marker in output for marker in ("no space left", "not enough disk space", "min-free-space")):
        return AppError("There’s not enough disk space. Free some space and try again.")
    return AppError(otherwise)


def read(argv, error, *, network=False, timeout=60):
    try:
        result = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                                env=tool_env(), timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise (Offline(OFFLINE) if network else AppError(error)) from exc
    if result.returncode:
        raise failure(result.stderr + result.stdout, error)
    return result.stdout


@contextmanager
def lock(name):
    state = xdg("STATE", Path.home() / ".local/state") / "hyprbro/apps"
    state.mkdir(parents=True, exist_ok=True)
    with (state / (name + ".lock")).open("a") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        yield


def matching_remote():
    remotes = read(flatpak("remotes", "--columns=name,url,options"), "Could not read your Flatpak sources.")
    names = set()
    for line in remotes.splitlines():
        fields = line.split("\t")
        names.add(fields[0])
        if len(fields) < 2 or not REMOTE.fullmatch(fields[0]):
            continue
        try:
            url = urlsplit(fields[1])
        except ValueError:
            continue
        options = fields[2].split(",") if len(fields) > 2 else []
        if (url.scheme == "https" and url.netloc in {"dl.flathub.org", "flathub.org"}
                and url.path.rstrip("/") == "/repo" and not (url.query or url.fragment)
                and not any(option in {"disabled", "no-gpg-verify", "no-enumerate"}
                            or option.startswith("subset=") for option in options)):
            return fields[0], False
    name = "flathub"
    while name in names:
        name = "bros-" + name
    return name, True


def flathub(emit):
    remote, add = matching_remote()
    if add:
        emit("Adding Flathub (dl.flathub.org) as your app source…", progress=True)
        read(flatpak("remote-add", "--if-not-exists", "--", remote, FLATHUB),
             "Could not set up Flathub. Try again.", network=True)
        remote, add = matching_remote()
        if add:
            raise AppError("Could not verify the Flathub source.")
    return remote


def row_for(ref, name, description, scope="user", *, installed=False, source="Flathub"):
    app_id, _, branch = APP_REF.fullmatch(ref).groups()
    return {"name": display(name) or app_id, "description": display(description), "id": app_id,
            "ref": "app/" + ref.removeprefix("app/"), "branch": branch, "source": source,
            "scope": scope, "installed": installed}


def installed_apps():
    rows = []
    for scope in ("user", "system"):
        lines = read(flatpak("list", "--app", "--columns=name:f,description:f,ref:f,origin:f", scope=scope),
                     "Could not read installed Flatpak apps. Try again.")
        for line in lines.splitlines():
            fields = line.split("\t", 3)
            if len(fields) == 4 and APP_REF.fullmatch(fields[2]):
                row = row_for(fields[2], fields[0], fields[1], scope, installed=True, source="Flatpak")
                rows.append({**row, "origin": fields[3]})
    return rows


def executable(path):
    return path.is_file() and os.access(path, os.X_OK)


def steam_launcher():
    """BrOS's launcher is Steam on its own. A PC that doesn't have it yet has the distribution's client."""
    return STEAM if executable(STEAM) else STEAM_CLIENT


def bros_steam():
    try:
        with STEAM.open("rb") as stream:
            return executable(STEAM) and stream.read(len(STEAM_MARK)) == STEAM_MARK
    except OSError:
        return False


def native_steam():
    if os.environ.get("HYPRBRO_NO_LIVE") == "1":
        return None
    if executable(STEAM_CLIENT) or bros_steam():
        return {"id": "steam", "ref": "steam", "name": "Steam", "description": "Open your Steam library",
                "branch": "", "source": "BrOS", "scope": "native", "installed": True}
    return None


def appstream_path(remote):
    arch = platform.machine()
    directory = xdg("DATA", Path.home() / ".local/share") / "flatpak/appstream" / remote / arch / "active"
    xml = directory / "appstream.xml"
    return xml if xml.is_file() else directory / "appstream.xml.gz"


def catalog(remote, emit, *, force=False):
    path = appstream_path(remote)
    stamp = cache_dir() / (remote + ".refreshed")
    if force or not path.is_file() or not stamp.exists() or time.time() - stamp.stat().st_mtime > 86400:
        emit("Getting the Flathub catalog…", progress=True)
        try:
            read(flatpak("update", "--appstream", "--noninteractive", "--", remote),
                 "Could not refresh the Flathub catalog. Try again.", network=True,
                 timeout=60 if path.is_file() else 600)  # The first one is the whole list, on any internet.
        except AppError as exc:
            if not path.is_file():
                raise
            return path, exc
        path = appstream_path(remote)
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.touch()
    return path, None


def cached_icon(icons, directory, ref):
    for size, name in icons:
        if size not in {"64", "128"} or not re.fullmatch(r"[\w.+-]+\.png", name):
            continue
        src = directory / "icons" / f"{size}x{size}" / name
        try:
            data = src.read_bytes()
            if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) > 1024 * 1024:
                continue
            dest = cache_dir() / "icons" / (ref.removeprefix("app/").replace("/", "_") + ".png")
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists() and dest.read_bytes() == data:
                return dest.as_uri()
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as file:
                temp = Path(file.name)
                try:
                    file.write(data)
                    file.close()
                    temp.replace(dest)
                finally:
                    temp.unlink(missing_ok=True)
            return dest.as_uri()
        except OSError:
            continue
    return ""


def normalize(text):
    return " ".join(re.findall(r"\w+", text.casefold()))


def keys(row):
    app_id = row["id"]
    return {normalize(text) for text in (row["name"], app_id, app_id.rsplit(".", 1)[-1], row["ref"])}


def matches(row, term):
    return term and any(term in key for key in keys(row))


def search_rank(row, term):
    if term in keys(row):
        return 0
    name = normalize(row["name"])
    words = term.split()
    if all(any(token.startswith(word) for token in name.split()) for word in words):
        return 1
    if matches(row, term):
        return 2
    metadata = set(normalize(row["description"] + " " + row.get("keywords", "")).split())
    if all(word in metadata or word in name.split() for word in words):
        return 3
    return None


def parse_catalog(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rb") as source:
        events = ET.iterparse(source, events=("start", "end"))
        _, document = next(events)
        for event, component in events:
            if event != "end" or component.tag != "component":
                continue
            ref = component.findtext("bundle[@type='flatpak']", "")
            if APP_REF.fullmatch(ref) and ref.startswith("app/"):
                row = row_for(ref, component.findtext("name", ""), component.findtext("summary", ""))
                publisher = component.findtext("developer/name") or component.findtext("developer_name", "")
                row.update(publisher=display(publisher),
                           verified=component.findtext(
                               "custom/value[@key='flathub::verification::verified']") == "true",
                           keywords=" ".join(node.text or "" for node in component.findall("keywords/keyword")),
                           icons=[(node.get("width", "64"), node.text or "")
                                  for node in component.findall("icon[@type='cached']")])
                yield row
            document.remove(component)


def catalog_index(path):
    # Flatpak switches the active AppStream deployment. The inode distinguishes
    # deployments even when the XML inside each has the same timestamp.
    info = path.stat()
    version = [1, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]
    index = cache_dir() / ("catalog-" + path.parents[2].name + ".json")
    try:
        cached = json.loads(index.read_bytes())
        if cached["version"] == version:
            return cached["rows"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    rows = list(parse_catalog(path))
    try:
        index.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=index.parent, mode="w", delete=False) as file:
            temp = Path(file.name)
            try:
                json.dump({"version": version, "rows": rows}, file, separators=(",", ":"))
                file.close()
                temp.replace(index)
            finally:
                temp.unlink(missing_ok=True)
    except OSError:
        pass  # Read-only cache still allows discovery.
    return rows


def ranking(row, term):
    rank = search_rank(row, term)
    return (rank if rank is not None else 4, row["branch"] != "stable", row["name"].casefold(), row["ref"])


def catalog_rows(path, term="", *, ids=None):
    try:
        rows = catalog_index(path)
    except (OSError, EOFError, ET.ParseError) as exc:
        raise AppError("Could not read the Flathub catalog. Try again.") from exc
    if ids is None:
        matches = (row for row in rows if search_rank(row, term) is not None)
        rows = sorted(matches, key=lambda row: ranking(row, term))[:100]
    else:
        rows = [row for row in rows if row["id"] in ids]
    return [{**{k: v for k, v in row.items() if k != "icons"},
             "icon": cached_icon(row["icons"], path.parent, row["ref"])} for row in rows]


def featured_rows(picks, rows):
    preferred = {}
    for row in sorted(rows, key=lambda row: (not row["installed"], row["branch"] != "stable")):
        preferred.setdefault(row["id"], row)
    output = []
    for category, group in picks.items():
        for app_id, (name, summary) in group.items():
            row = preferred.get(app_id, {
                "id": app_id, "name": name, "ref": "", "description": summary, "source": "Flathub",
                "branch": "", "scope": "user", "installed": False,
            })
            output.append({**row, "category": category})
    return output


def saved_matches(term):
    # Without Flatpak we cannot verify a remote. Search only the last index
    # Apps built, and use its text for discovery, never as an installation target.
    try:
        index = max(cache_dir().glob("catalog-*.json"), key=lambda path: path.stat().st_mtime_ns)
        rows = []
        for entry in json.loads(index.read_bytes())["rows"]:
            if not APP_REF.fullmatch(entry["ref"]):
                continue
            row = row_for(entry["ref"], entry["name"], entry["description"])
            row["keywords"] = entry.get("keywords", "")
            if search_rank(row, term) is not None:
                rows.append(row)
        return rows
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return []  # A missing or damaged index must not hide the built-in picks.


def discover(action, query, installed, emit, *, steam=None, show_early=False, force=False, local_only=False):
    picks = json.loads(FEATURED.read_text())
    ids = {app_id for group in picks.values() for app_id in group}
    browse = action == "browse"
    term = normalize(query)

    def results(catalog_rows, *, include_picks):
        have = {row["ref"]: row for row in reversed(installed)}
        found = {row["ref"]: {**row, **have.get(row["ref"], {})} for row in catalog_rows}
        found.update({ref: row for ref, row in have.items() if ref not in found and
                      (row["id"] in ids if browse else search_rank(row, term) is not None)})
        if browse:
            return [{**steam, "category": row["category"]} if steam and row["id"] == STEAM_FLATPAK else row
                    for row in featured_rows(picks, found.values())]
        rows = list(found.values())
        if include_picks:
            existing = {row["id"] for row in rows}
            rows.extend(row for row in featured_rows(picks, []) if row["id"] not in existing
                        and search_rank(row, term) is not None)
        if steam:  # The Steam that came with BrOS, not a second one.
            rows = [row for row in rows if row["id"] != STEAM_FLATPAK]
        rows = sorted(rows, key=lambda row: ranking(row, term))[:100]
        return [steam, *rows] if steam and matches(steam, term) else rows

    if not browse and not term:
        return [], None
    if local_only:
        rows = results([] if browse else saved_matches(term), include_picks=True)
        for row in rows:
            if row["scope"] not in {"native", "portable"}:
                row.update(installed=None, ref="")
        return rows, None
    remote, missing = matching_remote()
    path = appstream_path(remote)
    search_ids = ids if browse else None
    local = []
    if not missing and path.is_file():
        try:
            local = catalog_rows(path, term, ids=search_ids)
        except AppError:
            pass  # Try a refreshed catalog and fall back to local app data.
    early = results(local, include_picks=show_early)
    if not browse and local and not force:
        return early, None
    if show_early:
        emit(rows=early)
    emit("Searching Flathub…" if term else "Getting the app list from Flathub (dl.flathub.org); it refreshes at most once a day…",
         progress=True)
    problem = None
    try:
        with lock("catalog"):
            remote = flathub(emit)
            path, problem = catalog(remote, emit, force=force)
            local = catalog_rows(path, term, ids=search_ids)
    except AppError as exc:
        problem = exc
    return results(local, include_picks=browse or show_early or problem is not None), problem


def installed_metadata(rows):
    origins = {row["origin"] for row in rows if row["scope"] == "user"}
    if not origins:
        return rows
    try:
        remote, missing = matching_remote()
        path = appstream_path(remote)
        if missing or remote not in origins or not path.is_file():
            return rows
        ids = {row["id"] for row in rows if row["scope"] == "user" and row["origin"] == remote}
        metadata = {row["ref"]: row for row in catalog_rows(path, ids=ids)}
    except AppError:
        return rows
    return [{**metadata.get(row["ref"], {}), **row} if row["scope"] == "user" and row["origin"] == remote
            else row for row in rows]


def one_app(rows, query, *, exact, interactive):
    term = normalize(query)
    choices = [row for row in rows if term in keys(row)]
    if not choices and not exact:
        choices = [row for row in rows if matches(row, term)]
    stable = {(row["id"], row["scope"]) for row in choices if row["branch"] == "stable"}
    choices = [row for row in choices if row["branch"] == "stable" or (row["id"], row["scope"]) not in stable]
    if len(choices) < 2:
        return choices[0] if choices else None
    labels = [f"{row['name']} ({row['id']}, {row['branch']}, {row['scope']})" for row in choices]
    if not interactive:
        raise AppError("More than one app matched. Choose in the Apps window.")
    for index, label in enumerate(labels, 1):
        print(f"{index}. {label}")
    try:
        choice = int(input("Which app? "))
        return choices[choice - 1] if 1 <= choice <= len(choices) else None
    except (ValueError, EOFError):
        return None


def access(metadata):
    config = configparser.ConfigParser(interpolation=None, delimiters=("=",), strict=False)
    try:
        config.read_string(metadata)
    except configparser.Error:
        return "Access details unavailable."
    if "Application" not in config:
        return "Access details unavailable."
    def values(key):
        return set(config.get("Context", key, fallback="").strip(";").split(";")) - {""}

    requested = []
    shared, sockets, devices, files = (values(key) for key in ("shared", "sockets", "devices", "filesystems"))
    files = {entry.split(":", 1)[0] for entry in files if not entry.startswith("!")}
    if "network" in shared:
        requested.append("the internet")
    if files & {"host", "host-os", "host-etc", "/"}:
        requested.append("system and personal files" if files & {"host", "/"} else "system files")
    elif files & {"home", "~"}:
        requested.append("your home folder")
    elif files:
        requested.append("selected folders")
    if "pulseaudio" in sockets:
        requested.append("sound and microphone")
    if "all" in devices:
        requested.append("connected devices")
    elif devices - {"dri", "shm"}:
        requested.append("some connected devices")
    if "x11" in sockets:
        requested.append("other X11 windows")
    elif "fallback-x11" in sockets:
        requested.append("other app windows (X11)")
    if sockets & {"session-bus", "system-bus"}:
        requested.append("system or desktop services")
    elif any(value == "talk" for section in ("Session Bus Policy", "System Bus Policy")
             if section in config for value in config[section].values()):
        requested.append("some desktop services")
    return "Can access " + ", ".join(requested) + "." if requested else "Standard sandbox access."


def details(row, emit):
    with lock("catalog"):
        remote = flathub(emit)
    emit("Checking download size and access…", progress=True)
    argv = flatpak("remote-info")
    error = "Could not check this app on Flathub. Try again."
    info = read([*argv, "--", remote, row["ref"]], error, network=True)
    metadata = read([*argv, "--show-metadata", "--", remote, row["ref"]], error, network=True)
    size = re.search(r"^\s*(?:Download Size|Download):\s*([^\r\n]+)", info, re.MULTILINE)
    return {**row, "size": display(size[1]) if size else "", "access": access(metadata)}


def change(argv, emit, action, name):
    doing, progressive = {"add": ("install", "Downloading"), "remove": ("remove", "Removing"),
                          "refresh": ("update", "Downloading")}[action]
    last = ""
    canceled = False
    with subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          start_new_session=True, text=True, errors="replace", env=tool_env()) as job:
        def cancel(_signum, _frame):
            nonlocal canceled
            canceled = True
            try:
                os.killpg(job.pid, signal.SIGINT)
            except ProcessLookupError:
                pass

        previous = signal.signal(signal.SIGINT, cancel)
        try:
            emit(f"{progressive} {name}…", progress=True)
            for line in job.stdout:
                clean = display(line)
                if clean.lower().startswith(("error:", "warning:")):
                    last = clean
                match = re.match(r"(?:Installing|Updating|Uninstalling)(?: (\d+)/(\d+))?.*?\b(\d{1,3})%", clean)
                if match and not canceled:
                    part, total, value = match.groups()
                    percent = (100 * (int(part) - 1) + int(value)) // int(total) if part else int(value)
                    emit(f"{progressive} {name}… {percent}%", progress=True, percent=percent)
            if job.wait():
                if canceled:
                    raise AppError("Download canceled. You can try again.")
                raise failure(last, f"Could not {doing} {name}. Try again.")
        finally:
            signal.signal(signal.SIGINT, previous)


def change_app(action, row, emit):
    name, scope, ref = row["name"], row["scope"], row["ref"]
    if scope == "portable":
        if action == "open":
            return open_app([sys.executable, "-IB", portable.__file__, ref], name, emit)
        if action == "remove":
            portable.remove(ref)
            emit(f"{name} was removed. Your app data was kept.")
            return
        raise AppError("To update a portable app, import its new file.")
    if action == "open":
        _, arch, branch = APP_REF.fullmatch(ref).groups()
        open_app(flatpak("run", "--arch=" + arch, "--branch=" + branch, "--", row["id"], scope=scope),
                 name, emit)
        return
    commands = {"add": "install", "remove": "uninstall", "refresh": "update"}
    if scope != "user":
        raise AppError("Apps can only change Flatpaks installed in your account.")
    if action == "add":
        with lock("catalog"):
            remote = flathub(emit)
        operands = [remote, ref]
    else:
        operands = [ref]
    change(flatpak(commands[action], "--assumeyes", "--", *operands), emit, action, name)
    emit(f"{name} " + {"add": "is installed.", "remove": "was removed.", "refresh": "is up to date."}[action])


def open_app(argv, name, emit, *, launching=False):
    error = f"Could not open {name}. Try again."
    try:
        job = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, start_new_session=True)
        if job.wait(timeout=0.5):
            raise AppError(error)
    except subprocess.TimeoutExpired:
        pass
    except OSError as exc:
        raise AppError(error) from exc
    emit(f"Opening {name}…" if launching else f"Opened {name}.")


def run(args, emit):
    steam = native_steam()
    query = " ".join(args.app)
    if args.action == "import":
        location = urlsplit(query)
        if location.scheme == "file" and not location.netloc:
            query = unquote(location.path)
        emit("Copying the portable app…", progress=True)
        row = portable.import_app(args.portable_kind, query)
        emit(f"{row['name']} is installed. Open it here or from the launcher.")
        return
    if args.action == "use":
        if not steam or normalize(query) not in {"steam", STEAM_FLATPAK.lower()}:
            raise AppError(UNAVAILABLE)
        with lock("operation"):
            try:
                emit(steam_move.moved(steam_move.move(lambda text: emit(text, progress=True))))
            except steam_move.Problem as exc:
                raise AppError(str(exc)) from exc
        return
    if args.scope == "native":
        if args.action != "open" or query != "steam":
            raise AppError(UNAVAILABLE)
        if not steam:
            raise AppError("Steam isn’t on this PC.")
        open_app([steam_launcher()], steam["name"], emit, launching=True)
        return
    if steam and not args.scope and normalize(query) == "steam":
        if args.action == "open":
            open_app([steam_launcher()], steam["name"], emit, launching=True)
            return
        if args.action in {"search", "details"}:
            emit(rows=[steam])
            return
        if args.action == "add":
            emit("Steam is already installed.")
            return
    if args.scope == "portable":
        if args.action not in {"details", "open", "remove"}:
            raise AppError("Choose a portable app in Your apps.")
        row = portable.read_row(query)
        if args.action == "details":
            emit(rows=[row])
        else:
            change_app(args.action, row, emit)
        return
    if args.action in {"add", "remove", "refresh"}:
        flatpak_tool()
        with lock("operation"):
            perform(args, emit, steam)
    else:
        perform(args, emit, steam)


def perform(args, emit, steam):
    action = args.action
    query = " ".join(args.app)
    interactive = not args.json and sys.stdin.isatty()
    portables = portable.list_apps()
    missing = None
    try:
        installed = [*installed_apps(), *portables]
    except MissingFlatpak as exc:
        if action not in {"browse", "search", "list", "open", "details"}:
            raise
        missing = exc
        installed = portables
    except AppError as exc:
        if action != "list" or not (steam or portables):
            raise
        emit(str(exc), rows=[steam, *portables] if steam else portables)
        return
    if action == "list":
        rows = installed_metadata(installed)
        if steam and steam_move.other():
            rows = [{**row, "movable": True} if row["id"] == STEAM_FLATPAK else row for row in rows]
        if steam:
            rows = [steam, *rows]
        if missing:
            emit(MISSING, rows=rows, flatpak_missing=True)
        else:
            emit("" if rows else "No apps installed yet.", rows=rows)
        return
    if action in {"browse", "search"}:
        rows, notice = discover(action, query, installed, emit, steam=steam, show_early=args.json,
                                force=getattr(args, "reload_catalog", False), local_only=bool(missing))
        if missing:
            emit(MISSING, rows=rows, flatpak_missing=True)
        else:
            emit(str(notice) if notice else "", rows=rows, offline=isinstance(notice, Offline))
        return
    if action == "refresh" and not query:
        rows = [row for row in installed if row["scope"] == "user"]
        if rows:
            change(flatpak("update", "--assumeyes", "--", *(row["ref"] for row in rows)),
                   emit, action, "your Flatpak apps")
            emit("Your Flatpak apps are up to date.")
        else:
            emit("No Flatpak apps in your account to update.")
        return

    def select(rows, exact):
        if args.scope:
            return next((row for row in rows if row["ref"] == query and row["scope"] == args.scope), None)
        return one_app(rows, query, exact=exact, interactive=interactive)

    row = select(installed, bool(missing) or action in {"add", "details"})
    if missing and not row:
        raise missing
    if action in {"add", "details"} and not row:
        rows, notice = discover("search", query, installed, emit)
        row = select(rows, True)
        if not row or not row["ref"]:
            raise notice or AppError(UNAVAILABLE)
    if not row:
        raise AppError("No installed app matched.")
    if action == "details":
        if row["scope"] == "portable":
            emit(rows=[row])
        elif row["installed"]:
            try:
                metadata = read(flatpak("info", "--show-metadata", "--", row["ref"], scope=row["scope"]),
                                "Access details unavailable.")
                row = {**row, "access": access(metadata)}
            except AppError as exc:
                row = {**row, "access": str(exc)}
            emit(rows=[row])
        else:
            emit(rows=[details(row, emit)])
    elif action == "add" and row["installed"]:
        emit(f"{row['name']} is already installed.")
    else:
        change_app(action, row, emit)


def main():
    parser = Parser(prog="bro apps", description="Find apps and manage your installed apps.")
    parser.add_argument("action", choices=ACTIONS)
    parser.add_argument("--json", action="store_true", help="stream app results and progress as JSON")
    parser.add_argument("--reload-catalog", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--portable-kind", choices=("appimage", "folder"), help=argparse.SUPPRESS)
    parser.add_argument("--scope", choices=("user", "system", "native", "portable"), help="select an exact app installation")
    parser.add_argument("app", nargs="*")
    args = parser.parse_intermixed_args()
    if (args.action in {"search", "details", "add", "remove", "open", "use"} and not args.app
            or args.action in {"list", "browse"} and args.app or args.scope and len(args.app) != 1
            or args.action == "import" and (len(args.app) != 1 or not args.portable_kind or args.scope)
            or args.action != "import" and args.portable_kind):
        parser.error("Enter an app name for this action.")
    emit = emitter(args.json)
    try:
        run(args, emit)
    except (BrokenPipeError, KeyboardInterrupt):
        return 130
    except (AppError, ValueError, RecursionError) as exc:
        emit(str(exc), error=True, offline=isinstance(exc, Offline))
        return 1
    except OSError:
        emit("Apps could not read or write a local file. Try again.", error=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
