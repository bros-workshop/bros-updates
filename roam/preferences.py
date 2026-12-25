"""Roaming preferences shared by the daemon, CLI and Customize."""
import json
import os
from pathlib import Path

CONFIG = Path(os.environ.get("HYPRBRO_CONFIG", Path.home() / ".config/hyprbro")) / "roam.toml"
DEFAULT = dict(margin=17, cooldown=180, bands="higher")


def check(cfg):
    for key, low, high in (("margin", 8, 60), ("cooldown", 30, 3600)):
        if type(cfg[key]) != int or not low <= cfg[key] <= high:
            raise ValueError(f"{key} must be between {low} and {high}.")
    if cfg["bands"] not in ("higher", "signal") or cfg.keys() != DEFAULT.keys():
        raise ValueError("Use higher or signal for bands and only documented settings.")
    return cfg


def config():
    if not CONFIG.exists():
        return check(DEFAULT)
    import tomllib  # The watcher stays open all day, and most people have no file.
    return check(DEFAULT | tomllib.loads(CONFIG.read_text()))


if __name__ == "__main__":
    print(json.dumps({"roam": config()}))
