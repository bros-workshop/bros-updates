"""Hold network discovery open for the length of one printer search.

BrOS keeps avahi-daemon off. A search connects to the root search socket, waits
for discovery to be ready, and closes the connection when it ends. Nested
searches in one process share the connection.
"""
from contextlib import contextmanager
import os
from pathlib import Path
import socket
import threading

SOCKET = Path("/run/bros-print/search.sock")
_lock = threading.RLock()
_state = {"depth": 0, "conn": None}


def _open(path, timeout):
    if path == SOCKET and os.environ.get("HYPRBRO_TEST_SANDBOX"):
        return None  # Tests never reach the machine's own search service.
    if not path.is_socket():
        return None  # Older systems: discovery is whatever the administrator set up.
    conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        conn.settimeout(timeout)
        conn.connect(str(path))
        reply = b""
        while not reply.endswith(b"\n") and len(reply) < 32:
            data = conn.recv(32)
            if not data:
                break
            reply += data
        return conn
    except OSError:
        conn.close()
        return None


@contextmanager
def session(path=SOCKET, timeout=5):
    with _lock:
        if not _state["depth"]:
            _state["conn"] = _open(path, timeout)
        _state["depth"] += 1
    try:
        yield
    finally:
        with _lock:
            _state["depth"] -= 1
            if not _state["depth"] and _state["conn"] is not None:
                _state["conn"].close()
                _state["conn"] = None
