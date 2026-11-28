"""Fast path for a warm Windows preview, invoked by the page's argv."""

import json
import os
import socket
import sys


def main(argv):
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and len(argv) in (3, 4):
        session, key, raw = argv[:3]
        replay = argv[3:] == ["--replay"]
        if (1 <= len(session) <= 28 and all(c in "abcdefghijklmnopqrstuvwxyz0123456789-" for c in session)
                and (replay or len(argv) == 3)):
            payload = json.dumps({"key": key, "value": json.loads(raw), "replay": replay}, allow_nan=False)
            path = os.path.join(runtime, "hb-win", session, "ipc")
            with socket.socket(socket.AF_UNIX) as connection:
                connection.settimeout(9)
                try:
                    connection.connect(path)
                except OSError:
                    pass  # The owner command starts or recovers the session under its lock.
                else:
                    connection.sendall(payload.encode() + b"\n")
                    with connection.makefile("rb") as response:
                        sys.stdout.buffer.write(response.readline(16384))
                    return
    command = os.path.join(os.path.dirname(__file__), "..", "bin", "bro-window")
    os.execv(command, [command, "preview", *argv])


if __name__ == "__main__":
    main(sys.argv[1:])
