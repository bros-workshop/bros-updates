#!/usr/bin/env python3
"""Take the pictures for Studio's Top Shelf tiles from the real bar.

bar-tiles.py OUTPUT_DIR [SETTING...]   on a private desktop at 3x, 1280 logical pixels wide, with nothing open
bar-tiles.py OUTPUT_DIR crops          anywhere: these are cut from the captures that are already there

Each choice is put on through lib/tryon.py, the way Studio does it, and cut out of the screen. Nothing is saved.
The meters show the readings in BUSY, which the bar takes only in a shell started with TOPSHELF_TESTBED=1.
"""
import io
import json
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image

TOP = Path(__file__).resolve().parents[1]
WIDE = 1280
END = {"left": lambda w: 0, "right": lambda w: WIDE - w, "center": lambda w: (WIDE - w) / 2}
FLOAT = {"placement": "floating", "top_margin": 10, "side_margin": 12}
RACK = [("ts_io", 360, 0, 40, -14)]
# setting -> (what is on with it, [(where, how wide, from the top, how high)] for the tile, the same for the large picture)
CUTS = {
    "profile": ({}, [("left", 236, 0, 58), ("right", 236, 0, 58)], [("left", 427, 0, 60), ("center", 427, 0, 60), ("right", 427, 0, 60)]),
    "placement": ({"top_margin": 10, "side_margin": 12}, [("left", 170, 0, 92)], [("left", 420, 0, 92), ("right", 420, 0, 92)]),
    "corners": (FLOAT, [("left", 118, 4, 64)], None),
    "trim": (FLOAT, [("left", 118, 4, 64)], None),
    "workspaces": ({}, [("ts_spaces workspaces", 118, 0, 48, -26)], None),
    "clock_size": ({}, [("ts_clock clock", 210, 0, 46, 29)], None),
    "clock_style": ({}, [("left", 225, 0, 46, 110)], [("left", 420, 0, 46)]),
    "meter_style": ({}, [("ts_io", 118, 0, 40, -10)], RACK),
    "meter_colors": ({}, [("ts_io", 210, 0, 40, -60)], RACK),
    "values": ({}, [("ts_io", 118, 0, 40, -10)], RACK),
    "spark_style": ({"history_style": "classic"}, [("ts_io", 44, 0, 40, -127)], RACK),
    "net_spark": ({"history_style": "classic"}, [("ts_io", 44, 0, 40, 136)], RACK),
    "battery_colors": ({"battery_skin": "segments"}, [("ts_cell", 124, 0, 44, -8)], None),
    "show_battery": ({}, [("right", 316, 0, 46)], None),
    "power_button": ({}, [("right", 210, 0, 46)], None),
    "clock_position": ({}, [("left", 330, 0, 46), ("center", 330, 0, 46)], None),
    "island": ({}, [("center", 340, 0, 46)], None),
    "island_events": ({}, [("center", 220, 0, 46)], None),
    "notify_style": ({}, [("center", 520, 0, 260)], None),
    "app_icon_style": ({}, [("center", 240, 0, 84, -92)], None),
    "accent_style": ({}, [("center", 272, 82, 72, -66)], [("center", 424, 38, 262)]),
    "panels": ({}, [("center", 560, 48, 190)], [("center", 800, 40, 360)]),
}
# These show once something has happened, or in a panel.
PLAYS = {"island", "island_events", "app_icon_style", "notify_style"}
ONLY = {"notify_style": ["island"]}     # the others have their own captures
PANELS = {"accent_style": ["hyprbro/topshelf:shelf"], "panels": ["control-center", "audio"]}
# These are narrower or start further along than the others.
NUDGE = {("meter_style", "ring"): 37, ("meter_style", "slashes"): 4, ("values", False): 39, ("clock_size", "normal"): -27}
# Cards with more in them than the volume has.
CARD = {"media": ("center", 240, 0, 84, -92), "notifications": ("center", 240, 0, 84, -92), "charging": ("center", 300, 0, 46),
        "send": ("center", 330, 0, 46), "deck": ("center", 280, 0, 46)}
BUSY = {"cpu": {"usagePercent": 74, "tempC": 78}, "gpu": {"usagePercent": 46}, "ram": {"usagePercent": 63, "usedMb": 10140},
        "net": {"rxBytesPerSec": 2.4e6, "txBytesPerSec": 3.1e5},
        "past": {"cpu": [[v] for v in (.12, .18, .55, .22, .16, .38, .52, .66, .81, .74)],
                 "gpu": [[v] for v in (.08, .1, .3, .72, .64, .6, .41, .3, .26, .46)],
                 "net": [[v * 1e6, u * 1e5] for v, u in ((.1, .4), (.2, .4), (1.1, .9), (2.9, 2), (2.2, 4), (.7, 2.6), (.4, .8), (1.3, 1), (2, 2.2), (2.4, 3.1))]}}
