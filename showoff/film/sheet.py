"""The show's beat sheet as everything reads it: film/shots.json with Bruddy's switches applied.

shots.json is written with all three of Bruddy's pieces in. Each can be switched off there ("bruddy": {"pass": ...,
"campfire": ..., "roulette": ...}) and comes out without touching the rest:
  pass      the six added bars after Hellfire (a clip). Off: the section and its shot are gone, everything after is
            six bars earlier (shots, sections, cues, voice cues), and Hackerman arrives by the Prism wipe again.
  campfire  Hellfire's last six bars play from a clip of themselves with Bruddy over the burn. Off: that shot is
            live again and joins the Hellfire shot before it.
  roulette  the roulette and the outro's desk play from one clip with his heads. Off: the roulette plays from its
            plain clip (the live show) or live (the film rig), and the outro's desk is live.

    from sheet import load;  d = load()                      # as switched in the file
    load({"pass": False})                                     # the same, with overrides
    python3 -I sheet.py [--no pass,campfire] > resolved.json  # for tools that want a plain file (the score)
"""
import copy
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BAR_KEYS = ("bar", "drag_bar", "type_bar", "enter_bar", "until_bar", "end_bar", "reopen_bar")


def load(switch: dict | None = None, path: Path | None = None) -> dict:
    d = copy.deepcopy(json.loads((path or HERE / "shots.json").read_text()))
    on = {"pass": True, "campfire": True, "roulette": True, **(d.get("bruddy") or {}), **(switch or {})}
    d["bruddy"] = on
    # pieces that are whole shots or sections of their own
    gone = [s for s in d["sections"] if s.get("bruddy") and not on.get(s["bruddy"], True)]
    for g in sorted(gone, key=lambda s: -s["bar"]):
        at, n = g["bar"], g["bars"]
        d["sections"] = [s for s in d["sections"] if s is not g]
        d["shots"] = [s for s in d["shots"] if not (s.get("bruddy") == g["bruddy"])]
        for group in (d["sections"], d["shots"], d.get("cues", []), d.get("voice", [])):
            for x in group:
                for k in BAR_KEYS:
                    if k in x and x[k] >= at + n:
                        x[k] = x[k] - n
        d["bars"] -= n
    shots = []
    for s in d["shots"]:
        for piece, how in (s.get("in_without") or {}).items():
            if not on.get(piece, True):
                s["in"] = how
        for piece, clip in (s.get("bruddy_clip") or {}).items():
            if on.get(piece, True):
                s["as_clip"] = clip
            else:
                s.pop("clip_from", None)
        if s.get("joins") and not s.get("as_clip") and shots and shots[-1].get("deck") == s.get("deck") \
                and shots[-1]["kind"] == "desk" and not shots[-1].get("as_clip"):
            shots[-1]["bars"] += s["bars"]                   # live again: one continuous desk shot
            if s.get("beats"):
                shots[-1]["beats"] = (shots[-1].get("beats", "") + "; " + s["beats"]).strip("; ")
            continue
        shots.append(s)
    d["shots"] = shots
    for sec in d["sections"]:
        for piece, clip in (sec.get("bruddy_clip") or {}).items():
            if on.get(piece, True):
                sec["as_clip"] = clip
            elif sec.get("live_clip"):
                sec["as_clip"] = sec["live_clip"]
        if sec.get("live_clip") and "as_clip" not in sec:
            sec["as_clip"] = sec["live_clip"]
    return d


def score_name(d: dict) -> str:
    """Which rendered score goes with this sheet: the show's files carry one per length ("score", "score-86", ...)."""
    return "score" if d["bruddy"].get("pass", True) else f"score-{d['bars']}"


if __name__ == "__main__":
    off = {}
    if "--no" in sys.argv:
        off = {k: False for k in sys.argv[sys.argv.index("--no") + 1].split(",") if k}
    json.dump(load(off), sys.stdout, indent=1, ensure_ascii=False)
