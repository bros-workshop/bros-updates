"""Non-grabbing D-pad and face buttons, only while the bar page has focus. Use Hardware's verified joydev ports."""
import fcntl
import os
from pathlib import Path
import struct
import sys

EVENT = struct.Struct("=IhBB")
BUTTON, AXIS = 1, 2
DIRECTIONS = {0x220: "up", 0x221: "down", 0x222: "left", 0x223: "right"}
HATS = {0x10: ("left", "right"), 0x11: ("up", "down")}


def mapping(fd, number, size):
    data = bytearray(size)
    fcntl.ioctl(fd, 2 << 30 | size << 16 | ord("j") << 8 | number, data)
    return data


class Buttons:
    def __init__(self, codes, axes, nintendo=False):
        self.codes, self.axes = codes, axes
        self.held = self.moving = False
        self.faces = dict(zip((0x130, 0x131, 0x133, 0x134), "bayx" if nintendo else "abxy"))

    def read(self, data):
        for _, value, kind, index in EVENT.iter_unpack(data):
            if kind == AXIS and value and index < len(self.axes) and self.axes[index] in HATS:
                action = HATS[self.axes[index]][value > 0]
            elif kind == BUTTON and index < len(self.codes):
                code = self.codes[index]
                action = self.faces.get(code, DIRECTIONS.get(code))
                if action == "a":
                    tap = self.held and not value and not self.moving
                    self.held, self.moving = bool(value), False
                    if tap:
                        yield "a", False
                    continue
                if not action or not value:
                    continue
            else:
                continue  # including the initial states of buttons already held on entry
            self.moving |= self.held
            yield action, self.held


def open_pads():
    root = str(Path(__file__).resolve().parents[2])
    if root not in sys.path:
        sys.path.insert(0, root)
    from hardware.lib import gamepads
    found = {}
    for pad in gamepads.read():
        if not pad.port:
            continue
        port = None
        try:
            port = gamepads.Press(pad)
            codes = struct.unpack("=512H", mapping(port.fd, 0x34, 1024))
            axes = mapping(port.fd, 0x32, 64)
            vendor = (pad.node / "id/vendor").read_text().strip()
            if vendor == "28de" and (pad.node / "id/product").read_text().strip() == "11ff":
                port.close()  # Steam's virtual copy of a connected pad
                continue
            found[port.fd] = port, Buttons(codes, axes, vendor == "057e")
        except OSError:
            if port:
                port.close()
    return found


def receive(pads, fd):
    port, decoder = pads[fd]
    try:
        data = os.read(fd, 64 * EVENT.size) if port.access() else None
        if data and len(data) % EVENT.size == 0:
            yield from decoder.read(data)
            return
    except BlockingIOError:
        return
    except OSError:
        pass
    port.close()
    del pads[fd]
