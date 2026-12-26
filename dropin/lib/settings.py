"""Read and apply the settings on the Boot page."""
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

if __package__:
    from .dropin_common import ALL_ACTS, load_deck, local_settings, read_json
else:
    from dropin_common import ALL_ACTS, load_deck, local_settings, read_json

COMPONENT = Path(__file__).resolve().parents[1]
CHOICES = {
    "limine.style": ("neon", "minimal"),
    "plymouth": ("shuffle", *ALL_ACTS, "off"),
    "entrance": ("iris", "crt-warmup", "none"),
    "handover": ("plain", "finish"),
}
SWITCHES = {"entrance_wordmark", "limine.wallpaper", "limine.wordmark", "greeter"}
NUMBERS = {
    "entrance_duration": (0.2, 8, float),
    "ready_timeout": (0, 30, float),
    "min_layers": (0, 20, int),
}
ENTRANCE_KEYS = {"entrance", "entrance_duration", "entrance_wordmark", "ready_timeout", "min_layers"}
DEFAULTS = {"entrance_duration": 1.6, "ready_timeout": 4, "min_layers": 2}
REMOVE = object()  # a change value meaning "take this key out of dropin.json"
ALL_KEYS = set(CHOICES) | SWITCHES | set(NUMBERS) | {"rotation", "limine.timeout", "limine.resolution", "limine.branding"}
AUTH_DIALOG = COMPONENT.parent / "core/update/askpass"


def validate(key, value):
    if key == "handover" and value == "retain":
        return "plain"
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
        if value in ("system", "skip", None):
            return None
        value = {"always": 0, "wait": -1}.get(value, value) if isinstance(value, str) else value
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


def settings(*, include_local=True):
    current = DEFAULTS | load_deck(include_local=include_local)["dropin"]
    menu = current["limine"].copy()
    menu["timeout"] = "system" if menu["timeout"] is None else str(menu["timeout"])
    menu["resolution"] = menu["resolution"] or "auto"
    current["limine"] = menu
    return {"dropin": current}


def reset_info(current):
    """Describe exactly what removing the local value reveals, using the owner's own reader."""
    page = json.loads((COMPONENT / "customize/boot.json").read_text())
    deck = read_json(os.environ.get("HYPRBRO_DECK", "")) or {}
    title = deck.get("title") if isinstance(deck, dict) else None
    title = " ".join(title.split()) if isinstance(title, str) else ""
    local = local_settings()
    fallback = settings(include_local=False)
    result = {}
    for section in page["sections"]:
        for opt in section["options"]:
            key = opt["key"]
            now, target, source = current, fallback, deck
            saved = {"dropin": local}
            for part in key.split("."):
                now, target = now[part], target[part]
                source = source.get(part) if isinstance(source, dict) else None
                # A null timeout or resolution is still an explicit machine choice.
                overridden = isinstance(saved, dict) and part in saved
                saved = saved[part] if overridden else None
            labels = {c["value"]: c["label"] for c in opt.get("choices", [])}

            def human(value):
                if isinstance(value, list):
                    return ", ".join(labels.get(v, v) for v in value)
                if isinstance(value, bool):
                    return "On" if value else "Off"
                return labels.get(value, str(value)) + opt.get("unit", "")

            provider = "Deck" if source is not None else "System"
            origin = title if provider == "Deck" and title else provider.lower() + " default"
            name = human(target)
            short = f"{len(target)} acts" if isinstance(target, list) else name
            if len(short) > 20:
                short = short[:19] + "…"
            compact = origin if len(origin) <= 16 else origin[:15] + "…"
            verb = "Reset to" if overridden else "Using"
            result[key] = {"current": human(now), "target": name, "source": provider,
                           "origin": origin, "overridden": overridden,
                           "default_source": f"{title} default" if title and provider == "Deck" else origin.capitalize(),
                           "button": f"{verb} {short} ({compact})",
                           "description": f"{opt['label']}. {verb} {name} ({origin})"}
    return result


