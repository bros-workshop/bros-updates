"""Resume a boot-recovered BrOS update in the affected graphical session."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import sys
import tempfile
import time


DIRECTORY = Path("/run/bros-promotion-login")
MAX_RECORD = 8 * 1024**2
ROOT_FAILURE = ("BrOS could not finish automatic update recovery. Run bro update status. "
                "If it reports an interrupted update, run bro update undo.")
DESKTOP_FAILURE = ("BrOS restored the system, but desktop recovery needs another try. "
                   "Run systemctl --user restart bros-promotion-login.service.")


def trusted(path, kind):
    info = path.lstat()
    if not kind(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise ValueError(f"Unexpected recovery permissions for {path}.")
    return info


def read_attempt(directory):
    try:
        trusted(directory.parent, stat.S_ISDIR)
        trusted(directory, stat.S_ISDIR)
        request = directory / "request.json"
        if trusted(request, stat.S_ISREG).st_size > 4096:
            raise ValueError("The recovery request is too large.")
        marker = json.loads(request.read_bytes())
    except FileNotFoundError:
        return None
    if (set(marker) != {"uid", "snapshot", "commit", "tag", "predecessor", "undo", "system_before", "ready"}
            or type(marker["uid"]) is not int or str(marker["uid"]) != directory.name
            or type(marker["undo"]) is not bool or type(marker["ready"]) is not bool
            or not re.fullmatch(r"[1-9][0-9]*", marker["snapshot"])
            or not all(re.fullmatch(r"[0-9a-f]{40}", marker[key])
                       for key in ("commit", "predecessor", "system_before"))
            or not re.fullmatch(r"v[0-9]+(?:\.[0-9]+){2}", marker["tag"])):
        raise ValueError("Invalid BrOS recovery request.")
    return marker


def read_pending(home):
    record = home / ".local/state/hyprbro/updates/releases.json"
    try:
        with record.open("rb") as stream:
            data = stream.read(MAX_RECORD + 1)
    except FileNotFoundError:
        return {}
    if len(data) > MAX_RECORD:
        raise ValueError("The BrOS desktop update record is too large.")
    return json.loads(data).get("pending") or {}


def undo_notice(pending):
    """A desktop record can request a warning. It cannot authorize recovery."""
    phase = pending.get("desktop_first")
    if not phase:
        return ""
    source = (pending.get("fixed_undo") or {}).get("tag")
    target = (pending.get("old") or {}).get("tag")
    if not all(isinstance(tag, str) and re.fullmatch(r"v[0-9]{4}\.[0-9]{1,2}\.[0-9]{1,6}", tag)
               for tag in (source, target)):
        detail = "Undo stopped. The system version is unconfirmed."
    elif phase == "staging":
        detail = f"Undo stopped before switching the {source} system to {target}."
    else:
        detail = f"Undo from {source} to {target} stopped. The system version is unconfirmed."
    return f"{detail} Desktop files may be mixed. Run bro update to finish recovery."


def pending_attempt(home, marker):
    pending = read_pending(home)
    field = "fixed_undo" if marker["undo"] else "generation_request"
    return (pending.get(field) == {"commit": marker["commit"], "tag": marker["tag"]}
            and pending.get("snapshot") in (None, marker["snapshot"])
            and pending.get("old", {}).get("commit") == marker["predecessor"])


def named(tag):
    """BrOS 12.4"""
    return "BrOS" + re.sub(r"^v(20\d\d\.(?=\d+\.))?", " ", tag or "")


def notify(message, *, title="BrOS update recovery", persistent=False):
    print(title, message, file=sys.stderr, flush=True)
    options = ["--urgency=critical", "--expire-time=0"] if persistent else []
    # The notification server can still be starting at graphical login, or again after the desktop's files changed.
    for attempt in range(3):
        if attempt:
            time.sleep(2)
        try:
            result = subprocess.run(["/usr/bin/notify-send", "--app-name=BrOS", *options,
                                     title, message], timeout=4, check=False)
            if result.returncode == 0:
                return
        except (OSError, subprocess.TimeoutExpired):
            pass


def confirm_halfpipe(directory, home):
    challenge = directory / "halfpipe"
    if not challenge.exists():
        return
    trusted(directory.parent, stat.S_ISDIR)
    trusted(directory, stat.S_ISDIR)
    trusted(challenge, stat.S_ISREG)
    request = challenge.read_bytes()
    match = re.fullmatch(rb"([a-f0-9]{40}) [a-f0-9-]{36}(?:/[0-9]{1,6})?", request)
    if not match:
        raise ValueError("Invalid Halfpipe session trial.")
    # The service starts with graphical-session.target. Require a responding
    # candidate and a real output, even if the old session was still running.
    for _ in range(12):
        try:
            def query(command):
                return json.loads(subprocess.check_output(["/usr/bin/hyprctl", "-j", command], timeout=3))

            if query("version")["commit"] == match[1].decode() and query("monitors"):
                updates = home / ".local/state/hyprbro/updates"
                with tempfile.TemporaryDirectory(dir=updates) as temp:
                    path = Path(temp) / "ready"
                    path.write_bytes(request)
                    os.replace(path, updates / "halfpipe-ready")
                return
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            pass
        time.sleep(2)
    notify("BrOS could not confirm the new desktop. Restart to restore the previous release.", persistent=True)


@contextmanager
def card(root, tag):
    """Say what goes on while the other release's files go in. Without a card the work goes on the same."""
    shown = None
    try:
        sys.path.insert(0, str(root / "pipeup/lib"))
        import pipeup
        wait = pipeup.Wait("BrOS", f"Getting {named(tag)} ready",
                           "This can take a few minutes. Leave your PC on.", cancel="Hide")
        shown = wait.__enter__()
    except Exception as error:
        print(f"No card: {error}", file=sys.stderr, flush=True)
    try:
        yield
    finally:
        if shown:
            shown.__exit__(None, None, None)


