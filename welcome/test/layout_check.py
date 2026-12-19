#!/usr/bin/env python3
"""Checks one `qs ipc call welcome measure` snapshot (JSON on stdin or a file): every option label Welcome shows must be
fully readable. Used by test/nested-layout.sh for every chapter and every options page at 1280x720 and 1920x1080
logical. A label is a Text tagged `lbl:*` (option headers, chips, tiles, hexes, app names, the pager's tabs, the
moves' titles). Rules:
  1. no label's rectangle intersects an occluder: the header (lil bro, title, sub, toast line), lil bro, the gem
     rail, the footer, the pager, a floating toast pill (labels inside those occluders are their own, so a label is
     only checked against occluders that don't contain it);
  2. a label inside the options viewport lies fully inside it (nothing half-clipped at the edges);
  3. no label is elided or wider than its box (`truncated`, implicitWidth > width);
  4. the card itself is on screen;
  5. (optional) extra rectangles (e.g. a window the tour must not cover, from hyprctl) must not intersect the card.
    python3 -I layout_check.py SNAPSHOT.json [--avoid x,y,w,h ...]   -> exit 0 ok, 1 problems (printed)"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import argparse
import json
import sys


def inter(a, b, eps=0.5):
    return (min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"]) > eps and
            min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"]) > eps)


def inside(a, b, eps=1.0):
    return (a["x"] >= b["x"] - eps and a["y"] >= b["y"] - eps and a["x"] + a["w"] <= b["x"] + b["w"] + eps
            and a["y"] + a["h"] <= b["y"] + b["h"] + eps)


def problems(d: dict, avoid: list[dict] | None = None) -> list[str]:
    out = []
    where = f"{d.get('chapter')}[{d.get('screen', {}).get('w')}x{d.get('screen', {}).get('h')}" + \
            (f" p{d.get('page', 0) + 1}/{d.get('pages')}" if (d.get("pages") or 0) > 1 else "") + "]"
    scr = {"x": 0, "y": 0, "w": d["screen"]["w"], "h": d["screen"]["h"]}
    if not inside(d["card"], scr, 2):
        out.append(f"{where}: the card {d['card']} is off screen")
    occ = d.get("occluders") or []
    vp = d.get("viewport")
    for lab in d.get("labels") or []:
        r = lab["rect"]
        if r["w"] <= 0 or r["h"] <= 0:
            continue
        name = f"{lab['kind']} \"{lab['text'][:40]}\""
        for o in occ:
            if inside(r, o["rect"], 0.5):
                continue                                  # it's that occluder's own label (the pager's tabs, the footer)
            if inter(r, o["rect"]):
                out.append(f"{where}: {name} {r} is covered by the {o['name']} {o['rect']}")
        if lab.get("inBody") and vp and not inside(r, vp):
            out.append(f"{where}: {name} {r} is cut off by the options area {vp}")
        if lab.get("inApps") and d.get("apps") and not inside(r, d["apps"]) and not d.get("appsScrolls"):
            out.append(f"{where}: {name} {r} is cut off by the apps list {d['apps']} and nothing says it scrolls")
        if not inside(r, scr, 1):
            out.append(f"{where}: {name} {r} is off screen")
        if lab.get("truncated") or (not lab.get("wraps") and lab.get("width", 0) > 0 and lab.get("implicitWidth", 0) > lab["width"] + 1):
            out.append(f"{where}: {name} is cut short (needs {lab.get('implicitWidth')} px, has {lab.get('width')})")
    for a in avoid or []:
        if inter(d["card"], a, 1):
            out.append(f"{where}: the card {d['card']} stands in front of {a}")
    return out


def tour_pixels(d, frame):
    """The first-login marker must agree with a capture of the actual output.

    A delegate with an entrance delay can report both rectangles even when
    the user's frame contains only the glass card. Check each title's ink.
    """
    from PIL import Image, ImageStat

    titles = [label for label in d["labels"] if label["kind"] == "tour"]
    if d["chapter"] != "hello" or sorted(label["text"] for label in titles) != ["Full", "Quick"]:
        return ["expected both first-login routes on the Welcome card"]
    failures = []
    with Image.open(frame) as photo:
        sx, sy = photo.width / d["screen"]["w"], photo.height / d["screen"]["h"]
        for label in titles:
            r = label["rect"]
            region = photo.crop((round(r["x"] * sx), round(r["y"] * sy),
                                 round((r["x"] + r["w"]) * sx), round((r["y"] + r["h"]) * sy)))
            # Golden Era's empty glass varies by under 5 gray levels here.
            # Both lit and unselected route labels vary by more than 60.
            if not region.width or not region.height or ImageStat.Stat(region.convert("L")).stddev[0] < 24:
                failures.append(f"{frame}: {label['text']} has a layout box but no legible title")
    return failures


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("snapshot", nargs="?", default="-")
    ap.add_argument("--avoid", action="append", default=[], help="x,y,w,h the card must not cover")
    ap.add_argument("--ready-pages", metavar="CHAPTER", help="print the page count once this chapter has visible content")
    ap.add_argument("--expect-chapter")
    ap.add_argument("--expect-page", type=int)
    ap.add_argument("--expect-pages", type=int)
    ap.add_argument("--tour-frame", help="verify the Quick and Full titles in this matching Golden Era screenshot")
    a = ap.parse_args()
    d = json.load(sys.stdin if a.snapshot == "-" else open(a.snapshot))
    if a.ready_pages is not None:
        if d["chapter"] != a.ready_pages or not d["labels"]:
            return 1
        if not d["pages"] and d["stage"] not in ("apps", "moves"):
            return 1
        print(d["pages"])
        return 0
    avoid = []
    for s in a.avoid:
        x, y, w, h = (float(v) for v in s.split(","))
        avoid.append({"x": x, "y": y, "w": w, "h": h})
    probs = problems(d, avoid)
    if a.tour_frame:
        probs.extend(tour_pixels(d, a.tour_frame))
    if a.expect_chapter is not None:
        if (d["chapter"], d["page"], d["pages"]) != (a.expect_chapter, a.expect_page, a.expect_pages):
            probs.append(f"expected {a.expect_chapter} page index {a.expect_page} of {a.expect_pages} pages, "
                         f"measured {d['chapter']} index {d['page']} of {d['pages']}")
        if not d["labels"]:
            probs.append(f"{a.expect_chapter}: snapshot contains no visible labels")
    for p in probs:
        print(p)
    return 1 if probs else 0


if __name__ == "__main__":
    sys.exit(main())
