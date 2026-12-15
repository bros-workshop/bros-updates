#!/usr/bin/env python3
"""Exercise portable display registration and real bubblewrap with a disposable home."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

from array import array
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import socket
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps/lib"))
import portable
from portable_display import CONTEXT, HEADER, request, string, word


def wait_request(client, callback):
    data = b""
    descriptors = []
    while True:
        block, controls, _, _ = client.recvmsg(4096, socket.CMSG_SPACE(8))
        if not block:
            raise AssertionError("Portable display disconnected before the acknowledgement.")
        for level, kind, value in controls:
            if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                fds = array("i")
                fds.frombytes(value)
                descriptors.extend(fds)
        data += block
        while len(data) >= HEADER.size:
            object_id, control = HEADER.unpack_from(data)
            opcode, size = control & 0xffff, control >> 16
            if len(data) < size:
                break
            message, data = data[HEADER.size:size], data[size:]
            if (object_id, opcode) == (1, 0) and message == word(callback):
                return descriptors


def display_server(parent):
    with parent.accept()[0] as client:
        client.settimeout(5)
        assert not wait_request(client, 3)
        request(client, 2, 0, word(10) + string(CONTEXT) + word(1))
        request(client, 3, 0, word(0))
        sock, close = wait_request(client, 6)
        with socket.socket(fileno=sock) as listener, os.fdopen(close, "rb") as end:
            request(client, 6, 0, word(0))
            listener.settimeout(6)
            with listener.accept()[0] as connection:
                connection.settimeout(3)
                assert connection.recv(2) == b"ok"
            assert end.read(1) == b""


def main():
    with tempfile.TemporaryDirectory(dir=os.environ["APPS_TEST_SCRATCH"]) as temporary:
        work = Path(temporary)
        previous = Path.cwd()
        os.chdir(work)
        try:
            home = work / "home"
            home.mkdir()
            (home / "private").write_text("outside the app")
            (work / "runtime").mkdir(mode=0o700)
            folder = work / "fixture"
            folder.mkdir()
            executable = folder / "AppRun"
            executable.write_text(f"""#!/usr/bin/python3
from pathlib import Path
import os
import socket
assert not Path({str(home / "private")!r}).exists()
assert not Path("/run/dbus/system_bus_socket").exists()
assert "WAYLAND_SOCKET" not in os.environ
with socket.socket(socket.AF_UNIX) as connection:
    connection.connect("/run/portable/wayland-0")
    connection.sendall(b"ok")
Path.home().joinpath("saved").write_text("private app data")
""")
            executable.chmod(0o755)
            environment = {"PATH": "/usr/bin:/bin", "HOME": str(home), "XDG_RUNTIME_DIR": "/proc/self/cwd/runtime",
                           "WAYLAND_DISPLAY": "fixture", "XDG_DATA_HOME": str(home / "share")}
            with patch.dict(os.environ, environment, clear=True):
                with patch.object(portable.shutil, "disk_usage", return_value=SimpleNamespace(
                        total=8 * 1024**3, free=1)):
                    try:
                        portable.import_app("folder", executable)
                    except ValueError as exc:
                        assert "leave space for your desktop" in str(exc)
                    else:
                        raise AssertionError("An import with no free space was accepted.")
                assert not portable.list_apps()
                row = portable.import_app("folder", executable)
                with socket.socket(socket.AF_UNIX) as parent, ThreadPoolExecutor(max_workers=1) as executor:
                    parent.bind("runtime/fixture")
                    parent.listen()
                    parent.settimeout(8)
                    server = executor.submit(display_server, parent)
                    assert portable.run(row["id"]) == 0
                    server.result(timeout=10)
                saved = portable.storage() / "data" / row["id"] / "saved"
                assert saved.read_text() == "private app data"
                portable.remove(row["id"])
                assert saved.is_file()
                assert (home / "private").read_text() == "outside the app"
                assert not portable.launcher(row["id"]).is_symlink()
        finally:
            os.chdir(previous)


if __name__ == "__main__":
    main()
