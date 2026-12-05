"""The practice terminal: kitty with the HyprBro terminal's look, typed into over its own remote-control socket.

- `allow_remote_control socket-only` + `--listen-on unix:…` in the runtime dir: only this socket controls it.
- Text arrives with `send-text`, keys with `send-key` (no keystroke injection, focus doesn't matter).
- kitty's shell integration reports when a command finished (`at_prompt`, `last_reported_cmdline`).
- `create-marker` lights up output lines that matter.
- The shell keeps no history (fish --private; bash and zsh get HISTFILE=/dev/null).
- The practice folder ~/bro-practice is made fresh with a few files to play with and removed at the end; a
  folder of that name that isn't ours is never touched (another name is used)."""
from __future__ import annotations

import base64
import json
import os
import random
import shutil
import socket
import time
from pathlib import Path

from . import env, facts, hypr

CLASS = "bro-tutorial-term"
MARK = ".bro-practice"
SEED = {
    "notes/todo.txt": "fix the bearings\nbuy grip tape\nskate the bowl\n",
    "photos/beach.jpg": "", "photos/skatepark.jpg": "", "photos/sunset.jpg": "", "photos/map.png": "",
    "songs.txt": "".join(f"{s}\n" for s in (
        "Nightcall", "Resonance", "Midnight City", "Tech Noir", "Night Drive", "Turbo Killer", "Sunset",
        "Roller Mobster", "After Dark", "Running in the Night", "Odd Look", "Crystals")),
}


def playground() -> Path:
    h = env.home()
    for i in range(1, 20):
        p = h / ("bro-practice" if i == 1 else f"bro-practice-{i}")
        if not p.exists() or (p / MARK).exists():
            return p
    return h / f"bro-practice-{os.getpid()}"


def make_playground(p: Path) -> None:
    if p.exists():
        shutil.rmtree(p)
    p.mkdir(parents=True)
    (p / MARK).write_text("made by bro tutorial; removed when it ends\n")
    for rel, body in SEED.items():
        f = p / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body)


def remove_playground(p: Path) -> bool:
    if p.is_dir() and (p / MARK).exists():
        shutil.rmtree(p, ignore_errors=True)
        return True
    return False


def shell_argv(shell: str) -> tuple[list[str], dict]:
    name = os.path.basename(shell)
    sh = env.ROOT / "lingo" / "shell"
    extra = {"HYPRBRO_TERM": "1", "HYPRBRO_NO_WELCOME": "1", "HISTFILE": "/dev/null"}
    if name == "fish":
        src = sh / "fish" / "hyprbro-lingo.fish"
        init = f"set -g __bro_term_shell 1; source {src}" if src.is_file() else "true"
        return [shell, "--private", "-C", init], extra
    if name == "zsh" and (sh / "zsh" / "term").is_dir():
        extra.update({"ZDOTDIR": str(sh / "zsh" / "term"), "HYPRBRO_ZDOTDIR_ORIG": os.environ.get("ZDOTDIR", "")})
        return [shell, "-i"], extra
    if name == "bash" and (sh / "bash" / "term.bashrc").is_file():
        return [shell, "--rcfile", str(sh / "bash" / "term.bashrc"), "-i"], extra
    return [shell, "-i"], extra


def _q(s: str) -> str:
    return "'" + s.replace("'", "'\\''") + "'"


