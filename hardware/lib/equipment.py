"""Linux equipment that can be described from driver metadata.

Use sysfs and the existing udev records, never /dev/input, video devices,
Bluetooth discovery or a new Wi-Fi scan. No serial numbers are needed.
"""
from dataclasses import dataclass
from pathlib import Path
import re

from .inventory import _display, _percent


@dataclass(frozen=True)
class Equipment:
    path: str
    kind: str
    name: str
    state: str
    facts: tuple[str, ...] = ()
    destination: str | None = None
    built_in: bool = False
    active: bool = False
    attention: bool = False
    # For joining this row with its owner's. Never shown.
    block: str = ""  # a drive's kernel name
    address: str = ""  # an input device's Bluetooth address


@dataclass(frozen=True)
class Network:
    connected: bool | None = None
    radio: bool | None = None
    network: str | None = None
    signal: int | None = None


_INPUT = (
    ("TABLET", "Stylus"), ("JOYSTICK", "Controller"), ("TOUCHPAD", "Touchpad"),
    ("TOUCHSCREEN", "Touchscreen"), ("MOUSE", "Mouse"), ("KEYBOARD", "Keyboard"),
)


def _read(root, path, limit=256):
    try:
        absolute = path.resolve(strict=True)
        if not absolute.is_relative_to(root) or not absolute.is_file():
            return ""
        with absolute.open("rb") as stream:
            return stream.read(limit).decode("utf-8", errors="replace").strip()
    except (OSError, RuntimeError):
        return ""


def _entries(root, name, pattern="*"):
    try:
        entries = sorted((root / "class" / name).glob(pattern))
    except OSError:
        return
    for path in entries:
        try:
            target = path.resolve(strict=True)
            if target.is_relative_to(root) and target.is_dir():
                yield path
        except (OSError, RuntimeError):
            continue


@dataclass(frozen=True)
class Backlight:
    actual: int | None
    requested: int | None
    internal: bool


def backlights(sys_root="/sys"):
    """Read driver levels, never LEDs or monitor controls. More than one driver can represent one panel."""
    root = Path(sys_root).resolve()
    rows = []
    for path in _entries(root, "backlight"):
        def number(field):
            value = _read(root, path / field, 32)
            return int(value) if re.fullmatch(r"[0-9]{1,10}", value) else None

        maximum = number("max_brightness")

        def level(field):
            value = number(field)
            if maximum and value is not None and value <= maximum:
                return round(value * 100 / maximum)

        try:
            parts = path.resolve(strict=True).relative_to(root).parts
        except (RuntimeError, OSError, ValueError):
            continue
        internal = any(re.fullmatch(r"card\d+-(?:eDP|LVDS|DSI)-\d+", part) for part in parts)
        rows.append(Backlight(level("actual_brightness"), level("brightness"), internal))
    return rows


def _attributes(root, data, path):
    dev = _read(root, path / "dev")
    if not re.fullmatch("[0-9]+:[0-9]+", dev):
        return {}
    props = {}
    for line in _read(data, data / ("c" + dev), 32768).splitlines():
        key, _, value = line.removeprefix("E:").partition("=")
        if key in ("ID_BUS", "ID_INTEGRATION", "ID_V4L_CAPABILITIES") or key.startswith("ID_INPUT_"):
            props[key] = value
    return props


def _accessory_nodes(root, data):
    """Keep the input attachment private even when multiple nodes share one label."""
    for folder, pattern in (("input", "event*"), ("video4linux", "video*")):
        for path in _entries(root, folder, pattern):
            attrs = _attributes(root, data, path)
            try:
                node = (path / "device").resolve(strict=True)
            except (OSError, RuntimeError):
                continue
            if not node.is_relative_to(root):
                continue
            # BlueZ can present a wireless pad through UHID. Keep synthetic
            # desktop input (uinput), loopback cameras and other virtual entries out.
            if node.is_relative_to(root / "devices/virtual") and not (
                node.is_relative_to(root / "devices/virtual/misc/uhid")
                and attrs.get("ID_INPUT_JOYSTICK") == "1"
                and _read(root, node / "id/bustype") == "0005"
            ):
                continue
            if folder == "input":
                # Skip consumer-control siblings, power buttons and generic key sources.
                label = next((title for prop, title in _INPUT if attrs.get("ID_INPUT_" + prop) == "1"), None)
                if not label:
                    continue
                # A laptop's own touchpad is named by its board address. Leave the word after it.
                name = _display(re.sub(r"^[A-Z]{3,4}[0-9A-F]{4}:\d\d [0-9A-F]{4}:[0-9A-F]{4}\s*", "",
                                       _read(root, node / "name")), label)
            else:
                capabilities = attrs.get("ID_V4L_CAPABILITIES", "")
                if capabilities and ":capture:" not in capabilities:
                    continue
                label = "Video capture" if capabilities else "Video device"
                name = _display(_read(root, path / "name"), label)
            device = node.parent if node.parent.name == "input" else node
            bus = attrs.get("ID_BUS")
            if label == "Controller" and not bus:
                bus = {"0005": "bluetooth", "0003": "usb"}.get(_read(root, node / "id/bustype"))
            local = attrs.get("ID_INTEGRATION") == "internal" or bus in ("i8042", "platform") or node.is_relative_to(root / "devices/platform") and bus != "usb"
            details = {"usb": "USB", "bluetooth": "Bluetooth"}.get(bus)
            yield Equipment(str(device.relative_to(root)), label.lower(), name, "Detected",
                            (details,) if details else (), built_in=local,
                            address=_read(root, node / "uniq").lower() if bus == "bluetooth" else ""), node, attrs


