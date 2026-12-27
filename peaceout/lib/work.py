"""The sign-in choice, the record of open windows and the marks that go with it. All of it stays on this computer."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import socket
import tempfile

import desk


def config():
    return Path(os.environ.get("HYPRBRO_CONFIG") or
                Path(os.environ.get("XDG_CONFIG_HOME") or Path.home()/".config")/"hyprbro") / "reopen"


def mode():
    """always, unless the person said otherwise. An older "ask" means always too: nothing asks at sign-in anymore."""
    try:
        return "fresh" if config().read_text().strip() == "fresh" else "always"
    except (OSError, UnicodeError):
        return "always"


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


def consent():
    """Each opt-in is distinct. Old snapshots must stay forgotten even after a quick off/on."""
    try:
        value = config().with_name("reopen-filenames").read_text().strip()
        if re.fullmatch("[0-9a-f]{32}", value) and mode() != "fresh":
            return value
    except (OSError, UnicodeError):
        pass
    return None


def filenames(value):
    with locked() as folder:
        choice = config().with_name("reopen-filenames")
        if value == "on":
            if mode() == "fresh":
                raise ValueError("Turn on Bring my apps back first.")
            if not consent():
                atomic(choice, secrets.token_hex(16).encode())
        elif value == "off":
            choice.unlink(missing_ok=True)
            # Keep the remaining apps, their split and their focus. A damaged record
            # cannot be scrubbed reliably, so forget the whole thing in that case.
            record = load(folder)
            if not record:
                (folder/"windows").unlink(missing_ok=True)
            elif any("file" in row for row in record["windows"]):
                kept = {i for i, row in enumerate(record["windows"]) if "file" not in row}
                try:
                    atomic(folder/"windows", json.dumps(desk.only(record, kept)).encode())
                except (OSError, ValueError):
                    (folder/"windows").unlink(missing_ok=True)
        else:
            raise ValueError("Choose on or off.")


def choose(value):
    """on, off, or fresh for the next sign-in only."""
    with locked() as folder:
        if value == "fresh":
            (folder/"skip").touch(mode=0o600)
            return
        if value not in ("on", "off"):
            raise ValueError("Choose on, off or fresh.")
        atomic(config(), b"always\n" if value == "on" else b"fresh\n")
        (folder/"skip").unlink(missing_ok=True)
        if value == "off":
            (folder/"windows").unlink(missing_ok=True)
            config().with_name("reopen-filenames").unlink(missing_ok=True)


# ------------------------------------------------------------------------------------------------ this desktop
def runtime():
    return Path(os.environ["XDG_RUNTIME_DIR"])/"hypr"/os.environ["HYPRLAND_INSTANCE_SIGNATURE"]


def boot():
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def ask(request):
    """One question to Halfpipe, without starting a program."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as ipc:
        ipc.settimeout(10)  # sign-in is a busy moment
        ipc.connect(str(runtime()/".socket.sock"))
        ipc.sendall(request.encode())
        with ipc.makefile("rb") as answer:
            return answer.read().decode(errors="replace")


def look(*names):
    return [json.loads(ask("j/" + name)) for name in names]


def frozen():
    return (runtime()/".bros-frozen").exists()


def freeze(on):
    """Stop remembering while everything closes. "left" outlives the desktop and says it was meant to end."""
    if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return
    for flag in (runtime()/".bros-frozen", state()/"left"):
        if on:
            flag.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            flag.touch(mode=0o600)
        else:
            flag.unlink(missing_ok=True)


# ------------------------------------------------------------------------------------------------ the record
def load(folder):
    try:
        return desk.check(json.loads((folder/"windows").read_bytes()))
    except (OSError, ValueError):
        return None


def opening():
    """What was being started when the desktop stopped: a list of app ids, or None if nothing was."""
    try:
        apps = json.loads((state()/"opening").read_bytes())
        return [app for app in apps if isinstance(app, str) and desk.APP.fullmatch(app)]
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError):
        return []


def claim():
    """Once per desktop: the record to bring back, and what was opening if the desktop stopped on its own last time."""
    with locked() as folder:
        stamp = runtime()/".bros-reopened"
        if stamp.exists() or frozen():
            return None, None
        stamp.touch(mode=0o600, exist_ok=False)
        record, stopped = load(folder), opening()
        if mode() == "fresh" or (folder/"skip").exists():
            record = None
        if record and stopped is None and not (folder/"left").exists() and record.get("boot") == boot():
            stopped = []  # same start of the computer, and nobody asked the desktop to end
        for name in ("left", "opening", "skip"):
            (folder/name).unlink(missing_ok=True)
        return record, stopped if record else None