class Practice:
    def __init__(self, mon: dict, rect: tuple[int, int, int, int], cwd: str = "practice"):
        self.mon, self.rect = mon, rect
        self.dir = playground() if cwd == "practice" else Path(env.expand(cwd))
        self.own_dir = cwd == "practice"
        self.sock = env.runtime() / f"kitty-{os.getpid()}.sock"
        self.address = ""
        self.pid = 0
        self.marked = False

    def start(self) -> bool:
        if self.own_dir:
            make_playground(self.dir)
        env.runtime().mkdir(parents=True, exist_ok=True)
        if self.sock.exists():
            self.sock.unlink()
        sh = facts.login_shell()
        argv, extra = shell_argv(sh)
        kitty = shutil.which("kitty") or "kitty"
        cmd = [kitty, "--class", CLASS, "--title", "practice terminal"]
        uconf = env.config_home() / "kitty" / "kitty.conf"
        if uconf.is_file():
            cmd += ["--config", str(uconf)]
        lconf = env.hb_config() / "lingo" / "kitty.conf"
        if lconf.is_file():
            cmd += ["--config", str(lconf)]
        cmd += ["-o", "allow_remote_control=socket-only", "--listen-on", f"unix:{self.sock}",
                "-o", "confirm_os_window_close=0", "-o", "remember_window_size=no", "-o", "shell_integration=enabled",
                "--directory", str(self.dir)] + argv
        line = "env " + " ".join(f"{k}={_q(v)}" for k, v in extra.items()) + " " + " ".join(_q(c) for c in cmd)
        before = {c["address"] for c in hypr.clients() if c.get("class") == CLASS}
        if not hypr.exec_floating(line, self.mon, self.rect):
            return False
        c = hypr.wait_window(lambda c: c.get("class") == CLASS and c["address"] not in before, timeout=15)
        if not c:
            return False
        self.address, self.pid = c["address"], int(c.get("pid") or 0)
        end = time.monotonic() + 10
        while time.monotonic() < end:
            st = self.state()
            if st and st.get("at_prompt"):
                return True
            time.sleep(0.1)
        return self.state() is not None

    def stop(self) -> None:
        if self.address:
            hypr.close_window(self.address)
            end = time.monotonic() + 2
            while time.monotonic() < end and any(c["address"] == self.address for c in hypr.clients()):
                time.sleep(0.1)
        self.address = ""
        if self.own_dir:
            remove_playground(self.dir)
        try:
            self.sock.unlink()
        except OSError:
            pass

    def geometry(self) -> tuple[int, int, int, int] | None:
        for c in hypr.clients():
            if c["address"] == self.address:
                (x, y), (w, h) = c["at"], c["size"]
                return x - self.mon.get("x", 0), y - self.mon.get("y", 0), w, h
        return None

    # ------------------------------------------------------------------ remote control
    def _rc(self, cmd: str, payload: dict | None = None, want: bool = False):
        msg = {"cmd": cmd, "version": [0, 51, 0], "no_response": not want}
        if payload is not None:
            msg["payload"] = payload
        data = b"\x1bP@kitty-cmd" + json.dumps(msg).encode() + b"\x1b\\"
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(2.0)
                s.connect(str(self.sock))
                s.sendall(data)
                if not want:
                    return True
                buf = b""
                while not buf.endswith(b"\x1b\\"):
                    chunk = s.recv(65536)
                    if not chunk:
                        break
                    buf += chunk
        except OSError:
            return None
        if not buf.startswith(b"\x1bP@kitty-cmd"):
            return None
        try:
            resp = json.loads(buf[len(b"\x1bP@kitty-cmd"):-2])
        except ValueError:
            return None
        return resp.get("data") if resp.get("ok") else None

    def state(self) -> dict | None:
        data = self._rc("ls", {}, want=True)
        try:
            wins = json.loads(data) if isinstance(data, str) else None
        except ValueError:
            return None
        for osw in wins or []:
            for tab in osw.get("tabs", []):
                for w in tab.get("windows", []):
                    return w
        return None

    def text(self, s: str) -> None:
        self._rc("send-text", {"data": "base64:" + base64.b64encode(s.encode()).decode()})

    def keys(self, *keys: str) -> None:
        self._rc("send-key", {"keys": list(keys)})

    def mark(self, regex: str) -> None:
        self._rc("create-marker", {"marker_spec": ["iregex" if regex.startswith("(?i)") else "regex", "1",
                                                   regex.replace("(?i)", "")]})
        self.marked = True

    def unmark(self) -> None:
        if self.marked:
            self._rc("remove-marker", {})
            self.marked = False

    def clear(self) -> None:
        self.keys("ctrl+l")

    # ------------------------------------------------------------------ generators the director steps through
    def type_line(self, line: str, speed: float = 1.0):
        rnd = random.Random(len(line))
        for ch in line:
            self.text(ch)
            pause = 0.045 + rnd.random() * 0.05
            if ch == " ":
                pause += 0.04
            yield pause * speed

    def press(self, key: str):
        names = {"enter": "enter", "tab": "tab", "up": "up", "space": "space", "q": "q", "esc": "escape"}
        self.keys(names.get(key, key))
        yield 0.25

    def wait_done(self, before: str, line: str, timeout: float = 8.0):
        """Yield until the command finished (back at a prompt with this command reported), or timeout."""
        end = time.monotonic() + timeout
        yield 0.15
        while time.monotonic() < end:
            st = self.state() or {}
            if st.get("at_prompt") and (st.get("last_reported_cmdline") or "").strip() == line.strip():
                return
            yield 0.1

    def last_cmdline(self) -> str:
        return ((self.state() or {}).get("last_reported_cmdline") or "").strip()
