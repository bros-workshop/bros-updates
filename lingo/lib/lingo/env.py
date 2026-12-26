"""Paths, resolved exactly like core/lib/hooks.sh does (HYPRBRO_* first, then XDG, then ~)."""
import os
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent          # lingo/lib/lingo
LINGO = HERE.parent.parent                      # lingo/


sys.path.insert(0, str(HERE.parents[2] / "core/lib"))
import product_names as products


one_command = False  # this process answers one command and closes, so what it has read stays true


def _stable(root: Path) -> Path:
    """Persist the active release pointer instead of a prunable snapshot."""
    current = root.parent / "current"
    if (root.parent.name == "release" and re.fullmatch(r"(?:tree-)?[0-9a-f]{12,64}", root.name)
            and current.is_dir()):
        return current
    return root


requested = Path(os.environ.get("HYPRBRO_ROOT") or LINGO.parent).absolute()
STABLE_ROOT = _stable(requested)
STABLE_LINGO = STABLE_ROOT / "lingo"
staging = all(os.environ.get(key) == "1" for key in ("HYPRBRO_STAGED_UPDATE", "HYPRBRO_INSTALL_LOCKED"))
ROOT = requested if staging else STABLE_ROOT
LINGO = ROOT / "lingo" if (ROOT / "lingo" / "lib" / "lingo").is_dir() else LINGO


def _xdg(var: str, default: str) -> Path:
    v = os.environ.get(var, "")
    return Path(v) if v.startswith("/") else Path.home() / default


def home() -> Path:
    return Path.home()


def config_home() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config")


def state_home() -> Path:
    return _xdg("XDG_STATE_HOME", ".local/state")


def cache_home() -> Path:
    return _xdg("XDG_CACHE_HOME", ".cache")


def data_home() -> Path:
    return _xdg("XDG_DATA_HOME", ".local/share")


def config_dir() -> Path:
    return Path(os.environ.get("HYPRBRO_CONFIG") or config_home() / "hyprbro")


def state_dir() -> Path:
    return Path(os.environ.get("HYPRBRO_STATE") or state_home() / "hyprbro")


def windows_offered() -> bool:
    """Read Peace Out’s session hint only. Absence means no suggestion, never permission."""
    runtime = os.environ.get("HYPRBRO_RUNTIME", "")
    if not runtime.startswith("/"):
        xdg = os.environ.get("XDG_RUNTIME_DIR", "")
        if not xdg.startswith("/"):
            return False
        runtime = xdg + "/hyprbro"
    return (Path(runtime) / "peace-windows").is_file()


def lib_dir() -> Path:
    return Path(os.environ.get("HYPRBRO_LIB") or home() / ".local/lib/hyprbro")


def hypr_dir() -> Path:
    return Path(os.environ.get("HYPRBRO_HYPR") or config_home() / "hypr")


def rig_file() -> Path:
    return Path(os.environ.get("HYPRBRO_RIG") or config_dir() / "rig.json")


def deck_file() -> Path:
    return Path(os.environ.get("HYPRBRO_DECK") or state_dir() / "deck.json")


def lingo_cache() -> Path:
    return cache_home() / "hyprbro" / "lingo"


def lingo_state() -> Path:
    return state_dir() / "lingo"


def lingo_config() -> Path:
    return config_dir() / "lingo"


def expand(p: str) -> str:
    """Expand ~, $HYPRBRO_* and $XDG_* in a catalog path, with HyprBro's defaults (not the raw env)."""
    table = {
        "HYPRBRO_ROOT": str(ROOT), "HYPRBRO_CONFIG": str(config_dir()), "HYPRBRO_STATE": str(state_dir()),
        "HYPRBRO_LIB": str(lib_dir()), "HYPRBRO_HYPR": str(hypr_dir()), "HYPRBRO_RIG": str(rig_file()),
        "HYPRBRO_DECK": str(deck_file()), "XDG_CONFIG_HOME": str(config_home()),
        "XDG_STATE_HOME": str(state_home()), "XDG_CACHE_HOME": str(cache_home()),
        "XDG_DATA_HOME": str(data_home()), "HOME": str(home()),
    }
    out = p
    for k in sorted(table, key=len, reverse=True):
        out = out.replace("${%s}" % k, table[k]).replace("$" + k, table[k])
    if out.startswith("~/") or out == "~":
        out = str(home()) + out[1:]
    return out


def tilde(p) -> str:
    """Show a path the way a human types it."""
    s, h = str(p), str(home())
    if s == h:
        return "~"
    return "~" + s[len(h):] if s.startswith(h + "/") else s


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".lingo-new.%d" % os.getpid())
    tmp.write_text(text)
    os.replace(tmp, path)


def env_sane() -> tuple[bool, str]:
    """Same rule as core's bro_env_sane: every place we may write lies under $HOME."""
    if os.environ.get("HYPRBRO_IN_JAIL") or os.environ.get("HYPRBRO_ALLOW_SPLIT_HOME") == "1":
        return True, ""
    h = os.path.realpath(str(home()))
    bad = []
    for v in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "HYPRBRO_CONFIG",
              "HYPRBRO_STATE", "HYPRBRO_LIB", "HYPRBRO_HYPR"):
        val = os.environ.get(v)
        if not val:
            continue
        r = os.path.realpath(val)
        if r != h and not r.startswith(h + "/"):
            bad.append(f"{v}={val}")
    return (not bad), " ".join(bad)
