"""Boombox command line. Parser imports without desktop bindings for Lingo."""

import argparse
import errno
import json
import os
import re
import socket
import subprocess
import sys
import time
import wave
from pathlib import Path

import bruddy_foley
from events import CHIMES, EVENTS, OBSERVED, PACKS
from settings import (CHIME_KEYS, CONFIG_FILE, CUSTOM_KEYS, DRAFT_KEYS, ROOT, RUNTIME, SETTING_KEYS,
                      SOCKET, SOUND_KEYS, STATE, UI_FILE, USER_PACKS, chime_choices, config_status, cue,
                      deck_name, import_pack, inhibited, load, locked, manifest, play_args,
                      playback_timeout, preview_choice, refresh_ui, send_level, set_value, source_name,
                      volume_percent)

SERVICE = "hyprbro-fx-boombox.service"


def build_parser():
    parser = argparse.ArgumentParser(prog="bro boombox", description="Original desktop sound packs.")
    sub = parser.add_subparsers(dest="move")
    listing = sub.add_parser("list", help="show packs and event sources")
    listing.add_argument("--json", action="store_true", help="print sound pack choices as JSON")
    listing.add_argument("--chimes", action="store_true", help="list named chimes as JSON")
    listing.add_argument("--welcome-chimes", action="store_true", help="list first-boot chime choices as JSON")
    listing.add_argument("--sounds", choices=EVENTS, metavar="EVENT", help="list same-event sound choices as JSON")
    sub.add_parser("status", help="show the current pack and watcher state")
    get = sub.add_parser("get", help="print sound settings as JSON")
    get.add_argument("key", nargs="?", choices=SETTING_KEYS)
    change = sub.add_parser("set", help="set a pack, volume or event")
    change.add_argument("key", choices=SETTING_KEYS)
    change.add_argument("value")
    trial = sub.add_parser("try", help="audition an event, medley or chosen sound")
    trial.add_argument("event", choices=(*EVENTS, "pack"))
    trial.add_argument("name", nargs="?")
    sample = sub.add_parser("preview", help="audition a choice without applying it")
    sample.add_argument("key", choices=("pack", *CHIME_KEYS, *SOUND_KEYS, *DRAFT_KEYS))
    sample.add_argument("value", help="choice name, master volume percent, or WAV path")
    add = sub.add_parser("add", help="import a local directory of WAV cues")
    add.add_argument("directory", type=Path)
    return parser


def post(*words):
    packet = " ".join(words).encode("ascii")
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as control:
        control.setblocking(False)
        try:
            control.sendto(packet, str(SOCKET))
        except OSError as error:
            if error.errno in (errno.ENOENT, errno.ECONNREFUSED):
                return False
            if error.errno == errno.EAGAIN:
                return True  # Busy receiver. Drop this cue.
            raise
    return True


def await_ready():
    deadline = time.monotonic() + 3
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as control:
        while True:
            if load()["pack"] == "off" or (STATE / "bailed").exists():
                return 0
            try:
                control.connect(str(SOCKET))
            except OSError as error:
                if error.errno not in (errno.ENOENT, errno.ECONNREFUSED):
                    raise
                if time.monotonic() >= deadline:
                    print("boombox: the desktop cue listener did not start", file=sys.stderr)
                    return 1
                time.sleep(.05)
            else:
                return 0


def installed():
    return (STATE / "installed/boombox").is_file()


def live():
    return os.environ.get("HYPRBRO_BOOMBOX_LIVE") == "1" and os.environ.get("HYPRBRO_NO_LIVE") != "1"


def service_for(data):
    if not live() or not installed():
        return
    action = "stop" if data["pack"] == "off" or (STATE / "bailed").exists() else "start"
    subprocess.run(["systemctl", "--user", action, SERVICE], check=True, timeout=4)


