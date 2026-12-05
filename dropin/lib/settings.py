"""Read and apply the settings on the Boot page."""
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from dropin_common import ALL_ACTS, load_deck

COMPONENT = Path(__file__).resolve().parents[1]
CHOICES = {
    "limine.style": ("neon", "minimal"),
    "plymouth": ("shuffle", *ALL_ACTS, "off"),
    "entrance": ("iris", "crt-warmup", "none"),
    "handover": ("plain", "retain"),
}
SWITCHES = {"entrance_wordmark", "limine.wallpaper", "limine.wordmark", "greeter"}
NUMBERS = {
    "entrance_duration": (0.2, 8, float),
    "ready_timeout": (0, 30, float),
    "min_layers": (0, 20, int),
}
ENTRANCE_KEYS = {"entrance", "entrance_duration", "entrance_wordmark", "ready_timeout", "min_layers"}
DEFAULTS = {"entrance_duration": 1.6, "ready_timeout": 4, "min_layers": 2}
AUTH_DIALOG = COMPONENT.parent / "core/update/askpass"


def validate(key, value):
    if key in CHOICES and value in CHOICES[key]:
        return value
    if key in SWITCHES and isinstance(value, bool):
        return value
    if key == "rotation" and isinstance(value, list) and value and all(v in ALL_ACTS for v in value):
        return list(dict.fromkeys(value))
    if key in NUMBERS and type(value) in (int, float):
        low, high, kind = NUMBERS[key]
        if low <= value <= high and (kind is float or isinstance(value, int)):
            return value
    if key == "limine.timeout":
        if value == "system" or value is None:
            return None
        if isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,3}", value):
            value = int(value)
        if type(value) is int and -1 <= value <= 999:
            return value
    if key == "limine.resolution":
        if value == "auto" or value is None:
            return None
        if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{2,4}x[1-9][0-9]{2,4}", value):
            return value
    if key == "limine.branding" and isinstance(value, str) and len(value) <= 64 and value.isprintable():
        return value
    raise ValueError(f"invalid value for {key}")


def settings():
    current = DEFAULTS | load_deck()["dropin"]
    menu = current["limine"].copy()
    menu["timeout"] = "system" if menu["timeout"] is None else str(menu["timeout"])
    menu["resolution"] = menu["resolution"] or "auto"
    current["limine"] = menu
    return {"dropin": current}


def edit(changes, *, apply_boot):
    offline = os.environ.get("HYPRBRO_NO_LIVE") == "1"
    graphical = not sys.stdin.isatty() and (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"))
    if apply_boot and graphical and not offline:
        result = subprocess.run([str(AUTH_DIALOG), "--confirm", "Apply this boot change?",
                                 "Applies at next boot and asks for your administrator password."])
        if result.returncode:
            raise ValueError("Boot change canceled.")
    path = Path(os.environ["HYPRBRO_CONFIG"]).resolve() / "dropin.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    directory = os.open(path.parent, os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        config = json.loads(path.read_text()) if path.exists() else {}
        if not isinstance(config, dict):
            raise ValueError("dropin.json must contain an object")
        old_act = load_deck()["dropin"]["plymouth"] if "plymouth" in changes else None
        for key, value in changes.items():
            if key.startswith("limine."):
                config.setdefault("limine", {})[key.split(".")[1]] = value
            else:
                config[key] = value
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, prefix=".dropin-", delete=False) as stage:
            try:
                json.dump(config, stage, indent=2)
                stage.write("\n")
                stage.flush()
                if apply_boot:
                    env = os.environ | {"DROPIN_APPLY_SETTINGS": stage.name}
                    command = [str(COMPONENT / "bin/bro-dropin"), "apply"]
                    # Changing only the act or rotation doesn't affect Limine or
                    # SDDM. Switching the splash off or back on affects handover.
                    if changes.keys() == {"rotation"} or (
                        changes.keys() == {"plymouth"} and "off" not in (old_act, changes["plymouth"])
                    ):
                        command.extend(("--only", "plymouth"))
                    if offline:
                        env["DROPIN_TMPDIR"] = env.get("TMPDIR", str(path.parent))
                        command.append("--dry-run")
                    elif graphical:
                        env.setdefault("SUDO_ASKPASS", str(AUTH_DIALOG))
                    result = subprocess.run(command, env=env)
                    if result.returncode:
                        raise ValueError("Boot change was not saved. Authorization or boot apply failed.")
                os.replace(stage.name, path)
            finally:
                Path(stage.name).unlink(missing_ok=True)
        subprocess.run([str(COMPONENT / "hooks/deck"), os.environ["HYPRBRO_DECK"]], check=True)
    finally:
        os.close(directory)


def main(action, *args):
    if action == "get" and not args:
        print(json.dumps(settings()))
    elif action == "set" and len(args) == 2:
        key, raw = args
        key = key.removeprefix("dropin.")
        key = {"splash": "plymouth"}.get(key, key)  # the house word; Plymouth is the program that draws it
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            value = raw
        edit({key: validate(key, value)}, apply_boot=key not in ENTRANCE_KEYS)
    elif action == "shuffle" and len(args) == 1:
        rotation = ALL_ACTS if args[0] == "all" else args[0].split(",")
        edit({"rotation": validate("rotation", rotation), "plymouth": "shuffle"}, apply_boot=False)
        print("Shuffle saved. Run bro boot apply to update the boot splash.")
    else:
        raise ValueError("use bro boot get or bro boot set KEY VALUE")


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (OSError, ValueError, TypeError, subprocess.CalledProcessError) as error:
        sys.exit(f"bro boot: {error}")
