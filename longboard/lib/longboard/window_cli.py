"""Apply a window look or open a motion demo."""

import argparse
import json
import shutil

from . import deck, env, looks
from .cli import riding_now, save_values, scope_flags, warn
from .window_demo import spin


def apply_look(args):
    if args.preset == "default" or looks.PRESETS[args.group].get(args.preset) == {} or args.preset.startswith("{"):
        # A group reset drops only the group's keys. Undo can also put back
        # the sparse combination that was in use before applying a preset.
        allowed = looks.fields(args.group)
        existing = {}
        if args.preset.startswith("{"):
            witness = json.loads(args.preset)
            # Python accepts NaN and overflowed floats on input. Neither can
            # be saved as a number in the Deck's JSON settings.
            json.dumps(witness, allow_nan=False)
            if (not isinstance(witness, dict) or set(witness) != {"group", "deck", "overrides"}
                    or witness["group"] != args.group or not isinstance(witness["overrides"], dict)
                    or not witness["overrides"].keys() <= allowed):
                raise deck.DeckError("Invalid saved window settings.")
            if args.all or args.deck or not witness["deck"] or witness["deck"] != riding_now():
                raise deck.DeckError("These window settings belong to a different Deck.")
            args.deck = witness["deck"]
            existing = witness["overrides"]
        values = {f"window.{key}": value for key, value in existing.items()}
        clear = [f"window.{key}" for key in sorted(allowed - existing.keys())]
        return save_values(args, values, clear=clear)
    preset = looks.PRESETS[args.group].get(args.preset)
    if preset is None:
        raise deck.DeckError(f"choose a {args.group} preset: {', '.join(looks.PRESETS[args.group])}")
    return save_values(args, {f"window.{key}": value for key, value in preset.items()})


def build_parser():
    parser = argparse.ArgumentParser(prog="bro window", description=__doc__)
    actions = parser.add_subparsers(dest="action")
    look = actions.add_parser("look", help="apply a window appearance preset")
    scope_flags(look)
    look.add_argument("group", choices=looks.PRESETS)
    look.add_argument("preset")
    demo = actions.add_parser("spin", help="try window motion on two sample windows")
    demo.add_argument("key", choices=("wobble", "motion", "_resolved.looks.wobble", "animations.preset"))
    demo.add_argument("preset")
    preview = actions.add_parser("preview", help="render a frame in an isolated window preview session")
    preview.add_argument("session")
    preview.add_argument("key", nargs="?", default="")
    preview.add_argument("value", nargs="?", default="null")
    preview.add_argument("--replay", action="store_true")
    preview.add_argument("--close", action="store_true")
    preview.add_argument("--output", help="write a candidate frame to this PNG file")
    preview.add_argument("--session", dest="output_session", help="optional session name for candidate frames")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.action:
        parser.print_help()
        return 0
    env.require_sane_env("bro window")
    try:
        if args.action == "look":
            return apply_look(args)
        if args.action == "preview":
            from .window_preview import request

            if args.output:
                session = args.output_session or "studio-candidate"
                reply = request(session, args.session, deck.parse_value(args.key), idle=5)
                if not reply.get("ok"):
                    raise deck.DeckError(reply.get("error") or "the candidate frame is unavailable")
                shutil.copyfile(reply["image"], args.output)
            else:
                reply = request(args.session, args.key, deck.parse_value(args.value),
                                replay=args.replay, close=args.close)
                print(json.dumps(reply))
            return 0
        key = {"motion": "animations.preset", "wobble": "_resolved.looks.wobble"}.get(args.key, args.key)
        return spin(key, deck.parse_value(args.preset))
    except (deck.DeckError, ValueError, OSError) as error:
        warn(str(error))
        return 2
    except KeyboardInterrupt:
        return 130
