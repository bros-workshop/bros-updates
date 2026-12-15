"""bro show off — the automated BrOS demo reel. `build_parser()` is what Lingo's catalog check walks."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import director, env, reel

sys.path.insert(0, str(env.COMP_DIR.parent / "core/lib"))
from product_names import DESKTOP_PET


def _size(s: str) -> tuple[int, int]:
    try:
        w, h = s.lower().split("x")
        return int(w), int(h)
    except ValueError:
        raise argparse.ArgumentTypeError("size is WIDTHxHEIGHT, e.g. 1600x900")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="bro show", description="Show Off: the automated BrOS demo reel.")
    sub = p.add_subparsers(dest="cmd")
    off = sub.add_parser("off", help="play the demo reel on this desktop (any key ends it)")
    off.add_argument("what", nargs="?", choices=["check"], help="check: only the new show's cold open (8 s), to try it on this screen")
    off.add_argument("--motion", choices=["full", "less"], help="override the motion preference for this show")
    off.add_argument("--short", action="store_true", help="the quick cut (decks, effects, cube, Zalgo)")
    off.add_argument("--only", metavar="ACTS", help="just these acts, comma-separated: " + ",".join(reel.ACT_IDS[1:-1]))
    off.add_argument("--plan", action="store_true", help="print the reel this desktop would get, play nothing")
    off.add_argument("--json", action="store_true", help="with --plan: the whole plan as JSON")
    off.add_argument("--headless", type=_size, metavar="WxH", help=argparse.SUPPRESS)       # tests: no window
    off.add_argument("--frames", type=Path, metavar="DIR", help=argparse.SUPPRESS)          # tests: PNG frames
    off.add_argument("--frame-every", type=float, default=0.25, help=argparse.SUPPRESS)
    off.add_argument("--record", type=Path, metavar="FILE", help=argparse.SUPPRESS)         # tests: a clip
    off.add_argument("--log-dir", type=Path, help=argparse.SUPPRESS)
    sub.add_parser("stop", help="end a running show now")
    sub.add_parser("status", help="is a show on right now?")
    return p


def which(a, show, only) -> tuple[str, str]:
    """("new" | "classic", why): what `bro show off` plays on this machine right now with these options. The new show
    plays when its files are installed and match the manifest, its mixer is built for the running Hyprland, motion is
    full, and nothing asked for one of the classic reel's own options. `why` is the one line said when the classic
    reel plays in the new show's place ("" when the classic reel was simply what was asked for)."""
    if a.short or only or a.headless or a.frames or a.record or a.log_dir:
        return "classic", ""
    if show.motion == "less":
        return "classic", "less motion is on, so it's the classic reel (the calm cut)."
    from . import live
    bad = live.problems()
    return ("classic", live.stand_in_line(bad)) if bad else ("new", "")


def print_new_plan(as_json: bool) -> int:
    """`bro show off --plan` when the new show would play: its sections on the film clock, from the beat sheet."""
    from . import live
    if str(live.FILM) not in sys.path:
        sys.path.insert(0, str(live.FILM))
    import sheet                                             # the beat sheet with the pet’s switches applied
    shots = sheet.load()
    names = {d["id"]: d for d in json.loads((live.FILM / "names.json").read_text())["decks"]}
    total = shots["bars"] * 2.0
    rows = [{"start": (s["bar"] - 1) * 2.0, "seconds": s["bars"] * 2.0, "id": s["id"],
             "title": names.get(s["id"], {}).get("title", {"coldopen": "Cold open", "intro": "Boot", "arcade": "Arcade",
                                                           "roulette": "Every deck, a bar each", "outro": "Peace out", "pass": f"{DESKTOP_PET}: Pass"}.get(s["id"], s["id"])),
             "track": names.get(s["id"], {}).get("track", "")} for s in shots["sections"]]
    if as_json:
        print(json.dumps({"show": "new", "why": "", "total": total, "bars": shots["bars"], "sections": rows}, indent=1))
        return 0
    sharp = live.presenter_tools()[0] is not None
    print(f"BrOS show off · the new show · {int(total // 60)} min {int(total % 60)} s · motion full · with sound · "
          + ("at this screen's own pixels" if sharp else "in a window (a scaled screen shows it scaled up: the presenter is not installed)"))
    for r in rows:
        print(f"  {int(r['start'] // 60)}:{int(r['start'] % 60):02d}  {r['title']}" + (f"  ·  {r['track']}" if r["track"] else ""))
    notes = []
    if env.bailed():
        notes.append("bailed right now: the show won't start until `bro unbail`")
    if env.send_level() == "locked-in":
        notes.append("locked in (a game is running): the show waits for the game to end")
    for n in notes:
        print("  note: " + n)
    return 0


