"""Codes a phone can come in with: one on screen for a few minutes, and one for each phone you chose to remember."""
import base64
import json
import os
from pathlib import Path
import secrets
import time

GOOD_FOR = 300   # seconds a code on screen lasts


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class Code:
    def __init__(self, token=None, key=None, name="", kind="", kept=False, seen=0):
        self.token = token or secrets.token_urlsafe(6)
        self.key = key or secrets.token_bytes(32)
        self.name, self.kind, self.kept, self.seen = name, kind, kept, seen
        self.until = time.monotonic() + GOOD_FOR
        self.session = None   # while its phone is here: a Visit (front.py)
        self.peer = ""        # where it was the last time it spoke

    def address(self, host, port):
        return f"http://{host}:{port}/{self.token}#{b64(self.key)}"

    def alive(self):
        return self.kept or self.session is not None or time.monotonic() < self.until


class Book:
    """The remembered phones, in one file only this person can read."""

    def __init__(self, path):
        self.path = Path(path)

    def read(self):
        try:
            rows = json.loads(self.path.read_text())["phones"]
            return [Code(str(r["address"]), base64.urlsafe_b64decode(r["key"] + "="), str(r["name"]), str(r["kind"]),
                         True, float(r["seen"])) for r in rows]
        except (OSError, ValueError, KeyError, TypeError):
            return []

    def write(self, codes):
        rows = [{"address": c.token, "key": b64(c.key), "name": c.name, "kind": c.kind, "seen": int(c.seen)}
                for c in codes if c.kept]
        if not rows:
            self.path.unlink(missing_ok=True)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fresh = self.path.with_name(self.path.name + ".new")
        fresh.unlink(missing_ok=True)
        file = os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
        with os.fdopen(file, "w") as out:
            json.dump({"phones": rows}, out)
            out.flush()
            os.fsync(out.fileno())
        os.replace(fresh, self.path)
