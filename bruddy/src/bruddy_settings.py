"""The desktop pet's only persistent state is the person's choices."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core/lib"))
from product_names import DESKTOP_PET

DEFAULTS = {
    "enabled": "off",
    "height": "72",
    "idle_moments": "on",
    "motion": "normal",
}
VALUES = {
    "enabled": ("off", "on"),
    "height": ("64", "72", "80"),
    "idle_moments": ("off", "on"),
    "motion": ("normal", "reduced"),
}


def paths():
    config = Path(os.getenv("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "hyprbro"
    state = Path(os.getenv("XDG_STATE_HOME", str(Path.home() / ".local/state"))) / "hyprbro"
    return Path(os.getenv("HYPRBRO_CONFIG", config)), Path(os.getenv("HYPRBRO_STATE", state))


def read(path):
    try:
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def settings(path):
    raw = read(path)
    return {key: raw[key] if raw.get(key) in VALUES[key] else default for key, default in DEFAULTS.items()}


def save(path, values):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, prefix=".bruddy-", delete=False) as file:
        name = file.name
        try:
            json.dump(values, file)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
            os.replace(name, path)
        finally:
            Path(name).unlink(missing_ok=True)


def build_parser():
    parser = argparse.ArgumentParser(prog=f"bro {DESKTOP_PET.lower()}")
    sub = parser.add_subparsers(dest="action")
    get = sub.add_parser("get", help=f"see a {DESKTOP_PET} setting")
    get.add_argument("key", nargs="?", choices=VALUES)
    set_ = sub.add_parser("set", help=f"change a {DESKTOP_PET} setting")
    set_.add_argument("key", choices=VALUES)
    set_.add_argument("value")
    sub.add_parser("pick", help=f"pick up {DESKTOP_PET} for a moment")
    sub.add_parser("hide", help=f"hide {DESKTOP_PET} for this session")
    sub.add_parser("return", help=f"bring {DESKTOP_PET} back")
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    config, _ = paths()
    path = config / "bruddy.json"
    if args.action in (None, "get"):
        current = settings(path)
        print(current[args.key] if getattr(args, "key", None) else json.dumps(current))
        return
    if args.action == "set" and args.value not in VALUES[args.key]:
        parser.error(f"{args.key} accepts {', '.join(VALUES[args.key])}")
    config.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (config / ".bruddy.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        if args.action == "set":
            save(path, {**settings(path), args.key: args.value})
        else:
            runtime = Path(os.environ["XDG_RUNTIME_DIR"]) / "hyprbro"
            signature = os.getenv("HYPRLAND_INSTANCE_SIGNATURE", "")
            if not signature or "/" in signature:
                parser.error(f"{DESKTOP_PET} needs a running desktop")
            runtime.mkdir(mode=0o700, exist_ok=True)
            save(runtime / f"bruddy-action.{signature}", {"action": args.action})
