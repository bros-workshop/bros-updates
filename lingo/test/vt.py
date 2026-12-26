"""A tiny VT100 screen for tests: enough of CSI/ESC (cursor moves, save/restore, erase, SGR, scrolling) to
replay what lingo's palette and the shells draw, then read the screen back as text or as ANSI lines.

  python3 vt.py drive --cols 100 --rows 30 --keys 'de|TAB|ENTER' -- cmd args...   (prints the screen)
Keys: plain text, or |-separated tokens: TAB ENTER ESC UP DOWN BS BTAB CTRL-U SLEEP:0.3 TEXT:x.
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os
import re
import select
import struct
import sys
import time


class Screen:
    def __init__(self, cols=100, rows=30):
        self.cols, self.rows = cols, rows
        self.grid = [[(" ", "") for _ in range(cols)] for _ in range(rows)]
        self.x = self.y = 0
        self.saved = (0, 0)
        self.sgr = ""
        self.buf = ""
        self.reply = None  # callable(bytes): answers terminal queries (cursor position)

    def scroll(self):
        self.grid.pop(0)
        self.grid.append([(" ", "") for _ in range(self.cols)])

    def put(self, ch):
        if self.x >= self.cols:
            self.x = 0
            self.lf()
        self.grid[self.y][self.x] = (ch, self.sgr)
        self.x += 1
        try:
            import unicodedata
            if unicodedata.east_asian_width(ch) in ("W", "F") and self.x < self.cols:
                self.grid[self.y][self.x] = ("", self.sgr)
                self.x += 1
        except Exception:  # noqa: BLE001
            pass

    def lf(self):
        if self.y == self.rows - 1:
            self.scroll()
        else:
            self.y += 1

    def feed(self, data: str):
        s = self.buf + data
        self.buf = ""
        i = 0
        n = len(s)
        while i < n:
            c = s[i]
            if c == "\x1b":
                if i + 1 >= n:
                    self.buf = s[i:]
                    return
                nx = s[i + 1]
                if nx == "[":
                    m = re.match(r"\x1b\[([?0-9;:]*)([ -/]*)([@-~])", s[i:])
                    if not m:
                        self.buf = s[i:]
                        return
                    self.csi(m.group(1), m.group(3))
                    i += m.end()
                    continue
                if nx == "]":
                    end = s.find("\x07", i)
                    end2 = s.find("\x1b\\", i)
                    ends = [e for e in (end, end2) if e >= 0]
                    if not ends:
                        self.buf = s[i:]
                        return
                    e = min(ends)
                    i = e + (1 if e == end else 2)
                    continue
                if nx == "7":
                    self.saved = (self.x, self.y)
                elif nx == "8":
                    self.x, self.y = self.saved
                i += 2
                continue
            if c == "\r":
                self.x = 0
            elif c == "\n":
                self.lf()
            elif c == "\b":
                self.x = max(0, self.x - 1)
            elif c == "\x07" or ord(c) < 32:
                pass
            else:
                self.put(c)
            i += 1

    def csi(self, params, final):
        priv = params.startswith("?")
        ps = [int(x) if x.isdigit() else 0 for x in re.split("[;:]", params.lstrip("?"))] if params.lstrip("?") else []
        n = (ps[0] if ps and ps[0] else 1)
        if priv:
            return
        if final == "n" and ps[:1] == [6] and self.reply:
            self.reply(f"\x1b[{self.y + 1};{self.x + 1}R".encode())
            return
        if final == "A":
            self.y = max(0, self.y - n)
        elif final == "B":
            self.y = min(self.rows - 1, self.y + n)
        elif final == "C":
            self.x = min(self.cols - 1, self.x + n)
        elif final == "D":
            self.x = max(0, self.x - n)
        elif final == "G":
            self.x = min(self.cols - 1, n - 1)
        elif final in "Hf":
            self.y = min(self.rows - 1, (ps[0] if ps and ps[0] else 1) - 1)
            self.x = min(self.cols - 1, (ps[1] if len(ps) > 1 and ps[1] else 1) - 1)
        elif final == "K":
            mode = ps[0] if ps else 0
            rng = range(self.x, self.cols) if mode == 0 else range(0, self.x + 1) if mode == 1 else range(self.cols)
            for x in rng:
                self.grid[self.y][x] = (" ", "")
        elif final == "J":
            mode = ps[0] if ps else 0
            if mode == 0:
                for x in range(self.x, self.cols):
                    self.grid[self.y][x] = (" ", "")
                for y in range(self.y + 1, self.rows):
                    self.grid[y] = [(" ", "") for _ in range(self.cols)]
            elif mode == 2:
                self.grid = [[(" ", "") for _ in range(self.cols)] for _ in range(self.rows)]
        elif final == "m":
            p = params
            if p in ("", "0"):
                self.sgr = ""
            else:
                self.sgr = (self.sgr + ";" + p).strip(";") if not p.startswith("0;") else p[2:]

    def text(self) -> str:
        return "\n".join("".join(ch for ch, _a in row).rstrip() for row in self.grid).rstrip("\n")

    def ansi(self) -> str:
        out = []
        for row in self.grid:
            line, cur = [], None
            for ch, a in row:
                if a != cur:
                    line.append("\x1b[0m" + (f"\x1b[{a}m" if a else ""))
                    cur = a
                line.append(ch)
            out.append("".join(line).rstrip() + "\x1b[0m")
        while out and not re.sub(r"\x1b\[[0-9;]*m", "", out[-1]).strip():
            out.pop()
        return "\n".join(out)


KEYS = {"TAB": "\t", "ENTER": "\r", "ESC": "\x1b", "UP": "\x1b[A", "DOWN": "\x1b[B", "BS": "\x7f", "BTAB": "\x1b[Z",
        "CTRL-U": "\x15", "CTRL-C": "\x03", "CTRL-SPACE": "\x00", "PGDN": "\x1b[6~"}


def cpu_seconds(pid):
    """The processor time a running program and its finished children have used."""
    with open(f"/proc/{pid}/stat", encoding="utf-8") as f:
        used = f.read().rsplit(")", 1)[1].split()[11:15]
    return sum(map(int, used)) / os.sysconf("SC_CLK_TCK")


def activity(pid):
    """(busy, a mark that changes with every bit of work) for a program and everything it started."""
    busy, mark, left = False, [], [pid]
    while left:
        p = left.pop()
        try:
            with open(f"/proc/{p}/stat", encoding="utf-8") as f:
                state = f.read().rsplit(")", 1)[1].split()[0]
            with open(f"/proc/{p}/schedstat", encoding="utf-8") as f:
                mark.append((p, f.read().split()[0]))
            with open(f"/proc/{p}/task/{p}/children", encoding="utf-8") as f:
                left += map(int, f.read().split())
        except OSError:
            continue
        busy = busy or state in "RD"
    return busy, mark


def drive(cmd, keys, cols=100, rows=30, env=None, settle=0.35, pre="", reply_prefix=b"", reply_suffix=b""):
    import fcntl
    import pty
    import termios
    pid, fd = pty.fork()
    if pid == 0:
        if env is not None:
            os.execvpe(cmd[0], cmd, env)
        os.execvp(cmd[0], cmd)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    scr = Screen(cols, rows)
    scr.reply = lambda b: os.write(fd, reply_prefix + b + reply_suffix)
    if pre:
        scr.feed(pre)
    first_paint = None

    def pump(timeout):
        nonlocal first_paint
        end = time.time() + timeout
        while True:
            left = end - time.time()
            if left <= 0:
                return True
            r, _w, _x = select.select([fd], [], [], left)
            if not r:
                return True
            try:
                d = os.read(fd, 65536)
            except OSError:
                return False
            if not d:
                return False
            used = cpu_seconds(pid) if first_paint is None else 0
            scr.feed(d.decode("utf-8", "replace"))
            if first_paint is None and scr.text().strip():
                first_paint = used

    def finish(least):
        """At least this long, and on a busy computer until the program waits for the next key (20 s at most)."""
        alive, still, last, end = pump(least), 0, None, time.time() + 20
        while alive and still < 3 and time.time() < end:
            busy, mark = activity(pid)
            still = 0 if busy or mark != last else still + 1
            last = mark
            alive = pump(0.01)
        return alive

    # wait for the first paint (the program is ready), then a moment to settle
    end = time.time() + 20
    alive = True
    while first_paint is None and time.time() < end and alive:
        alive = pump(0.05)
    alive = alive and finish(settle)
    for k in keys:
        if not alive:
            break
        if k.startswith("SLEEP:"):
            alive = pump(float(k[6:]))
            continue
        data = KEYS.get(k, k[5:] if k.startswith("TEXT:") else k)
        os.write(fd, data.encode())
        alive = finish(0.12)
    if alive:
        finish(settle)
    try:
        os.kill(pid, 9)
    except OSError:
        pass
    try:
        _p, status = os.waitpid(pid, 0)
    except ChildProcessError:
        status = 0
    os.close(fd)
    return scr, first_paint, status


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["drive"]:
        cols, rows, keys, ansi = 100, 30, [], False
        a = a[1:]
        while a and a[0] != "--":
            if a[0] == "--cols":
                cols = int(a[1]); a = a[2:]
            elif a[0] == "--rows":
                rows = int(a[1]); a = a[2:]
            elif a[0] == "--keys":
                keys = [k for k in a[1].split("|") if k]; a = a[2:]
            elif a[0] == "--ansi":
                ansi = True; a = a[1:]
            else:
                break
        scr, fp, st = drive(a[1:], keys, cols, rows)
        print(scr.ansi() if ansi else scr.text())
        print(f"# first paint: {fp if fp is None else round(fp * 1000)} ms", file=sys.stderr)  # of processor time
