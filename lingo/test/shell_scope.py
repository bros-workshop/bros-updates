#!/usr/bin/env python3
"""Shell checks for run.sh, each in a real pty (the shells only decorate a real terminal):

  shell_scope.py LINGO_DIR          prints one line per check: "ok <name>" / "FAIL <name>: why"

- zsh, the way the HyprBro terminal starts it (lingo's ZDOTDIR, your ~/.zshrc first): typing works (a space is
  a space), the cosmetics are on, the shimmer draws several frames;
- the scope guard: zsh / fish / bash that merely inherit HYPRBRO_TERM (tool and agent shells, subshells) and
  shells over SSH get no cosmetics; the shell the terminal started does;
- the login shell beats $SHELL for the terminal's command line.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os
import pty
import re
import resource
import select
import sys
import time


def run(argv, env, script, wait=3.0):
    """Start argv in a pty, wait, type `script`, return all output. Each item is text to type, ('sleep', s), or
    ('until', test): go on once test(output) holds, so a busy PC is only slower. A shell that never answers still fails."""
    pid, fd = pty.fork()
    if pid == 0:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        os.execve(argv[0], argv, env)
    out = bytearray()

    def pump(t, done=None):
        end = time.time() + t
        while time.time() < end and not (done and done(out)):
            r, _w, _x = select.select([fd], [], [], 0.02)
            if r:
                try:
                    d = os.read(fd, 65536)
                except OSError:
                    return
                out.extend(d)
                if b"\x1b[6n" in d:
                    os.write(fd, b"\x1b[30;1R")
                if b"\x1b[c" in d or b"\x1b[0c" in d:  # fish 4 asks for the terminal's attributes and waits
                    os.write(fd, b"\x1b[?62;22c")
    pump(wait)
    for item in script:
        if isinstance(item, tuple) and item[0] == "until":
            pump(20, item[1])
        elif isinstance(item, tuple):
            pump(item[1])
        else:
            for ch in item:
                os.write(fd, ch.encode())
                pump(0.004)
    pump(0.6)
    try:
        os.write(fd, b"\x15exit\r")
    except OSError:
        pass
    pump(0.4)
    try:
        os.kill(pid, 9)
        os.waitpid(pid, 0)
    except OSError:
        pass
    return bytes(out)


def main():
    lingo = sys.argv[1]
    root = os.path.dirname(lingo)
    base = dict(os.environ, TERM="xterm-256color", COLORTERM="truecolor", HYPRBRO_ROOT=root,
                POWERLEVEL9K_DISABLE_CONFIGURATION_WIZARD="true")
    for k in ("SSH_CONNECTION", "SSH_TTY", "KITTY_WINDOW_ID", "ZDOTDIR"):
        base.pop(k, None)
    home = base["HOME"]
    probe = os.path.join(home, "probe.txt")
    results = []

    def check(name, ok, why=""):
        results.append(f"ok {name}" if ok else f"FAIL {name}: {why}")

    def read_probe():
        try:
            with open(probe) as f:
                return f.read().strip()
        except OSError:
            return ""

    answered = ("until", lambda _out: read_probe())

    def shimmer(out):
        return set(re.findall(rb"38;2;(\d+;\d+;\d+)", bytes(out[-4000:])))

    # ---- zsh in the HyprBro terminal
    if os.path.exists("/usr/bin/zsh"):
        zterm = dict(base, HYPRBRO_TERM="1", ZDOTDIR=f"{lingo}/shell/zsh/term", HYPRBRO_ZDOTDIR_ORIG="")
        if os.path.exists(probe):
            os.unlink(probe)
        out = run(["/usr/bin/zsh", "-i"], zterm, [
            f"echo cosm=$__bro_cosmetic space=${{+functions[__bro_space]}} hl=${{+functions[__bro_hl]}} >{probe}\r",
            answered, ("sleep", 1.0), "bro", ("sleep", 0.3), " ", ("sleep", 0.6),
            ("until", lambda out: len(shimmer(out)) >= 4)], wait=4.0)
        p = read_probe()
        check("zsh (HyprBro terminal): typing works — a space is a space", p.startswith("cosm="), repr(p) or "nothing ran")
        check("zsh (HyprBro terminal): cosmetics on", "cosm=1 space=1 hl=1" in p, p)
        tail = out[out.rfind(b"bro"):] if b"bro" in out else b""
        frames = shimmer(out)
        check("zsh: the shimmer draws frames after `bro `", len(frames) >= 4, f"{len(frames)} colors")
        _ = tail
        # an agent/tool zsh that only inherits HYPRBRO_TERM and sources bro.zsh (an opted-in ~/.zshrc)
        if os.path.exists(probe):
            os.unlink(probe)
        zrc = os.path.join(home, "zdot-optin")
        os.makedirs(zrc, exist_ok=True)
        with open(os.path.join(zrc, ".zshrc"), "w") as f:
            f.write(f"source {lingo}/shell/zsh/bro.zsh\n")
        run(["/usr/bin/zsh", "-i"], dict(base, HYPRBRO_TERM="1", ZDOTDIR=zrc),
            [f"echo cosm=$__bro_cosmetic space=${{+functions[__bro_space]}} hl=${{+functions[__bro_hl]}} >{probe}\r", answered])
        p = read_probe()
        check("zsh that only inherits HYPRBRO_TERM: no cosmetics", "cosm=0 space=0 hl=0" in p, p or "nothing ran")
        if os.path.exists(probe):
            os.unlink(probe)
        run(["/usr/bin/zsh", "-i"], dict(zterm, SSH_CONNECTION="10.0.0.2 5000 10.0.0.1 22"),
            [f"echo cosm=$__bro_cosmetic hl=${{+functions[__bro_hl]}} >{probe}\r", answered], wait=4.0)
        p = read_probe()
        check("zsh over SSH: no cosmetics", "cosm=0 hl=0" in p, p or "nothing ran")

    # ---- fish: the vendor file loads in every fish; only the terminal's own shell decorates
    if os.path.exists("/usr/bin/fish"):
        vend = f"{lingo}/shell/fish/hyprbro-lingo.fish"
        for name, argv, extra, want in (
                ("fish that only inherits HYPRBRO_TERM: no cosmetics", ["/usr/bin/fish", "-i", "-C", f"source {vend}"], {}, "0"),
                ("fish started by the HyprBro terminal: cosmetics on",
                 ["/usr/bin/fish", "-i", "-C", f"set -g __bro_term_shell 1; source {vend}"], {}, "1"),
                ("fish over SSH: no cosmetics",
                 ["/usr/bin/fish", "-i", "-C", f"set -g __bro_term_shell 1; source {vend}"],
                 {"SSH_CONNECTION": "10.0.0.2 5000 10.0.0.1 22"}, "0")):
            if os.path.exists(probe):
                os.unlink(probe)
            run(argv, dict(base, HYPRBRO_TERM="1", **extra),
                [f"echo (set -q __bro_cosmetic; and echo $__bro_cosmetic; or echo 0) >{probe}\r", answered], wait=2.5)
            p = read_probe()
            check(name, p == want, repr(p))

    # ---- bash
    if os.path.exists("/usr/bin/bash"):
        for name, argv, want in (
                ("bash that only inherits HYPRBRO_TERM: no cosmetics", ["/usr/bin/bash", "--rcfile", f"{lingo}/shell/bash/bro.bash", "-i"], "0"),
                ("bash started by the HyprBro terminal: cosmetics on", ["/usr/bin/bash", "--rcfile", f"{lingo}/shell/bash/term.bashrc", "-i"], "1")):
            if os.path.exists(probe):
                os.unlink(probe)
            run(argv, dict(base, HYPRBRO_TERM="1"), [f"echo ${{__bro_cosmetic:-0}} >{probe}\r", answered], wait=2.0)
            p = read_probe()
            check(name, p == want, repr(p))
    print("\n".join(results))
    return 0 if all(r.startswith("ok") for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
