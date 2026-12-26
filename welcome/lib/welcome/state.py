"""Welcome's progress: route, guide, where you are, what's done. `$HYPRBRO_STATE/welcome/state.json`.

The first login after installation opens Welcome once. The box "don't show
this again" starts checked, so closing Welcome without touching it means it never opens by itself again; unchecking
it (`show_again`) brings it back at every login. `bro welcome` always opens it by hand. Both facts live here, in the
user's own state (never in an install marker), so a reinstall can't make it pop up again."""
from __future__ import annotations

import fcntl
import os
import subprocess
import time
from pathlib import Path

from . import env

# what the BrOS installer carries over (accessibility choices made before the desktop existed)
INSTALLER_PREFS = Path("/var/lib/bros-install/welcome-preferences.json")

STATUSES = ("todo", "seen", "done", "skipped")
PREFERENCES = {"guide": ("lilbro", "plain"), "route": ("full", "quick", "mike", "skip"),
               "motion": ("full", "less"), "text_size": ("normal", "big")}


def set_preferences(changes: dict) -> None:
    """A separate owner file lets an open tour save progress without undoing a Studio edit."""
    for key, value in changes.items():
        if value not in PREFERENCES[key]:
            raise ValueError(f"{key} expects one of {', '.join(PREFERENCES[key])}, got {value!r}")
    ok, why = env.sane()
    if not ok:
        raise PermissionError(why)
    directory = env.wstate()
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "preferences.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        prefs = env.read_json(directory / "preferences.json", {})
        if not isinstance(prefs, dict):
            raise ValueError("Welcome preferences must be a JSON object")
        updated = prefs | changes
        if updated == prefs:
            return
        refresh = "motion" in changes and load()["motion"] != changes["motion"]
        pref_file = directory / "preferences.json"
        env.write_json(pref_file, updated)
        if refresh:
            try:
                _refresh_drip()
                _refresh_pointer()
            except OSError:
                # Leave the previous selection in place so retrying the same command re-runs the hook.
                env.write_json(pref_file, prefs)
                raise


def _refresh_drip() -> None:
    # The owner's deck hook checks the registry (including older installs) and holds.
    hook = env.ROOT / "drip" / "hooks" / "deck"
    deck = env.deck_file()
    if not deck.is_file() or not hook.is_file():
        return
    child_env = dict(os.environ, HYPRBRO_ROOT=str(env.ROOT))
    result = subprocess.run([hook, deck], env=child_env, stdin=subprocess.DEVNULL,
                            capture_output=True, text=True)
    if result.returncode:
        raise OSError(f"Drip deck refresh failed: {result.stderr.strip() or result.returncode}")


def _refresh_pointer() -> None:
    # Less motion keeps a floppy pointer stiff. Any other pointer has nothing to hear.
    command = env.ROOT / "fit" / "lib" / "cursorcli"
    cursor = env.read_json(env.deck_file(), {}).get("cursor")
    if not isinstance(cursor, dict) or cursor.get("floppy") is not True or not command.is_file():
        return
    result = subprocess.run([command, "apply"], env=dict(os.environ, HYPRBRO_ROOT=str(env.ROOT)), stdin=subprocess.DEVNULL,
                            capture_output=True, text=True)
    if result.returncode:
        raise OSError(f"Pointer refresh failed: {result.stderr.strip() or result.returncode}")


def path():
    return env.wstate() / "state.json"


def exists() -> bool:
    return path().exists()


def installer_prefs() -> dict:
    p = Path(os.environ.get("WELCOME_INSTALLER_PREFS") or INSTALLER_PREFS)
    prefs = env.read_json(p, {})
    return prefs if isinstance(prefs, dict) else {}


def fresh() -> dict:
    prefs = installer_prefs()
    return {"version": 1, "started": time.strftime("%Y-%m-%dT%H:%M:%S"), "route": "quick", "guide": "lilbro",
            "text_size": "big" if prefs.get("text_size") == "big" else "normal",
            "motion": "less" if prefs.get("motion") == "less" else "full",
            "chapter": "hello", "chapters": {}, "moves": {}, "local": {}, "finished": None, "launches": 0,
            "auto_opened": None, "show_again": False}


