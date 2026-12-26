"""Importable parser for the Bro Signal CLI and Lingo catalog."""

import argparse
import re
from pathlib import Path
import sys

sys.path.append(str(Path(__file__).resolve().parents[2] / "core/lib"))
from quick_args import Parser  # noqa: E402

UUID4 = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")


def parser():
    cli = Parser(prog="bro signal", description="Preview and manage BrOS reports.")
    commands = cli.add_subparsers(dest="command")
    help_text = {
        "preview": "Review a report locally.",
        "on": "Allow reports.",
        "off": "Withdraw report permission and clear the queue.",
        "now": "Request a report now.",
        "connect": "Save the private repository connection.",
        "status": "Show report settings and delivery status.",
        "name": "Choose whether the report includes your name.",
        "list": "List devices from the maintainer inbox.",
        "show": "Read a device summary from the maintainer inbox.",
    }
    for name, description in help_text.items():
        sub = commands.add_parser(name, help=description)
        if name in {"preview", "list", "show", "connect"}:
            sub.add_argument("--dialog", action="store_true")
        if name == "name":
            sub.add_argument("mode", choices=("on", "off"))
        if name == "status":
            format_flags = sub.add_mutually_exclusive_group()
            format_flags.add_argument("--json", action="store_true")
            format_flags.add_argument("--field", choices=("enabled",))
        if name == "show":
            sub.add_argument("id", nargs="?", type=machine_id)
    return cli


def machine_id(raw):
    if UUID4.fullmatch(raw) is None:
        raise argparse.ArgumentTypeError("Enter a machine ID from bro signal list.")
    return raw
