#!/usr/bin/env python3
"""Fake Hyprland IPC for bro-sendd tests: serves socket1 (j/clients from a JSON file, eval -> "ok")
and socket2 (events pushed through a control FIFO). Never touches a real compositor.

usage: fakehypr.py RUNTIME_DIR SIG CLIENTS_JSON CONTROL_FIFO
control lines: "event NAME>>DATA" | "restart" (drop sockets, recreate after 0.5 s) | "quit"
"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import os
import selectors
import socket
import sys
import time
from pathlib import Path

rt, sig, clients_path, fifo = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4])
d = rt / "hypr" / sig
log = open(d.parent / f"{sig}.fakelog", "a", buffering=1) if (d.parent).is_dir() else None


def make():
    d.mkdir(parents=True, exist_ok=True)
    (d / "hyprland.lock").write_text(f"{os.getpid()}\nwayland-fake\n")
    s1 = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s2 = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    for s, n in ((s1, ".socket.sock"), (s2, ".socket2.sock")):
        p = d / n
        p.unlink(missing_ok=True)
        s.bind(str(p))
        s.listen(8)
        s.setblocking(False)
    return s1, s2


sel = selectors.DefaultSelector()
s1, s2 = make()
sel.register(s1, selectors.EVENT_READ, "s1")
sel.register(s2, selectors.EVENT_READ, "s2")
fd = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)
keep = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)  # keep the FIFO open so reads don't see EOF
sel.register(fd, selectors.EVENT_READ, "ctl")
listeners: list[socket.socket] = []
buf = b""
print("fakehypr ready", flush=True)
while True:
    for key, _ in sel.select():
        if key.data == "s1":
            c, _ = s1.accept()
            c.settimeout(2)
            req = c.recv(65536).decode()
            if log:
                log.write(f"s1 {req}\n")
            if req.startswith("j/monitors"):
                try:
                    c.sendall(clients_path.with_name("monitors.json").read_bytes())
                except OSError:
                    c.sendall(b"[]")
            elif req.startswith("j/clients"):
                try:
                    c.sendall(clients_path.read_bytes())
                except OSError:
                    c.sendall(b"[]")
            elif req.startswith("eval") or "eval" in req[:20]:
                c.sendall(b"ok")
            else:
                c.sendall(b"ok")
            c.close()
        elif key.data == "s2":
            c, _ = s2.accept()
            listeners.append(c)
        elif key.data == "ctl":
            buf += os.read(fd, 65536)
            *lines, buf = buf.split(b"\n")
            for line in lines:
                line = line.decode().strip()
                if line.startswith("event "):
                    msg = (line[6:] + "\n").encode()
                    for c in list(listeners):
                        try:
                            c.sendall(msg)
                        except OSError:
                            listeners.remove(c)
                elif line == "restart":
                    for c in listeners:
                        c.close()
                    listeners.clear()
                    for s in (s1, s2):
                        sel.unregister(s)
                        s.close()
                    for n in (".socket.sock", ".socket2.sock"):
                        (d / n).unlink(missing_ok=True)
                    time.sleep(0.5)
                    s1, s2 = make()
                    sel.register(s1, selectors.EVENT_READ, "s1")
                    sel.register(s2, selectors.EVENT_READ, "s2")
                elif line == "quit":
                    sys.exit(0)
