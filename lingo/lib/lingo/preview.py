"""`bro term preview --follow`: the HyprBro terminal on Studio's Terminal page, and on the Decks page for a Deck's terminal
colors (studio/ui/Guest.qml hosts it).

The real kitty profile, your shell setup and lingo's own welcome, with the setting on show changed in a private copy of
lingo's files. It reads {"show": KEY, "value": VALUE} lines, never saves, and ends with its input. The page gives it no
keyboard: the few words in it are typed from here. Only fish can greet again without a new window; with another shell
the page keeps its pictures.
"""
import fcntl
import json
import os
import select
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
from pathlib import Path

from . import brot, env, prefs, term, welcome

GREET, SHOWN, CLEAR = "\ue777", "\ue778", "\ue779"
BAND = object()
LINE = "bro make wallpapers infinite"
COLORS = ("palette.terminal.normal", "palette.terminal.bright")
# Something that repeats stops when nobody has pointed at anything for this long.
AWAKE = 60


def sample() -> str:
    """Things a terminal says, in the sixteen colors a Deck has for it."""
    def ink(color, text):
        return f"\033[{color}m{text}\033[0m"
    names = [(30 + i, name) for i, name in enumerate(brot.ORDER)]
    rows = ["".join(ink(color + step, f"{name:<9}") for color, name in names) for step in (0, 60)]
    rows += ["".join(ink(color + step, "███████  ") for color, _ in names) for step in (0, 60)]
    return "\n".join(["", *("  " + row for row in rows), "",
        "  " + ink(32, "~/Projects/site") + " on " + ink(35, "main"),
        "  " + ink(94, "photos") + "  " + ink(94, "music") + "  " + ink(92, "build.sh") + "  " + ink(96, "latest") + "  notes.txt", "",
        "  " + ink(36, "@@ -12,3 +12,3 @@"), "  " + ink(31, "- <h1>Hello</h1>"), "  " + ink(32, "+ <h1>Hello there</h1>"), "",
        "  " + ink(93, "warning") + "  2 links go nowhere", "  " + ink(91, "error") + "    page.css is missing",
        "  " + ink(90, "# finished in 0.4 s")]) + "\n"


def private(real: Path, mine: Path, *own) -> Path:
    """A directory that is `real` except for the names in `own`, which start empty."""
    mine.mkdir(parents=True)
    for entry in real.iterdir() if real.is_dir() else ():
        if entry.name not in own:
            (mine / entry.name).symlink_to(entry)
    return mine


def calm() -> bool:
    sys.path.append(str(env.ROOT / "longboard/lib"))
    from longboard import optin
    return optin.less_motion()


def relay(home: Path) -> str:
    """The page's compositor as kitty can use it. Qt has the first version of the clipboard's service and kitty asks for
    the third, which ends the connection. Hidden, kitty does without."""
    page = env.expand(os.environ.get("XDG_RUNTIME_DIR", "")) + "/" + os.environ["WAYLAND_DISPLAY"]
    door = socket.socket(socket.AF_UNIX)
    door.bind(str(home / "wayland"))
    door.listen()

    def carry(source, target, hide):
        kept, waiting = b"", []
        while True:
            try:
                data, fds, _, _ = socket.recv_fds(source, 65536, 28)
            except OSError:
                data = b""
            if not data:
                break
            kept, out = kept + data, b""
            while len(kept) >= 8 and len(kept) >= (size := int.from_bytes(kept[4:8], sys.byteorder) >> 16) >= 8:
                message, kept = kept[:size], kept[size:]
                if not (hide and message[16:39] == b"wl_data_device_manager\0"):
                    out += message
            waiting += fds
            if not out:
                continue
            # descriptors keep their order, whichever bytes they travel with
            try:
                target.sendall(out[socket.send_fds(target, [out], waiting) if waiting else 0:])
            except OSError:
                break
            for fd in waiting:
                os.close(fd)
            waiting = []
        for end in (source, target):
            end.close()

    def answer():
        while True:
            kitty, _ = door.accept()
            real = socket.socket(socket.AF_UNIX)
            real.connect(page)
            for way in ((kitty, real, False), (real, kitty, True)):
                threading.Thread(target=carry, args=way, daemon=True).start()
    threading.Thread(target=answer, daemon=True).start()
    return str(home / "wayland")


