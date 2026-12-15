"""Paths and environment (charter: honor $HOME/XDG/HYPRBRO_* so everything runs against a throwaway HOME)."""
import os
import pwd
import re
import sys
from pathlib import Path

# The entry point supplies a logical root, including the release/current symlink.
# Resolving __file__ here would persist a prunable snapshot in deck.json.
ROOT = Path(os.environ.get("HYPRBRO_ROOT") or Path(__file__).absolute().parents[3])
LONGBOARD_DIR = ROOT / "longboard"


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


def published_path(value: str) -> str:
    """Use the active release pointer for an installed asset's durable address."""
    releases = (ROOT.parent if ROOT.parent.name == "release" else
                Path(os.environ.get("HYPRBRO_LIB") or home() / ".local/lib/hyprbro") / "release")
    path = Path(value)
    if path.is_relative_to(releases):
        parts = path.relative_to(releases).parts
        if parts and re.fullmatch(r"(?:tree-)?[0-9a-f]{12,64}", parts[0]) and (releases / "current").is_dir():
            return str(releases.joinpath("current", *parts[1:]))
    return value


def overrides_file() -> Path:
    return config_dir() / "deck-overrides.json"


def user_decks_dir() -> Path:
    return config_dir() / "decks"


def builtin_decks_dir() -> Path:
    return LONGBOARD_DIR / "decks"


def schema_file() -> Path:
    return LONGBOARD_DIR / "schema" / "deck.schema.json"


def fragments_dir() -> Path:
    """core: fragments go to $HYPRBRO_HYPR/hyprbro/<order>-<comp>.lua (HYPRBRO_HYPR = ~/.config/hypr)."""
    v = os.environ.get("HYPRBRO_HYPR")
    return (Path(v) if v else xdg("XDG_CONFIG_HOME", ".config") / "hypr") / "hyprbro"


def noctalia_config_dir() -> Path:
    """Noctalia reads $NOCTALIA_CONFIG_HOME/noctalia (a parent dir, like XDG_CONFIG_HOME), else XDG."""
    v = os.environ.get("NOCTALIA_CONFIG_HOME")
    return (Path(v) if v and os.path.isabs(v) else xdg("XDG_CONFIG_HOME", ".config")) / "noctalia"


def cache_dir() -> Path:
    return xdg("XDG_CACHE_HOME", ".cache") / "hyprbro" / "longboard"


def sandboxed() -> bool:
    """True when HOME is not the account's real home: never touch the live session then."""
    try:
        real = pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return True
    return os.path.realpath(str(home())) != os.path.realpath(real)


def live_allowed() -> bool:
    """May we talk to a running Hyprland/Noctalia? Off with HYPRBRO_NO_LIVE=1, off in a sandbox HOME
    unless HYPRBRO_HYPR_SIG explicitly targets an instance (nested test compositor)."""
    if os.environ.get("HYPRBRO_NO_LIVE") == "1":
        return False
    if sandboxed() and not os.environ.get("HYPRBRO_HYPR_SIG"):
        return False
    return True


def core(script: str, *args: str, timeout: float = 30):
    """Run a core/lib/hooks.sh helper (bro_reload_request, bro_installed …). None when core is missing."""
    import subprocess
    helper = ROOT / "core" / "lib" / "hooks.sh"
    if not helper.is_file():
        return None
    e = dict(os.environ, HYPRBRO_ROOT=str(ROOT), HYPRBRO_STATE=str(state_dir()), HYPRBRO_CONFIG=str(config_dir()))
    e.setdefault("HYPRBRO_COMPONENT", "longboard")
    try:
        return subprocess.run(["bash", "-c", '. "$HYPRBRO_ROOT/core/lib/hooks.sh"; ' + script, "bro", *args],
                              capture_output=True, text=True, env=e, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None


def installed(comp: str) -> bool:
    """core's registry; without core everything counts as installed."""
    r = core('bro_installed "$1"', comp)
    return True if r is None else r.returncode == 0


def write_if_changed(path: Path, text: str) -> bool:
    try:
        if path.read_text() == text:
            return False
    except OSError:
        pass
    atomic_write(path, text)
    return True


def bailed() -> bool:
    return (state_dir() / "bailed").exists()


def _test_fence(path):
    """Test fence: with HYPRBRO_NO_LIVE=1 or HYPRBRO_TEST_SANDBOX set, refuse writes under the real home
    unless the target also lies under HYPRBRO_TEST_SANDBOX."""
    import pwd
    import sys
    if os.environ.get("HYPRBRO_NO_LIVE") != "1" and not os.environ.get("HYPRBRO_TEST_SANDBOX"):
        return
    real = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
    target = os.path.realpath(str(path))

    def under(p, root):
        return p == root or p.startswith(root.rstrip(os.sep) + os.sep)

    sandbox = os.environ.get("HYPRBRO_TEST_SANDBOX", "")
    if not under(target, real) or (sandbox and under(target, os.path.realpath(sandbox))):
        return
    msg = f"hyprbro: test fence refused write to {path}"
    print(msg, file=sys.stderr)
    raise PermissionError(msg)


def atomic_write(path: Path, data: str | bytes, mode: int = 0o644) -> None:
    _test_fence(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp{os.getpid()}")
    with open(tmp, "wb") as f:
        f.write(data.encode() if isinstance(data, str) else data)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, path)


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
