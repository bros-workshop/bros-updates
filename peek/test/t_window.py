#!/usr/bin/python3 -I
"""t_window.py BUILD: the peek's own window, opened for real against stand.c (the desktop's side of the protocols, no screen). Opens,
shows the right file, takes every key and click it promises, and goes."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import itertools, os, queue, socket, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image, ImageDraw

BUILD = Path(sys.argv[1]).resolve()
KEEP = Path(sys.argv[2]) if len(sys.argv) > 2 else None      # a folder for the pictures, to look at
WORK = Path(tempfile.mkdtemp(prefix="window-"))
ESC, ENTER, SPACE, RIGHT, LEFT, DOWN, PAGE_DOWN = 1, 28, 57, 106, 105, 108, 109
RED, GREEN, BLUE = (200, 40, 40), (40, 170, 60), (40, 60, 200)
passed, failed, times = 0, [], []


def check(name, ok, more=""):
    global passed
    if ok:
        passed += 1
        print("ok  ", name, flush=True)
    else:
        failed.append(name)
        print("FAIL", name, more, flush=True)


for name, color, size in (("a red", RED, (3000, 2000)), ("b green", GREEN, (1200, 1600)), ("c blue", BLUE, (640, 640))):
    Image.new("RGB", size, color).save(WORK / f"{name}.jpg", quality=92)
FILES = [WORK / "a red.jpg", WORK / "b green.jpg", WORK / "c blue.jpg"]
long = WORK / "long.txt"
long.write_text("".join(f"{n:4}  {'the ramp ' * (n % 9 + 1)}\n" for n in range(1, 900)))
opened = WORK / "opened"
tools = WORK / "bin"
tools.mkdir()
(tools / "xdg-open").write_text(f'#!/bin/sh\nprintf "%s" "$1" > "{opened}.new" && mv "{opened}.new" "{opened}"\n')
(tools / "xdg-open").chmod(0o755)


class Stand:
    """The stand-in, and one peek on it."""
    count = itertools.count(1)

    def __init__(self, size="1920x1200", scale="1"):
        self.name = f"peek-stand-{next(Stand.count)}"
        self.w, self.h, self.scale = *map(int, size.split("x")), float(scale)
        self.p = subprocess.Popen([BUILD / "stand", size, scale, self.name], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.lines, self.said, self.peek = queue.Queue(), [], None
        threading.Thread(target=lambda: [self.lines.put(line.split()) for line in self.p.stdout], daemon=True).start()
        self.wait("up")

    def tell(self, words):
        self.p.stdin.write(words + "\n")
        self.p.stdin.flush()

    def wait(self, word, seconds=30):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                line = self.lines.get(timeout=.2)
            except queue.Empty:
                if self.p.poll() is not None:
                    return None
                continue
            self.said.append(" ".join(line[1:]))
            if line[1] == word:
                return line
        return None

    def open(self, *words, **more):
        env = dict(os.environ, WAYLAND_DISPLAY=self.name, PATH=f"{tools}:{os.environ['PATH']}")
        env.pop("HYPRLAND_INSTANCE_SIGNATURE", None)
        self.tell("clock")
        self.peek = subprocess.Popen([BUILD / "hyprbro-peek", *map(str, words)], env=env, stderr=subprocess.PIPE, **more)
        line = self.wait("shown")
        if line:
            times.append(float(line[0]))
        return line

    def shot(self, name="x"):
        file = WORK / f"{self.name}-{name}.ppm"
        self.tell(f"shot {file}")
        if not self.wait("shot"):
            return None
        im = Image.open(file).convert("RGB")
        if KEEP:
            im.save(KEEP / f"{self.name}-{name}.png")
        return im

    def until(self, wanted, name="x", seconds=20):
        """Looks until the picture is what wanted says, and it has settled."""
        end, before = time.monotonic() + seconds, None
        while time.monotonic() < end:
            im = self.shot(name)
            if im is None:
                return None
            if wanted(im) and before == im.tobytes():
                return im
            before = im.tobytes()
            time.sleep(.1)
        return None

    def key(self, code):
        self.tell(f"key {code} 1\nkey {code} 0")       # in one go: a tap stays a tap when this test is kept waiting

    def ended(self, seconds=20):
        try:
            return self.peek.wait(seconds)
        except subprocess.TimeoutExpired:
            return "still there"

    def done(self):
        if self.peek and self.peek.poll() is None:
            self.peek.kill()
        self.tell("quit")
        self.p.wait(10)
        while not self.lines.empty():
            self.said.append(" ".join(self.lines.get()[1:]))
        return [s for s in self.said if s.startswith("RULE")]


def near(im, color, at=(.5, .4)):
    p = im.getpixel((int(im.width * at[0]), int(im.height * at[1])))
    return all(abs(a - b) < 14 for a, b in zip(p, color))


def show(i):
    return b"\0".join([b"show", str(i).encode(), b"3", b"100,100,96,96", bytes(FILES[i]), bytes(FILES[i + 1]) if i < 2 else b"-", bytes(FILES[i - 1]) if i else b"-"]) + b"\0\0"


def arrows():
    """Opens, the arrows, and Space again."""
    s = Stand()
    check("opens over everything", s.open("--at", "0", *FILES) is not None, s.said)
    im = s.until(lambda i: near(i, RED), "photo")
    check("the photo is up", im is not None)
    if im:
        wide = sum(near(im, RED, (x / 200, .4)) for x in range(200)) / 200
        check("and large", wide > .6, wide)
    s.key(RIGHT)
    check("right: the next file", s.until(lambda i: near(i, GREEN), "next") is not None)
    s.key(DOWN)
    check("down: the one after", s.until(lambda i: near(i, BLUE), "after") is not None)
    s.key(LEFT)
    check("left: back", s.until(lambda i: near(i, GREEN), "back") is not None)
    s.key(SPACE)
    check("Space again: gone", s.ended() == 0 and s.wait("closed", 5) is not None, s.said)
    check("nothing against the rules", s.done() == [] and s.p.returncode == 0, s.said)


def scaled():
    """A screen at 150%, and Escape."""
    s = Stand("1280x800", "1.5")
    s.open("--at", "0", FILES[2])
    im = s.until(lambda i: near(i, BLUE), "scaled")
    check("a screen at 150%", im is not None and im.size == (1920, 1200))
    s.key(ESC)
    check("Escape: gone", s.ended() == 0, s.said)
    check("nothing against the rules at 150%", s.done() == [], s.said)


def glance():
    """Held to glance."""
    s = Stand()
    s.open("--at", "0", FILES[0])
    s.tell(f"held {SPACE}")
    s.until(lambda i: near(i, RED))
    time.sleep(.6)
    s.tell(f"key {SPACE} 0")
    check("held to glance: letting go closes it", s.ended() == 0, s.said)
    s.done()


def beside():
    """A click beside it."""
    s = Stand()
    s.open("--at", "0", FILES[0])
    s.until(lambda i: near(i, RED))
    s.tell("move 20 600")
    s.tell("press")
    check("a click beside it: gone", s.ended() == 0, s.said)
    s.done()


def enter():
    """Enter opens the file."""
    s = Stand()
    s.open("--at", "0", FILES[1])
    s.until(lambda i: near(i, GREEN))
    s.key(ENTER)
    check("Enter: gone", s.ended() == 0, s.said)
    end = time.monotonic() + 10
    while not opened.exists() and time.monotonic() < end:
        time.sleep(.05)
    check("and the file opens", opened.exists() and opened.read_text() == str(FILES[1]))
    s.done()


def words():
    """A long text scrolls."""
    s = Stand()
    s.open("--at", "0", long)
    first = s.until(lambda i: True, "words")
    s.tell("move 960 500")
    s.tell("wheel 60")
    moved = s.until(lambda i: i.tobytes() != first.tobytes(), "wheel") if first else None
    check("the wheel scrolls", moved is not None)
    s.key(PAGE_DOWN)
    check("and Page Down", moved is not None and s.until(lambda i: i.tobytes() != moved.tobytes(), "page") is not None)
    s.key(SPACE)
    s.ended()
    check("nothing against the rules in a text", s.done() == [], s.said)


def files():
    """Driven by Files: it sends the picked file, the peek sends the arrow keys back, and goes when the window does."""
    s = Stand()
    window, ask = socket.socketpair()
    window.settimeout(20)
    window.sendall(show(0))
    s.open("--files", os.getpid(), stdin=ask)
    ask.close()
    check("Files: the picked photo", s.until(lambda i: near(i, RED)) is not None, s.said)
    s.key(RIGHT)
    check("Files is told about the arrow", window.recv(99) == b"key right\n")
    window.sendall(show(1))
    check("and the next photo comes", s.until(lambda i: near(i, GREEN)) is not None)
    window.close()
    check("the Files window closes: gone", s.ended() == 0, s.said)
    check("nothing against the rules with Files", s.done() == [], s.said)


with ThreadPoolExecutor(3) as pool:
    for job in [pool.submit(f) for f in (arrows, words, files, enter, scaled, glance, beside)]:
        try:
            job.result()
        except Exception as e:
            check("the test itself", False, repr(e))
times.sort()
print(f"program started to picture on the surface: {times[0]:.0f} to {times[-1]:.0f} ms over {len(times)}, load {os.getloadavg()[0]:.0f}")
print(f"{passed} passed, {len(failed)} failed")
sys.exit(bool(failed))
