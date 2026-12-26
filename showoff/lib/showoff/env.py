"""Paths and read-only facts about the session (motion preference, Send level, Bail). Show Off never writes settings."""

import json
import os
from pathlib import Path

COMP_DIR = Path(__file__).resolve().parents[2]            # <root>/showoff
ROOT = Path(os.environ.get("HYPRBRO_ROOT") or COMP_DIR.parent)


def home() -> Path:
    return Path(os.environ.get("HOME") or os.path.expanduser("~"))


def xdg(var: str, fallback: str) -> Path:
    v = os.environ.get(var, "")
    return Path(v) if v.startswith("/") else home() / fallback


def state_dir() -> Path:
    v = os.environ.get("HYPRBRO_STATE", "")
    return Path(v) if v.startswith("/") else xdg("XDG_STATE_HOME", ".local/state") / "hyprbro"


def lib_dir() -> Path:
    v = os.environ.get("HYPRBRO_LIB", "")
    return Path(v) if v.startswith("/") else home() / ".local/lib/hyprbro"


def cache_dir() -> Path:
    """The stage's own home (font/shader caches survive between shows, so the second show starts fast)."""
    return xdg("XDG_CACHE_HOME", ".cache") / "hyprbro" / "showoff"


def runtime_dir() -> Path:
    v = os.environ.get("XDG_RUNTIME_DIR", "")
    return Path(v) if v.startswith("/") else Path("/tmp")


def run_file() -> Path:
    """`bro show off` while a show runs: {pid, stage_pid, player_pid, started}. player_pid is the process that
    plays the music, or null in a show without sound. Removed when the show ends."""
    return runtime_dir() / "hyprbro-showoff.json"


INSTALLER_PREFS = Path("/var/lib/bros-install/welcome-preferences.json")


def less_motion() -> tuple[bool, str]:
    """(less?, where it came from). Same sources and order as LongBoard's optin.less_motion(), plus the
    desktop-wide GTK animation switch as the last word when nothing HyprBro-specific is set."""
    v = os.environ.get("HYPRBRO_MOTION")
    if v in ("less", "full"):
        return v == "less", "HYPRBRO_MOTION"
    welcome = state_dir() / "welcome"
    for f in (welcome / "preferences.json", welcome / "state.json", INSTALLER_PREFS):
        try:
            m = json.loads(f.read_text()).get("motion")
        except (OSError, ValueError, AttributeError):
            continue
        if m in ("less", "full"):
            return m == "less", str(f)
    gtk = xdg("XDG_CONFIG_HOME", ".config") / "gtk-4.0" / "settings.ini"
    try:
        for line in gtk.read_text().splitlines():
            k, _, val = line.partition("=")
            if k.strip() == "gtk-enable-animations" and val.strip().lower() in ("false", "0"):
                return True, str(gtk)
    except OSError:
        pass
    return False, "default"


def send_level() -> str:
    v = os.environ.get("HYPRBRO_SEND", "")
    if v in ("full-send", "chill", "locked-in"):
        return v
    try:
        v = (state_dir() / "send").read_text().strip()
    except OSError:
        v = ""
    return v if v in ("full-send", "chill", "locked-in") else "full-send"


def bailed() -> bool:
    return (state_dir() / "bailed").exists()


def rig() -> dict:
    p = os.environ.get("HYPRBRO_RIG") or str(xdg("XDG_CONFIG_HOME", ".config") / "hyprbro" / "rig.json")
    try:
        d = json.loads(Path(p).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def tier() -> str:
    t = rig().get("tier")
    return t if isinstance(t, str) and t else "solid"
