"""Big Bro's saved voice choice. CLI, Studio and the approval card share this writer."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wake_phrase  # noqa: E402


SWITCHES = ("voice", "hey_bro", "t3_aloud", "do_it")
DEFAULTS = {"do_it": True}


def path():
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return Path(os.environ.get("HYPRBRO_CONFIG") or base / "hyprbro") / "bigbro.json"


def read():
    try:
        data = json.loads(path().read_text())
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict) or any(type(data.get(k, False)) is not bool for k in SWITCHES):
        raise ValueError("invalid Big Bro settings")
    if type(data.get("wake_phrase", "")) is not str:
        raise ValueError("invalid Big Bro settings")
    return data


def enabled():
    try:
        return read().get("voice", False)
    except (ValueError, OSError):
        return False


def do_it():
    """Does a request said out loud start at once? A file nobody can read means he waits."""
    try:
        return read().get("do_it", True)
    except (ValueError, OSError):
        return False


def set_do_it(value, *, expected=...):
    save(value, key="do_it", expected=expected)


def save(value, *, expected=..., key="voice"):
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = read()
        if expected is not ... and (type(data.get(key)) is not type(expected) or data.get(key) != expected):
            raise ValueError("voice changed during review")
        if value is None:
            data.pop(key, None)
        elif type(value) is bool or key == "wake_phrase" and type(value) is str:
            data[key] = value
        else:
            raise ValueError("voice takes on or off")
        with tempfile.NamedTemporaryFile("w", dir=target.parent, delete=False) as tmp:
            try:
                json.dump(data, tmp)
                tmp.close()
                os.replace(tmp.name, target)
            finally:
                Path(tmp.name).unlink(missing_ok=True)


def kit():
    """Can he hear at all? The full speech model and its Python are both here."""
    import parakeet
    return (Path.home() / ".local/share/parakeet/venv/bin/python").is_file() and parakeet.full()


def wake_available():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import wake
    from jean import CACHE
    try:
        wake.files()
        parts = (CACHE, *(Path.home() / ".local/share/parakeet/venv/lib").glob("python3.*/site-packages"))
        return kit() and any((part / "sentencepiece").is_dir() for part in parts)
    except (ValueError, OSError):
        return False


def set_wake(value, *, expected=...):
    if value and not wake_available():
        sys.exit(f"Big Bro can’t listen for “{phrase()}” until the full speech kit is here. To get it: bro get the full speech kit")
    set_service("hey_bro", value, "bros-hey-bro.service", f"Listening for “{phrase()}”", expected)


def phrase():
    """The words that wake Big Bro now."""
    try:
        return wake_phrase.current(read())
    except (ValueError, OSError):
        return wake_phrase.DEFAULT


def set_phrase(value, *, expected=...):
    """Save the person's wake phrase. The running listener rereads it when this file changes."""
    if value is not None:
        try:
            value = wake_phrase.check(value)
        except wake_phrase.Refused as error:
            sys.exit(str(error))
        if value == wake_phrase.DEFAULT:
            value = None
    save(value, key="wake_phrase", expected=expected)


def set_aloud(value, *, expected=...):
    set_service("t3_aloud", value, "bros-t3-aloud.service", "Reading T3 aloud", expected)


def set_service(key, value, unit, label, expected):
    save(value, key=key, expected=expected)
    if (os.getenv("HYPRBRO_TEST_JAIL") or os.getenv("HYPRBRO_NO_LIVE") == "1"
            or os.getenv("HYPRBRO_NO_SYSTEMCTL") == "1" or os.getenv("HYPRBRO_DRY_RUN") == "1"):
        return
    try:
        subprocess.run(["systemctl", "--user", "start" if value else "stop", unit],
                       check=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        if value:
            save(False, key=key, expected=True)
        sys.exit(f"{label} is off in Settings. Sign out and back in to refresh the listener.")


def main(args):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core/lib"))
    import copy_checks
    if len(args) >= 2 and args[1] == copy_checks.KEY:
        sys.exit(copy_checks.main(args))
    match args:
        case ["--aloud-enabled"]:
            sys.exit(0 if read().get("t3_aloud") else 1)
        case ["get", "t3_aloud"]:
            print(json.dumps(read().get("t3_aloud", False)))
        case ["set", "t3_aloud", value] if value in ("on", "off", "true", "false"):
            set_aloud(value in ("on", "true"))
        case ["unset", "t3_aloud"]:
            set_aloud(None)
        case ["--wake-enabled"]:
            sys.exit(0 if read().get("hey_bro") and wake_available() else 1)
        case ["get", "do_it"]:
            print(json.dumps(read().get("do_it", True)))
        case ["set", "do_it", value] if value in ("on", "off", "true", "false"):
            set_do_it(value in ("on", "true"))
        case ["unset", "do_it"]:
            set_do_it(None)
        case ["get", "hey_bro"]:
            print(json.dumps(read().get("hey_bro", False)))
        case ["set", "hey_bro", value] if value in ("on", "off", "true", "false"):
            set_wake(value in ("on", "true"))
        case ["unset", "hey_bro"]:
            set_wake(None)
        case ["get", "wake_phrase"]:
            print(json.dumps(phrase()))
        case ["set", "wake_phrase", *words] if words:
            set_phrase(" ".join(words))
        case ["unset", "wake_phrase"]:
            set_phrase(None)
        case ["get"]:
            saved = read()
            print(json.dumps({"t3_aloud": saved.get("t3_aloud", False),
                              "hey_bro": saved.get("hey_bro", False), "voice": saved.get("voice", False),
                              "do_it": saved.get("do_it", True),
                              "wake_phrase": wake_phrase.current(saved),
                              copy_checks.KEY: copy_checks.enabled()}))
        case ["get", "voice"]:
            print(json.dumps(read().get("voice", False)))
        case ["set", "voice", value] if value in ("on", "off", "true", "false"):
            save(value in ("on", "true"))
        case ["unset"]:
            set_aloud(None)
            set_wake(None)
            set_phrase(None)
            set_do_it(None)
            copy_checks.reset()
            save(None)
        case ["unset", "voice"]:
            save(None)
        case _:
            sys.exit("Use bro set bigbro voice on, bro set bigbro voice off or bro reset bigbro voice.")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (ValueError, OSError):
        sys.exit("Big Bro couldn't read or save the voice setting. Check bigbro.json in your BrOS settings.")
