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
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

MISSING = "Flatpak is missing on this BrOS installation."
UNAVAILABLE = "This app is not available on this BrOS release."
OFFLINE = "Flathub is unreachable. Check your internet connection and try again."
FLATHUB = "https://dl.flathub.org/repo/flathub.flatpakrepo"
APP_REF = re.compile(r"(?:app/)?([\w-]+(?:\.[\w-]+){2,})/([\w-]+)/([\w.-]+)", re.ASCII)
REMOTE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*")
CONTROL = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|[\x00-\x1f\x7f]")
ACTIONS = ["browse", "search", "details", "add", "remove", "list", "refresh", "open"]
FEATURED = Path(__file__).resolve().parents[1] / "featured.json"


class AppError(Exception):
    pass


class Offline(AppError):
    pass


def display(value):
    return " ".join(CONTROL.sub(" ", value).split())


def emitter(as_json):
    def emit(message="", *, rows=None, error=False, progress=False, percent=None, offline=False):
        if as_json:
            print(json.dumps({"message": message, "rows": rows, "error": error,
                              "progress": progress, "percent": percent, "offline": offline}), flush=True)
        elif rows is not None:
            for row in rows:
                print(row["name"] + (f"  —  {row['description']}" if row["description"] else ""))
                if "access" in row:
                    publisher = row["publisher"] or "Publisher not listed"
                    verification = " · Flathub verified" if row["verified"] else ""
                    print(f"  {publisher}{verification}")
                    print("  " + (row["size"] + " app download." if row["size"] else "Download size unavailable."))
                    print("  " + row["access"])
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
        raise AppError(MISSING)
    return tool


def flatpak(action, *args, scope="user"):
    # The only system-scope operations here read the list or launch an installed app.
    if scope != "user" and not (scope == "system" and action in {"list", "run"}):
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


def read(argv, error, *, network=False):
    try:
        result = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                                env=tool_env(), timeout=60)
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
        emit("Setting up Flathub…", progress=True)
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


def appstream_path(remote):
    arch = platform.machine()
    directory = xdg("DATA", Path.home() / ".local/share") / "flatpak/appstream" / remote / arch / "active"
    xml = directory / "appstream.xml"
    return xml if xml.is_file() else directory / "appstream.xml.gz"


def catalog(remote, emit):
    path = appstream_path(remote)
    stamp = cache_dir() / (remote + ".refreshed")
    if not path.is_file() or not stamp.exists() or time.time() - stamp.stat().st_mtime > 86400:
        emit("Getting the Flathub catalog…", progress=True)
        try:
            read(flatpak("update", "--appstream", "--noninteractive", "--", remote),
                 "Could not refresh the Flathub catalog. Try again.", network=True)
        except AppError as exc:
            if not path.is_file():
                raise
            return path, exc
        path = appstream_path(remote)
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.touch()
    return path, None


def cached_icon(component, directory, ref):
    for node in component.findall("icon[@type='cached']"):
        name = node.text or ""
        size = node.get("width", "64")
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


def catalog_rows(path, term="", *, ids=None):
    rows = []
    try:
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rb") as source:
            for _, component in ET.iterparse(source, events=("end",)):
                if component.tag != "component":
                    continue
                ref = component.findtext("bundle[@type='flatpak']", "")
                if APP_REF.fullmatch(ref) and ref.startswith("app/"):
                    row = row_for(ref, component.findtext("name", ""), component.findtext("summary", ""))
                    if (row["id"] in ids if ids is not None else matches(row, term)):
                        publisher = component.findtext("developer/name") or component.findtext("developer_name", "")
                        row.update(publisher=display(publisher),
                                   verified=component.findtext(
                                       "custom/value[@key='flathub::verification::verified']") == "true",
                                   icon=cached_icon(component, path.parent, ref))
                        rows.append(row)
                component.clear()
    except (OSError, EOFError, ET.ParseError) as exc:
        raise AppError("Could not read the Flathub catalog. Try again.") from exc
    return rows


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