BUSY_KEYS = {"meter_style", "meter_colors", "values", "spark_style", "net_spark"}
# setting -> the part of its choices' captures in assets/customize/examples
CROPS = {"history_style": (214, 92, 588, 190), "battery_skin": (300, 84, 674, 176), "battery_hearts": (300, 84, 674, 176),
         "battery_pixel": (300, 84, 674, 176), "pill_finish": (40, 92, 726, 344),
         "weather": (80, 215, 690, 365), "viz": (240, 220, 540, 350),
         "clock_pm": (64, 132, 704, 300),
         **dict.fromkeys(("extra_start", "extra_center", "extra_end"), (288, 240, 481, 279))}
WIDER = {("history_style", "classic"): (196, 92, 612, 190)}


def shoot(high=100):
    """The top of the screen as it is."""
    shot = subprocess.run(["grim", "-g", f"0,0 {WIDE}x{high}", "-"], check=True, capture_output=True).stdout
    return Image.open(io.BytesIO(shot)).convert("RGB")


def cut(shot, spots, where, wide, top, high, along=0):
    if where in END:
        x = END[where](wide) + along
    else:
        lane, middle, _ = next(spots[name] for name in where.split() if name in spots)
        x = {"start": middle, "center": WIDE / 2 + middle, "end": WIDE - middle}[lane] - wide / 2 + along
    scale = shot.width / WIDE
    return shot.crop([round(v * scale) for v in (x, top, x + wide, top + high)])


def save(sheet, to):
    sheet.quantize(256, method=Image.MEDIANCUT, dither=Image.Dither.NONE).save(to, optimize=True)
    print(to.name, to.stat().st_size)


def picture(shot, spots, cuts, width):
    parts = [cut(shot, spots, *c) for c in cuts]
    gap = 12
    sheet = Image.new("RGB", (max(p.width for p in parts), sum(p.height for p in parts) + gap * (len(parts) - 1)), "#17162b")
    y = 0
    for part in parts:
        sheet.paste(part, ((sheet.width - part.width) // 2, y))
        y += part.height + gap
    return sheet.resize((width, round(sheet.height * width / sheet.width)), Image.LANCZOS)


def called(value):
    return {None: "auto"}.get(value, str(value).lower())


def main():
    out, only = Path(sys.argv[1]), sys.argv[2:]
    page = json.loads((TOP / "plugin/assets/customize/topshelf.json").read_text())
    options = {o["key"]: o for s in page["sections"] for o in s["options"]}
    if only == ["crops"]:
        for key, box in CROPS.items():
            for choice in options[key]["choices"]:
                box_ = WIDER.get((key, choice["value"]), box)
                save(Image.open(TOP / "plugin" / choice["preview"]["image"]).convert("RGB").crop(box_),
                     out / f"{key}-{called(choice['value'])}-tile.png")
        return
    fitting = subprocess.Popen([sys.executable, "-I", TOP / "lib/tryon.py"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def say(**line):
        fitting.stdin.write(json.dumps(line) + "\n")
        fitting.stdin.flush()
        reply = json.loads(fitting.stdout.readline())
        assert reply["ok"], reply
        return reply

    assert say(hello=True)["live"], "no bar to try it on"
    for key, (base, tile, large) in CUTS.items():
        if only and key not in only:
            continue
        for choice in options[key]["choices"]:
            if choice["value"] not in ONLY.get(key, [choice["value"]]):
                continue
            say(off=True)
            spots = say(wear=base | {key: [choice["value"]] if options[key]["type"] == "multi" else choice["value"]})["spots"][""]
            time.sleep(1.2)
            if key in BUSY_KEYS:
                subprocess.run(["noctalia", "msg", "plugin", "hyprbro/topshelf:rack", "all", "seed", json.dumps(BUSY)], check=True, stdout=subprocess.DEVNULL)
                time.sleep(.4)
            value = called(choice["value"])
            nudge = NUDGE.get((key, choice["value"]), 0)
            if key == "island_events":
                tile = [CARD.get(value, CUTS[key][1][0])]
            tile_ = [(*c[:4], (c[4] if len(c) > 4 else 0) + nudge) for c in tile]
            if key in PLAYS:
                fitting.stdin.write(json.dumps({"play": {key: choice["value"]}}) + "\n")   # with the island off, nothing
                fitting.stdin.flush()
                fitting.stdout.readline()
                time.sleep(.9)
            panel = ["noctalia", "msg", "panel-toggle", *PANELS.get(key, [])]
            if key in PANELS:
                subprocess.run(panel, check=True, stdout=subprocess.DEVNULL)
                time.sleep(1.3)
            shot = shoot(400 if key in PANELS or key in ONLY else 100)
            if key in PANELS:
                subprocess.run(panel, check=True, stdout=subprocess.DEVNULL)
                time.sleep(.6)
            for cuts, width, name in ((tile_, 360, "tile"), (large, 860, "bar")):
                if cuts:
                    save(picture(shot, spots, cuts, width), out / f"{key}-{value}-{name}.png")
    fitting.stdin.close()
    fitting.wait()


if __name__ == "__main__":
    main()
