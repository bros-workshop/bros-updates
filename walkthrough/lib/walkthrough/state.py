"""Where you are in the tutorial, and your choices (pace, your turns, the house tour's voice).

- position: ~/.local/state/hyprbro/walkthrough/position.json  {"chapter", "beat", "done": [...]}
- choices:  ~/.config/hyprbro/walkthrough/settings.json        {"pace": "normal", "turns": true, "voice": true}
  (the Customize/Studio page's local store; a deck may carry the same keys under `walkthrough`)
- the running director's pid: $XDG_RUNTIME_DIR/hyprbro/walkthrough/director.pid"""
from __future__ import annotations

import os
import time

from . import env

SPEC = {"pace": ("relaxed", "normal", "quick"), "turns": (True, False), "voice": (True, False)}
DEFAULTS = {"pace": "normal", "turns": True, "voice": True}


def _sane() -> bool:
    if os.environ.get("HYPRBRO_NO_STATE_WRITE") == "1":
        return False
    h = str(env.home())
    return all(str(p).startswith(h + "/") or os.environ.get("HYPRBRO_ALLOW_SPLIT_HOME") == "1"
               for p in (env.my_state(), env.my_config()))


def position() -> dict:
    d = env.read_json(env.my_state() / "position.json", {}) or {}
    return d if isinstance(d, dict) else {}


def save_position(chapter: str, beat: str) -> None:
    if not _sane() or chapter not in env.CHAPTERS:      # the house tour never moves your place in Linux 101
        return
    d = position()
    d.update({"chapter": chapter, "beat": beat, "at": time.strftime("%Y-%m-%dT%H:%M:%S")})
    try:
        env.write_json(env.my_state() / "position.json", d)
    except OSError:
        pass


def mark_done(chapter: str) -> None:
    if not _sane():
        return
    d = position()
    done = [c for c in d.get("done", []) if c != chapter] + [chapter]
    d["done"] = done
    if chapter in env.CHAPTERS:
        d.update({"chapter": "", "beat": ""})
    try:
        env.write_json(env.my_state() / "position.json", d)
    except OSError:
        pass


def forget() -> None:
    try:
        (env.my_state() / "position.json").unlink()
    except OSError:
        pass


def settings() -> dict:
    out = dict(DEFAULTS)
    deck = env.read_json(env.deck_file(), {}) or {}
    w = deck.get("walkthrough") if isinstance(deck, dict) else None
    for src in (w if isinstance(w, dict) else {}, env.read_json(env.my_config() / "settings.json", {}) or {}):
        for k, allowed in SPEC.items():
            if k in src and src[k] in allowed:
                out[k] = src[k]
    return out


def put(key: str, value) -> None:
    if key not in SPEC:
        raise KeyError(key)
    if value not in SPEC[key]:
        raise ValueError(f"{key}: one of {', '.join(str(v).lower() for v in SPEC[key])}")
    if not _sane():
        raise PermissionError("refusing to write outside your home")
    p = env.my_config() / "settings.json"
    d = env.read_json(p, {}) or {}
    d[key] = value
    env.write_json(p, d)


def unset(key: str | None) -> None:
    p = env.my_config() / "settings.json"
    d = env.read_json(p, {}) or {}
    for k in ([key] if key else list(SPEC)):
        d.pop(k, None)
    if _sane():
        env.write_json(p, d)


def write_now(chapter: str) -> None:
    """Which chapter is on screen (runtime only), for `bro tutorial status`."""
    try:
        (env.runtime() / "now").write_text(chapter + "\n")
    except OSError:
        pass


def now() -> str:
    try:
        return (env.runtime() / "now").read_text().strip()
    except OSError:
        return ""


def pid_file():
    return env.runtime() / "director.pid"


def write_pid(pid: int) -> None:
    try:
        env.runtime().mkdir(parents=True, exist_ok=True)
        pid_file().write_text(f"{pid}\n")
    except OSError:
        pass


def clear_pid() -> None:
    try:
        if pid_file().read_text().strip() == str(os.getpid()):
            pid_file().unlink()
    except OSError:
        pass


def running_pid() -> int:
    try:
        pid = int(pid_file().read_text().strip())
    except (OSError, ValueError):
        return 0
    try:
        os.kill(pid, 0)
    except OSError:
        return 0
    try:
        cmd = open(f"/proc/{pid}/cmdline", "rb").read()
    except OSError:
        return 0
    return pid if b"walkthrough" in cmd else 0
