"""Paths and environment rules (HOME/XDG honored; never write outside HOME unless jailed)."""
import json
import os
import tempfile
from pathlib import Path


def home() -> Path:
    return Path(os.environ.get("HOME") or os.path.expanduser("~"))


def real_home() -> Path:
    """The account's home from the password database (HOME may be a test sandbox). Read-only uses."""
    import pwd
    try:
        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        return home()


def _xdg(var: str, fallback: str) -> Path:
    v = os.environ.get(var, "")
    return Path(v) if v.startswith("/") else home() / fallback


def config_dir() -> Path:
    v = os.environ.get("HYPRBRO_CONFIG")
    return Path(v) if v else _xdg("XDG_CONFIG_HOME", ".config") / "hyprbro"


def state_dir() -> Path:
    v = os.environ.get("HYPRBRO_STATE")
    return Path(v) if v else _xdg("XDG_STATE_HOME", ".local/state") / "hyprbro"


def cache_dir() -> Path:
    return _xdg("XDG_CACHE_HOME", ".cache") / "hyprbro" / "lift"


def lib_dir() -> Path:
    v = os.environ.get("HYPRBRO_LIB")
    return Path(v) if v else home() / ".local/lib/hyprbro"


def rig_file() -> Path:
    v = os.environ.get("HYPRBRO_RIG")
    return Path(v) if v else config_dir() / "rig.json"


def repo_root() -> Path:
    v = os.environ.get("HYPRBRO_ROOT")
    if v:
        return Path(v)
    return Path(__file__).resolve().parents[3]


def lift_dir() -> Path:
    return repo_root() / "lift"


def gains_file() -> Path:
    return state_dir() / "gains.json"


def runs_dir() -> Path:
    return state_dir() / "lift"


def restore_file() -> Path:
    return runs_dir() / "restore.json"


def runtime_dir() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")


def env_problems() -> list[str]:
    """Places we may write must be under HOME (CHARTER incident 2026-11-25)."""
    if os.environ.get("HYPRBRO_IN_JAIL") or os.environ.get("HYPRBRO_ALLOW_SPLIT_HOME") == "1":
        return []
    h = str(home()).rstrip("/")
    bad = []
    for v in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME",
              "HYPRBRO_CONFIG", "HYPRBRO_STATE", "HYPRBRO_LIB"):
        val = os.environ.get(v, "")
        if val and not (val == h or val.startswith(h + "/")):
            bad.append(f"{v}={val}")
    return bad


def require_sane_env(who: str = "bro lift") -> None:
    bad = env_problems()
    if bad:
        raise SystemExit(f"{who}: refusing to write: not under HOME={home()}: {' '.join(bad)}\n"
                         "  Set HOME and all four XDG_* dirs to the same place (env -i ...), or unset them.")


def atomic_write(path: Path, data: str, mode: int = 0o644, *, durable=False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w") as f:
            f.write(data)
            os.fchmod(f.fileno(), mode)
            if durable:
                f.flush()
                os.fsync(f.fileno())
        os.replace(tmp, path)
        if durable:
            d = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(d)
            finally:
                os.close(d)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_json(path: Path, obj, *, durable=False) -> None:
    atomic_write(path, json.dumps(obj, indent=1, sort_keys=False) + "\n", durable=durable)


def read_json(path: Path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default
