"""Shared sign-in choice and the per-compositor stop gate."""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import tempfile


def config():
    return Path(os.environ.get("HYPRBRO_CONFIG") or
                Path(os.environ.get("XDG_CONFIG_HOME") or Path.home()/".config")/"hyprbro") / "reopen"


def mode():
    try:
        value = config().read_text().strip()
        return value if value in ("always", "fresh") else "ask"
    except (OSError, UnicodeError):
        return "ask"


def state():
    return Path(os.environ.get("HYPRBRO_STATE") or
                Path(os.environ.get("XDG_STATE_HOME") or Path.home()/".local/state")/"hyprbro") / "reopen"


def atomic(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        try:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
            os.replace(file.name, path)
            directory = os.open(path.parent, os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            Path(file.name).unlink(missing_ok=True)


@contextmanager
def locked():
    folder = state()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield folder
    finally:
        os.close(fd)


def choose(value):
    if value not in ("ask", "always", "fresh"):
        raise ValueError("Choose always, ask or fresh.")
    with locked() as folder:
        atomic(config(), (value + "\n").encode())
        if value == "fresh":
            atomic(folder/"windows", b"[]")


def runtime():
    return Path(os.environ["XDG_RUNTIME_DIR"])/"hypr"/os.environ["HYPRLAND_INSTANCE_SIGNATURE"]


def freeze(on):
    if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return
    flag = runtime()/".bros-frozen"
    if on:
        flag.touch(mode=0o600)
    else:
        flag.unlink(missing_ok=True)