def discover(action, query, installed, emit, *, show_early=False):
    picks = json.loads(FEATURED.read_text()) if action == "browse" else {}
    ids = {app_id for group in picks.values() for app_id in group}
    term = normalize(query)
    if picks and show_early:
        emit(rows=featured_rows(picks, installed))
    emit("Searching Flathub…" if term else "Loading Discover…", progress=True)
    problem = None
    try:
        with lock("catalog"):
            remote = flathub(emit)
            path, problem = catalog(remote, emit)
            rows = catalog_rows(path, term, ids=ids if picks else None)
    except AppError as exc:
        if not picks:
            raise
        rows, problem = [], exc
    have = {row["ref"]: row for row in reversed(installed)}
    found = {row["ref"]: {**row, **have.get(row["ref"], {})} for row in rows}
    found.update({ref: row for ref, row in have.items() if ref not in found and
                  (row["id"] in ids if picks else matches(row, term))})
    if picks:
        return featured_rows(picks, found.values()), problem
    return sorted(found.values(), key=lambda row: (term not in keys(row), row["name"].casefold(), row["branch"])), problem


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
    if action == "open":
        _, arch, branch = APP_REF.fullmatch(ref).groups()
        with open(os.devnull, "rb") as stdin:
            job = subprocess.Popen(flatpak("run", "--arch=" + arch, "--branch=" + branch, "--", row["id"],
                                           scope=scope), stdin=stdin, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=True)
            try:
                status = job.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                status = 0
            if status:
                raise AppError(f"Could not open {name}. Try again.")
        emit(f"Opened {name}.")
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


def run(args, emit):
    flatpak_tool()
    if args.scope == "native":
        raise AppError(UNAVAILABLE)
    if args.action in {"add", "remove", "refresh"}:
        with lock("operation"):
            perform(args, emit)
    else:
        perform(args, emit)


def perform(args, emit):
    installed = installed_apps()
    action = args.action
    query = " ".join(args.app)
    interactive = not args.json and sys.stdin.isatty()
    if action == "list":
        emit("" if installed else "No apps installed yet.", rows=installed_metadata(installed))
        return
    if action in {"browse", "search"}:
        rows, notice = discover(action, query, installed, emit, show_early=args.json)
        emit(str(notice) if notice else "", rows=rows, offline=isinstance(notice, Offline))
        return
    if action == "refresh" and not query:
        rows = [row for row in installed if row["scope"] == "user"]
        for index, row in enumerate(rows, 1):
            emit(f"App {index} of {len(rows)}", progress=True)
            change_app(action, row, emit)
        emit("Your Flatpak apps are up to date." if rows else "No Flatpak apps in your account to update.")
        return

    def select(rows, exact):
        if args.scope:
            return next((row for row in rows if row["ref"] == query and row["scope"] == args.scope), None)
        return one_app(rows, query, exact=exact, interactive=interactive)

    row = select(installed, action in {"add", "details"})
    if action in {"add", "details"} and not row:
        rows, notice = discover("search", query, installed, emit)
        row = select(rows, True)
        if not row:
            raise notice or AppError(UNAVAILABLE)
    if not row:
        raise AppError("No installed app matched.")
    if action == "details":
        emit(rows=[details(row, emit) if not row["installed"] else row])
    elif action == "add" and row["installed"]:
        emit(f"{row['name']} is already installed.")
    else:
        change_app(action, row, emit)


def main():
    parser = argparse.ArgumentParser(prog="bro apps", description="Find apps and manage your installed apps.")
    parser.add_argument("action", choices=ACTIONS)
    parser.add_argument("--json", action="store_true", help="stream app results and progress as JSON")
    parser.add_argument("--scope", choices=("user", "system", "native"), help="select an exact app installation")
    parser.add_argument("app", nargs="*")
    args = parser.parse_intermixed_args()
    if (args.action in {"search", "details", "add", "remove", "open"} and not args.app
            or args.action in {"list", "browse"} and args.app or args.scope and len(args.app) != 1):
        parser.error("Enter an app name for this action.")
    emit = emitter(args.json)
    try:
        run(args, emit)
    except (BrokenPipeError, KeyboardInterrupt):
        return 130
    except AppError as exc:
        emit(str(exc), error=True, offline=isinstance(exc, Offline))
        return 1
    except OSError:
        emit("Apps could not read or write a local file. Try again.", error=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
