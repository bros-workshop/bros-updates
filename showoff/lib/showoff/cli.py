"""bro show off — the automated BrOS demo reel. `build_parser()` is what Lingo's catalog check walks."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import director, env, reel


def _size(s: str) -> tuple[int, int]:
    try:
        w, h = s.lower().split("x")
        return int(w), int(h)
    except ValueError:
        raise argparse.ArgumentTypeError("size is WIDTHxHEIGHT, e.g. 1600x900")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="bro show", description="Show Off: the automated BrOS demo reel.")
    sub = p.add_subparsers(dest="cmd")
    off = sub.add_parser("off", help="play the demo reel on this desktop (any key ends it; nothing is saved)")
    off.add_argument("--motion", choices=["full", "less"], help="override the motion preference for this show")
    off.add_argument("--short", action="store_true", help="the 30-second cut (decks, effects, cube)")
    off.add_argument("--only", metavar="ACTS", help="just these acts, comma-separated: " + ",".join(reel.ACT_IDS[1:-1]))
    off.add_argument("--plan", action="store_true", help="print the reel this desktop would get, play nothing")
    off.add_argument("--json", action="store_true", help="with --plan: the whole plan as JSON")
    off.add_argument("--headless", type=_size, metavar="WxH", help=argparse.SUPPRESS)       # tests: no window
    off.add_argument("--frames", type=Path, metavar="DIR", help=argparse.SUPPRESS)          # tests: PNG frames
    off.add_argument("--frame-every", type=float, default=0.25, help=argparse.SUPPRESS)
    off.add_argument("--record", type=Path, metavar="FILE", help=argparse.SUPPRESS)         # tests: a clip
    off.add_argument("--log-dir", type=Path, help=argparse.SUPPRESS)
    sub.add_parser("stop", help="end a running show now (your desktop comes back as it was)")
    sub.add_parser("status", help="is a show on right now?")
    return p


def main(argv: list[str]) -> int:
    p = build_parser()
    a = p.parse_args(argv)
    if a.cmd is None:
        print("bro show off            the BrOS demo reel, right here (about a minute; any key ends it)\n"
              "bro show off --short    the 30-second cut\n"
              "bro show off --plan     what this desktop would show, without playing it\n"
              "bro show off stop       end a running show")
        return 0
    if a.cmd == "stop":
        if director.stop_running():
            print("Show's over.")
        else:
            print("No show is on.")
        return 0
    if a.cmd == "status":
        d = director.running()
        if d:
            print(f"showing off (pid {d.get('pid')}, about {d.get('total', 0):.0f} s long)")
            return 0
        print("no show on")
        return 1
    only = [x.strip() for x in a.only.split(",") if x.strip()] if a.only else None
    if only:
        bad = [x for x in only if x not in reel.ACT_IDS[1:-1]]
        if bad:
            print(f"bro show off: no act called {', '.join(bad)} (acts: {', '.join(reel.ACT_IDS[1:-1])})", file=sys.stderr)
            return 64
    show = director.Show(motion=a.motion, length="short" if a.short else "full", only=only, headless=a.headless,
                         frames=a.frames, frame_every=a.frame_every, record=a.record, log_dir=a.log_dir)
    if a.plan:
        level, tier = env.send_level(), env.tier()
        try:
            plan = show.plan(level=level, tier=tier)
        except Exception as e:          # a broken deck install: say so, don't trace
            print(f"bro show off: couldn't build the reel ({e})", file=sys.stderr)
            return 1
        if a.json:
            print(json.dumps(plan, indent=1))
            return 0
        print(f"BrOS show off · {plan['total']:.0f} s · motion {plan['motion']} ({show.motion_why}) · Send {level}")
        for act in plan["acts"]:
            print(f"  {act['start']:5.1f}s  {act['id']:<6} {act['kicker']}: {act['title']}")
        notes = []
        if env.bailed():
            notes.append("bailed right now: the show won't start until `bro unbail`")
        if level == "locked-in":
            notes.append("locked in (a game is running): the show waits for the game to end")
        for n in notes:
            print("  note: " + n)
        return 0
    try:
        return show.run()
    except director.Refused as e:
        print(f"bro show off: {e}", file=sys.stderr)
        return 3
    except Exception as e:
        print(f"bro show off: the stage didn't come up ({e}). Your desktop is untouched.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
