"""Read and patch the idle and power settings in Zone's line-oriented config."""
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import tomllib

# bro-zone invokes this module with python -I.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import locker

DEFAULTS = tomllib.loads((Path(__file__).resolve().parents[1] /
                          "config/zone.example.toml").read_text())
LIMITS = {"idle": 86400, "saver": 3600, "screen_off": 86400, "suspend": 604800}
KEYS = {f"{profile}.{key}": DEFAULTS[profile][key]
        for profile in ("ac", "battery") for key in LIMITS}
BEHAVIOR = {"chill": ("half", "skip"), "power_key": ("menu", "logind"), "tap_to_sleep": (True, False),
            "caffeine_at_sign_in": (True, False)}
SWITCH = {"true": True, "on": True, "false": False, "off": False}
KEYS.update({f"zone.{key}": DEFAULTS["zone"][key] for key in BEHAVIOR})
HEADER = re.compile(r"^\s*\[\s*([^\]]*?)\s*\]")


def setting(text, key, replacement=None, *, create=True):
    profile, name = key.split(".")
    assignment = re.compile(rf"^([ \t]*{name}[ \t]*=[ \t]*)([^#\r\n]*?)([ \t]*(?:#.*)?)(\r?\n)?$")
    lines = text.splitlines(keepends=True)
    active = profile == "zone"
    value = KEYS[key]
    position = match = None
    insert = None
    for index, line in enumerate(lines):
        header = HEADER.match(line)
        if header:
            active = header[1] == profile
            if active:
                insert = index + 1
        elif active and (entry := assignment.fullmatch(line)):
            position, match = index, entry
            if profile == "zone":
                raw = entry[2].strip()
                candidate = raw[1:-1] if raw.startswith('"') and raw.endswith('"') else SWITCH.get(raw)
                if candidate in BEHAVIOR[name]:
                    value = candidate
                continue
            try:
                number = float(entry[2])
            except ValueError:
                continue
            if 0 <= number <= LIMITS[name]:
                value = number
    if replacement is None:
        return value
    if match:
        lines[position] = match[1] + replacement + match[3] + (match[4] or "")
    elif create:
        newline = "\r\n" if "\r\n" in text else "\n"
        if insert is None:
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += newline
            lines.append(f"[{profile}]{newline}")
            insert = len(lines)
        elif not lines[insert - 1].endswith("\n"):
            lines[insert - 1] += newline
        lines.insert(insert, f"{name} = {replacement}{newline}")
    return "".join(lines)


def read(path):
    try:
        return path.read_bytes().decode("utf-8", "surrogateescape")
    except FileNotFoundError:
        return ""


def mirror(text):
    """$HYPRBRO_STATE/zone/timings.json: every timing as JSON ({"ac": {"idle": 300, ...}, "battery": {...}}) for
    HyprBro Customize's Screensaver page (its store.local); zone.toml stays the source. Best effort."""
    state = Path(os.environ.get("HYPRBRO_STATE") or
                 Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "hyprbro")
    out = {}
    for key in KEYS:
        if key.startswith("zone."):
            continue
        profile, name = key.split(".")
        value = setting(text, key)
        out.setdefault(profile, {})[name] = tidy(value)
    try:
        (state / "zone").mkdir(parents=True, exist_ok=True)
        tmp = state / "zone" / "timings.json.tmp"
        tmp.write_text(json.dumps(out) + "\n")
        os.replace(tmp, state / "zone" / "timings.json")
    except OSError:
        pass


def tidy(value):
    return int(value) if isinstance(value, float) and value.is_integer() else value


def main(binary, action, *args):
    config = Path(os.environ.get("HYPRBRO_CONFIG") or
                  Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "hyprbro")
    path = Path(os.environ.get("ZONE_CONFIG") or config / "zone.toml").resolve()
    if action == "settings" and not args:
        text = read(path)
        values = {key: tidy(setting(text, key)) for key in KEYS}
        values["zone.lock"] = locker.lock_setting(text, DEFAULTS["zone"]["lock"])
        print(json.dumps(values))
        return
    if action == "locker":
        default = DEFAULTS["zone"]["lock"]
        if args in ((), ("get",), ("list",)):
            current = locker.lock_setting(read(path), default)
            print(json.dumps(locker.choices(current, default)) if args == ("list",) else current)
            return
        if args == ("reset",):
            command = default
        elif len(args) == 2 and args[0] == "set":
            command = args[1]
            locker.validate(command)
        else:
            raise ValueError("use bro zone locker get|list|set COMMAND|reset")
    elif action == "behavior":
        if not 1 <= len(args) <= 2 or args[0] not in BEHAVIOR:
            raise ValueError("use bro zone behavior chill|power_key|tap_to_sleep|caffeine_at_sign_in [VALUE]")
        key = "zone." + args[0]
        if len(args) == 1:
            value = setting(read(path), key)
            print({True: "on", False: "off"}.get(value, value))
            return
        value = args[1]
        if BEHAVIOR[args[0]] == (True, False):
            value = SWITCH.get(value)
        if value not in BEHAVIOR[args[0]]:
            raise ValueError(f"{args[0]} needs " + ("on or off" if value is None else " or ".join(BEHAVIOR[args[0]])))
        changes = {key: json.dumps(value)}
    elif args and (args[0] not in KEYS or args[0].startswith("zone.")):
        raise ValueError("unknown timing")
    if action == "get" and len(args) <= 1:
        text = read(path)
        if not args or not args[0].startswith("zone."):
            mirror(text)
        for key in args or (key for key in KEYS if not key.startswith("zone.")):
            print(("" if args else key + " = ") + str(tidy(setting(text, key))))
        return
    if action == "set" and len(args) == 2:
        key, value = args
        limit = LIMITS[key.split(".")[1]]
        if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value) or not 0 <= float(value) <= limit:
            raise ValueError(f"{key} needs seconds between 0 and {limit}")
        changes = {key: value}
    elif action == "reset" and not args:
        changes = {key: str(value) for key, value in KEYS.items() if not key.startswith("zone.")}
    elif action not in ("behavior", "locker"):
        raise ValueError("use bro zone get, set, behavior, settings, or reset")
    path.parent.mkdir(parents=True, exist_ok=True)
    directory = os.open(path.parent, os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        original = read(path)
        if action == "locker":
            updated = locker.lock_setting(original, default, command)
        else:
            updated = original
            for key, value in changes.items():
                updated = setting(updated, key, value, create=action != "reset")
        if updated != original:
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
                try:
                    if path.exists():
                        os.fchmod(tmp.fileno(), stat.S_IMODE(path.stat().st_mode))
                    tmp.write(updated.encode("utf-8", "surrogateescape"))
                    tmp.flush()
                    os.replace(tmp.name, path)
                finally:
                    Path(tmp.name).unlink(missing_ok=True)
        mirror(updated)
        if updated == original:
            return
    finally:
        os.close(directory)
    if os.environ.get("HYPRBRO_NO_LIVE") != "1" and os.access(binary, os.X_OK):
        result = subprocess.run([binary, "reload"], capture_output=True, text=True)
        if result.returncode and "idle watcher is not running" not in result.stderr:
            raise ValueError("setting saved, run bro zone reload to retry: " + (result.stderr.strip() or str(result.returncode)))


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (OSError, ValueError) as error:
        sys.exit(f"bro zone: {error}")