def main(argv: list[str]) -> int:
    p = build_parser()
    a = p.parse_args(argv)
    if a.cmd is None:
        print("bro show off            the BrOS demo reel, right here (about a minute; any key ends it)\n"
              "bro show off --short    the quick cut\n"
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
            what = {"new": "the new show", "classic": "the classic reel"}.get(d.get("show", ""), "a show")
            print(f"showing off: {what} (pid {d.get('pid')}, about {d.get('total', 0):.0f} s long)")
            return 0
        kind, why = which(build_parser().parse_args(["off"]), director.Show(), None)
        print("no show on. `bro show off` would play " + ("the new show." if kind == "new" else "the classic reel" + (f": {why}" if why else ".")))
        return 1
    only = [x.strip() for x in a.only.split(",") if x.strip()] if a.only else None
    if only:
        bad = [x for x in only if x not in reel.ACT_IDS[1:-1]]
        if bad:
            print(f"bro show off: no act called {', '.join(bad)} (acts: {', '.join(reel.ACT_IDS[1:-1])})", file=sys.stderr)
            return 64
    show = director.Show(motion=a.motion, length="short" if a.short else "full", only=only, headless=a.headless,
                         frames=a.frames, frame_every=a.frame_every, record=a.record, log_dir=a.log_dir)
    kind, why = which(a, show, only)
    if a.what == "check" and kind != "new":
        print("bro show off check: " + (why or "the check is for the new show, and the classic reel was asked for."))
        return 1
    if kind == "new" and not a.plan:
        from . import live
        show = live.LiveShow(motion=a.motion, bars="1-4" if a.what == "check" else "")
    elif why and not a.plan:
        print("bro show off: " + why)
        if why.startswith("the new show's files"):      # missing or wrong: try the download now, for next time
            from . import fetch
            fetch.start_in_background()
    if a.plan and kind == "new":
        return print_new_plan(a.json)
    if a.plan:
        level, tier = env.send_level(), env.tier()
        try:
            plan = show.plan(level=level, tier=tier)
        except Exception as e:          # a broken deck install: say so, don't trace
            print(f"bro show off: couldn't build the reel ({e})", file=sys.stderr)
            return 1
        if a.json:
            print(json.dumps(dict(plan, show="classic", why=why), indent=1))
            return 0
        print(f"BrOS show off · the classic reel · {plan['total']:.0f} s · motion {plan['motion']} ({show.motion_why}) · Send {level}")
        if why:
            print("  why the classic reel: " + why)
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
        if kind != "new" or a.what == "check":
            print(f"bro show off: the stage didn't come up ({e}).", file=sys.stderr)
            return 1
        # the new show could not start on this machine (its stage, its mixer): say so once and play the classic reel
        print(f"bro show off: the new show couldn't start here ({str(e)[:160]}), so here's the classic reel.")
        try:
            return director.Show(motion=a.motion).run()
        except director.Refused as e2:
            print(f"bro show off: {e2}", file=sys.stderr)
            return 3
        except Exception as e2:
            print(f"bro show off: the stage didn't come up ({e2}).", file=sys.stderr)
            return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
