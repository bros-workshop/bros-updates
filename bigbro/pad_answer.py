"""A controller answers a card that waits for a hand. It is read only while that card is up, and let go right after.

A short hold, never a tap: the button that means yes to its owner approves, the one that means no closes the card, and
the D-pad moves between choices. A button that was already down when the card came up doesn't count until it's let go.

A game keeps reading the same buttons, and nothing stops that cleanly: a grab hides them from programs that read evdev,
but Steam and SDL read many pads through hidraw, and a game that loses the release thinks the button is still down. So
while Send says a game is running the controller doesn't answer, and the card shows Enter alone.
"""
import array
import errno
import fcntl
import json
import os
from pathlib import Path
import stat
import struct
import time

from lingo import env
import private_json
import words as w

HOLD = .7
EVENT = struct.Struct("=IhBB")  # Linux joydev js_event
BUTTON, AXIS, INITIAL = 1, 2, 0x80
SOUTH, EAST = 0x130, 0x131      # by place, whatever the maker prints on them
UP, DOWN = 0x220, 0x221
HAT_Y = 0x11
STEAM = ("28de", "11ff")        # Steam's stand-in for a pad that is already here


def _ask(fd, number, size):
    data = array.array("B", bytes(size))
    fcntl.ioctl(fd, 2 << 30 | size << 16 | ord("j") << 8 | number, data)
    return data.tobytes()


def layout(fd):
    """What each button and axis number of this pad is."""
    buttons, axes = _ask(fd, 0x12, 1)[0], _ask(fd, 0x11, 1)[0]
    codes = struct.unpack("=512H", _ask(fd, 0x34, 1024))
    return codes[:buttons], tuple(_ask(fd, 0x32, 64)[:axes])


def maker(pad):
    def read(name):
        try:
            return (pad.node / "id" / name).read_text().strip().lower()
        except OSError:
            return ""
    vendor, name = read("vendor"), pad.name.lower()
    if (vendor, read("product")) == STEAM:
        return "steam"
    if vendor == "054c" or "dualsense" in name or "dualshock" in name:
        return "playstation"
    if vendor == "057e" or "nintendo" in name or "joy-con" in name:
        return "nintendo"
    return "xbox" if vendor == "045e" or "xbox" in name or "x-box" in name else "other"


def buttons(style):
    """Yes and no as this pad's owner knows them. Nintendo's A is on the right and means yes."""
    marks = w.PAD_MARKS[style]
    yes, no = ("east", "south") if style == "nintendo" else ("south", "east")
    return dict(style=style, yes=dict(at=yes, mark=marks[yes]), no=dict(at=no, mark=marks[no]))


def playing():
    path = env.state_dir() / "send-desktop.json"
    try:
        return json.loads(path.read_text()).get("game") is not False
    except (OSError, ValueError, AttributeError):
        return True  # Nothing says there is no game. The microphone keeps to the same rule.


def usable(pads):
    """The real ones. Steam adds a second pad with other letters for each it knows."""
    found = [(pad, maker(pad)) for pad in pads if pad.port]
    real = [row for row in found if row[1] != "steam"]
    return real or [(pad, "xbox") for pad, _ in found]


def _mark():
    return Path(os.environ.get("XDG_RUNTIME_DIR", "")) / "bros-bigbro-pad"


def remember(style):
    """Whether the last card was answered with a controller, so he names its button and not a key."""
    try:
        if style:
            private_json.write(_mark(), dict(style=style))
        else:
            _mark().unlink(missing_ok=True)
    except (OSError, ValueError):
        pass


def last():
    try:
        style = private_json.read(_mark())["style"]
        return w.SAID_HOLD.format(button=w.PAD_NAMES[style]) if not playing() else ""
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def connect(pad):
    path = Path("/dev/input") / f"js{pad.port.index}"
    before = os.lstat(path)
    if not stat.S_ISCHR(before.st_mode) or before.st_rdev != pad.port.rdev:
        raise OSError(errno.ENODEV, "Controller changed")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK | os.O_NOCTTY)
    try:
        if not os.path.samestat(before, os.fstat(fd)):
            raise OSError(errno.ENODEV, "Controller changed")
        return fd, layout(fd)
    except BaseException:
        os.close(fd)
        raise


class Hands:
    """The pads of one card."""

    def __init__(self, card, pads, connect=connect, clock=time.monotonic):
        self.card, self.clock = card, clock
        self.open = {}
        self.down = None  # (fd, button number, yes or no, when it went down)
        for pad, style in usable(pads)[:4]:
            try:
                fd, (codes, axes) = connect(pad)
            except OSError:
                continue
            meaning = buttons(style)
            place = {SOUTH: "south", EAST: "east"}
            means = {place[code]: number for number, code in enumerate(codes) if code in place}
            if len(means) < 2:
                os.close(fd)  # An old pad with numbered buttons. Nobody could say which one is yes.
                continue
            self.open[fd] = (style, {means[meaning[answer]["at"]]: answer for answer in ("yes", "no")},
                             {n: -1 if code == UP else 1 for n, code in enumerate(codes) if code in (UP, DOWN)},
                             axes.index(HAT_Y) if HAT_Y in axes else None)

    def wait(self):
        """Seconds until a hold is long enough, or a look at whether the pad is still there."""
        return max(0, self.down[3] + HOLD - self.clock()) if self.down else 1

    def read(self, ready):
        """What to tell the glass, in order."""
        told = []
        for fd in ready:
            if fd in self.open:
                told += self.one(fd)
        if self.down and self.clock() >= self.down[3] + HOLD:
            fd, _, answer, _ = self.down
            told.append(dict(done=answer, card=self.card, style=self.open[fd][0]))
            self.close()
        return told

    def one(self, fd):
        style, answers, steps, hat = self.open[fd]
        try:
            data = os.read(fd, 64 * EVENT.size)
        except BlockingIOError:
            return []
        except OSError:
            data = b""
        if not data or len(data) % EVENT.size:
            return self.drop(fd)
        told = []
        for _, value, kind, number in EVENT.iter_unpack(data):
            if kind & INITIAL:
                continue  # How things stood when the card came up. A button held since then has yet to be let go.
            if kind == AXIS and number == hat and value:
                told.append(dict(move=1 if value > 0 else -1))
            elif kind == BUTTON and number in steps and value:
                told.append(dict(move=steps[number]))
            elif kind == BUTTON and number in answers:
                if value and not self.down:
                    self.down = fd, number, answers[number], self.clock()
                    told.append(dict(hold=answers[number], milliseconds=round(HOLD * 1000)))
                elif not value and self.down and self.down[:2] == (fd, number):
                    self.down = None
                    told.append(dict(hold=""))
        return told

    def drop(self, fd):
        del self.open[fd]
        os.close(fd)
        if self.down and self.down[0] == fd:
            self.down = None
            return [dict(hold="")]
        return []

    def close(self):
        for fd in self.open:
            os.close(fd)
        self.open.clear()
        self.down = None
