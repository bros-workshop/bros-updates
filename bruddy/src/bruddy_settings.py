"""The desktop pet's only persistent state is the person's choices."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core/lib"))
from product_names import DESKTOP_PET

DEFAULTS = {
    "enabled": "off",
    "idle_moments": "on",
    "motion": "normal",
    "games": "yield",
    "bro_jokes": "off",
}
VALUES = {
    "enabled": ("off", "on"),
    "idle_moments": ("off", "on"),
    "motion": ("normal", "reduced"),
    "games": ("yield", "show"),
    "bro_jokes": ("off", "on"),
}


# The appearance and travel choices and their defaults come from the same page as Studio and Lingo.
_page = Path(__file__).resolve().parents[1] / "customize/bruddy.json"
for _section in json.loads(_page.read_text())["sections"]:
    for _option in _section["options"]:
        _key = _option["key"]
        if _key in ("build", "height"):
            DEFAULTS[_key] = _option["default"]
            VALUES[_key] = range(_option["min"], _option["max"] + 1, _option["step"])
            if _key == "build":
                BUILD_NAMES = _option["value_aliases"]
        elif _key in ("talk", "bubble_style", "speaker_name", "body", "head", "more_skater", "getting_around", "wandering", "interactivity", "screen_awareness"):
            if _option["type"] == "toggle":
                VALUES[_key] = ("off", "on")
                DEFAULTS[_key] = "on" if _option["default"] else "off"
            else:
                DEFAULTS[_key] = _option["default"]
                VALUES[_key] = tuple(choice["value"] for choice in _option["choices"])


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
    # Older releases saved the height tile as a string.
    if isinstance(raw.get("height"), str) and raw["height"] in ("64", "72", "80"):
        raw["height"] = int(raw["height"])
    if type(raw.get("height")) is not int:
        raw.pop("height", None)
    if type(raw.get("build")) is not int:
        raw.pop("build", None)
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
    sub.add_parser("unset", help="restore a default").add_argument("key", choices=VALUES)
    set_ = sub.add_parser("set", help=f"change a {DESKTOP_PET} setting")
    set_.add_argument("key", choices=VALUES)
    set_.add_argument("value")
    sub.add_parser("pick", help=f"pick up {DESKTOP_PET} for a moment")
    sub.add_parser("hide", help=f"hide {DESKTOP_PET} for this session")
    sub.add_parser("return", help=f"bring {DESKTOP_PET} back")
    sub.add_parser("camp", help="start a plugin-free visit to the focused T3 Code window")
    # Invitations. He takes one when he is standing or sitting on a clear window top.
    sub.add_parser("sack", help=f"ask {DESKTOP_PET} to play hacky sack")
    sub.add_parser("board", help=f"ask {DESKTOP_PET} to ride his longboard along the window top")
    sub.add_parser("nod", help=f"ask {DESKTOP_PET} for a nod")
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    if args.action == "camp":
        os.execv(sys.executable, [sys.executable, "-IB", str(Path(__file__).with_name("desktop.py")), "--camp-here"])
    if args.action is None and sys.stdout.isatty():
        root = Path(__file__).resolve().parents[2]
        desktop = os.getenv("WAYLAND_DISPLAY") and (root / "studio/bin/bro-studio").is_file()
        os.execv(root / "bin/bro", ["bro", *(("studio", "bruddy") if desktop else ("list", "desktop-pet"))])
    config, _ = paths()
    path = config / "bruddy.json"
    if args.action in (None, "get"):
        current = settings(path)
        if getattr(args, "key", None):
            print(current[args.key])
        else:
            print(json.dumps({**current, "speaker_name": current["speaker_name"] == "on",
                              "screen_awareness": current["screen_awareness"] == "on",
                              "more_skater": current["more_skater"] == "on"}))
        return
    if args.action == "set" and args.key in ("screen_awareness", "more_skater", "speaker_name"):
        args.value = {"true": "on", "false": "off"}.get(args.value, args.value)
    delta = 0
    if args.action == "set" and args.key in ("build", "height"):
        steps = {"thinner": -25, "chunkier": 25} if args.key == "build" else {"smaller": -8, "bigger": 8}
        delta = steps.get(args.value, 0)
        if not delta:
            limits = VALUES[args.key]
            try:
                args.value = int(BUILD_NAMES.get(args.value, args.value) if args.key == "build" else args.value)
            except ValueError:
                args.value = None
            if args.value not in limits:
                parser.error(f"{args.key} accepts a whole number from {limits.start} to {limits[-1]}")
    elif args.action == "set" and args.value not in VALUES[args.key]:
        parser.error(f"{args.key} accepts {', '.join(VALUES[args.key])}")
    config.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (config / ".bruddy.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        toggle = getattr(args, "key", None) == "enabled"
        was_on = toggle and settings(path)["enabled"] == "on"
        if args.action == "unset":
            values = read(path)
            values.pop(args.key, None)
            save(path, values)
        elif args.action == "set":
            if delta:
                # Read after locking so repeated voice changes accumulate.
                limits = VALUES[args.key]
                args.value = max(limits.start, min(limits[-1], settings(path)[args.key] + delta))
            values = {**read(path), args.key: args.value}
            save(path, values)
            if args.key == "enabled" and args.value == "on":
                if settings(path)["interactivity"] == "edges":
                    print(f"{DESKTOP_PET} will keep to the bar and window edges. Choose how much he explores in Studio.")
                else:
                    print(f"{DESKTOP_PET} finds a quiet spot inside your window and reacts to what is around him.")
        else:
            runtime = Path(os.environ["XDG_RUNTIME_DIR"]) / "hyprbro"
            signature = os.getenv("HYPRLAND_INSTANCE_SIGNATURE", "")
            if not signature or "/" in signature:
                parser.error(f"{DESKTOP_PET} needs a running desktop")
            runtime.mkdir(mode=0o700, exist_ok=True)
            save(runtime / f"bruddy-action.{signature}", {"action": args.action})
        # A normal config reload reconciles plugin paths through the crash and ABI gates.
        if toggle and was_on != (settings(path)["enabled"] == "on"):
            root = Path(__file__).resolve().parents[2]
            subprocess.run(["bash", "-c", '. "$HYPRBRO_ROOT/core/lib/hooks.sh" && bro_reload_request'],
                           env=dict(os.environ, HYPRBRO_ROOT=str(root), HYPRBRO_COMPONENT="bruddy"), check=True)
