"""The chapters (data/*.toml) -> beats ready to play: this machine's facts filled in, beats that don't apply
dropped, a reading time on each. Format: data/FORMAT.md."""
from __future__ import annotations

import os
import re
import tomllib
import sys
from pathlib import Path

from . import anatomy, env, facts as factsmod, house

sys.path.insert(0, str(env.COMP.parent / "core/lib"))
from product_names import TUTORIAL_GUIDE

KINDS = {"card", "map", "live", "turn", "term", "quiet", "keys", "end", "room"}
WPS = 3.7            # reading speed, words per second (~220 wpm)
MIN_LINGER = 3.5
PACE = {"relaxed": 1.4, "normal": 1.0, "quick": 0.7}
ALIASES = {
    "files": "files", "where": "files", "everything": "files", "folders": "files", "filesystem": "files",
    "terminal": "terminal", "commands": "terminal", "command": "terminal", "shell": "terminal",
    "house": "house", "around": "house", "tour": "house",
    "fixing": "fixing", "fix": "fixing", "troubleshooting": "fixing", "diagnose": "fixing", "diagnostics": "fixing",
}


def load_raw(cid: str) -> dict:
    with open(env.DATA / f"{cid}.toml", "rb") as f:
        return tomllib.load(f)


def _needs_ok(needs: dict, f: dict) -> bool:
    for k, v in (needs or {}).items():
        if k == "path" and not os.path.exists(env.expand(v)):
            return False
        if k == "nonempty":
            try:
                if not os.listdir(env.expand(v)):
                    return False
            except OSError:
                return False
        if k == "empty":
            try:
                if os.listdir(env.expand(v)):
                    return False
            except OSError:
                return False
        if k == "fact" and not f.get(v):
            return False
        if k == "nofact" and f.get(v):
            return False
        if k == "command" and not env.which(v):
            return False
    return True


def kind_of(b: dict) -> str:
    if b.get("kind"):
        return b["kind"]
    if any(k in b for k in ("run", "show", "type", "paste")) or b.get("keys"):
        return "term"
    if b.get("go") or b.get("select") or b.get("actions") or b.get("split") or b.get("focus"):
        return "live"
    return "map" if b.get("map") else "card"


def linger(b: dict, pace: str = "normal") -> float:
    words = len(re.findall(r"\S+", (b.get("title") or "") + " " + (b.get("body") or "")))
    code = b.get("code") or b.get("run") or b.get("show") or b.get("paste") or ""
    extra = 0.6 * min(4, len(code.split())) / 2 if code else 0.0
    extra += 1.2 if b.get("peek") else 0.0
    extra += float(b.get("hold", 0))
    return round(max(MIN_LINGER, words / WPS + 1.2 + extra) * PACE.get(pace, 1.0), 2)


def build(cid: str, f: dict | None = None, pace: str = "normal") -> dict:
    """One chapter, ready to play: {"chapter": {...}, "beats": [...]}."""
    raw = load_raw(cid)
    f = factsmod.collect() if f is None else f
    if cid == env.TOUR and "ask_studio" not in f:
        f = {**f, **house.facts()}
    ch = factsmod.fill(dict(raw["chapter"]), f)
    # The same byline reaches the title card and the terminal transcript.
    ch["kicker"] += f" · with {TUTORIAL_GUIDE}"
    beats = []
    section = ""
    for b in raw.get("beat", []):
        b = factsmod.fill(dict(b), f)
        if not _needs_ok(b.get("needs") or {}, f):
            continue
        b["kind"] = kind_of(b)
        if b.get("section"):
            section = b["section"]
        b["section"] = section
        line = b.get("run") or b.get("show") or b.get("type") or ""
        if b.get("paste"):
            line = b["paste"].split("\n", 1)[0]
        if line:
            b["anatomy"] = anatomy.explain(line, b.get("explain") or {})
        if b["kind"] not in ("quiet",):
            b["seconds"] = linger(b, pace)
        beats.append(b)
    return {"chapter": ch, "beats": beats}


def resolve(word: str) -> str | None:
    return ALIASES.get((word or "").lower())
