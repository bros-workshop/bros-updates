"""The moment of a ride: bar, wallpaper, windows and pointer all change together.

`bro deck ride` starts core's bro_run_ride (core/lib/hooks.sh) and stays on the line with it, one word at a time:

  runner  turn        this ride has its turn (one paints at a time)
  here    lead        this side tells the shell; LongBoard's hook only writes files
  here    listed      wallpapers.json names this Deck's pictures, which Kickflip reads
  runner  go SIG      everything a person sees change is on disk. Then, up to a NUL, the Lua for a compositor that
                      can take it all in one frame (core/lib/deck-switch.lua), or nothing.
  here    ok | ...    what the compositor said

Before that moment the shell loads the coming picture out of sight and leaves changed settings files alone
(`look-prepare`). At the moment the compositor hears first, and waits for the shell's next picture. Then the shell
takes the picture, the colors and the files as one change (`look-set`). A running shell from before these two gets
the picture and the colors one by one, at the same moment.
"""
import fcntl
import os
import socket
import subprocess
import time

from . import env, noctalia, walls

PICTURE = 0.5   # s: with everything else ready, how long a picture that is still loading may hold the ride up
# The layer whose next picture brings the new look, and the longest the compositor waits for it. When the wallpaper
# stays the same, the bar may stay the same too: then nothing is coming and the wait is for nothing.
WAIT = {True: '{ wait = { "noctalia-wallpaper" }, limit = 500 }', False: '{ wait = { "noctalia-bar-default" }, limit = 150 }'}


def run(argv: list[str], e: dict, deck: dict) -> int:
    """Run the ride's hooks (argv) and lead its moment. -> what argv returned."""
    here, there = socket.socketpair()
    with here, subprocess.Popen(argv, env=dict(e, HYPRBRO_RIDE_LINE=str(there.fileno())), pass_fds=[there.fileno()]) as runner:
        there.close()
        try:
            _lead(deck, here)
        except OSError as err:
            print(f"longboard: noctalia: {err}")
        here.close()    # the runner hears at once that nothing more is coming
    return runner.returncode


def _lead(deck: dict, line: socket.socket) -> None:
    def say(word):
        line.sendall(word.encode() + b"\n")
    reach = env.live_allowed() and noctalia.ipc_ok()[0]
    if reach and _nobody_paints():
        _prepare(noctalia.messages(deck))    # the picture takes the shell longest
    with line.makefile("rb") as said:
        if said.readline() != b"turn\n":
            return
        if not reach:
            return say("alone")
        say("lead")
        walls.write_state(deck)
        say("listed")
        messages = noctalia.messages(deck)
        coming = _prepare(messages)
        with noctalia.turn():    # the colors of the ride before this one come first; `--finish` waits for these
            go, _, sig = said.readline().decode().strip().partition(" ")
            if go != "go":
                return
            lua = b"".join(iter(lambda: said.read(1).strip(b"\0"), b"")).decode()
            if noctalia.multi(deck):    # someone may be on another desktop by now, which has another picture
                messages = noctalia.messages(deck)
                coming = _prepare(messages)
            until = time.monotonic() + PICTURE
            while coming == "ok loading" and time.monotonic() < until:
                time.sleep(0.004)
                coming = _prepare(messages)
            say(_compositor(sig, f"do local shell = {WAIT[coming != 'ok same']}\n{lua}\nend") if lua else "-")
            took = _tell(messages, whole=coming.startswith("ok"))
            noctalia._remember_pending("later" if took else "missed")
    walls.nudge_follower()


def _nobody_paints() -> bool:
    """False while another ride paints: the shell keeps the pictures of one ride ready."""
    try:
        with open(env.state_dir() / "ride.lock") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _prepare(messages) -> str:
    """-> "ok same", "ok ready" or "ok loading": the picture these bring. Anything else: an older shell."""
    return noctalia.ask("look-prepare", messages)[1]


def _tell(messages, whole: bool) -> bool:
    if not whole:
        return all([noctalia._send(m, []) for m in messages])
    return noctalia.ask("look-set", messages) == (True, "ok")


def _compositor(sig: str, lua: str) -> str:
    """Run this in the compositor. -> "ok", or in one line why not."""
    try:
        if exe := os.environ.get("HYPRBRO_HYPRCTL"):
            said = subprocess.run([exe, "-i", sig, "eval", lua], capture_output=True, text=True, timeout=5).stdout
        else:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(5)
                runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
                s.connect(f"{runtime}/hypr/{sig}/.socket.sock")
                s.sendall(f"/eval {lua}".encode())
                said = b"".join(iter(lambda: s.recv(4096), b"")).decode(errors="replace")
    except (OSError, subprocess.TimeoutExpired) as e:
        said = repr(e)
    return " ".join(said.split()) or "-"
