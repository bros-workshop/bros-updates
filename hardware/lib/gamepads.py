"""One Hardware attachment and one deliberate button press. No evdev or key capture."""
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import stat
import struct
import time

from .equipment import _accessory_nodes, _entries, _read

SECONDS = 12
_EVENT = struct.Struct("=IhBB")  # Linux joydev js_event
_BUTTON = 1


@dataclass(frozen=True)
class Port:
    index: int
    rdev: int
    generation: int


@dataclass(frozen=True)
class Pad:
    node: Path
    generation: int
    name: str
    bus: str
    port: Port | None
    charge: int | None = field(compare=False)


def _ports(root):
    for path in _entries(root, "input", "js*"):
        if not re.fullmatch(r"js(?:0|[1-9]\d{0,2})", path.name):
            continue
        dev = re.fullmatch(r"13:(\d{1,5})", _read(root, path / "dev"))
        if not dev:
            continue
        try:
            yield (path / "device").resolve(strict=True), Port(
                int(path.name[2:]), os.makedev(13, int(dev[1])), path.stat().st_ino)
        except (OSError, RuntimeError):
            continue


def _charge(root, node):
    # Use only a battery on this input's own HID attachment. Never join on
    # the model name, a Bluetooth address, or the first available battery.
    parent = node.parent.parent if node.parent.name == "input" else node
    matches = []
    for path in _entries(root, "power_supply"):
        try:
            if (path / "device").resolve(strict=True) not in (parent, node):
                continue
        except (OSError, RuntimeError):
            continue
        if (_read(root, path / "type") == "Battery" and _read(root, path / "scope") == "Device"
                and _read(root, path / "present") != "0"):
            value = _read(root, path / "capacity")
            matches.append(int(value) if re.fullmatch(r"[0-9]{1,2}|100", value) else None)
    return matches[0] if len(matches) == 1 else None


def read(*, sys_root="/sys", udev="/run/udev/data"):
    root, data = Path(sys_root).resolve(), Path(udev).resolve()
    ports = list(_ports(root))
    result = {}
    for item, node, attrs in _accessory_nodes(root, data):
        if item.kind != "controller" or node in result:
            continue
        links = [port for owner, port in ports if owner == node]
        mixed = any(attrs.get("ID_INPUT_" + kind) == "1" for kind in ("KEYBOARD", "MOUSE", "TOUCHPAD"))
        port = links[0] if len(links) == 1 and not mixed else None
        try:
            result[node] = Pad(node, node.stat().st_ino, item.name, next(iter(item.facts), ""),
                               port, _charge(root, node))
        except OSError:
            continue
    return sorted(result.values(), key=lambda p: p.port.index if p.port else 1000)


class Press:
    """A non-grabbing, read-only joydev descriptor for one visible test."""

    def __init__(self, pad, inventory=read, clock=time.monotonic):
        if not pad.port or pad not in inventory():
            raise OSError("Controller changed")
        self.pad, self.inventory, self.clock = pad, inventory, clock
        self.path = Path("/dev/input") / f"js{pad.port.index}"
        self.before = os.lstat(self.path)
        if not stat.S_ISCHR(self.before.st_mode) or self.before.st_rdev != pad.port.rdev:
            raise OSError("Controller unavailable")
        self.fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK | os.O_NOCTTY)
        try:
            if not self.access() or pad not in inventory():
                raise OSError("Controller changed")
            self.until = clock() + SECONDS
        except BaseException:
            self.close()
            raise

    def access(self):
        try:
            return (self.fd is not None and os.path.samestat(self.before, os.fstat(self.fd))
                    and os.path.samestat(self.before, os.lstat(self.path)) and os.access(self.path, os.R_OK))
        except OSError:
            return False

    def remaining(self):
        return max(0, self.until - self.clock())

    def check(self, ready):
        """Called on readiness, the regular display tick (ACL check), or the deadline."""
        try:
            result = self._read(ready)
        except BaseException:
            self.close()
            raise
        if result:
            self.close()
        return result

    def _read(self, ready):
        if not self.remaining():
            return "timeout"
        if not self.access():
            return "lost"
        if not ready:
            return None
        try:
            data = os.read(self.fd, 64 * _EVENT.size)
        except BlockingIOError:
            return None
        except OSError:
            return "lost"
        if not data or len(data) % _EVENT.size:
            return "lost"
        # Held buttons reported on open have JS_EVENT_INIT set. Discard
        # those, releases and every axis value. Never retain the event.
        if any(kind == _BUTTON and value == 1 for _, value, kind, _ in _EVENT.iter_unpack(data)):
            if self.pad not in self.inventory() or not self.access():
                return "lost"
            return "pressed" if self.remaining() else "timeout"
        return None

    def close(self):
        if self.fd is not None:
            fd, self.fd = self.fd, None
            os.close(fd)
