#!/usr/bin/python3 -I
"""Stands in for hyprbro-peek: writes down what Dolphin says, and answers with the keys in PEEK_KEYS."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os, socket, sys
line = socket.socket(fileno=0)
keys = os.environ.get("PEEK_KEYS", "").split()
log = open(os.environ["PEEK_LOG"], "a", buffering=1)
print("start", *sys.argv[1:2], file=log)
data = b""
while chunk := line.recv(65536):
    data += chunk
    while b"\0\0" in data:
        message, data = data.split(b"\0\0", 1)
        print(" ".join(os.path.basename(f.decode()) if f[:1] == b"/" else f.decode() for f in message.split(b"\0")), file=log)
        if message == b"close":
            raise SystemExit
        if keys:
            key = keys.pop(0)
            line.sendall(b"open\n" if key == "open" else f"key {key}\n".encode())
print("line closed", file=log)