def preview(data, event, name):
    """Play one sample because a person pressed play: make sound, or say why not."""
    if event == "pack" and name == "off":
        raise ValueError("Off has no sample to play; it is silence")
    volume = volume_percent(name) if event == "volume" else data["volume"]
    if event in bruddy_foley.DEFAULTS:
        level = data["bruddy-level"]
        if event == "bruddy-level":
            level = name
        elif level == "off":
            level = bruddy_foley.SHIPPING_LEVEL
        volume = bruddy_foley.preview_gain(data, level)
        if name in ("off", "false"):
            raise ValueError(f"This {bruddy_foley.DESKTOP_PET} sound is off.")
    if volume == 0:
        raise ValueError("Boombox volume is zero, so the sample would be silent")
    path = preview_choice(data, event, name)
    if not path:
        raise ValueError("this pack has no cue for that event")
    if os.environ.get("HYPRBRO_NO_LIVE") == "1":
        print("boombox: nothing played: live actions are switched off here (HYPRBRO_NO_LIVE)", file=sys.stderr)
        return
    if not live():
        raise ValueError("samples only play from your own desktop session")
    audition(path, volume, precision=4 if event in bruddy_foley.DEFAULTS else 2)


def output_problem():
    """Why the default output cannot be heard, or None."""
    try:
        state = subprocess.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], capture_output=True,
                               text=True, timeout=2, env={**os.environ, "LC_ALL": "C"})
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        return "could not check output volume and mute. Check your output and press play again"
    words = state.stdout.split()
    if state.returncode or words[:1] != ["Volume:"]:
        return "there is no sound output to play through"
    if "[MUTED]" in words:
        return "your sound output is muted; unmute it and press play again"
    if len(words) != 2 or not re.fullmatch(r"[0-9]+(?:[.][0-9]+)?", words[1]):
        return "could not read output volume. Check your output and press play again"
    if float(words[1]) == 0:
        return "your system volume is at zero; turn it up and press play again"
    return None


def audition(path, volume, *, precision=2):
    """A one-shot player of our own, so a failure is ours to report. The gates on automatic cues
    (Off, switches, lock, Do Not Disturb, Send, Hold, Bail) do not apply."""
    limit = playback_timeout(path) + 4
    try:
        with locked(RUNTIME, patience=1.5):  # One at a time; wait out the tail of the last.
            # Mute can change while another preview finishes. Probe at admission.
            problem = output_problem()
            if problem:
                raise ValueError(problem)
            player = subprocess.run(play_args(path, volume, remembered=False, precision=precision), stdin=subprocess.DEVNULL,
                                    capture_output=True, text=True, errors="replace", timeout=limit)
    except BlockingIOError:
        raise ValueError("another sample is still playing") from None
    except FileNotFoundError as error:
        if error.filename != "pw-play":
            raise
        raise ValueError("pw-play is missing (it comes with PipeWire), so samples cannot play") from None
    except subprocess.TimeoutExpired:
        raise ValueError("the sample never finished; the sound system is not responding") from None
    if player.returncode:
        lines = player.stderr.strip().splitlines()
        reason = lines[-1] if lines else f"pw-play exited with status {player.returncode}"
        raise ValueError(f"the sample could not play: {reason}")


def payload():
    data = load()
    data["enabled"] = data["pack"] != "off"
    del data["last_pack"]
    data.update({key: source_name(data, key[6:]) for key in SOUND_KEYS})
    data.update({key: data["custom"].get(key[7:], "") for key in CUSTOM_KEYS})
    del data["custom"], data["sounds"]
    data["events"] = {event: data["events"].get(event, "on" if default else "off")
                      for event, default in EVENTS.items()}
    return data


def packs():
    try:
        active = load()["pack"]
    except (OSError, ValueError):
        active = None
    entries = [(name, CHIMES[name], description) for name, description in PACKS.items()]
    entries.append(("off", "Off", "Silence."))
    for directory in sorted(USER_PACKS.glob("*")):
        try:
            info = manifest(directory)
            if directory.name == info["name"]:
                entries.append((directory.name, directory.name, info.get("description", "")))
        except (OSError, ValueError):
            continue
    return [{"value": name, "label": label, "description": description,
             "current": name == active, "pick": name == "glass",
             "image": str(ROOT / "packs" / name / "preview.png") if name in PACKS
             else str(ROOT / "customize/off.png") if name == "off" else ""}
            for name, label, description in entries]


def sound_choices(event):
    data = load()
    rows = [{"value": "pack", "label": "Pack default"}]
    for entry in packs():
        name = entry["value"]
        if name != "off" and cue(name, event):
            value = f"{name}:{event}" if name in {"pack", "custom"} else name
            rows.append({"value": value, "label": entry["label"]})
    if event in data["custom"]:
        rows.append({"value": "custom", "label": "Custom WAV"})
    current = source_name(data, event)
    if all(row["value"] != current for row in rows):
        rows.append({"value": current, "label": current})
    return rows


