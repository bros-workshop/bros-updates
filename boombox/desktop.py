"""Desktop event sources and one-shot PipeWire playback."""

import json
import os
import socket
from pathlib import Path

import gi
from gi.repository import Gio, GLib

from settings import RUNTIME

LOGIN = "org.freedesktop.login1"
MANAGER = LOGIN + ".Manager"
SESSION = LOGIN + ".Session"
UP = "org.freedesktop.UPower"
DEVICE = UP + ".Device"
DISPLAY = "/org/freedesktop/UPower/devices/DisplayDevice"
PROPERTIES = "org.freedesktop.DBus.Properties"


def method(bus, name, path, interface, command, signature, *args):
    return bus.call_sync(name, path, interface, command, GLib.Variant(signature, args),
                         None, Gio.DBusCallFlags.NONE, 350, None).unpack()[0]


def properties(bus, name, path, interface):
    try:
        return method(bus, name, path, PROPERTIES, "GetAll", "(s)", interface)
    except GLib.Error:
        return {}


def compositor():
    signature = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    if signature and Path(signature).name == signature and signature not in (".", ".."):
        directory = RUNTIME / "hypr" / signature
        if (directory / ".socket2.sock").is_socket():
            return directory
    return None


def session_path(bus, directory):
    try:
        pid = int((directory / "hyprland.lock").read_text().splitlines()[0])
        return method(bus, LOGIN, "/org/freedesktop/login1", MANAGER, "GetSessionByPID", "(u)", pid)
    except (GLib.Error, OSError, ValueError, IndexError):
        # A compositor managed by UWSM can live in the user manager's cgroup.
        user = properties(bus, LOGIN, f"/org/freedesktop/login1/user/_{os.getuid()}", LOGIN + ".User")
        return user.get("Display", ("", "/"))[1]


def connect_system():
    return Gio.bus_get_sync(Gio.BusType.SYSTEM, None)


def hypr_query(directory, request, limit):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as ipc:
        ipc.settimeout(.035)
        ipc.connect(str(directory / ".socket.sock"))
        ipc.sendall(request)
        with ipc.makefile("rb") as file:
            return file.read(limit)


def drip_has_sound(directory):
    """Let Drip keep its explicitly enabled FWOOSH; fail quiet on uncertain IPC."""
    try:
        response = hypr_query(directory, b"j/getoption plugin:drip:sound", 4096)
        if response.startswith(b"no such option"):
            return False
        data = json.loads(response)
        return data.get("bool", data.get("int", True)) not in (False, 0, "false", "0")
    except (OSError, ValueError, AttributeError):
        return True


def layers(directory):
    def namespaces(data):
        if isinstance(data, dict):
            if isinstance(data.get("namespace"), str):
                yield data["namespace"]
            for value in data.values():
                yield from namespaces(value)
        elif isinstance(data, list):
            for value in data:
                yield from namespaces(value)

    try:
        return set(namespaces(json.loads(hypr_query(directory, b"j/layers", 256 * 1024))))
    except (OSError, ValueError, RecursionError):
        return None


def noctalia_query(directory, command, limit=64):
    # Noctalia 5.6 IPC accepts a bare command followed by a write shutdown.
    # Hyprland records the display in its own lockfile, including nested sessions.
    try:
        display = (directory / "hyprland.lock").read_text().splitlines()[1]
        if not display or Path(display).name != display:
            return None
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as ipc:
            ipc.settimeout(.035)
            ipc.connect(str(RUNTIME / f"noctalia-{display}.sock"))
            ipc.sendall(command)
            ipc.shutdown(socket.SHUT_WR)
            with ipc.makefile("rb") as response:
                return response.read(limit).strip()
    except (OSError, ValueError, IndexError):
        return None


def dnd_clear(directory):
    state = noctalia_query(directory, b"notification-dnd-status")
    return {b"off": True, b"on": False}.get(state)


def shell_sound(directory, event):
    if event == "power" and noctalia_query(
        directory, b'config-get plugin_settings."hyprbro/topshelf".charger_sound'
    ) in (b"noctalia", b"'noctalia'", b'"noctalia"'):
        return True
    # Defer to Noctalia when it owns the cue or ownership is uncertain.
    return (noctalia_query(directory, b"config-get audio.enable_sounds") != b"false" and
            noctalia_query(directory, f"config-get audio.enable_{event}_sounds".encode("ascii")) != b"false")


def play_args(path, volume):
    return ["pw-play", "--media-role=Notification",
            "--properties={ application.name = Boombox }", "--latency=8ms",
            f"--volume={volume / 100:.2f}", str(path)]
