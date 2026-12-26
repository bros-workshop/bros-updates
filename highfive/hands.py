"""High Five's switches: a palm that stops Big Bro, and the mode that turns the cube by hand. Both start off."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HOME = Path.home()
UNIT = "bros-highfive.service"
# Centimeters a hand swipes for one side of the cube.
REACH = {"short": 15, "medium": 18, "long": 23}
DEFAULTS = {"stop": False, "reach": "medium"}
SUBS = ["on", "off", "get", "set", "unset"]   # read by `bro lingo check`
USAGE = "usage: bro highfive [on | off | get | set stop on|off | set reach short|medium|long | unset [stop | reach]]"
MISSING = "High Five isn’t on this PC yet."


def path():
    config = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config")
    return Path(os.environ.get("HYPRBRO_CONFIG") or config / "hyprbro") / "highfive.json"


def runtime():
    return Path(os.environ.get("XDG_RUNTIME_DIR") or "/nowhere")


def read():
    try:
        saved = json.loads(path().read_text())
    except (OSError, ValueError):
        saved = {}
    saved = saved if isinstance(saved, dict) else {}
    return {"stop": saved.get("stop") is True, "reach": saved["reach"] if saved.get("reach") in REACH else DEFAULTS["reach"]}


def save(key, value):
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    folder = os.open(target.parent, os.O_RDONLY)
    try:
        fcntl.flock(folder, fcntl.LOCK_EX)
        data = {k: v for k, v in (read() | {key: value}).items() if v != DEFAULTS[k]}
        with tempfile.NamedTemporaryFile("w", dir=target.parent, delete=False) as new:
            json.dump(data, new)
        os.replace(new.name, target)
    finally:
        os.close(folder)


def helper():
    """The program and its two networks, or None while a part is missing."""
    folder = Path(os.environ.get("HYPRBRO_LIB") or HOME / ".local/lib/hyprbro") / "highfive"
    whole = all((folder / name).is_file() for name in ("highfive", "palm.net", "marks.net"))
    return folder / "highfive" if whole else None


def live():
    return not (os.getenv("HYPRBRO_TEST_JAIL") or os.getenv("HYPRBRO_NO_LIVE") == "1" or os.getenv("HYPRBRO_NO_SYSTEMCTL") == "1"
                or os.getenv("HYPRBRO_DRY_RUN") == "1")


def systemctl(*words):
    return subprocess.run(["systemctl", "--user", *words], capture_output=True, text=True, timeout=12)


def turning():
    return live() and systemctl("is-active", UNIT).stdout.strip() == "active"


def cube():
    """Why the cube can't be turned by hand, or nothing. Asked before the camera opens."""
    try:
        said = subprocess.run(["hyprctl", "kickflip", "hand", "cancel"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        said = ""
    if said.startswith("no: the cube is off"):
        return "The cube is off, so there is nothing to turn. Turn on Kickflip first."
    return "" if said.startswith(("no:", "ok")) else "This desktop can’t turn the cube by hand yet. Update BrOS, then restart the PC."


def turn(on):
    """Hand mode for the cube. Starting waits until the camera is on, so what it says is what happened."""
    if not on:
        close()
        return "Hand mode is off."
    if not helper():
        sys.exit(MISSING)
    if not live():
        sys.exit("No desktop here.")
    if turning():
        return "Hand mode is already on."
    if why := cube():
        sys.exit(why)
    if systemctl("start", UNIT).returncode:
        said = systemctl("show", "--property=StatusText", "--value", UNIT).stdout.strip()
        sys.exit(said.removeprefix("off ") or "Hand mode did not start.")
    return "Hand mode is on. Swipe your open hand sideways. It ends after a minute without a hand."


def close():
    """Every camera helper lets go, whoever started it."""
    try:
        (runtime() / "bro-hands-off").write_text("1")
    except OSError:
        pass
    if live():
        systemctl("stop", UNIT)


def switch(word):
    if word not in ("on", "off", "true", "false"):
        sys.exit(USAGE)
    return word in ("on", "true")


def main(args):
    match args:
        case ["on" | "off" as word]:
            print(turn(word == "on"))
        case ["set", "cube", word]:
            print(turn(switch(word)))
        case ["unset", "cube"]:
            print(turn(False))
        case []:
            now = read()
            print("The cube:", "hand mode is on" if turning() else "hand mode is off")
            print("Big Bro:", "an open palm stops him while he talks" if now["stop"] else "a palm does nothing")
            print("One side of the cube:", now["reach"], f"({REACH[now['reach']]} cm)")
        case ["get"]:
            print(json.dumps(read() | {"cube": turning(), "ready": helper() is not None}))
        case ["get", "cube"]:
            print(json.dumps(turning()))
        case ["get", ("stop" | "reach") as key]:
            print(json.dumps(read()[key]))
        case ["set", "stop", word]:
            on = switch(word)
            if on and not helper():
                sys.exit(MISSING)
            save("stop", on)
            if not on:
                close()
        case ["set", "reach", word] if word in REACH:
            save("reach", word)
        case ["unset", ("stop" | "reach") as key]:
            save(key, DEFAULTS[key])
        case ["unset"]:
            for key, value in DEFAULTS.items():
                save(key, value)
            close()
        case ["--serve"]:  # for the service
            tool = helper()
            if not tool:
                sys.exit(MISSING)
            os.execv(tool, [tool, "turn", "--models", str(tool.parent), "--reach", str(REACH[read()["reach"]])])
        case _:
            sys.exit(USAGE)


if __name__ == "__main__":
    main(sys.argv[1:])