def draw_pointers(later, env):
    """The drawing 12.4's installer was spared (undo-build/saved-programs.sh)."""
    try:
        command = later.read_text().split("\0")[:-1]
        later.unlink()
        subprocess.run(["/usr/bin/nice", *command], env=env, stdout=subprocess.DEVNULL, check=True, timeout=300)
    except FileNotFoundError:
        pass
    except (OSError, subprocess.SubprocessError) as error:
        print(f"The pointers stay as they are: {error}", file=sys.stderr, flush=True)


def recover_login():
    uid = os.getuid()
    if uid == 0:
        raise ValueError("BrOS desktop recovery runs as the signed-in user.")
    home = Path(pwd.getpwuid(uid).pw_dir)
    directory = DIRECTORY / str(uid)
    marker = read_attempt(directory)
    if marker is None:
        confirm_halfpipe(directory, home)
    if marker and not marker["ready"] and (directory / "startup").exists():
        trusted(directory / "startup", stat.S_ISREG)
        notify((directory / "startup").read_text(), persistent=True)
        return 1
    # A cut during desktop staging predates the root request. A completed
    # return to 12.0 or 12.1 can also remove the system boot service. Their
    # systemd user directories retain the signed login helper in both cases.
    if not marker or not marker["ready"] or not pending_attempt(home, marker):
        if message := undo_notice(read_pending(home)):
            notify(message, persistent=True)
            return 0
    if marker is None:
        if (DIRECTORY / "boot-failed").exists():
            trusted(DIRECTORY, stat.S_ISDIR)
            trusted(DIRECTORY / "boot-failed", stat.S_ISREG)
            notify(ROOT_FAILURE)
            return 1
        return 0
    if not marker["ready"]:
        notify(ROOT_FAILURE)
        return 1
    if not pending_attempt(home, marker):
        return 0
    pending = read_pending(home)
    trusted(directory / "lib", stat.S_ISDIR)
    entry = directory / "lib/update.py"
    trusted(entry, stat.S_ISREG)
    env = os.environ.copy()
    for key in ("HYPRBRO_CONFIG", "HYPRBRO_STATE", "HYPRBRO_LIB", "HYPRBRO_NO_LIVE",
                "HYPRBRO_NO_SYSTEMCTL", "HYPRBRO_DRY_RUN"):
        env.pop(key, None)
    release = home / ".local/lib/hyprbro/release"
    # The release a PC was installed with has a shorter folder name.
    root = release / marker["commit"] if (release / marker["commit"]).is_dir() else release / "current"
    env.update(HOME=str(home), PATH="/usr/bin", HYPRBRO_ROOT=str(root),
               HYPRBRO_REPO=str(home / ".local/src/hyprbro"))
    runtime = Path(env.get("XDG_RUNTIME_DIR", f"/run/user/{uid}"))
    if (runtime / "bus").is_socket():
        env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={runtime}/bus")
    env["XDG_RUNTIME_DIR"] = str(runtime)
    later = runtime / "bros-pointers-later"
    later.unlink(missing_ok=True)
    env["BROS_POINTERS_LATER"] = str(later)
    try:
        with card(root, pending["old"].get("tag")):
            subprocess.run(["/usr/bin/python3", "-IB", entry, "recover-promotion-desktop", marker["snapshot"],
                            "undo" if marker["undo"] else "apply", marker["predecessor"], marker["commit"],
                            marker["tag"]], env=env, check=True, timeout=450)
    except (OSError, subprocess.SubprocessError) as error:
        print(error, file=sys.stderr, flush=True)
        if pending_attempt(home, marker):
            notify(DESKTOP_FAILURE)
        else:
            notify("BrOS could not confirm desktop recovery. Run bro update status.")
        return 1
    if pending_attempt(home, marker):
        notify(DESKTOP_FAILURE)
        return 1
    # Somebody who undid the update or kept a saved copy has what they asked for, and a saved copy that runs has a notice
    # of its own (startup.py). An update that BrOS took back by itself is news.
    chosen = marker["undo"] or pending.get("follow") or pending.get("system_started")
    notify("" if chosen else f"The update to {named(marker['tag'])} didn’t finish. You can try it again from Updates.",
           title=f"{named(pending['old'].get('tag'))} is ready")
    draw_pointers(later, env)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(recover_login())
    except (OSError, KeyError, TypeError, ValueError) as error:
        print(error, file=sys.stderr, flush=True)
        notify(ROOT_FAILURE)
        sys.exit(1)