def should_autostart(st: dict | None = None) -> bool:
    """The login rule: once ever (auto_opened unset), then only while "don't show this again" is unchecked."""
    if not exists():
        return True
    st = st or load()
    return not st.get("auto_opened") or bool(st.get("show_again"))


def load() -> dict:
    st = env.read_json(path(), None)
    base = fresh()
    if isinstance(st, dict):
        # Early saves without a preference were on the original Full route.
        if "route" not in st and (st.get("chapters") or st.get("chapter", "hello") != "hello"):
            base["route"] = "full"
        base.update(st)
    prefs = env.read_json(env.wstate() / "preferences.json", {})
    if isinstance(prefs, dict):
        if prefs.get("route") in PREFERENCES["route"] and prefs["route"] != base["route"]:
            base["follow_remaining"] = base["chapter"] != "hello"
        base.update({k: v for k, v in prefs.items() if k in PREFERENCES and v in PREFERENCES[k]})
    return base


def save(st: dict) -> None:
    st["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    env.write_json(path(), st)


def route_ids(st: dict, chapters: dict) -> list[str]:
    routes = chapters["routes"]
    ids = list(routes.get(st.get("route") or "quick", routes["quick"]))
    # Keep a Full-only chapter open until the person leaves it, even across a restart.
    here = st.get("chapter")
    if st.get("route") == "quick" and here in routes["full"] and here not in ids:
        later = routes["full"][routes["full"].index(here) + 1:]
        ids.insert(next(i for i, cid in enumerate(ids) if cid in later), here)
    return ids


def quick_options(data: dict, cid: str) -> list[str]:
    ids = [o["id"] for o in next(c for c in data["chapters"] if c["id"] == cid).get("options", [])]
    picks = data["quick_options"].get(cid, ids[:2])
    return [oid for oid in ids if oid in picks]


def status(st: dict, cid: str, route: str) -> str:
    if route == "full" and cid in st.get("quick_covered", {}):
        return "todo"
    return st["chapters"].get(cid, "todo")


def next_stop(st: dict, data: dict) -> str:
    ids = route_ids(st, data)
    here = st["chapter"]
    pos = ids.index(here) if here in ids else 0
    if not st.get("follow_remaining"):
        return ids[min(pos + 1, len(ids) - 1)]
    # Switching can add stops behind us. Finish ahead first, then collect those.
    for cid in ids[pos + 1:] + ids[:pos]:
        if cid not in ("hello", "done") and status(st, cid, st["route"]) not in ("done", "skipped"):
            return cid
    return "done"


def mark(st: dict, cid: str, status: str) -> None:
    if status not in STATUSES:
        raise ValueError(status)
    cur = st["chapters"].get(cid, "todo")
    # done wins over seen; skipped only replaces todo/seen
    if cur == "done" and status in ("seen", "skipped"):
        return
    st["chapters"][cid] = status


def resume_at(st: dict, chapters: dict) -> str:
    """The chapter to open: the saved one if it is on the route, else the first not done/skipped."""
    ids = route_ids(st, chapters)
    if st.get("chapter") in ids and status(st, st["chapter"], st["route"]) != "done":
        return st["chapter"]
    for cid in ids:
        if status(st, cid, st["route"]) in ("todo", "seen"):
            return cid
    return ids[-1]


def progress(st: dict, chapters: dict) -> dict:
    ids = route_ids(st, chapters)
    marks = {c: status(st, c, st["route"]) for c in ids}
    done = sum(v == "done" for v in marks.values())
    skipped = sum(v == "skipped" for v in marks.values())
    return {"route": st.get("route"), "chapters": ids, "done": done, "skipped": skipped, "total": len(ids),
            "status": marks, "at": st.get("chapter"),
            "finished": st.get("finished")}
