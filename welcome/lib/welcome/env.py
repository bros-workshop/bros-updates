"""Paths and environment for Welcome. Stdlib only.

Every path honors HOME / XDG / HYPRBRO_* so tests run against a throwaway HOME. Writes are refused when the XDG
dirs or HYPRBRO_STATE lie outside $HOME, unless HYPRBRO_IN_JAIL or
HYPRBRO_ALLOW_SPLIT_HOME=1."""
from __future__ import annotations

import functools
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve()
WELCOME_DIR = HERE.parents[2]                     # <root>/welcome
ROOT = Path(os.environ.get("HYPRBRO_ROOT") or WELCOME_DIR.parent)
DATA = WELCOME_DIR / "data"
UI = WELCOME_DIR / "ui"
ASSETS = WELCOME_DIR / "assets"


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


def hb_lib() -> Path:
    return Path(os.environ.get("HYPRBRO_LIB") or home() / ".local/lib/hyprbro")


def deck_file() -> Path:
    return Path(os.environ.get("HYPRBRO_DECK") or hb_state() / "deck.json")


def rig_file() -> Path:
    return Path(os.environ.get("HYPRBRO_RIG") or hb_config() / "rig.json")


def overrides_file() -> Path:
    return hb_config() / "deck-overrides.json"


def shelf_file() -> Path:
    return hb_config() / "topshelf.json"


def wstate() -> Path:
    """Welcome's own state dir: progress, journal, apps queue, logs."""
    return hb_state() / "welcome"


def customize_dirs() -> list[Path]:
    """Where HyprBro Customize pages live: the installed ones first, then the sources in the tree."""
    component_pages = sorted(path for path in ROOT.glob("*/customize")
                             if (path.parent / "component.json").is_file())
    return [data_home() / "hyprbro" / "customize",
            *component_pages,
            ROOT / "topshelf" / "plugin" / "assets" / "customize",
            DATA / "pages"]


def bro() -> str:
    """The `bro` Welcome runs: WELCOME_BRO (tests), else the dispatcher of the tree Welcome itself runs from
    (a release or a checkout under `bro dev`), else `bro` on PATH."""
    b = os.environ.get("WELCOME_BRO")
    if b:
        return b
    cand = ROOT / "bin" / "bro"
    if cand.exists():
        return str(cand)
    return "bro"


def sane() -> tuple[bool, str]:
    """Every place Welcome may write must be under $HOME (see module doc)."""
    if os.environ.get("HYPRBRO_IN_JAIL") or os.environ.get("HYPRBRO_ALLOW_SPLIT_HOME") == "1":
        return True, ""
    h = str(home().resolve()) + "/"
    for var in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "HYPRBRO_CONFIG", "HYPRBRO_STATE"):
        v = os.environ.get(var)
        if v and not (str(Path(v).resolve()) + "/").startswith(h):
            return False, f"{var}={v} is outside HOME={home()}"
    return True, ""


def live_allowed() -> bool:
    """May Welcome talk to a running Hyprland? Never with HYPRBRO_NO_LIVE=1; in a test HOME only when
    HYPRBRO_HYPR_SIG names the (nested) instance to target (core's rule, env.live_allowed)."""
    if os.environ.get("HYPRBRO_NO_LIVE") == "1":
        return False
    if os.environ.get("HYPRBRO_HYPR_SIG"):
        return True
    return bool(os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")) and not os.environ.get("HYPRBRO_TEST")


def hypr_sig() -> str:
    return os.environ.get("HYPRBRO_HYPR_SIG") or os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")


def read_json(path: Path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def write_json(path: Path, obj) -> None:
    ok, why = sane()
    if not ok:
        raise PermissionError(f"welcome: refusing to write ({why})")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def rig() -> dict:
    return read_json(rig_file(), {}) or {}


def rig_get(dotted: str, default=None):
    cur = rig()
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


@functools.cache
def windows_here() -> bool:
    """Does this PC still have its Windows? Move In knows (installer/migrate/move_in_offer.py)."""
    look = ROOT / "installer/migrate/move_in_offer.py"
    return look.is_file() and subprocess.run([sys.executable, "-IB", str(look), "here"], capture_output=True).returncode == 0


def send_level() -> str:
    st = read_json(hb_state() / "send.json", {}) or {}
    lv = (st.get("components") or {}).get("welcome") or st.get("level")
    if not lv:
        try:
            lv = (hb_state() / "send").read_text().strip()
        except OSError:
            lv = ""
    return lv or os.environ.get("HYPRBRO_SEND") or "full-send"


def bailed() -> bool:
    return (hb_state() / "bailed").exists()


def palette() -> dict:
    d = read_json(deck_file(), {}) or {}
    pal = d.get("palette") or {}
    base = {"bg": "#0b0d12", "surface": "#161a22", "fg": "#e8ecf4", "muted": "#8b93a7", "accent": "#38d9de",
            "accent2": "#b669ff", "good": "#45da72", "warn": "#ffdf44", "bad": "#ff4545",
            "rainbow": ["#ff4545", "#ff922b", "#ffdf44", "#45da72", "#38d9de", "#5185ff", "#b669ff"]}
    base.update({k: v for k, v in pal.items() if k in base})
    return base
