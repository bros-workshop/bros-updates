"""Load, validate and edit Boombox settings and user packs."""

import fcntl
import json
import os
import re
import shutil
import sys
import tempfile
import time
import tomllib
import wave
from contextlib import contextmanager
from pathlib import Path

import bruddy_foley
from events import CHIMES, EVENTS, PACKS, WELCOME_CHIMES

ROOT = Path(__file__).absolute().parent
HOME = Path.home()
CONFIG = Path(os.environ.get("HYPRBRO_CONFIG", Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config")) / "hyprbro"))
STATE = Path(os.environ.get("HYPRBRO_STATE", Path(os.environ.get("XDG_STATE_HOME", HOME / ".local/state")) / "hyprbro"))
LIB = Path(os.environ.get("HYPRBRO_LIB", HOME / ".local/lib/hyprbro"))
RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
CONFIG_FILE = CONFIG / "boombox.toml"
UI_FILE = LIB / "boombox/customize-values.json"
WELCOME_TICKET = LIB / "boombox/first-welcome"
DATA = Path(os.environ.get("XDG_DATA_HOME", HOME / ".local/share"))
WELCOME_MARKER = DATA / "hyprbro/boombox/first-welcome"
DECK_FILE = Path(os.environ.get("HYPRBRO_DECK", STATE / "deck.json"))
USER_PACKS = CONFIG / "boombox-packs"
SOCKET = RUNTIME / "hyprbro-boombox/control"
SHELL_SOCKET = SOCKET.with_name("shell")
GOOD_CONFIG = SOCKET.parent / "last-good.toml"
RELEASE_LINK = LIB / "release/current"
VOLUME = 20
CHIME_KEYS = {"welcome_chime": "welcome", "login_chime": "login"}
SOUND_KEYS = tuple(f"sound-{event}" for event in EVENTS)
CUSTOM_KEYS = tuple(f"custom-{event}" for event in EVENTS)
SETTING_KEYS = ("pack", "enabled", "volume", *CHIME_KEYS, *bruddy_foley.DEFAULTS, *EVENTS, *SOUND_KEYS, *CUSTOM_KEYS)
DRAFT_KEYS = ("volume", *bruddy_foley.DEFAULTS, *CUSTOM_KEYS)
NAME = re.compile(r"[a-z][a-z0-9-]{0,39}\Z")
LEVELS = {"full-send", "chill", "locked-in"}


def read(path):
    with path.open("rb") as file:
        return tomllib.load(file)


def pack_directory(name):
    if not NAME.fullmatch(name) or name == "off":
        raise ValueError(f"invalid pack name: {name}")
    return (ROOT / "packs" if name in PACKS else USER_PACKS) / name


def manifest(directory):
    info = read(directory / "pack.toml")
    name = info.get("name")
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError("pack.toml needs a lowercase name, e.g. name = \"my-pack\"")
    if not isinstance(info.get("description", ""), str):
        raise ValueError("pack description must be a string")
    return info


def cue(pack, sound):
    if sound not in EVENTS:
        raise ValueError(f"unknown cue: {sound}")
    directory = pack_directory(pack)
    if not (directory / "pack.toml").is_file():
        raise ValueError(f"unknown pack: {pack}")
    path = directory / f"{sound}.wav"
    return path if path.is_file() else None


def pack_preview(pack):
    for event in ("login", *EVENTS):
        path = cue(pack, event)
        if path:
            return path
    return None


def pack_medley(pack):
    path = pack_directory(pack) / "medley.wav"
    if pack in PACKS and path.is_file():
        return path
    return pack_preview(pack)


def chime_choices(event):
    return WELCOME_CHIMES if event == "welcome" else CHIMES


def named_chime(name, event):
    if name not in chime_choices(event):
        raise ValueError(f"unknown chime: {name}")
    if name in PACKS:
        return cue(name, event)
    return ROOT / "packs/chimes" / f"{name}-{event}.wav"


def default_pack():
    try:
        return (LIB / "boombox/default-pack").read_text().strip()
    except FileNotFoundError:
        return "off"


def load(path=CONFIG_FILE, *, unknown=None):
    try:
        chosen = read(path)
    except FileNotFoundError:
        chosen = {}
    data = {"pack": default_pack(), "volume": VOLUME, "events": {}, "last_pack": "glass",
            "sounds": {}, "custom": {}, **dict.fromkeys(CHIME_KEYS, "pack"), **bruddy_foley.DEFAULTS}
    extra = sorted(chosen.keys() - data.keys())
    data.update({key: chosen[key] for key in data.keys() & chosen.keys()})
    if not isinstance(data["pack"], str):
        raise ValueError("pack must be a string")
    if not isinstance(data["last_pack"], str) or not NAME.fullmatch(data["last_pack"]):
        raise ValueError("last_pack must be a pack name")
    if data["pack"] != "off" and not (pack_directory(data["pack"]) / "pack.toml").is_file():
        extra.append(f"pack {data['pack']} (its folder is gone, so glass plays)")
        data["pack"] = "glass"
    if type(data["volume"]) is not int or not 0 <= data["volume"] <= 100:
        raise ValueError("volume must be an integer from 0 to 100")
    if isinstance(data["bruddy-level"], str):
        data["bruddy-level"] = bruddy_foley.LEGACY.get(data["bruddy-level"], data["bruddy-level"])
    if not isinstance(data["bruddy-level"], str) or data["bruddy-level"] not in bruddy_foley.LEVELS:
        raise ValueError(f"Invalid {bruddy_foley.DESKTOP_PET} sounds level.")
    if any(type(data[key]) is not bool for key in bruddy_foley.DEFAULTS if key != "bruddy-level"):
        raise ValueError(f"{bruddy_foley.DESKTOP_PET} sound groups take true or false.")
    if not isinstance(data["events"], dict):
        raise ValueError("[events] must be a table")
    extra.extend(f"events.{event}" for event in sorted(data["events"].keys() - EVENTS.keys()))
    data["events"] = {key: value for key, value in data["events"].items() if key in EVENTS}
    for event, value in data["events"].items():
        if not isinstance(value, str):
            raise ValueError(f"invalid event setting: {event}")
        validate_cue_setting(value)
    for key, event in CHIME_KEYS.items():
        if data[key] not in ("pack", *chime_choices(event)):
            raise ValueError(f"{key} must be pack or a named chime")
    for key in ("sounds", "custom"):
        if not isinstance(data[key], dict):
            raise ValueError(f"[{key}] must be a table")
        extra.extend(f"{key}.{event}" for event in sorted(data[key].keys() - EVENTS.keys()))
        data[key] = {event: value for event, value in data[key].items() if event in EVENTS}
    for event, source in data["sounds"].items():
        if not isinstance(source, str) or not (source == "custom" or NAME.fullmatch(source) or
                (":" in source and NAME.fullmatch(source.partition(":")[0]) and
                 source.partition(":")[2] in EVENTS)):
            raise ValueError(f"invalid sound source for {event}")
    for event, path in data["custom"].items():
        if not isinstance(path, str) or not Path(path).is_absolute():
            raise ValueError(f"custom.{event} must be an absolute WAV path")
    if unknown is not None:
        unknown.extend(extra)
    return data


def config_status():
    unknown = []
    try:
        data = load(unknown=unknown)
        return data, f"ignoring unknown keys: {', '.join(unknown)}" if unknown else None
    except (OSError, ValueError) as error:
        message = f"invalid settings: {error}"
        if GOOD_CONFIG.is_file():
            try:
                return load(GOOD_CONFIG), message + " (using last valid settings)"
            except (OSError, ValueError):
                pass
        return None, message


class PlaybackSettings:
    def __init__(self):
        self.data = None
        self.warning = None

    def reload(self):
        data, warning = config_status()
        if warning != self.warning:
            self.warning = warning
            if warning:
                print(f"boombox: {warning}", file=sys.stderr)
        if data is not None and data != self.data:
            self.data = data
            if GOOD_CONFIG.parent.is_dir():
                try:
                    write_atomic(GOOD_CONFIG, render(data))
                except OSError as error:
                    print(f"boombox: could not cache settings: {error}", file=sys.stderr)
        return self.data


def release_target():
    try:
        return RELEASE_LINK.readlink()
    except OSError:
        return None


def validate_cue_setting(value):
    if value in ("on", "off"):
        return
    pack, _, sound = value.partition(":")
    if not sound or cue(pack, sound) is None:
        raise ValueError(f"expected on, off or an existing pack:sound, got {value!r}")


def switched(data, event):
    return data["events"].get(event, "on" if EVENTS[event] else "off") != "off"


def source_name(data, event):
    legacy = data["events"].get(event, "")
    pack, separator, sound = legacy.partition(":")
    if separator and sound == event and pack not in {"pack", "custom"}:
        legacy = pack
    return data["sounds"].get(event, legacy if legacy and legacy not in ("on", "off") else "pack")


def custom_path(data, event):
    value = data["custom"].get(event)
    path = Path(value) if value else None
    return path if path and path.is_file() else None


def sound_choice(data, event, source):
    if source == "custom":
        return custom_path(data, event)
    if source == "pack":
        if data["pack"] == "jazz" and event == "welcome":
            return named_chime("jazz-curtain-up", event)
        return cue("glass" if data["pack"] == "off" else data["pack"], event)
    if ":" in source:
        pack, _, cue_name = source.partition(":")
        return cue(pack, cue_name)
    return cue(source, event)


def selected(data, event, *, preview=False):
    if not preview and (data["pack"] == "off" or not switched(data, event)):
        return None
    chime = data.get(f"{event}_chime", "pack")
    if chime != "pack":
        return named_chime(chime, event)
    return sound_choice(data, event, source_name(data, event))


def volume_percent(value):
    if not isinstance(value, str) or not value.isascii() or not value.isdecimal() or len(value) > 3 or int(value) > 100:
        raise ValueError("volume must be an integer from 0 to 100")
    return int(value)


def draft_wav(value, event):
    if not value:
        raise ValueError("choose a WAV file")
    try:
        path = Path(value).expanduser().resolve(strict=True)
    except RuntimeError as error:
        raise ValueError(str(error)) from error
    validate_wav(path, event)
    return path


def directory_preview(value):
    if not value:
        return None
    folder = Path(value).expanduser()
    index = folder / "pack.toml"
    if not index.is_file() or index.stat().st_size > 1024 * 1024:
        raise ValueError("choose a folder containing a valid pack.toml")
    info = manifest(folder)
    if info["name"] in {*PACKS, "off", "pack", "custom"}:
        raise ValueError(f'reserved factory pack name: {info["name"]}')
    for event in dict.fromkeys(("login", *EVENTS)):
        path = folder / f"{event}.wav"
        if path.is_file():
            if path.is_symlink():
                raise ValueError(f"invalid cue file: {path.name}")
            validate_wav(path, event, imported=True)
            return path
    return None


def preview_choice(data, key, value=None):
    if key in bruddy_foley.DEFAULTS:
        if value in ("off", "false", False):
            return None
        cue = bruddy_foley.PREVIEWS[key]
        return bruddy_foley.BANK / f"{cue}-2.wav"
    if key == "volume":
        return selected(data, "volume-tick", preview=True)
    if key in CUSTOM_KEYS:
        return draft_wav(value, key[7:]) if value else None
    if key == "import-directory":
        return directory_preview(value)
    if key == "pack":
        return pack_medley(value) if value != "off" else None
    if key in CHIME_KEYS:
        event = CHIME_KEYS[key]
        if value == "pack":
            return sound_choice(data, event, source_name(data, event))
        return named_chime(value, event)
    if key in SOUND_KEYS:
        return sound_choice(data, key[6:], value)
    return selected(data, key, preview=True)


def play_args(path, volume, *, remembered=True, precision=2):
    """The one-shot PipeWire player for a cue."""
    # WirePlumber files a remembered volume and mute under the media role, which every notification
    # sound on the desktop shares. An audition opts out: it neither inherits that nor overwrites it.
    properties = "application.name = Boombox"
    if not remembered:
        properties += " state.restore-props = false state.restore-target = false"
    return ["pw-play", "--media-role=Notification", f"--properties={{ {properties} }}",
            "--latency=8ms", f"--volume={volume / 100:.{precision}f}", str(path)]


def playback_timeout(path):
    with wave.open(str(path), "rb") as clip:
        return .6 + clip.getnframes() / clip.getframerate()


def render(data, *, explicit_bruddy_level=False):
    lines = [f'pack = {json.dumps(data["pack"])}', f'volume = {data["volume"]}',
             f'last_pack = {json.dumps(data["last_pack"])}']
    lines.extend(f"{key} = {json.dumps(data[key])}" for key in CHIME_KEYS)
    lines.extend(f"{key} = {json.dumps(data[key])}" for key in bruddy_foley.DEFAULTS
                 if data[key] != bruddy_foley.DEFAULTS[key] or (key == "bruddy-level" and explicit_bruddy_level))
    for key in ("events", "sounds", "custom"):
        lines.extend(("", f"[{key}]"))
        lines.extend(f"{event} = {json.dumps(value, ensure_ascii=False)}"
                     for event, value in sorted(data[key].items()))
    return "\n".join(lines) + "\n"


@contextmanager
def locked(path, *, wait=False, patience=0):
    """Lock an existing directory without writing a lockfile into the user's home."""
    fd = os.open(path, os.O_DIRECTORY)
    try:
        deadline = time.monotonic() + patience
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(.05)
        yield
    finally:
        os.close(fd)


def _test_fence(path):
    """Test fence: with HYPRBRO_NO_LIVE=1 or HYPRBRO_TEST_SANDBOX set, refuse writes under the real home
    unless the target also lies under HYPRBRO_TEST_SANDBOX."""
    import pwd
    import sys
    if os.environ.get("HYPRBRO_NO_LIVE") != "1" and not os.environ.get("HYPRBRO_TEST_SANDBOX"):
        return
    real = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
    target = os.path.realpath(str(path))

    def under(p, root):
        return p == root or p.startswith(root.rstrip(os.sep) + os.sep)

    sandbox = os.environ.get("HYPRBRO_TEST_SANDBOX", "")
    if not under(target, real) or (sandbox and under(target, os.path.realpath(sandbox))):
        return
    msg = f"hyprbro: test fence refused write to {path}"
    print(msg, file=sys.stderr)
    raise PermissionError(msg)


def write_atomic(path, content):
    _test_fence(path)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as file:
        temp = Path(file.name)
        try:
            file.write(content)
            file.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def update_ui(data):
    # A derived JSON view for Top Shelf contract 1, which reads a JSON file.
    if UI_FILE.parent.is_dir():
        switches = {event: switched(data, event) for event in EVENTS}
        view = {"pack": data["pack"], "enabled": data["pack"] != "off", "volume": data["volume"], **switches}
        view.update({key: data[key] for key in (*CHIME_KEYS, *bruddy_foley.DEFAULTS)})
        view.update({f"sound-{event}": source_name(data, event) for event in EVENTS})
        view.update({f"custom-{event}": data["custom"].get(event, "") for event in EVENTS})
        write_atomic(UI_FILE, json.dumps(view) + "\n")


def refresh_ui():
    with locked(CONFIG, wait=True):
        data, _ = config_status()
        if data is not None:
            update_ui(data)


def set_value(key, value):
    CONFIG.mkdir(parents=True, exist_ok=True)
    with locked(CONFIG, wait=True):
        data = load()
        if key == "enabled":
            value = {"true": "on", "false": "off"}.get(value, value)
            if value not in ("on", "off", "default"):
                raise ValueError("enabled takes on, off or default")
            if value == "on":
                remembered = data["last_pack"]
                value = remembered if remembered != "off" and (pack_directory(remembered) / "pack.toml").is_file() else "glass"
            else:
                value = default_pack() if value == "default" else "off"
            key = "pack"
        if key == "pack":
            value = default_pack() if value == "default" else value
            if value != "off" and not (pack_directory(value) / "pack.toml").is_file():
                raise ValueError(f"unknown pack: {value}")
            if value != "off":
                data["last_pack"] = value
            elif data["pack"] != "off":
                data["last_pack"] = data["pack"]
            data[key] = value
        elif key == "volume":
            value = str(VOLUME) if value == "default" else value
            data[key] = volume_percent(value)
        elif key in bruddy_foley.DEFAULTS:
            data[key] = bruddy_foley.setting(key, value)
        elif key in CHIME_KEYS:
            value = "pack" if value == "default" else value
            if value != "pack":
                named_chime(value, CHIME_KEYS[key])
            data[key] = value
        elif key in SOUND_KEYS:
            event = key[6:]
            if value in ("default", "pack"):
                data["sounds"].pop(event, None)
                if ":" in data["events"].get(event, ""):
                    data["events"][event] = "on"
            else:
                if not (NAME.fullmatch(value) or
                        (":" in value and (value == source_name(data, event) or
                         value in {f"pack:{event}", f"custom:{event}"}))):
                    raise ValueError(f"invalid sound selector: {value}")
                if sound_choice(data, event, value) is None:
                    raise ValueError("choose a pack with this cue or supply a custom WAV")
                data["sounds"][event] = value
        elif key in CUSTOM_KEYS:
            event = key[7:]
            if value in ("default", ""):
                data["custom"].pop(event, None)
                if data["sounds"].get(event) == "custom":
                    data["sounds"].pop(event)
            else:
                path = draft_wav(value, event)
                data["custom"][event] = str(path)
                data["sounds"][event] = "custom"
        elif value == "default":
            if ":" in data["events"].get(key, ""):
                data["sounds"].setdefault(key, source_name(data, key))
            data["events"].pop(key, None)
        else:
            value = {"true": "on", "false": "off"}.get(value, value)
            validate_cue_setting(value)
            old_source = data["events"].get(key, "")
            if ":" in value:
                data["sounds"].pop(key, None)
            elif ":" in old_source:
                # Preserve the old pack:sound selection when first toggling a legacy event.
                data["sounds"].setdefault(key, source_name(data, key))
            data["events"][key] = value
        explicit_level = key == "bruddy-level" and value != "default"
        if key != "bruddy-level" and CONFIG_FILE.exists():
            explicit_level = "bruddy-level" in read(CONFIG_FILE)
        write_atomic(CONFIG_FILE, render(data, explicit_bruddy_level=explicit_level))
        update_ui(data)
    return data


def validate_wav(path, event, *, imported=False):
    if not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise ValueError(f"invalid cue file: {path.name}")
    limit = {"welcome": 5, "login": 2.5, "logout": 2.5, "shutdown": 3, "reboot": 3,
             "window-open": .149, "window-close": .149, "workspace": .149, "volume-tick": .149}.get(event, 1.25)
    if imported:
        limit = max(1.25, limit)
    with wave.open(str(path), "rb") as clip:
        frames, rate = clip.getnframes(), clip.getframerate()
        if not (0 < frames <= rate * limit and 8000 <= rate <= 48000 and
                clip.getnchannels() in (1, 2) and clip.getsampwidth() == 2):
            raise ValueError(f"{path.name}: need PCM16 mono/stereo WAV, 8–48 kHz, at most {limit:g} seconds")
        if len(clip.readframes(frames)) != frames * clip.getnchannels() * 2:
            raise ValueError(f"{path.name}: truncated WAV")


def import_pack(source):
    info = manifest(source)
    name = info["name"]
    if name in PACKS or name in {"off", "pack", "custom"}:
        raise ValueError(f"reserved factory pack name: {name}")
    sounds = []
    for path in sorted(source.glob("*.wav")):
        if path.stem not in EVENTS or path.is_symlink():
            raise ValueError(f"invalid cue file: {path.name}")
        validate_wav(path, path.stem, imported=True)
        sounds.append(path)
    if not sounds:
        raise ValueError("pack must have at least one event WAV")
    USER_PACKS.mkdir(parents=True, exist_ok=True)
    with locked(USER_PACKS, wait=True):
        target = USER_PACKS / name
        if target.exists() or target.is_symlink():
            raise ValueError(f"pack already exists: {name}")
        directory = Path(tempfile.mkdtemp(prefix=".import-", dir=USER_PACKS))
        try:
            (directory / "pack.toml").write_text(
                f'name = "{name}"\ndescription = {json.dumps(info.get("description", ""), ensure_ascii=False)}\n')
            for path in sounds:
                shutil.copyfile(path, directory / path.name)
            directory.rename(target)
        finally:
            if directory.exists():
                shutil.rmtree(directory)
    return name


def deck_name(path=DECK_FILE):
    try:
        name = json.loads(path.read_text())["name"]
        return name if isinstance(name, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", name) else None
    except (OSError, ValueError, TypeError, KeyError):
        return None


def send_level():
    try:
        data = json.loads((STATE / "send.json").read_text())
        level = data["components"].get("boombox", data["level"])
        if level in LEVELS:
            return level
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        pass
    try:
        level = (STATE / "send").read_text().strip()
        if level in LEVELS:
            return level
    except OSError:
        pass
    return "full-send"


def inhibited():
    return ((STATE / "bailed").exists() or (STATE / "hold/boombox").exists()
            or send_level() == "locked-in")