def _accessories(root, data):
    # Suppress secondary nodes of one interface, never the same model on another port.
    rows = {}
    for item, _, _ in _accessory_nodes(root, data):
        rows.setdefault((item.path, item.kind), item)
    # A touchpad also answers as a plain mouse, and a PlayStation controller as a touchpad.
    parts = {"mouse": "touchpad", "touchpad": "controller"}
    for (path, kind), item in rows.items():
        if (path, parts.get(kind)) not in rows:
            yield item


def _network(root, networks):
    for path in _entries(root, "net"):
        if path.name == "lo" or not (path / "device").is_dir():
            continue
        try:
            device = (path / "device").resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if not device.is_relative_to(root) or _read(root, path / "type") != "1":
            continue
        owner = networks.get(path.name, Network())
        if not isinstance(owner, Network):
            owner = Network()
        token = str(device.relative_to(root)) + "/" + path.name
        if (path / "wireless").is_dir() or (path / "phy80211").is_dir():
            connected = owner.connected is True and owner.radio is not False
            status = ("Radio off" if owner.radio is False else "Connected" if connected else
                      "On, disconnected" if owner.radio is True and owner.connected is False else
                      "Radio on" if owner.radio is True else "Disconnected" if owner.connected is False else "Detected")
            details = [_display(path.name, "")]
            if connected:
                details.append(_display(owner.network, ""))
                level = _percent(owner.signal)
                if level:
                    details.append(f"Signal {level}")
            yield Equipment(token, "wifi", "Wi-Fi", status, tuple(filter(None, details)),
                            destination="wifi", active=connected)
        else:
            carrier = _read(root, path / "carrier")
            speed = _read(root, path / "speed") if carrier == "1" else ""
            connected = carrier == "1" and owner.connected is True
            facts = [_display(path.name, "")]
            if speed.isascii() and speed.isdigit() and 0 < int(speed) <= 10 ** 7:
                facts.append(f"{int(speed):,} Mb/s")
            if carrier == "0":
                status = "No link"
            elif carrier != "1":
                status = "Link unknown"
            elif owner.connected is False:
                status = "Link up, no active network"
            else:
                status = "Network connected" if connected else "Link up"
            yield Equipment(token, "ethernet", "Ethernet", status, tuple(facts),
                            active=connected, attention=carrier == "1" and owner.connected is False)


def _capacity(sectors):
    # sysfs counts 512-byte sectors even on disks with a larger logical block.
    if not re.fullmatch(r"[0-9]{1,20}", sectors):
        return ""
    total = int(sectors) * 512
    for scale, unit in ((10**12, "TB"), (10**9, "GB"), (10**6, "MB"), (10**3, "kB")):
        if total >= scale:
            return f"{total / scale:.1f} {unit}"
    return f"{total} bytes" if total else ""


def _storage(root):
    for path in _entries(root, "block"):
        if (path / "partition").exists() or not (path / "device").is_dir():
            continue
        try:
            device = (path / "device").resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if not device.is_relative_to(root):
            continue
        usb = any(re.fullmatch("usb[0-9]+", bit) for bit in device.parts)
        if not usb and _read(root, path / "removable") != "1":
            continue
        sectors = _read(root, path / "size")
        if sectors == "0":
            continue
        size = _capacity(sectors)
        name = _display(_read(root, device / "model"), "USB drive" if usb else "Removable drive")
        yield Equipment(str(device.relative_to(root)), "drive", name, "Attached", (size,) if size else (),
                        destination="files", block=path.name)


def _power(root):
    for path in _entries(root, "power_supply"):
        if _read(root, path / "scope") == "Device" or _read(root, path / "present") == "0":
            continue
        kind = _read(root, path / "type")
        if kind == "Battery":
            raw = _read(root, path / "capacity")
            level = _percent(int(raw)) if raw.isascii() and raw.isdigit() else ""
            status = _display(_read(root, path / "status"), "Detected")
            yield Equipment(path.name, "battery", "Battery", status, (level,) if level else (), built_in=True)
        elif kind in ("Mains", "USB", "USB_C", "USB_PD"):
            connected = _read(root, path / "online")
            state = {"1": "Supplying power", "0": "Not supplying power"}.get(connected, "Detected")
            yield Equipment(path.name, "power", "Power adapter", state, built_in=True)


def read(*, sys_root="/sys", udev="/run/udev/data", networks=None):
    """Read metadata once. A missing service never implies a disabled radio or a live connection."""
    root, data = Path(sys_root).resolve(), Path(udev).resolve()
    return (*_network(root, networks or {}), *_accessories(root, data), *_storage(root), *_power(root))
