#!/usr/bin/env python3
"""Stress the zsh integration in a pty the way a HyprBro terminal is used: zsh -i with lingo's ZDOTDIR (and
your own ~/.zshrc behind it — CachyOS loads oh-my-zsh, zsh-syntax-highlighting, autosuggestions, p10k), level
full-send so the shimmer runs, then type `bro ` again and again, paste bursts, resize, storm `zle reset-prompt`.

  zsh_stress.py LINGO_DIR SECONDS [--zshrc FILE]     (env: a sandbox HOME/XDG_*; prints a verdict, exit 1 on a crash)

Core dumps are disabled for the shells it starts (RLIMIT_CORE 0): a crash here is a test result, not a journal entry.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import fcntl
import os
import pty
import random
import resource
import select
import signal
import struct
import sys
import termios
import time


def set_size(fd, rows, cols):
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def startup(lingo, n, with_lingo=True):
    """Open n shells the way SUPER+Return does several times in a row: every new tile re-tiles the others, so a
    shell gets a burst of SIGWINCH while zle runs its first line-init / pre-redraw hooks."""
    env = dict(os.environ)
    env.update({"TERM": "xterm-256color"})
    if with_lingo:
        env.update({"HYPRBRO_TERM": "1", "ZDOTDIR": f"{lingo}/shell/zsh/term", "HYPRBRO_ZDOTDIR_ORIG": "",
                    "HYPRBRO_ROOT": os.path.dirname(lingo)})
    rnd = random.Random(n)
    died = []
    for k in range(n):
        pid, fd = pty.fork()
        if pid == 0:
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            os.execve("/usr/bin/zsh", ["zsh", "-i"], env)
        # A terminal keeps displaying output when a busy shell cannot take more keystrokes.
        os.set_blocking(fd, False)
        set_size(fd, 30, 110)
        end = time.time() + rnd.uniform(0.6, 1.4)
        while time.time() < end:
            set_size(fd, rnd.randint(8, 60), rnd.randint(30, 200))
            try:
                os.kill(pid, signal.SIGWINCH)
            except OSError:
                break
            r, _w, _x = select.select([fd], [], [], rnd.choice((0.002, 0.005, 0.02)))
            if r:
                try:
                    data = os.read(fd, 65536)
                except OSError:
                    break
                if b"\x1b[6n" in data:
                    os.write(fd, b"\x1b[30;1R")
            if k % 3 == 0:
                try:
                    os.write(fd, b"bro ")
                except BlockingIOError:
                    pass
                except OSError:
                    break
        p, status = os.waitpid(pid, os.WNOHANG)
        if p:
            died.append((k, os.WTERMSIG(status) if os.WIFSIGNALED(status) else os.WEXITSTATUS(status)))
        else:
            try:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
            except OSError:
                pass
        os.close(fd)
    print(f"startup x{n} ({'with' if with_lingo else 'without'} lingo): " + (f"DIED {died}" if died else "all survived"))
    return 1 if died else 0


def main():
    if sys.argv[2] == "startup":
        return startup(sys.argv[1], int(sys.argv[3]), with_lingo=(len(sys.argv) < 5 or sys.argv[4] != "plain"))
    lingo, secs = sys.argv[1], float(sys.argv[2])
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 7
    env = dict(os.environ)
    env.update({"HYPRBRO_TERM": "1", "TERM": "xterm-256color", "ZDOTDIR": f"{lingo}/shell/zsh/term",
                "HYPRBRO_ZDOTDIR_ORIG": env.get("HYPRBRO_ZDOTDIR_ORIG", ""), "HYPRBRO_ROOT": os.path.dirname(lingo)})
    env.pop("KITTY_WINDOW_ID", None)
    pid, fd = pty.fork()
    if pid == 0:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        os.execve("/usr/bin/zsh", ["zsh", "-i"], env)
    set_size(fd, 30, 110)
    rnd = random.Random(seed)
    out = bytearray()

    def pump(t):
        end = time.time() + t
        while True:
            left = end - time.time()
            if left <= 0:
                return True
            r, _w, _x = select.select([fd], [], [], left)
            if r:
                try:
                    data = os.read(fd, 65536)
                except OSError:
                    return False
                if not data:
                    return False
                out.extend(data[-4000:])
                # answer cursor-position queries (p10k, the welcome) so nothing waits on us
                if b"\x1b[6n" in data:
                    os.write(fd, b"\x1b[30;1R")

    def alive():
        p, status = os.waitpid(pid, os.WNOHANG)
        return (True, None) if p == 0 else (False, status)

    pump(3.0)  # startup, welcome, prompt
    end = time.time() + secs
    n = {"bro": 0, "paste": 0, "resize": 0, "reset": 0, "clear": 0}
    while time.time() < end:
        r = rnd.random()
        try:
            if r < 0.45:
                for ch in "bro ":
                    os.write(fd, ch.encode())
                    pump(rnd.choice((0.0, 0.005, 0.02, 0.05)))
                n["bro"] += 1
                pump(rnd.choice((0.01, 0.05, 0.12, 0.3)))
                os.write(fd, b"\x15")  # ctrl-u
            elif r < 0.60:
                os.write(fd, b"\x1b[200~bro ride the hellfire deck bro what can i say\x1b[201~")
                n["paste"] += 1
                pump(0.05)
                os.write(fd, b"\x15")
            elif r < 0.72:
                set_size(fd, rnd.randint(8, 60), rnd.randint(30, 200))
                os.kill(pid, signal.SIGWINCH)
                n["resize"] += 1
            elif r < 0.86:
                os.write(fd, b"bro \x1b[24~" * 3)  # a typed bro + F12 bound to reset-prompt below
                n["reset"] += 1
                pump(0.03)
                os.write(fd, b"\x15")
            else:
                os.write(fd, b"bro rid\x7f\x7f\x7fride the\x15")
                n["clear"] += 1
            pump(rnd.choice((0.0, 0.01, 0.04)))
        except OSError:
            break
        ok, status = alive()
        if not ok:
            break
    ok, status = alive()
    if ok:
        os.write(fd, b"\x15exit\r")
        pump(1.0)
        try:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
        except OSError:
            pass
        print(f"survived {secs:g}s: " + ", ".join(f"{k} {v}" for k, v in n.items()))
        return 0
    sig = os.WTERMSIG(status) if os.WIFSIGNALED(status) else None
    print(f"zsh DIED (signal {sig}, exit {os.WEXITSTATUS(status) if os.WIFEXITED(status) else '-'}) after "
          + ", ".join(f"{k} {v}" for k, v in n.items()))
    print("last output:", bytes(out[-600:]).decode("utf-8", "replace").replace("\x1b", "^["))
    return 1


if __name__ == "__main__":
    sys.exit(main())
