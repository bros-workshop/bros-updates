"""Paths/env for Send (same rules as the rest of HyprBro: honor $HOME, XDG, HYPRBRO_*)."""
import os
import pwd
import sys
from pathlib import Path

SEND_DIR = Path(__file__).resolve().parents[2]            # <root>/send
ROOT = Path(os.environ.get("HYPRBRO_ROOT") or SEND_DIR.parent)
LEVELS = ("full-send", "chill", "locked-in")


def home() -> Path:
    return Path(os.environ.get("HOME") or pwd.getpwuid(os.getuid()).pw_dir)


def xdg(var: str, fallback: str) -> Path:
    v = os.environ.get(var)
    return Path(v) if v and os.path.isabs(v) else home() / fallback


def config_dir() -> Path:
    v = os.environ.get("HYPRBRO_CONFIG")
    return Path(v) if v else xdg("XDG_CONFIG_HOME", ".config") / "hyprbro"


def state_dir() -> Path:
    v = os.environ.get("HYPRBRO_STATE")
    return Path(v) if v else xdg("XDG_STATE_HOME", ".local/state") / "hyprbro"


def deck_file() -> Path:
    v = os.environ.get("HYPRBRO_DECK")
    return Path(v) if v else state_dir() / "deck.json"


def fragments_dir() -> Path:
    v = os.environ.get("HYPRBRO_HYPR")
    return (Path(v) if v else xdg("XDG_CONFIG_HOME", ".config") / "hypr") / "hyprbro"


def runtime_dir() -> Path:
    v = os.environ.get("XDG_RUNTIME_DIR")
    return Path(v) if v else Path(f"/run/user/{os.getuid()}")


def sandboxed() -> bool:
    try:
        real = pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return True
    return os.path.realpath(str(home())) != os.path.realpath(real)


def live_allowed() -> bool:
    if os.environ.get("HYPRBRO_NO_LIVE") == "1":
        return False
    if sandboxed() and not os.environ.get("HYPRBRO_HYPR_SIG"):
        return False
    return True


def bailed() -> bool:
    return (state_dir() / "bailed").exists()


def atomic_write(path: Path, data: str | bytes, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp{os.getpid()}")
    with open(tmp, "wb") as f:
        f.write(data.encode() if isinstance(data, str) else data)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def core(script: str, *args: str, timeout: float = 30):
    """Run a core/lib/hooks.sh helper. None when core is missing."""
    import subprocess
    helper = ROOT / "core" / "lib" / "hooks.sh"
    if not helper.is_file():
        return None
    e = dict(os.environ, HYPRBRO_ROOT=str(ROOT), HYPRBRO_STATE=str(state_dir()), HYPRBRO_CONFIG=str(config_dir()))
    e.setdefault("HYPRBRO_COMPONENT", "send")
    try:
        return subprocess.run(["bash", "-c", '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; ' + script, "bro", *args],
                              capture_output=True, text=True, env=e, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None


def longboard_lib() -> Path | None:
    """Send reuses LongBoard's deck defaults and animation presets when LongBoard is installed."""
    p = ROOT / "longboard" / "lib"
    if (p / "longboard" / "hypr.py").is_file():
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))
        return p
    return None


SPLIT_VARS = ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "HYPRBRO_CONFIG",
              "HYPRBRO_STATE", "HYPRBRO_LIB", "HYPRBRO_HYPR", "NOCTALIA_CONFIG_HOME", "NOCTALIA_STATE_HOME")


def env_problems() -> list[str]:
    """Same rule as core's bro_env_sane: every XDG/HYPRBRO dir must live under $HOME, otherwise a
    half-sandboxed test (HOME=/sandbox, XDG_CONFIG_HOME=/home/you/.config) writes somebody's real config
    (CHARTER incident 2026-11-25). Exempt: HYPRBRO_IN_JAIL (core's dry-run jail), HYPRBRO_ALLOW_SPLIT_HOME=1."""
    if os.environ.get("HYPRBRO_IN_JAIL") or os.environ.get("HYPRBRO_ALLOW_SPLIT_HOME") == "1":
        return []
    h = os.path.realpath(str(home()))
    bad = []
    for v in SPLIT_VARS:
        val = os.environ.get(v)
        if not val:
            continue
        r = os.path.realpath(val)
        if r != h and not r.startswith(h + os.sep):
            bad.append(f"{v}={val}")
    return bad


def require_sane_env(who: str) -> None:
    bad = env_problems()
    if bad:
        print(f"{who}: refusing to write: not under HOME={home()}: {' '.join(bad)}\n"
              f"  Set HOME and all four XDG_* dirs to the same place (or unset them), or "
              f"HYPRBRO_ALLOW_SPLIT_HOME=1 if this really is what you want.", file=sys.stderr)
        raise SystemExit(3)
