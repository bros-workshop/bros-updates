"""Boombox command line. Parser imports without desktop bindings for Lingo."""

import argparse
import errno
import json
import os
import socket
import subprocess
import sys
import time
import wave
from pathlib import Path

from events import CHIMES, EVENTS, OBSERVED, PACKS
from settings import (CHIME_KEYS, CONFIG_FILE, CUSTOM_KEYS, DRAFT_KEYS, DRAFT_PACKET_LIMIT, ROOT,
                      RUNTIME, SETTING_KEYS, SOCKET, SOUND_KEYS, STATE, UI_FILE, USER_PACKS,
                      chime_choices, config_status, cue, deck_name, import_pack, inhibited, load,
                      locked, manifest, playback_timeout, preview_choice, refresh_ui, send_level,
                      set_value, source_name, volume_percent)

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
    return post_packet(" ".join(words).encode("ascii"))


def post_packet(packet):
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
    if event == "pack" and name == "off":
        return
    volume = volume_percent(name) if event == "volume" else data["volume"]
    if event == "volume" and volume == 0:
        return
    path = preview_choice(data, event, name)
    if not path:
        raise ValueError("this pack has no cue for that event")
    if not live() or not installed() or inhibited() or volume == 0:
        return
    if event in DRAFT_KEYS:
        value = str(volume) if event == "volume" else str(path)
        packet = os.fsencode(f"try-draft {event} {value}")
        if len(packet) > DRAFT_PACKET_LIMIT:
            raise ValueError("audition path is too long")
    else:
        words = ("try-choice", event, name) if name is not None else ("try", event)
        packet = " ".join(words).encode("ascii")
    if post_packet(packet):
        return

    # Audition while Off without starting a service. Concurrent clicks are dropped.
    from desktop import LOGIN, SESSION, Gio, GLib, compositor, connect_system, dnd_clear, play_args, properties, session_path

    directory = compositor()
    if directory is None:
        return
    try:
        with locked(RUNTIME):
            if post_packet(packet):
                return
            started = time.monotonic()
            bus = connect_system()
            path_to_session = session_path(bus, directory)
            if properties(bus, LOGIN, path_to_session, SESSION).get("LockedHint") is False and dnd_clear(directory) is True:
                player = Gio.Subprocess.new(play_args(path, volume), Gio.SubprocessFlags.NONE)
                deadline = time.monotonic() + playback_timeout(path)
                loop = GLib.MainLoop()

                def check():
                    locked_now = properties(bus, LOGIN, path_to_session, SESSION).get("LockedHint") is not False
                    if inhibited() or locked_now or time.monotonic() >= deadline:
                        player.force_exit()
                        return GLib.SOURCE_REMOVE
                    return GLib.SOURCE_CONTINUE

                GLib.timeout_add(50, check)
                player.wait_async(None, lambda *_: loop.quit())
                loop.run()
                time.sleep(max(0, .30 - (time.monotonic() - started)))
    except (BlockingIOError, GLib.Error):
        pass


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
        print(json.dumps(page, indent=2))
        return 0
    if argv and argv[0].startswith("@"):
        if not live() or not installed():
            return 0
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
            print("Playback paused by Bail, Hold or Send.")
        print(f"Settings {CONFIG_FILE}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError, subprocess.SubprocessError, wave.Error, EOFError) as error:
        sys.exit(f"boombox: {error}")
