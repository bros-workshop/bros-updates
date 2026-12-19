"""Shared defaults, validation, and storage for BrOS notice preferences."""

from contextlib import suppress
import fcntl
import json
import os
from pathlib import Path
import tempfile

POSITIONS = ("top-right", "top-left", "bottom-right", "bottom-left")
DURATION_MIN = 25
DURATION_MAX = 200
CLICK_MODES = ("open", "dismiss")
DEFAULTS = {"enabled": True, "position": "top-right", "duration": 100, "click": "open", "swipe": True}


def config_file():
    override = os.environ.get("HYPRBRO_CONFIG")
    xdg = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return (Path(override) if override else xdg / "hyprbro") / "notices.json"


def valid(key, value):
    if key in ("enabled", "swipe"):
        return type(value) is bool
    if key == "position":
        return value in POSITIONS
    if key == "click":
        return value in CLICK_MODES
    if key == "duration":
        return type(value) is int and DURATION_MIN <= value <= DURATION_MAX
    return False


def _read(path):
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"Notice settings must be a JSON object ({path})")
    return data


def load():
    try:
        stored = _read(config_file())
    except (OSError, ValueError):
        stored = {}
    return {key: stored[key] if valid(key, stored.get(key)) else default
            for key, default in DEFAULTS.items()}


class Conflict(ValueError):
    """Another writer changed the selected preference."""


_UNCHECKED = object()


def explicit(key):
    """Read the stored value strictly. None means the preference is absent."""
    if key not in DEFAULTS:
        raise ValueError(f"Unknown setting {key}")
    return _explicit(_read(config_file()), key)


def _explicit(stored, key):
    if key not in stored:
        return None
    if not valid(key, stored[key]):
        raise ValueError(f"Invalid stored value for {key}")
    return stored[key]


def save(key, value, *, expected=_UNCHECKED):
    """Pass expected=explicit(key) from the start of editing to guard a save."""
    if not valid(key, value):
        raise ValueError(f"Invalid value for {key}")
    _change({key: value}, expected)


def reset(key=None, *, expected=_UNCHECKED):
    """An optional expected value guards a single preference reset."""
    if key is not None and key not in DEFAULTS:
        raise ValueError(f"Unknown setting {key}")
    _change(dict.fromkeys(DEFAULTS if key is None else (key,)), expected)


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


def _change(changes, expected=_UNCHECKED):
    if expected is not _UNCHECKED:
        if len(changes) != 1:
            raise ValueError("A conditional change requires one preference")
        key = next(iter(changes))
        if expected is not None and not valid(key, expected):
            raise ValueError(f"Invalid expected value for {key}")
    path = config_file()
    _test_fence(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_fd = os.open(path.with_suffix(".lock"), os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(lock_fd, "rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        stored = _read(path)
        if expected is not _UNCHECKED and _explicit(stored, key) != expected:
            raise Conflict(f"Notice preference {key} changed")
        for key, value in changes.items():
            if value is None:
                stored.pop(key, None)
            else:
                stored[key] = value
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, prefix=".notices-", delete=False) as out:
            temp = Path(out.name)
            try:
                json.dump(stored, out, indent=2)
                out.write("\n")
                out.close()
                temp.replace(path)
            finally:
                with suppress(FileNotFoundError):
                    temp.unlink()
