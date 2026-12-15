"""Give a portable app a restricted Wayland connection."""

from array import array
from contextlib import contextmanager
import os
from pathlib import Path
import socket
import struct
import tempfile


CONTEXT = b"wp_security_context_manager_v1"
U32 = struct.Struct("=I")
HEADER = struct.Struct("=II")


def word(value):
    return U32.pack(value)


def string(value):
    value += b"\0"
    return word(len(value)) + value + bytes(-len(value) % 4)


def request(display, object_id, opcode, payload=b"", fds=()):
    message = HEADER.pack(object_id, ((HEADER.size + len(payload)) << 16) | opcode) + payload
    if fds:
        sent = display.sendmsg([message], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array("i", fds))])
        display.sendall(message[sent:])
    else:
        display.sendall(message)


def read_exact(display, size):
    result = bytearray()
    while len(result) < size:
        part = display.recv(size - len(result))
        if not part:
            raise ValueError("The desktop closed the portable app's display setup.")
        result += part
    return result


def roundtrip(display, callback):
    request(display, 1, 0, word(callback))  # wl_display.sync
    while True:
        object_id, control = HEADER.unpack(read_exact(display, HEADER.size))
        opcode, size = control & 0xffff, control >> 16
        if size < HEADER.size or size % 4:
            raise ValueError("Invalid desktop response during portable app setup.")
        payload = read_exact(display, size - HEADER.size)
        if object_id == 1 and opcode == 0:
            raise ValueError("The desktop refused the portable app's isolated display.")
        if object_id == callback:
            return
        yield object_id, opcode, payload


@contextmanager
def restricted_display(app):
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", ""))
    if not runtime.is_absolute() or not runtime.is_dir() or runtime.stat().st_uid != os.getuid():
        raise ValueError("Open portable apps from your BrOS desktop.")
    address = runtime / os.environ.get("WAYLAND_DISPLAY", "wayland-0")
    with tempfile.TemporaryDirectory(prefix="bros-app-", dir=runtime) as work:
        path = Path(work) / "display"
        close_read, close_write = os.pipe()
        try:
            with socket.socket(socket.AF_UNIX) as display, socket.socket(socket.AF_UNIX) as listener:
                display.settimeout(5)
                display.connect(str(address))
                request(display, 1, 1, word(2))  # wl_display.get_registry
                manager = None
                for object_id, opcode, payload in roundtrip(display, 3):
                    if object_id == 2 and opcode == 0 and len(payload) >= 12:
                        global_id, length = HEADER.unpack_from(payload)
                        if payload[8:8 + length] == CONTEXT + b"\0":
                            manager = global_id
                if manager is None:
                    raise ValueError("This desktop cannot isolate a portable app's display.")
                listener.bind(str(path))
                listener.listen()
                request(display, 2, 0, word(manager) + string(CONTEXT) + word(1) + word(4))
                request(display, 4, 1, word(5), (listener.fileno(), close_read))  # create_listener
                request(display, 5, 1, string(b"org.bros.Portable"))
                request(display, 5, 2, string(app.encode("ascii")))
                request(display, 5, 4)  # commit
                for _ in roundtrip(display, 6):
                    pass
            yield path
        finally:
            os.close(close_read)
            os.close(close_write)