class Terminal:
    """One kitty with one shell in it. Its files are a private copy, so the welcome and the colors on show are nobody's
    saved ones."""

    def __init__(self, home: Path):
        self.home, self.saved, self.still = home, prefs.local_file(), calm()
        self.kitty, self.key, self.typed, self.piece = None, None, "", None
        self.plan, self.due, self.repeats, self.touched = [], 0.0, False, 0.0
        ours, config = env.lingo_config(), private(env.config_dir(), home / "config", "lingo")
        state = private(env.state_dir(), home / "state", "lingo")
        private(env.cache_home(), home / "cache", "hyprbro")
        if not (ours / "kitty.conf").exists():
            brot.write_conf()
        private(ours, config / "lingo", "settings.json")
        (state / "lingo").mkdir()
        os.environ.update(HYPRBRO_CONFIG=str(config), HYPRBRO_STATE=str(state), XDG_CACHE_HOME=str(home / "cache"),
                          LINGO_TERM_SINGLE="0", TERM="xterm-kitty")
        self.art = env.lingo_state() / "preview.ans"
        self.art.touch()
        # the shell says here where it is and how many lines its prompt takes, at first and when its size changes
        os.mkfifo(env.lingo_state() / "preview.size")
        self.size = os.open(env.lingo_state() / "preview.size", os.O_RDWR | os.O_CLOEXEC)
        self.window = self.screen = None

    def open(self) -> None:
        fish = env.STABLE_LINGO / "shell/fish"
        argv = brot.kitty_argv(None, None)[0]
        argv = argv[:argv.index("--directory")]
        for option in ("allow_remote_control=socket-only", "cursor_shape_unfocused=beam", "cursor_blink_interval=0",
                       "remember_window_size=no", "enable_audio_bell=no"):
            argv += ["--override", option]
        argv += ["--listen-on", f"unix:{self.home / 'kitty'}", "--directory", os.environ.get("HOME", "/"),
                 brot.user_shell(), "-C", f"set -g __bro_term_shell 1; source {fish / 'hyprbro-lingo.fish'}; "
                                          f"source {fish / 'preview.fish'}"]
        self.kitty = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, env=dict(
            os.environ, HYPRBRO_TERM="1", HYPRBRO_ROOT=str(env.ROOT), fish_history="", WAYLAND_DISPLAY=relay(self.home)))

    def keys(self, text: str) -> None:
        self.typed = "" if CLEAR in text else self.typed
        self.typed += "".join(c for c in text if c < "\ue000")
        ask = {"cmd": "send-text", "version": [0, 26, 0], "no_response": True, "payload": {"data": "text:" + text}}
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(str(self.home / "kitty"))
            s.sendall(b"\x1bP@kitty-cmd" + json.dumps(ask).encode() + b"\x1b\\")

    def show(self, key, value) -> None:
        """One setting as it would be; None is as saved."""
        self.touched = time.monotonic()
        if key in COLORS:
            fresh, self.key = self.key not in COLORS, key
            return self.color(key, value, fresh)
        look = prefs._local(self.saved)
        if value is not None:
            look[key] = prefs.valid(key, value)
        env.atomic_write(prefs.local_file(), json.dumps(look))
        brot.write_rainbow()
        self.key = key
        self.go()

    def color(self, key, value, fresh) -> None:
        """The Deck's terminal colors with these on top. A window that is open takes new ones as they come."""
        try:
            deck = json.loads(env.deck_file().read_text())
        except (OSError, ValueError):
            deck = {}
        if value is not None:
            deck.setdefault("palette", {}).setdefault("terminal", {})[key.rpartition(".")[2]] = value
        found = brot.ansi16(term.load_palette(), deck)
        self.inks = "".join(f"\033]4;{i};{c}\033\\" for i, c in enumerate(
            found[bank][name] for bank in ("normal", "bright") for name in brot.ORDER)).encode()
        if fresh:
            return self.go()
        self.plan = [step for step in self.plan if not isinstance(step[1], bytes)] + [(0, self.inks)]
        self.due = min(self.due, time.monotonic())

    def moved(self) -> None:
        """The shell is there, or its window has another size."""
        tty, lines = os.read(self.size, 4096).decode().splitlines()[-1].split()
        self.screen = self.screen or os.open(tty, os.O_RDWR | os.O_NOCTTY | os.O_CLOEXEC)
        rows, cols, across, down = struct.unpack("HHHH", fcntl.ioctl(self.screen, termios.TIOCGWINSZ, b"\0" * 8))
        self.window = cols, rows, max(1, int(lines)), across / cols / (down / rows / 2) if across and down else None
        self.go()

    def go(self) -> None:
        """What happens in the window from here: (seconds to wait, keys to press or, for the light, text to write)."""
        key, moves = self.key, prefs.value("motion") and not self.still and brot.level() == "full-send"
        greet = [(0, GREET), (0, SHOWN)] + ([(.15, BAND)] if moves else [])
        self.repeats = False
        if key in COLORS:
            self.plan = [(0, CLEAR)] + greet[:2] + [(0, self.inks)]
        elif key in ("text", "pink_bias"):
            self.plan = greet
            if self.typed != LINE:
                self.plan += [(.1, CLEAR + LINE)] if self.still else [(.3, CLEAR)] + [(.035, c) for c in LINE]
        elif key == "motion":
            self.repeats = moves
            self.plan = [(0, CLEAR)] + greet + ([(.5, "b"), (.09, "r"), (.09, "o"), (.12, " "), (1.8, "")] if moves
                                                else [(.1, "bro ")])
        else:
            self.repeats = prefs.value("welcome") == "random" and not self.still
            self.plan = [(0, CLEAR)] + greet + ([(2.4, "")] if self.repeats else [])
        self.due = time.monotonic() + self.plan[0][0]

    def paint(self) -> None:
        if self.key in COLORS:
            return env.atomic_write(self.art, welcome.GFX_DELETE + welcome.HEAD + sample())
        cols, rows, lines, aspect = self.window
        text = welcome.GFX_DELETE + welcome.HEAD
        # the same stars and the same tip from one choice to the next, except where a new one is the point
        piece = welcome.pref() if welcome.pref() == "off" else welcome.pick(self.piece)
        if self.key == "motion" and piece in ("neon", "bros", "off"):
            piece = "sunset"  # the light runs over text; the wordmarks are pictures
        if piece != "off":
            text, self.piece = welcome.compose(piece, cols, rows, lines, aspect=aspect,
                                               seed=None if self.repeats and self.key == "welcome" else 5)
        env.atomic_write(self.art, text)
        self.light = welcome.drawn(text)

    def band(self) -> list:
        """The band of light a new window gets (welcome.sweep), row by row."""
        pad, lines = self.light
        rows = [y for y, line in enumerate(lines) if welcome.inked(line)]
        steps = [(.36 / len(lines), [(y, True)] + ([(rows[i - 1], False)] if i else [])) for i, y in enumerate(rows)]
        return [(wait, "".join(welcome.lit_row(pad, lines, *row) for row in put).encode())
                for wait, put in steps + ([(.02, [(rows[-1], False)])] if rows else [])]

    def step(self) -> None:
        _, text = self.plan.pop(0)
        if text is BAND:
            self.plan = self.band() + self.plan
        elif isinstance(text, bytes):
            os.write(self.screen, text)
        elif text:
            if GREET in text:
                self.paint()
            self.keys(text)
        if not self.plan and self.repeats and time.monotonic() - self.touched < AWAKE:
            return self.go()
        self.due = time.monotonic() + (self.plan[0][0] if self.plan else 0)

    def follow(self) -> int:
        kept = b""
        while self.kitty is None or self.kitty.poll() is None:
            wait = max(0.0, self.due - time.monotonic()) if self.window and self.plan else None if self.window else .2
            ready = select.select([0, self.size], [], [], wait)[0]
            if self.size in ready:
                self.moved()
            if 0 in ready:
                data = os.read(0, 65536)
                if not data:
                    return 0
                *lines, kept = (kept + data).split(b"\n")
                try:
                    word = json.loads(lines[-1])
                    if word["show"] in prefs.SPEC or word["show"] in COLORS:
                        self.show(word["show"], word["value"])
                except (IndexError, KeyError, ValueError):
                    pass
                if self.key and not self.kitty:
                    self.open()
            elif not ready and self.window and self.plan:
                self.step()
        return 1

    def close(self) -> None:
        if self.kitty:
            self.kitty.terminate()
            try:
                self.kitty.wait(3)
            except subprocess.TimeoutExpired:
                self.kitty.kill()


def main(argv) -> int:
    if argv != ["--follow"] or os.path.basename(brot.user_shell()) != "fish" or not shutil.which("kitty"):
        return 64
    # Studio ends this process with a kill. The child then sees its input end, and leaves nothing behind.
    if child := os.fork():
        return os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
    home = Path(tempfile.mkdtemp(prefix="bros-terminal-", dir=os.environ.get("XDG_RUNTIME_DIR")))
    terminal = None
    try:
        terminal = Terminal(home)
        return terminal.follow()
    finally:
        if terminal:
            terminal.close()
        shutil.rmtree(home, ignore_errors=True)
