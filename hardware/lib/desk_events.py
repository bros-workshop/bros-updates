"""One small hook on the desktop's existing monitor event stream. No polling or startup replay."""
import fcntl
import json
import os
import re
import stat
import threading


MARKER = ".bros-desk"
EVENTS = {b"monitoraddedv2", b"monitorremovedv2", b"moveworkspacev2", b"destroyworkspacev2"}


def _marker(directory, flags):
    fd = os.open(directory / MARKER, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    info = os.fstat(fd)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_nlink != 1 or info.st_mode & 0o077):
        os.close(fd)
        raise PermissionError()
    return fd


def connection(directory):
    """The file alone means nothing. The matching socket listener must still own the lock."""
    try:
        fd = _marker(directory, os.O_RDONLY)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                token = os.read(fd, 33)
                if re.fullmatch(b"[a-f0-9]{32}", token):
                    return token.decode("ascii")
        finally:
            os.close(fd)
    except OSError:
        pass
    return None


class Follower:
    def __init__(self, directory, folder, request, allowed, mixer):
        self.folder, self.request, self.allowed, self.mixer = folder, request, allowed, mixer
        self.visit = None
        self.arrivals, self.departures, self.touched = set(), set(), set()
        self.lock = threading.Lock()
        # Seed only the duplicate filter. Never treat an existing screen as an arrival.
        rows = json.loads(request("j/monitors"))
        if type(rows) is not list or any(type(r) is not dict for r in rows):
            raise ValueError()
        self.ports = {r["name"] for r in rows if type(r.get("name")) is str}
        self.fd = _marker(directory, os.O_CREAT | os.O_RDWR)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            os.ftruncate(self.fd, 0)
            self._advance()
        except OSError:
            self.close()
            raise

    def close(self):
        self.token = None
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def _advance(self):
        self.token = os.urandom(16).hex()
        if os.pwrite(self.fd, self.token.encode(), 0) != 32:
            raise OSError()

    def event(self, line):
        """Return true only to schedule one settling timer for a real port transition."""
        kind, _, body = line.partition(b">>")
        if self.fd is None or kind not in EVENTS:
            return False
        number, _, rest = body.partition(b",")
        if not number.isdigit() or len(number) > 10:
            return False
        if kind in (b"moveworkspacev2", b"destroyworkspacev2"):
            workspace = int(number)
            if self.arrivals:
                self.touched.add(workspace)
            if self.visit:
                port = rest.rpartition(b",")[2].decode("ascii", "ignore") if kind == b"moveworkspacev2" else ""
                self.visit.observe(workspace, port)
            return False
        raw = rest.partition(b",")[0]
        if not re.fullmatch(b"[a-zA-Z][a-zA-Z0-9_-]{0,47}", raw):
            return False
        port = raw.decode()
        added = kind == b"monitoraddedv2"
        if (port in self.ports) == added:
            return False
        if added:
            self.ports.add(port)
            self.arrivals.add(port)
        else:
            self.ports.remove(port)
            self.arrivals.discard(port)
            self.departures.add(port)
        self._advance()
        return True

    def settle(self):
        """Mixer round trips must never stall the desktop's socket reader."""
        batch = self.token, self.arrivals, self.departures, self.touched
        self.arrivals, self.departures, self.touched = set(), set(), set()
        if not self.visit and not (self.folder / "docks.sqlite").is_file():
            return
        worker = threading.Thread(target=self._settled, args=batch, name="desk", daemon=True)
        worker.start()
        return worker

    def _settled(self, token, arrived, departed, touched):
        from contextlib import closing
        import sqlite3
        from .desk import Visit
        from .docks import DockSetups, ReviewRequired

        def current():
            return token if token and self.token == token and self.allowed() else None

        with self.lock:
            if not current():
                return
            try:
                if self.visit and (self.visit.ports & departed or not self.visit.ports <= self.ports):
                    self.visit.connection = current
                    self.visit.unplug()
                    self.visit = None
                if not arrived or self.visit:
                    return
                visit = Visit(self.request, current, touched)
                view = visit.read(audio=False)
                visit.ports = {s.port for s in view.screens if not s.internal}
                if not visit.ports.intersection(arrived):
                    return
                with closing(DockSetups(self.folder, visit)) as setups:
                    rule = setups.saved(view.key)
                    if not rule or not rule.enabled:
                        return
                    visit.tracking = {place.workspace for place in rule.places}
                    if rule.speaker:
                        visit.mixer = self.mixer()
                    self.visit = visit
                    setups.connected(view.key, token)
            except (OSError, ReviewRequired, sqlite3.Error, ImportError):
                return  # A missed attachment never grants a later retry.
