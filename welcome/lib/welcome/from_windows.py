"""The apps this person had in Windows, offered again from Flathub through BrOS Apps.

Setup leaves their short names in ~/.config/hyprbro/from-windows.json. Only names in data/apps.json count. Nothing is
downloaded until somebody presses install. One process then adds them in turn, and it ends with the last one.
"""
from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from welcome import env

BUSY = ("queued", "downloading")
STOPPED = "Didn’t finish. Choose it again."


def bundle() -> dict:
    return json.loads((env.DATA / "apps.json").read_text())["from_windows"]


def offered() -> dict:
    """id -> item, in our order."""
    had = (env.read_json(env.hb_config() / "from-windows.json", {}) or {}).get("apps", [])
    return {it["id"]: it for it in bundle()["items"] if it["id"] in had}


def installed(it: dict) -> bool:
    return any((base / "app" / it["flathub"]).is_dir() for base in (env.data_home() / "flatpak", Path("/var/lib/flatpak")))


def catalog() -> list[dict]:
    items = [{**it, "installed": installed(it), "available": True, "where": "flathub", "pick": False,
              "chosen": True} for it in offered().values()]
    return [{**bundle(), "items": items}] if items else []


def _file() -> Path:
    return env.wstate() / "from-windows.json"


@contextmanager
def _lock(name: str, wait=True):
    env.wstate().mkdir(parents=True, exist_ok=True)
    with open(env.wstate() / f"from-windows.{name}", "a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
            yield True
        except BlockingIOError:
            yield False


def _update(app: str, **changes) -> None:
    with _lock("file"):
        items = env.read_json(_file(), {}) or {}
        items[app] = {"state": "queued", "progress": 0, "why": "", **items.get(app, {}), **changes}
        env.write_json(_file(), items)


def status() -> dict:
    """The state of each app somebody asked for. One left halfway by a restart can be chosen again."""
    known = offered()
    items = {app: item for app, item in (env.read_json(_file(), {}) or {}).items() if app in known}
    if any(item["state"] in BUSY for item in items.values()):
        with _lock("work", wait=False) as idle:
            if idle:
                items = {app: {**item, "state": "failed", "why": STOPPED} if item["state"] in BUSY else item
                         for app, item in items.items()}
    return items


def queue(ids: list[str]) -> None:
    for app in ids:
        _update(app, state="queued", progress=0, why="")
    ready, started = os.pipe()
    subprocess.Popen([sys.executable, "-IB", __file__, str(started)], pass_fds=(started,), stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    os.close(started)
    with os.fdopen(ready, "rb") as line:   # until it holds the lock, so the first look doesn't say it stopped
        line.read(1)


def add(it: dict) -> None:
    app = it["id"]
    _update(app, state="downloading")
    job = subprocess.Popen([str(env.ROOT / "apps/bin/bro-apps"), "add", "--json", "--", it["flathub"]],
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    why = ""
    with job:
        for line in job.stdout:
            try:
                said = json.loads(line)
            except ValueError:
                continue
            if said.get("percent") is not None:
                _update(app, progress=round(said["percent"] / 100, 2))
            if said.get("error"):
                why = said["message"]
    _update(app, **({"state": "failed", "why": why or STOPPED} if job.returncode else {"state": "done", "progress": 1}))


def work(started: int) -> None:
    with _lock("work"):
        os.close(started)
        known = offered()
        while True:
            waiting = [app for app, item in (env.read_json(_file(), {}) or {}).items() if item["state"] == "queued" and app in known]
            if not waiting:
                return
            add(known[waiting[0]])


if __name__ == "__main__":
    work(int(sys.argv[1]))
