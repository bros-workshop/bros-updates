"""Pass Qoopa's last chosen image to Halfpipe at session startup."""
import os
from pathlib import Path
import tomllib

state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
try:
    with (state / "noctalia/settings.toml").open("rb") as stream:
        wallpaper = tomllib.load(stream).get("wallpaper", {})
    for key in ("last", "default"):
        value = wallpaper.get(key, {}).get("path")
        if isinstance(value, str) and value.isprintable():
            path = Path(value)
            if path.is_absolute() and path.is_file() and os.access(path, os.R_OK):
                print(path)
                break
except (OSError, ValueError, AttributeError):
    pass  # Halfpipe also handles absent, stale and undecodable images.
