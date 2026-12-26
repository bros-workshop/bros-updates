#!/usr/bin/env python3
"""Read and change notice settings or inspect local notice details."""

import argparse
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core/lib"), str(ROOT / "lingo/lib")]
from notices import model, quiet, settings
from quick_args import Parser


def build_parser():
    parser = Parser(prog="bro notices", description=__doc__)
    sub = parser.add_subparsers(dest="command")
    get = sub.add_parser("get", help="read notice settings")
    get.add_argument("key", choices=settings.DEFAULTS, nargs="?")
    set_value = sub.add_parser("set", help="change a notice setting")
    set_value.add_argument("key", choices=settings.DEFAULTS)
    set_value.add_argument("value")
    reset = sub.add_parser("unset", help="restore one or all notice settings to their defaults")
    reset.add_argument("key", choices=settings.DEFAULTS, nargs="?")
    log = sub.add_parser("log", help="show the local notice log")
    log.add_argument("--dialog", action="store_true", help="open the log in a readable window")
    status = sub.add_parser("status", help="check Do Not Disturb and its timer")
    status.add_argument("--json", action="store_true", help=argparse.SUPPRESS)
    hold = sub.add_parser("quiet", help="quiet notifications for a while")
    hold.add_argument("duration", nargs="+", help="minutes or a duration such as 1h")
    sub.add_parser("resume", help="end the current Do Not Disturb timer")
    return parser


def parse_value(key, text):
    if key in ("enabled", "swipe"):
        booleans = {"on": True, "true": True, "off": False, "false": False}
        if text not in booleans:
            raise ValueError(f"Choose on or off for {key}.")
        return booleans[text]
    if key == "duration":
        if text.isascii() and text.isdecimal():
            value = int(text)
            if settings.valid(key, value):
                return value
        raise ValueError(f"Choose a whole number from {settings.DURATION_MIN} to {settings.DURATION_MAX} percent.")
    if key == "click":
        if text not in settings.CLICK_MODES:
            raise ValueError("Choose open or dismiss for notification clicks.")
        return text
    if text not in settings.POSITIONS:
        raise ValueError("Choose " + ", ".join(settings.POSITIONS[:-1]) + " or " + settings.POSITIONS[-1] + ".")
    return text


def read_log():
    current = model.state_dir() / "notices.jsonl"
    chunks = []
    for file in (current.with_suffix(".jsonl.1"), current):
        try:
            fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            continue
        with os.fdopen(fd, "rb") as stream:
            attrs = os.fstat(stream.fileno())
            if not stat.S_ISREG(attrs.st_mode) or attrs.st_uid != os.getuid() or attrs.st_nlink != 1:
                raise OSError("Unsafe notice log.")
            contents = stream.read(model.LOG_LIMIT)
            chunks.append(contents.decode("utf-8", errors="replace").rstrip("\n"))
    return "\n".join(chunk for chunk in chunks if chunk)


def main():
    args = build_parser().parse_args()
    try:
        if args.command == "status":
            print(json.dumps({"page": quiet.page(quiet.read())}) if args.json else quiet.describe(quiet.read()))
        elif args.command == "quiet":
            print(quiet.describe(quiet.start(quiet.minutes(args.duration))))
        elif args.command == "resume":
            print(quiet.describe(quiet.resume(quiet.read())))
        elif args.command == "set":
            settings.save(args.key, parse_value(args.key, args.value))
        elif args.command == "unset":
            settings.reset(args.key)
        elif args.command == "log":
            if args.dialog:
                if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
                    raise ValueError("Open the notice log from the desktop or use bro notices log.")
                subprocess.Popen(
                    [sys.executable, "-I", "-B", str(Path(__file__).with_name("log_dialog.py"))],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            else:
                print(read_log() or "No notices recorded yet.")
        else:
            values = settings.load()
            key = getattr(args, "key", None)
            if key:
                print(json.dumps(values[key]) if key not in ("position", "click") else values[key])
            else:
                print(json.dumps(values))
    except (ImportError, OSError, ValueError) as exc:
        print(f"bro notices: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
