"""Paths and environment for Walk Through. Stdlib only.

Every path honors HOME / XDG / HYPRBRO_* so tests run against a throwaway HOME."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

HERE = Path(__file__).resolve()
COMP = HERE.parents[2]                                 # <root>/walkthrough
ROOT = Path(os.environ.get("HYPRBRO_ROOT") or COMP.parent)
DATA = COMP / "data"
UI = COMP / "ui"
CHAPTERS = ["files", "terminal", "fixing"]             # Linux 101: played in a row, remembers where you stopped
TOUR = "house"                                         # Show Me Around: optional, on its own, keeps no place
ALL = [TOUR, *CHAPTERS]                                # every chapter, in the order people see them listed


def home() -> Path:
    return Path(os.environ.get("HOME") or Path.home())


def _xdg(var: str, rel: str) -> Path:
    v = os.environ.get(var, "")
    return Path(v) if v.startswith("/") else home() / rel


def config_home() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config")


def data_home() -> Path:
    return _xdg("XDG_DATA_HOME", ".local/share")


def state_home() -> Path:
    return _xdg("XDG_STATE_HOME", ".local/state")


def cache_home() -> Path:
    return _xdg("XDG_CACHE_HOME", ".cache")


def hb_config() -> Path:
    return Path(os.environ.get("HYPRBRO_CONFIG") or config_home() / "hyprbro")


def hb_state() -> Path:
    return Path(os.environ.get("HYPRBRO_STATE") or state_home() / "hyprbro")


def my_state() -> Path:
    return hb_state() / "walkthrough"


def my_config() -> Path:
    return hb_config() / "walkthrough"


def my_cache() -> Path:
    return cache_home() / "hyprbro" / "walkthrough"


def runtime() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/hyprbro-{os.getuid()}"
    return Path(base) / "hyprbro" / "walkthrough"


def deck_file() -> Path:
    return Path(os.environ.get("HYPRBRO_DECK") or hb_state() / "deck.json")


def tilde(p) -> str:
    s, h = str(p), str(home())
    if s == h:
        return "~"
    return "~" + s[len(h):] if s.startswith(h + "/") else s


def expand(p: str) -> str:
    if p == "~" or p.startswith("~/"):
        return str(home()) + p[1:]
    return p


def which(name: str) -> str | None:
    return shutil.which(name)


def hypr_sig() -> str:
    return os.environ.get("HYPRBRO_HYPR_SIG") or os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")


def live_allowed() -> bool:
    """Talk to a compositor at all: never under HYPRBRO_NO_LIVE (tests and the jail), except a nested test
    instance named by HYPRBRO_HYPR_SIG."""
    if os.environ.get("HYPRBRO_HYPR_SIG"):
        return True
    if os.environ.get("HYPRBRO_NO_LIVE") == "1":
        return False
    return bool(os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") and os.environ.get("WAYLAND_DISPLAY"))


def send_level() -> str:
    try:
        return (hb_state() / "send").read_text().strip() or "full-send"
    except OSError:
        return "full-send"


def bailed() -> bool:
    return (hb_state() / "bailed").exists() or send_level() == "bailed"


def read_json(p: Path, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return default


def write_json(p: Path, data) -> None:
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".tmp{os.getpid()}")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    os.replace(tmp, p)


def palette() -> dict:
    """The riding deck's colors, for the overlay (same keys Welcome and Show Off use)."""
    deck = read_json(deck_file(), {}) or {}
    pal = deck.get("palette") if isinstance(deck.get("palette"), dict) else {}
    out = {"bg": "#0b0d12", "surface": "#161a22", "fg": "#e8ecf4", "muted": "#8b93a7", "accent": "#38d9de",
           "accent2": "#b669ff", "good": "#45da72", "warn": "#ffdf44", "bad": "#ff4545",
           "rainbow": ["#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"]}
    for k in ("bg", "surface", "fg", "muted", "accent", "accent2", "good", "warn", "bad"):
        v = pal.get(k)
        if isinstance(v, str) and v.startswith("#"):
            out[k] = v
    rb = pal.get("rainbow")
    if isinstance(rb, list) and len([c for c in rb if isinstance(c, str)]) >= 3:
        out["rainbow"] = [c for c in rb if isinstance(c, str)]
    return out


def welcome_pref(key: str, default: str) -> str:
    """Welcome's saved preferences (guide, motion, text size): the tutorial follows them."""
    d = read_json(hb_state() / "welcome" / "preferences.json", {}) or {}
    v = d.get(key) if isinstance(d, dict) else None
    return v if isinstance(v, str) else default


def motion_less() -> bool:
    """Less motion: an explicit HYPRBRO_MOTION, else Welcome's saved choice, else full."""
    m = os.environ.get("HYPRBRO_MOTION")
    if m in ("less", "full"):
        return m == "less"
    return welcome_pref("motion", "full") == "less"


def big_text() -> bool:
    return welcome_pref("text_size", "normal") == "big"


def plain_guide() -> bool:
    return welcome_pref("guide", "lilbro") == "plain"
