from pathlib import Path
import sys

sys.path.append(str(Path(__file__).resolve().parents[1] / "core/lib"))
from quick_args import Parser  # noqa: E402


def build_parser():
    parser = Parser(prog="bro roam")
    subs = parser.add_subparsers(dest="action")
    subs.add_parser("status", help="show current and candidate radios").add_argument("--show-names", action="store_true")
    for cmd in ("why", "now", "on", "off"):
        subs.add_parser(cmd, help={"why": "explain recent decisions", "now": "evaluate this link",
                                   "on": "enable roaming", "off": "pause roaming"}[cmd])
    setting = subs.add_parser("set", help="adjust roaming preferences")
    setting.add_argument("key", choices=("margin", "cooldown", "bands"))
    setting.add_argument("value")
    return parser
