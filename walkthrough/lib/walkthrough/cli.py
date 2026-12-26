"""bro tutorial — Linux 101 as a short film on your own desktop.

    bro tutorial                     the whole thing: where everything is, terminal commands, how we fix things
                                     (picks up where you stopped)
    bro tutorial house               Show Me Around, the short house tour (bro show me around)
    bro tutorial files               one chapter: files (where is everything), terminal, fixing
    bro tutorial again               from the top
    bro tutorial --text [CHAPTER]    the same, as text in this terminal
    bro tutorial stop | status [--json]
    bro tutorial set pace relaxed|normal|quick      bro tutorial set turns on|off      get | unset [KEY]
    bro tutorial set voice on|off    whether the guide talks in the house tour
    bro tutorial check               every beat is safe to run and every command it teaches exists
    bro tutorial plan CHAPTER [--json]   the beats this machine would play
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time

from . import chapters, env, safety, state, text

sys.path.append(str(env.ROOT / "core/lib"))
from quick_args import Parser  # noqa: E402

SAY = {cid: chapters.load_raw(cid)["chapter"]["say"] for cid in env.ALL}
SUBCOMMANDS = ["stop", "status", "set", "get", "unset", "check", "plan"]   # lingo checks its catalog against this


def _parser() -> argparse.ArgumentParser:
    p = Parser(prog="bro tutorial", description=f"Linux 101 with {chapters.TUTORIAL_GUIDE} on your desktop.",
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument("words", nargs="*", help="house | files | terminal | fixing | all | again, or stop / status / set / get / "
                                            "unset / check / plan")
    p.add_argument("--text", action="store_true", help="the same tutorial as text, in this terminal")
    p.add_argument("--pace", choices=chapters.PACE, help="relaxed, normal or quick (this time only)")
    p.add_argument("--no-turns", action="store_true", help="do every step yourself, without asking (this time only)")
    p.add_argument("--from", dest="start", default="", help=argparse.SUPPRESS)
    p.add_argument("--json", action="store_true", help=argparse.SUPPRESS)
    return p


def _chapters_from(words: list[str]) -> tuple[list[str], bool, bool]:
    picked, again, everything = [], False, False
    for w in words:
        w = w.lower()
        if w in ("again", "restart", "over"):
            again = True
        elif w in ("all", "everything", "linux", "overview"):
            everything = True
        elif chapters.resolve(w):
            c = chapters.resolve(w)
            if c not in picked:
                picked.append(c)
    if not picked:
        everything = True
    return picked, again, everything


def page(st: dict) -> dict:
    """What the Tutorial page in Toggles says at the top. The flag on its steps is lit once everything has been watched."""
    names = {c: chapters.load_raw(c)["chapter"]["title"] for c in env.ALL}
    done = [c for c in env.ALL if c in st["done"]]
    said = {"lamps": [1, int(len(done) == len(names))]}
    if st["playing"]:
        return said | {"title": "Playing now", "detail": names.get(state.now()) or names.get(st["chapter"], "")}
    if st["chapter"] in names:
        return said | {"title": "You stopped in " + names[st["chapter"]], "detail": "All of Linux 101 picks it up there."}
    if not done:
        return said | {"title": "Nothing watched yet", "detail": "Show Me Around takes about three minutes."}
    return said | {"title": "You’ve watched them all" if len(done) == len(names) else f"Watched {len(done)} of {len(names)}",
                   "detail": ", ".join(names[c] for c in done)}


def cmd_status(as_json: bool) -> int:
    pos = state.position()
    pid = state.running_pid()
    st = {"playing": bool(pid), "pid": pid, "chapter": pos.get("chapter", ""), "beat": pos.get("beat", ""),
          "done": pos.get("done", []), "settings": state.settings()}
    if as_json:
        print(json.dumps(dict(st, page=page(st))))
        return 0
    if pid and state.now() == env.TOUR:
        print(f"Playing now: {chapters.load_raw(env.TOUR)['chapter']['title']}. bro tutorial stop ends it.")
    elif pid:
        print(f"Playing now: {pos.get('chapter', '?')} (at {pos.get('beat', '?')}). bro tutorial stop ends it.")
    elif pos.get("chapter"):
        print(f"Stopped in {chapters.load_raw(pos['chapter'])['chapter']['title']}; bro tutorial picks it up there.")
    done = [chapters.load_raw(c)["chapter"]["title"] for c in st["done"] if c in env.ALL]
    print("Watched: " + (", ".join(done) if done else "nothing yet"))
    s = st["settings"]
    print(f"Pace: {s['pace']}   Your turns: {'on' if s['turns'] else 'off'}   "
          f"House tour voice: {'on' if s['voice'] else 'off'}")
    return 0


def cmd_stop() -> int:
    pid = state.running_pid()
    if not pid:
        print("No tutorial is playing.")
        return 0
    os.kill(pid, signal.SIGTERM)
    for _ in range(40):
        if not state.running_pid():
            break
        time.sleep(0.1)
    print("Tutorial stopped; everything it opened is put away.")
    return 0


def cmd_check(quiet: bool = False) -> int:
    from . import facts
    bad = []
    f = facts.collect()
    for cid in env.ALL:
        try:
            ch = chapters.build(cid, f)
        except Exception as e:  # noqa: BLE001
            bad.append(f"{cid}: does not load: {e}")
            continue
        bad += safety.check_chapter(ch)
        raw = chapters.load_raw(cid)
        for b in raw.get("beat", []):
            k = chapters.kind_of(b)
            if k not in chapters.KINDS:
                bad.append(f"{cid}/{b.get('id')}: unknown kind {k}")
            if k not in ("quiet", "end") and not b.get("title"):
                bad.append(f"{cid}/{b.get('id')}: no title")
            for word in ("-", "_"):
                pass
        ids = [b.get("id") for b in raw.get("beat", [])]
        if len(ids) != len(set(ids)):
            bad.append(f"{cid}: duplicate beat ids")
    for line in bad:
        print("  FAIL " + line)
    if not quiet:
        print(f"bro tutorial check: {'ok' if not bad else str(len(bad)) + ' problem(s)'}")
    return 1 if bad else 0


def cmd_settings(words: list[str]) -> int:
    verb = words[0]
    if verb == "get":
        s = state.settings()
        if len(words) > 1:
            print(json.dumps(s.get(words[1])))
        else:
            print(json.dumps(s))
        return 0
    if verb == "unset":
        state.unset(words[1] if len(words) > 1 else None)
        return 0
    if len(words) < 3:
        print("bro tutorial set pace relaxed|normal|quick   ·   bro tutorial set turns on|off   ·   "
              "bro tutorial set voice on|off", file=sys.stderr)
        return 64
    key, raw = words[1], " ".join(words[2:]).strip().lower()
    try:
        val = json.loads(raw) if raw in ("true", "false") or raw.startswith('"') else raw
    except ValueError:
        val = raw
    if key in ("turns", "voice") and val in ("on", "yes", "true", "off", "no", "false"):
        val = val in ("on", "yes", "true")
    try:
        state.put(key, val)
    except (KeyError, ValueError, PermissionError) as e:
        print(f"bro tutorial set: {e}", file=sys.stderr)
        return 64
    print(f"Tutorial {key}: {'on' if val is True else 'off' if val is False else val}")
    return 0


def _prefill(say: str) -> None:
    """Leave the next sentence at the next prompt of the HyprBro terminal (lingo's shells read it once)."""
    if not (os.environ.get("HYPRBRO_TERM") and sys.stdout.isatty()):
        return
    try:
        d = env.runtime().parent / "lingo"
        d.mkdir(parents=True, exist_ok=True)
        tty = os.ttyname(sys.stdout.fileno())
        (d / "next-command").write_text(f"{tty}\n{int(time.time())}\n{say}\n")
    except OSError:
        pass


def play(cids: list[str], args, everything: bool) -> int:
    from .director import Director
    s = state.settings()
    pace = args.pace or s["pace"]
    turns = s["turns"] and not args.no_turns
    if state.running_pid():
        print("A tutorial is already playing. bro tutorial stop ends it.")
        return 1
    knobs = [k for k in os.environ if k.startswith("HYPRBRO_WALK_")]
    if knobs and not os.environ.get("HYPRBRO_HYPR_SIG"):
        # test-only settings without a nested test compositor named: never play on the real desktop
        print(f"bro tutorial: {', '.join(sorted(knobs))} are for tests and need HYPRBRO_HYPR_SIG; not playing.",
              file=sys.stderr)
        return 3
    why = ""
    if not env.live_allowed():
        why = "There's no desktop here, so here's the text version."
    elif env.bailed():
        why = "Bail is on, so no film for now (bro unbail brings the effects back). Here's the text version."
    elif env.send_level() == "locked-in":
        why = "A game is running, so the film waits. Here's the text version."
    if why or args.text:
        if why:
            print(why)
        return text.show(cids)
    if sys.stdout.isatty():
        print(f"▶ {', '.join(chapters.load_raw(c)['chapter']['title'] for c in cids)} — playing on your screen. "
              "Space pauses, ← → step, Esc stops.")
    d = Director(cids, start_beat=args.start, pace=pace, turns=turns, all_chapters=everything)
    rc = d.run()
    if rc != 0:
        print(f"The tutorial stopped: {d.result.removeprefix('error: ')}. The text version: bro tutorial --text")
        return rc
    if d.result == "stopped":
        print(f"Stopped. {SAY[env.TOUR]} starts the tour again." if d.playing == env.TOUR
              else "Stopped. bro tutorial picks up where you left off.")
        return 0
    if d.next_say:
        print(f"Next up: {d.next_say}")
        _prefill(d.next_say)
    elif d.done:
        print("That's the tutorial. Any part again: bro tutorial files, terminal or fixing.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    words = [w for w in args.words]
    verb = words[0].lower() if words else ""
    if verb == "stop":
        return cmd_stop()
    if verb == "status":
        return cmd_status(args.json or "--json" in words)
    if verb == "check":
        return cmd_check()
    if verb in ("set", "get", "unset"):
        return cmd_settings(words)
    if verb == "plan":
        cid = chapters.resolve(words[1]) if len(words) > 1 else "files"
        ch = chapters.build(cid or "files")
        if args.json:
            print(json.dumps(ch, ensure_ascii=False))
        else:
            for b in ch["beats"]:
                print(f"{b['id']:<14} {b['kind']:<6} {b.get('seconds', 0):>5}s  {b.get('title', '')}")
        return 0
    cids, again, everything = _chapters_from(words)
    if again and cids != [env.TOUR]:        # replaying the house tour leaves your place in Linux 101 alone
        state.forget()
    if everything:
        pos = state.position()
        start = pos.get("chapter") if not again and pos.get("chapter") in env.CHAPTERS else env.CHAPTERS[0]
        cids = env.CHAPTERS[env.CHAPTERS.index(start):]
        if not args.start and not again and pos.get("chapter") == start:
            args.start = pos.get("beat", "")
    if args.text:
        return text.show(cids)
    return play(cids[:1] if not everything else cids, args, everything)
