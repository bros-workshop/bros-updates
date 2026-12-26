#!/usr/bin/env python3
"""The April prank: a minute and a half of everything BrOS will never do, in pop-ups. Then it says so.

On the first of April rain/watch.py plays it once, with "real YEAR". `bro april fools` plays it again on any day, and
nothing that lists commands mentions that. It draws its own pictures (rain/april/) and changes nothing else. This program
shows them, takes them away when something more important begins, and has Escape heard while they are up.
"""
import ctypes
import fcntl
import json
import os
from pathlib import Path
import selectors
import signal
import socket
import subprocess
import sys
import time

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("HYPRBRO_ROOT") or HERE.parent)
sys.path[:0] = [str(HERE), str(ROOT / "pipeup/lib"), str(ROOT / "bruddy/src")]
import holidays
from switch import Problem, ask, deck, state

PATIENCE = 1800     # How long the quiet "April Fools!" waits for a call or a film to end, in seconds.
PAUSE = 3           # Between two looks at that.
ESCAPE = "bros-april-escape"


def tell(command):
    """One line of Lua for the desktop."""
    door = Path(os.environ["XDG_RUNTIME_DIR"]) / "hypr" / os.environ["HYPRLAND_INSTANCE_SIGNATURE"] / ".socket.sock"
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(2)
        sock.connect(str(door))
        sock.sendall(b"eval " + command.encode())
        return sock.recv(4096)


def trouble(asked=False):
    """-> what is more important right now, in words, or None."""
    monitors = ask(b"monitors")
    if holidays.away(monitors) or holidays.curtain(ask(b"layers")):
        return "The screens are locked or dark."
    if holidays.full_screen(monitors, ask(b"clients")):
        return "Something is full screen. Leave it first, then try again."
    if holidays.updating(Path.home()):
        return "BrOS is updating. Try again when it’s done."
    if holidays.low_battery():
        return "The battery is nearly empty. Plug in first."
    if asked or time.monotonic() >= trouble.next:
        trouble.next = time.monotonic() + 3
        graph = holidays.audio_graph()
        trouble.call = graph is not None and holidays.on_air(graph)
    return "The microphone, the camera or the screen is in use. Try again after the call." if trouble.call else None


trouble.next, trouble.call = 0, False


def years():
    return json.loads((HERE / "april/years.json").read_text())


def which():
    """The newest, unless there are several and somebody can choose."""
    known = sorted(years(), reverse=True)
    if len(known) == 1 or not sys.stdin.isatty():
        return known[0]
    print("Which year? " + " · ".join(known))
    while True:
        said = input(f"[{known[0]}] ").strip() or known[0]
        if said in known:
            return said


def pet():
    """How their own Little Bro looks."""
    try:
        import bruddy_settings
        chosen = bruddy_settings.settings(bruddy_settings.paths()[0] / "bruddy.json")
        return {"body": chosen["body"], "head": chosen["head"], "build": chosen["build"], "bubble": chosen["bubble_style"]}
    except (ImportError, OSError, KeyError, ValueError):
        return {}


def setup(year, only=None):
    import pipeup
    # A test sets the clock ahead, as in rain/watch.py.
    ahead = float(os.environ.get("HYPRBRO_HOLIDAY_AHEAD") or 0) if os.getenv("HYPRBRO_NO_LIVE") == "1" else 0
    palette, font, calm = pipeup._look()
    screen = next((m for m in ask(b"monitors") if m.get("focused")), None) or ask(b"monitors")[0]
    return {"root": str(ROOT), "screen": screen["name"], "palette": palette, "font": font, "calm": calm, "deck": deck().get("name"),
            "bar": max(0, screen.get("reserved", [0, 42])[1]), "hour": time.localtime(time.time() + ahead).tm_hour, "lineup": years()[year], "pet": pet(), "only": only}


def show(what):
    """Until somebody answers the last card, or something more important begins. -> whether it was answered."""
    # The window goes with this program, however this one ends.
    libc = ctypes.CDLL(None)
    env = dict(os.environ, BRO_APRIL=json.dumps(what), QS_DISABLE_CRASH_HANDLER="1", QS_DISABLE_FILE_WATCHER="1", QS_NO_RELOAD_POPUP="1")
    folder = state()
    with open(folder / "april.log", "wb") as log:
        child = subprocess.Popen(["qs", "-p", str(HERE / "april/shell.qml")], env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                 preexec_fn=lambda: libc.prctl(1, signal.SIGTERM))
    door = Path(os.environ["XDG_RUNTIME_DIR"]) / "hypr" / os.environ["HYPRLAND_INSTANCE_SIGNATURE"] / ".socket2.sock"
    try:
        # The app in use hears its Escape too: it is a word for us and nothing else.
        tell(f'if bros_april then bros_april:remove() end bros_april = hl.bind("Escape", hl.dsp.event("{ESCAPE}"), {{ non_consuming = true }})')
        with selectors.DefaultSelector() as ready, socket.socket(socket.AF_UNIX) as events:
            events.connect(str(door))
            events.setblocking(False)
            gone = os.pidfd_open(child.pid)
            ready.register(gone, selectors.EVENT_READ)
            ready.register(events, selectors.EVENT_READ)
            try:
                while child.poll() is None:
                    ready.select(1)
                    try:
                        if events.recv(65536) == b"":
                            return True     # The desktop is gone, and so is everything on it.
                    except BlockingIOError:
                        pass
                    if child.poll() is None and trouble():
                        return False
            finally:
                os.close(gone)
        return True
    finally:
        try:
            tell("if bros_april then bros_april:remove() bros_april = nil end")
        except (OSError, KeyError):
            pass
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(2)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def main(args):
    real = args[:1] == ["real"]
    try:
        year = args[1] if real else which()
        with open(Path(os.environ["XDG_RUNTIME_DIR"]) / "hyprbro-april.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if not real and (why := trouble(asked=True)):
                raise Problem(why)
            if year not in years():
                year = which()
            if show(setup(year)):
                return
            # It was in the way. "April Fools!" still has to be said, quietly, once the screen is free again.
            until = time.monotonic() + PATIENCE
            while time.monotonic() < until:
                time.sleep(PAUSE)
                if not trouble() and show(setup(year, "reveal")):
                    return
    except BlockingIOError:
        raise Problem("It’s already on your screen.") from None
    except (OSError, KeyError, ValueError) as error:
        if isinstance(error, Problem):
            raise
        raise Problem("This needs your desktop. Try again after signing in.") from error


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        main(sys.argv[1:])
    except KeyboardInterrupt:
        pass
    except Problem as problem:
        print(problem, file=sys.stderr)
        sys.exit(1)
