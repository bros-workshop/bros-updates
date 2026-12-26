#!/usr/bin/python3 -IB
"""The one-time offer to move in from Windows.

    move_in_offer.py here    Exit 0 when this PC still has a Windows drive. Welcome's last page asks.
    move_in_offer.py         At sign-in: open the question when it is due, otherwise end.

It is due once, for the account setup made, when Welcome was open in an earlier session, doesn't open in this one, and
nobody has opened Move In yet. A saved copy of BrOS from the startup menu, picked or gone back to, leaves it to the next
normal start. The drive list is the system's own, so nothing here needs a password.
"""
import json
import os
from pathlib import Path
import sys
import time

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2] / "core/lib")]
import move_in_drive
import root_guard

ACCOUNT = Path("/var/lib/bros-install/account")
SMALLEST = 16 << 30     # Windows itself needs more. Recovery and maker's partitions are smaller.


def state(name):
    home = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    return home / "hyprbro" / name


def here(lsblk=None):
    return any(int(dev.get("size") or 0) >= SMALLEST for dev in move_in_drive.partitions(lsblk))


def due(account=ACCOUNT):
    try:
        mine = account.read_text().strip() == Path.home().name
        root_guard.require_persistent_root()
        welcome = state("welcome/state.json")
        seen = time.time() - welcome.stat().st_mtime > 60 and not json.loads(welcome.read_text()).get("show_again")
    except (OSError, ValueError, AttributeError, RuntimeError):
        return False
    said = state("move-in-offered").exists() or state("move-in").exists()
    return mine and seen and not said and here()


if __name__ == "__main__":
    if sys.argv[1:] == ["here"]:
        sys.exit(not here())
    if due():
        os.execv(sys.executable, [sys.executable, "-IB", str(Path(__file__).with_name("move_in_screen.py")), "--offer"])