def edit(changes, *, apply_boot, migrate=False):
    offline = os.environ.get("HYPRBRO_NO_LIVE") == "1"
    graphical = not sys.stdin.isatty() and (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"))
    path = Path(os.environ["HYPRBRO_CONFIG"]).resolve() / "dropin.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    directory = os.open(path.parent, os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        if migrate and (not path.is_file() or path.is_symlink()):
            return False
        config = json.loads(path.read_text()) if path.exists() else {}
        if not isinstance(config, dict):
            raise ValueError("dropin.json must contain an object")
        if migrate:
            if config.get("handover") != "retain":
                return False
            config["handover"] = "plain"
        if not migrate and "limine" in config and not isinstance(config["limine"], dict):
            raise ValueError("dropin.json needs a startup menu object. Your settings were left alone.")
        # Check for a no-op under the same lock as the edit, before requesting authorization.
        if len(changes) == 1:
            key, value = next(iter(changes.items()))
            if value is REMOVE:
                present = key in config if not key.startswith("limine.") else key.split(".")[1] in config.get("limine", {})
                if not present:
                    return False
        if apply_boot and graphical and not offline:
            result = subprocess.run([str(AUTH_DIALOG), "--confirm", "Apply this boot change?",
                                     "Applies at next boot and asks for your administrator password."])
            if result.returncode:
                raise ValueError("Boot change canceled.")
        old_act = load_deck()["dropin"]["plymouth"] if "plymouth" in changes else None
        for key, value in changes.items():
            if key.startswith("limine."):
                part = key.split(".")[1]
                menu = config.get("limine")
                if value is REMOVE:
                    if isinstance(menu, dict):
                        menu.pop(part, None)
                        if not menu:
                            del config["limine"]
                else:
                    config.setdefault("limine", {})[part] = value
            elif value is REMOVE:
                config.pop(key, None)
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
                        changes.keys() == {"plymouth"} and changes["plymouth"] is not REMOVE
                        and "off" not in (old_act, changes["plymouth"])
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
        if not migrate:
            subprocess.run([str(COMPONENT / "hooks/deck"), os.environ["HYPRBRO_DECK"]], check=True)
        return True
    finally:
        os.close(directory)


def native_key(raw):
    key = raw.removeprefix("dropin.")
    if key == "splash":
        key = "plymouth"
    if key not in ALL_KEYS:
        raise ValueError(f"invalid key {key}")
    return key


def main(action, *args):
    if action == "migrate-handover" and not args:
        if edit({}, apply_boot=False, migrate=True):
            print("BrOS switched to the standard sign-in transition. Keeping the splash frame could block sign-in.")
    elif action == "get" and not args:
        current = settings()
        print(json.dumps({**current, "_reset": reset_info(current)}))
    elif action == "get" and len(args) == 1:
        key = native_key(args[0])
        value = settings()["dropin"]
        for part in key.split("."):
            value = value[part]
        print(value if isinstance(value, str) else json.dumps(value))
    elif action == "set" and len(args) == 2:
        key, raw = native_key(args[0]), args[1]
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            value = raw
        if key == "limine.branding" and not isinstance(value, str):
            value = raw
        edit({key: validate(key, value)}, apply_boot=key not in ENTRANCE_KEYS)
        if key == "handover" and value == "retain":
            print("Keeping the splash frame could block sign-in. BrOS used the standard transition instead.")
    elif action == "unset" and args == ("all",):
        # One question and one password, however many choices go back.
        path = Path(os.environ["HYPRBRO_CONFIG"]) / "dropin.json"
        config = json.loads(path.read_text()) if path.exists() else {}
        saved = {key: REMOVE for key in ALL_KEYS if key in config or key.startswith("limine.")
                 and key.split(".")[1] in (config.get("limine") or {})}
        if saved:
            edit(saved, apply_boot=not saved.keys() <= ENTRANCE_KEYS)
        print("Startup now uses its defaults." if saved else "Startup already uses its defaults.")
    elif action == "unset" and len(args) == 1:
        key = native_key(args[0])
        changed = edit({key: REMOVE}, apply_boot=key not in ENTRANCE_KEYS)
        label = key.replace(".", " ").replace("_", " ")
        info = reset_info(settings())["dropin." + key]
        label = "splash" if label == "plymouth" else label.removeprefix("limine ")
        print(f"{label.capitalize()} {'now' if changed else 'already'} uses {info['target']} ({info['origin']}).")
    elif action == "shuffle" and len(args) == 1:
        rotation = ALL_ACTS if args[0] == "all" else args[0].split(",")
        edit({"rotation": validate("rotation", rotation), "plymouth": "shuffle"}, apply_boot=False)
        print("Shuffle saved. Run bro boot apply to update the boot splash.")
    else:
        raise ValueError("use bro boot get, bro boot set KEY VALUE or bro boot unset KEY")


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (OSError, ValueError, TypeError, subprocess.CalledProcessError) as error:
        sys.exit(f"bro boot: {error}")
