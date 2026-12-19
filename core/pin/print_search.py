#!/usr/bin/python3 -I
"""Run network discovery only while a printer search holds a connection open.

systemd passes the listening socket /run/bros-print/search.sock. The first
search starts avahi-daemon if it isn't already running. When the last search
closes its connection, or after LIMIT seconds, the service stops what it
started and exits. A discovery service an administrator enabled is left alone.
"""
import os
import selectors
import socket
import subprocess
import sys
import time

LIMIT = 120  # seconds one search may keep discovery running
IDLE = 5     # seconds without searches before the service exits
UNITS = ("avahi-daemon.service", "avahi-daemon.socket")


def systemctl(*args, run=subprocess.run):
    return run(["/usr/bin/systemctl", *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
               stderr=subprocess.DEVNULL, timeout=30).returncode == 0


class Discovery:
    def __init__(self, run=subprocess.run):
        self.run, self.ours = run, False

    def start(self):
        if self.ours or systemctl("is-active", "--quiet", UNITS[0], run=self.run):
            return True
        self.ours = systemctl("start", UNITS[0], run=self.run)
        return self.ours

    def stop(self):
        if self.ours:
            systemctl("stop", *UNITS, run=self.run)
            self.ours = False


def serve(server, discovery, clock=time.monotonic, limit=LIMIT, idle=IDLE):
    server.setblocking(False)
    chooser = selectors.DefaultSelector()
    chooser.register(server, selectors.EVENT_READ)
    clients = {}
    quiet = clock()
    try:
        while True:
            now = clock()
            for conn, deadline in list(clients.items()):
                if now >= deadline:
                    chooser.unregister(conn)
                    conn.close()
                    del clients[conn]
            if not clients:
                discovery.stop()
                if now - quiet >= idle:
                    return
            wait = (min(clients.values()) if clients else quiet + idle) - now
            for key, _ in chooser.select(max(0.05, wait)):
                if key.fileobj is server:
                    try:
                        conn, _ = server.accept()
                    except BlockingIOError:
                        continue
                    if len(clients) >= 8:
                        conn.close()
                        continue
                    ready = discovery.start()
                    try:
                        conn.sendall(b"ready\n" if ready else b"unavailable\n")
                    except OSError:
                        conn.close()
                        continue
                    conn.setblocking(False)
                    chooser.register(conn, selectors.EVENT_READ)
                    clients[conn] = clock() + limit
                else:
                    conn = key.fileobj
                    try:
                        data = conn.recv(64)
                    except BlockingIOError:
                        continue
                    except OSError:
                        data = b""
                    if not data:
                        chooser.unregister(conn)
                        conn.close()
                        del clients[conn]
                        if not clients:
                            quiet = clock()
    finally:
        for conn in clients:
            conn.close()
        discovery.stop()


def main():
    if os.geteuid() or os.environ.get("LISTEN_PID") != str(os.getpid()) or os.environ.get("LISTEN_FDS") != "1":
        return 2
    serve(socket.socket(fileno=3), Discovery())
    return 0


if __name__ == "__main__":
    sys.exit(main())
