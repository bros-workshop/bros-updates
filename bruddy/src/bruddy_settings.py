"""Little Bro’s settings and helpers for storing his local state."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core/lib"))
from product_names import DESKTOP_PET
from quick_args import Parser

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
        elif _key in ("talk", "bubble_style", "speaker_name", "body", "head", "costume", "hat", "more_skater", "getting_around", "wandering", "interactivity", "screen_awareness"):
            if _option["type"] == "toggle":
                VALUES[_key] = ("off", "on")
                DEFAULTS[_key] = "on" if _option["default"] else "off"
            else:
                DEFAULTS[_key] = _option["default"]
                VALUES[_key] = tuple(choice["value"] for choice in _option["choices"])

DEFAULTS["hat"] = "match"      # until somebody chooses, he wears it on the Decks that bring it


# What he does wherever he is, as soon as he is free: the name his desktop knows it by, and the words for it.
ACTS = {"stretch": ("stretch", "stretch"), "yoga": ("yoga", "do some yoga"),
        "pushups": ("push_ups", "do some push-ups"), "trick": ("magic_trick", "do a magic trick")}


def reply(action, chosen):
    """What the person should know when he can't do it as things are."""
    if flat_mark().exists():
        return f"{DESKTOP_PET} needs 3D graphics for that, and this PC is drawing him without them."
    if chosen["enabled"] == "off":
        return f"{DESKTOP_PET} is off. Say “turn {DESKTOP_PET} on” first."
    if chosen["motion"] == "reduced":
        return f"{DESKTOP_PET} is keeping still. Set his motion to normal first."
    if action == "trick" and not in_hat(chosen):
        return f"{DESKTOP_PET} needs his top hat for that. Say “give {DESKTOP_PET} a top hat”."


def paths():
    config = Path(os.getenv("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "hyprbro"
    state = Path(os.getenv("XDG_STATE_HOME", str(Path.home() / ".local/state"))) / "hyprbro"
    return Path(os.getenv("HYPRBRO_CONFIG", config)), Path(os.getenv("HYPRBRO_STATE", state))


def flat_mark():
    """Present while this PC draws him without 3D graphics. Studio then leaves out what can't show."""
    return paths()[1] / "bruddy-flat"


def note_drawing(renderer, known=None):
    """Keep the mark true. The programs that draw him for the person call this after a frame."""
    flat = True if renderer.failed else False if renderer.handle else known
    if flat != known:
        try:
            flat_mark().touch() if flat else flat_mark().unlink(missing_ok=True)
        except OSError:
            pass
    return flat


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


def in_hat(chosen):
    """Whether he has his top hat on, with the Deck that is on now."""
    from figure.costume import hat
    return hat(chosen["hat"], read(Path(os.getenv("HYPRBRO_DECK", paths()[1] / "deck.json"))))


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
    parser = Parser(prog=f"bro {DESKTOP_PET.lower()}")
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
    sub.add_parser("rally", help=f"play hacky sack with {DESKTOP_PET}")
    # Invitations. He takes one when he is standing or sitting on a clear window top.
    sub.add_parser("sack", help=f"ask {DESKTOP_PET} to play hacky sack")
    sub.add_parser("board", help=f"ask {DESKTOP_PET} to ride his longboard along the window top")
    sub.add_parser("nod", help=f"ask {DESKTOP_PET} for a nod")
    for name, words in ACTS.items():
        sub.add_parser(name, help=f"ask {DESKTOP_PET} to {words[1]}")
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    if args.action == "rally":
        if (not os.getenv("WAYLAND_DISPLAY") or not os.getenv("XDG_RUNTIME_DIR")
                or os.getenv("HYPRBRO_NO_LIVE") == "1" or os.getenv("HYPRBRO_DRY_RUN") == "1"):
            parser.error("Open Hacky sack from your desktop.")
        # Studio waits for its command. Release it as soon as the window opens.
        from select import select
        child = subprocess.Popen([sys.executable, "-IB", str(Path(__file__).with_name("rally_window.py"))],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 start_new_session=True, text=True)
        if not select([child.stdout], [], [], 8)[0]:
            child.terminate()
            parser.error("The game window took too long to open. Try again from Studio.")
        if child.stdout.readline().strip() != "ready":
            parser.error("Hacky sack could not open. Try again on an unlocked desktop outside a game.")
        return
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
        current["hat"] = "on" if in_hat(current) else "off"
        if getattr(args, "key", None):
            print(current[args.key])
        else:
            print(json.dumps({**current, "speaker_name": current["speaker_name"] == "on",
                              "screen_awareness": current["screen_awareness"] == "on",
                              "more_skater": current["more_skater"] == "on", "hat": current["hat"] == "on"}))
        return
    if args.action == "set" and args.key in ("screen_awareness", "more_skater", "speaker_name", "hat"):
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
            elif args.key in ("costume", "hat") and args.value not in ("none", "off") and flat_mark().exists():
                print(f"Saved. {DESKTOP_PET} needs 3D graphics to wear it, and this PC is drawing him without them.")
        else:
            runtime = Path(os.environ["XDG_RUNTIME_DIR"]) / "hyprbro"
            signature = os.getenv("HYPRLAND_INSTANCE_SIGNATURE", "")
            if not signature or "/" in signature:
                parser.error(f"{DESKTOP_PET} needs a running desktop")
            runtime.mkdir(mode=0o700, exist_ok=True)
            save(runtime / f"bruddy-action.{signature}", {"action": ACTS.get(args.action, (args.action,))[0]})
            if args.action in ACTS and (words := reply(args.action, settings(path))):
                print(words)
        # A normal config reload reconciles plugin paths through the crash and ABI gates.
        if toggle and was_on != (settings(path)["enabled"] == "on"):
            root = Path(__file__).resolve().parents[2]
            subprocess.run(["bash", "-c", '. "$HYPRBRO_ROOT/core/lib/hooks.sh" && bro_reload_request'],
                           env=dict(os.environ, HYPRBRO_ROOT=str(root), HYPRBRO_COMPONENT="bruddy"), check=True)
