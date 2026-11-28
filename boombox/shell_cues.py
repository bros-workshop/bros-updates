"""Two-phase claim for sounds admitted by Noctalia."""

import socket

from gi.repository import GLibUnix
from desktop import GLib

CUES = {b"notification": "notification", b"screenshot": "screenshot"}


class ShellCues:
    def __init__(self, path, owns, play):
        self.path = path
        self.owns = owns
        self.play = play
        self.clients = {}
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET | socket.SOCK_NONBLOCK)
        try:
            path.unlink(missing_ok=True)
            self.listener.bind(str(path))
            path.chmod(0o600)
            self.listener.listen(8)
        except OSError:
            self.listener.close()
            raise
        self.watch = GLibUnix.fd_add_full(GLib.PRIORITY_HIGH, self.listener.fileno(),
                                          GLib.IOCondition.IN, self.accept)

    def accept(self, _fd, _condition):
        try:
            client, _ = self.listener.accept()
        except BlockingIOError:
            return GLib.SOURCE_CONTINUE
        if len(self.clients) >= 8:
            client.close()
            return GLib.SOURCE_CONTINUE

        client.setblocking(False)
        cue = None

        def receive(_fd, _condition):
            nonlocal cue
            try:
                packet = client.recv(32)
                if cue is None and packet in CUES and self.owns():
                    client.sendall(b"ready")
                    cue = CUES[packet]
                    return GLib.SOURCE_CONTINUE
            except BlockingIOError:
                return GLib.SOURCE_CONTINUE
            except OSError:
                packet = b""
            self.close_client(client, remove_watch=False)
            if cue is not None and packet == b"play" and self.owns():
                self.play(cue)
            return GLib.SOURCE_REMOVE

        watch = GLibUnix.fd_add_full(GLib.PRIORITY_HIGH, client.fileno(),
                                     GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR, receive)
        timer = GLib.timeout_add(500, self.expire, client)
        self.clients[client] = (watch, timer)
        return GLib.SOURCE_CONTINUE

    def close_client(self, client, *, remove_watch=True, remove_timer=True):
        watch, timer = self.clients.pop(client)
        if remove_watch:
            GLib.source_remove(watch)
        if remove_timer:
            GLib.source_remove(timer)
        client.close()

    def expire(self, client):
        self.close_client(client, remove_timer=False)
        return GLib.SOURCE_REMOVE

    def stop(self):
        GLib.source_remove(self.watch)
        for client in tuple(self.clients):
            self.close_client(client)
        self.listener.close()
        self.path.unlink(missing_ok=True)
