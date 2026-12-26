"""Find or close a drive for Big Bro, as its own process: closing him never leaves it half let go."""
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / part) for part in ("bigbro", "core/lib", "lingo/lib", "")]

from hardware.lib import drives  # noqa: E402
from notices import model, send  # noqa: E402
import words as w  # noqa: E402


def find(wanted):
    """Whether the words mean one drive, and the drives they could mean."""
    disks = drives.connect()
    try:
        rows = drives.read(disks) if disks else None
    except drives.Failed:
        rows = None
    if rows is None:
        return [False, None]
    found = drives.find(rows, wanted)
    return [len(found) == 1, [[d.path, drives.titled(d, rows)] for d in found or rows]]


def eject(path, patience):
    began = time.monotonic()
    disks = drives.connect()
    try:
        drive = disks and next((d for d in drives.read(disks) if d.path == path), None)
    except drives.Failed:
        drive = None
    answer = drives.eject(disks, drive) if drive else drives.Answer(False, w.EJECT_GONE)
    if time.monotonic() - began > patience:  # Nobody is looking at the card anymore.
        send.deliver(model.Event("Drive", "good" if answer.done else "warning", answer.text))
    return [answer.done, answer.text]


if __name__ == "__main__":
    print(json.dumps(find(sys.argv[2]) if sys.argv[1] == "find" else eject(sys.argv[2], float(sys.argv[3]))))
