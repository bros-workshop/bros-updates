"""Import and run portable Wayland apps in the signed-in user's account."""

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
from portable_display import restricted_display


ID = re.compile(r"org\.bros\.Portable\.App[a-f0-9]{32}")
APPIMAGE_MAGIC = b"AI\x02"
ROOT = "/home/portable"


def path_home():
    path = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return path if path.is_absolute() else Path.home() / ".local/share"


def storage():
    return path_home() / "hyprbro/portable"


@contextmanager
def lock():
    storage().mkdir(mode=0o700, parents=True, exist_ok=True)
    with (storage() / "lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        for path in storage().iterdir():
            app_id = path.name.removeprefix(".pending-").removeprefix(".removed-")
            if (path.name.startswith((".pending-", ".removed-")) and ID.fullmatch(app_id)
                    and not path.is_symlink() and path.is_dir()):
                entry = launcher(app_id)
                live = storage() / app_id
                if not live.exists() and entry.is_symlink() and entry.readlink() == live / "launcher.desktop":
                    entry.unlink()
                shutil.rmtree(path)
        yield


def looks_like_appimage(header):
    return header[:4] == b"\x7fELF" and header[8:11] == APPIMAGE_MAGIC


def copy_file(source, destination, fd=None):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(source, flags, dir_fd=fd), "rb") as src, destination.open("xb") as out:
        info = os.fstat(src.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Portable apps can only include files, folders and internal links.")
        usage = shutil.disk_usage(destination.parent)
        reserve = min(2 * 1024**3, max(256 * 1024**2, usage.total // 20))
        if info.st_size > usage.free - reserve:
            raise ValueError("There isn’t room to copy this app and leave space for your desktop.")
        remaining = info.st_size
        while remaining:
            block = src.read(min(remaining, 1024**2))
            if not block:
                raise ValueError("The app file changed while Apps was copying it.")
            out.write(block)
            remaining -= len(block)
        if src.read(1):
            raise ValueError("The app file changed while Apps was copying it.")
    destination.chmod(0o700 if info.st_mode & 0o111 else 0o600)
    return destination.stat().st_size


def copy_tree(source, destination):
    """Copy regular files using directory descriptors. Validate links in the private copy."""
    links = []
    size = 0

    def copy(folder, target):
        nonlocal size
        target.mkdir(mode=0o700)
        for name in os.listdir(folder):
            path = target / name
            kind = os.stat(name, dir_fd=folder, follow_symlinks=False).st_mode
            if stat.S_ISDIR(kind):
                subdir(name, path, folder)
            elif stat.S_ISLNK(kind):
                relative = os.readlink(name, dir_fd=folder)
                if Path(relative).is_absolute():
                    raise ValueError("An app link points outside the selected folder.")
                path.symlink_to(relative)
                links.append(path)
            else:
                size += copy_file(name, path, folder)

    def subdir(path, target, parent=None):
        fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        try:
            copy(fd, target)
        finally:
            os.close(fd)

    subdir(source, destination)
    for link in links:
        if not link.resolve().is_relative_to(destination):
            raise ValueError("An app link points outside the selected folder.")
    return size


def launcher(app_id):
    return path_home() / "applications" / (app_id + ".desktop")


def read_row(app_id):
    if not ID.fullmatch(app_id):
        raise ValueError("Unknown portable app.")
    try:
        raw = (storage() / app_id / "app.json").read_text()
    except FileNotFoundError as exc:
        raise ValueError("That portable app is no longer installed.") from exc
    return json.loads(raw)


def list_apps():
    rows = []
    for directory in storage().glob("org.bros.Portable.App*"):
        if ID.fullmatch(directory.name) and (directory / "app.json").is_file():
            rows.append(read_row(directory.name))
    return sorted(rows, key=lambda row: row["name"].casefold())


def publish(app, name, appimage):
    path = storage() / app["id"]
    stage = path.parent / (".pending-" + app["id"])
    entry = launcher(app["id"])
    try:
        stage.mkdir(mode=0o700)
        if appimage:
            (stage / "payload").mkdir(mode=0o700)
            result = stage / "payload" / app["executable"]
            size = copy_file(name, result)
            with result.open("rb") as archive:
                if not looks_like_appimage(archive.read(16)):
                    raise ValueError("Choose a Type 2 AppImage.")
            result.chmod(0o700)
        else:
            if stage.resolve().is_relative_to(name.parent.resolve()):
                raise ValueError("Choose an executable inside its own unpacked app folder.")
            size = copy_tree(name.parent, stage / "payload")
            result = stage / "payload" / app["executable"]
            if not result.is_file() or not os.access(result, os.X_OK):
                raise ValueError("Choose an executable inside an unpacked app folder.")
        app["size_bytes"] = size
        (stage / "app.json").write_text(json.dumps(app))
        translated = app["name"].replace("\\", "\\\\")
        (stage / "launcher.desktop").write_text(
            f"[Desktop Entry]\nType=Application\nName={translated}\n"
            f"Exec=bro apps open --scope portable -- {app['id']}\n"
            "Icon=application-x-executable\nTerminal=false\n")
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.symlink_to(path / "launcher.desktop")
        try:
            stage.rename(path)
        except OSError:
            entry.unlink()
            raise
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    return app


def import_app(kind, selected):
    selected = Path(selected).absolute()
    if kind not in {"appimage", "folder"} or not selected.is_file():
        raise ValueError("Choose an AppImage or an executable inside an unpacked app folder.")
    if kind == "folder" and selected.parent in (Path.home(), Path("/"), Path("/usr/bin"), Path("/usr/local/bin")):
        raise ValueError("Choose an executable inside its own unpacked app folder.")
    title = " ".join(selected.stem.split())[:96] or "Portable app"
    if title == selected.stem and title.casefold() == "apprun":
        title = " ".join(selected.parent.name.split())[:96] or title
    app_id = "org.bros.Portable.App" + uuid4().hex
    row = {"name": title, "description": "Runs with its own files and no network access.",
           "ref": app_id, "id": app_id, "scope": "portable", "source": "Portable", "branch": "",
           "installed": True, "kind": kind, "executable": selected.name,
           "access": "Runs in a private folder with a restricted desktop connection."}
    with lock():
        return publish(row, selected, kind == "appimage")


def remove(app_id):
    with lock():
        row = read_row(app_id)
        entry = launcher(app_id)
        path = storage() / app_id
        removed = storage() / (".removed-" + app_id)
        path.rename(removed)
        if entry.is_symlink() and entry.readlink() == path / "launcher.desktop":
            entry.unlink()
        shutil.rmtree(removed)
        return row


def sandbox_argv(app, display):
    app_id = app["id"]
    payload = storage() / app_id / "payload"
    home = storage() / "data" / app_id
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    argv = [
        "/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--cap-drop", "ALL",
        "--clearenv", "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib",
        "--symlink", "usr/lib", "/lib64", "--symlink", "usr/bin", "/bin", "--dev", "/dev",
        "--proc", "/proc", "--tmpfs", "/tmp", "--ro-bind", str(payload), "/app",
        "--bind", str(home), ROOT, "--ro-bind", str(display), "/run/portable/wayland-0",
        "--setenv", "HOME", ROOT, "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "LANG", "C.UTF-8",
        "--setenv", "XDG_RUNTIME_DIR", "/run/portable", "--setenv", "WAYLAND_DISPLAY", "wayland-0",
        "--setenv", "XDG_SESSION_TYPE", "wayland", "--setenv", "QT_QPA_PLATFORM", "wayland",
        "--setenv", "APPIMAGE_EXTRACT_AND_RUN", "1", "--chdir", "/app",
    ]
    for path in ("/etc/fonts", "/etc/localtime", "/etc/ld.so.cache"):
        if Path(path).exists():
            argv.extend(("--ro-bind", path, path))
    return [*argv, "--", "/app/" + app["executable"]]


def run(app_id):
    if os.environ.get("HYPRBRO_NO_LIVE") == "1":
        raise ValueError("Portable apps cannot open in this test environment.")
    app = read_row(app_id)
    with restricted_display(app_id) as socket:
        return subprocess.run(sandbox_argv(app, socket), check=False).returncode


if __name__ == "__main__":
    try:
        sys.exit(run(sys.argv[1]))
    except (OSError, ValueError, RecursionError) as exc:
        sys.exit(str(exc))
