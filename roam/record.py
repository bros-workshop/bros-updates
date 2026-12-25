"""Roam's saved state and the decision itself. Standard library only: the watcher holds it all day."""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import tempfile

STATE = Path(os.environ.get("HYPRBRO_STATE", Path.home() / ".local/state/hyprbro"))
HELPER = "/usr/lib/hyprbro/roam"
POLICY = "/usr/share/polkit-1/actions/org.hyprbro.roam.policy"


def seamless():
    return os.access(HELPER, os.X_OK) and Path(POLICY).is_file()


def atomic(path, contents):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temp:
        temp.write(contents)
    os.replace(temp.name, path)


@contextlib.contextmanager
def locked():
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / "roam.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def state():
    try:
        return json.loads((STATE / "roam.json").read_text())
    except FileNotFoundError:
        return {}


def band(freq):
    return 6 if freq >= 5925 else 5 if freq >= 4900 else 2.4


def decide(current, candidates, cfg, locked_in, busy):
    if current >= 30 and (locked_in or busy):
        return None, "Holding this link during a game or active traffic."
    strong = [a for a in candidates if a["strength"] >= current + cfg["margin"]]
    if not strong:
        return None, "No compatible radio clears the signal margin."
    peak = max(a["strength"] for a in strong)
    if cfg["bands"] == "higher":
        strong = [a for a in strong if a["strength"] >= peak - 3]
    best = max(strong, key=lambda a: (a["band"] if cfg["bands"] == "higher" else 0,
                                      a["strength"], a["id"]))
    return best, "A compatible radio clears the signal margin."


def paused():
    return any((STATE / flag).exists() for flag in ("bailed", "hold/roam", "roam.off"))


def gaming():
    return any((STATE / name).exists() and (STATE / name).read_text().strip() == "locked-in"
               for name in ("send", "roam.level"))


def write_report(report, previous):
    history = previous.get("history", [])
    if not history or history[-1] != report["reason"]:
        history = (history + [report["reason"]])[-5:]
    report["history"] = history
    atomic(STATE / "roam.json", json.dumps(report) + "\n")