def main(argv):
    if argv == ["@doctor"]:
        data, warning = config_status()
        if warning:
            print(f"boombox: {warning}")
            return 1 if data is not None else 2
        print(data["pack"])
        return 0
    if argv == ["@install-page"]:
        refresh_ui()
        page = json.loads((ROOT / "customize/boombox.json").read_text())
        page["store"]["local"] = str(UI_FILE)
        for section in page["sections"]:
            for option in section["options"]:
                if option["key"] in bruddy_foley.DEFAULTS:
                    option["default"] = bruddy_foley.DEFAULTS[option["key"]]
        print(json.dumps(page, indent=2))
        return 0
    if argv and argv[0].startswith("@"):
        if not live() or not installed():
            return 0
        if argv == ["@await-ready"]:
            return await_ready()
        if argv == ["@session"]:
            data = load()
            if data["pack"] == "off" or (STATE / "bailed").exists():
                from first_boot import consume, eligible
                if eligible():
                    consume()
                return 0
            service_for(data)
            if data["pack"] != "off":
                for _ in range(75):
                    if post("session"):
                        break
                    time.sleep(.04)
        elif argv == ["@welcome-presented"]:
            post("welcome-presented")
        elif argv == ["@resume"]:
            service_for(load())
        elif len(argv) == 2 and argv[0] == "@deck":
            name = deck_name(Path(argv[1]))
            if name:
                post("deck", name)
        elif argv == ["@send"]:
            post("send")
        elif len(argv) == 2 and argv[0] == "@emit" and argv[1] in EVENTS:
            post("emit", argv[1])
        return 0
    args = build_parser().parse_args(argv)
    if args.move == "list":
        if args.chimes or args.welcome_chimes:
            choices = chime_choices("welcome" if args.welcome_chimes else "login")
            print(json.dumps([{"value": name, "label": label} for name, label in
                              (("pack", "Pack default"), *choices.items())]))
            return 0
        if args.sounds:
            print(json.dumps(sound_choices(args.sounds)))
            return 0
        entries = packs()
        if args.json:
            print(json.dumps(entries, indent=2))
            return 0
        for pack in entries:
            star = " ★" if pack["pick"] else ""
            print(f"{pack['value']}{star}  {pack['description']}")
        print("\nWatched     " + " ".join(name for name in EVENTS if name in OBSERVED))
        print("Audition    " + " ".join(name for name in EVENTS if name not in OBSERVED))
    elif args.move == "get":
        data = payload()
        value = data.get(args.key, data["events"].get(args.key)) if args.key else data
        print(value if args.key else json.dumps(value, indent=2))
    elif args.move == "set":
        data = set_value(args.key, args.value)
        service_for(data)
        if args.key in bruddy_foley.DEFAULTS:
            label = bruddy_foley.DESKTOP_PET + (" sounds" if args.key == "bruddy-level" else " " + args.key[7:])
            value = data[args.key]
            spoken = "on" if value is True else "off" if value is False else value
            print(f"{label} set to {spoken}.")
        else:
            print(f"{args.key} = {args.value}")
    elif args.move == "add":
        print(f"Added {import_pack(args.directory.expanduser())}")
    elif args.move == "try":
        if (args.event == "pack") != (args.name is not None):
            raise ValueError("use try EVENT or try pack NAME")
        preview(load(), args.event, args.name)
    elif args.move == "preview":
        preview(load(), args.key, args.value)
    else:
        data, warning = config_status()
        if warning:
            print(f"Settings warning: {warning}")
        if data is None:
            return 1
        watcher = "off" if data["pack"] == "off" else "listening" if SOCKET.is_socket() else "stopped"
        print(f"Boombox {data['pack']} · {data['volume']}% · {watcher} · Send {send_level()}")
        if inhibited():
            print("Automatic cues paused by Bail, Hold or Send.")
        print(f"Settings {CONFIG_FILE}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError, subprocess.SubprocessError, wave.Error, EOFError) as error:
        sys.exit(f"boombox: {error}")
