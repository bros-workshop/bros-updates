#!/usr/bin/env python3
"""The Night Market saver, offscreen (no compositor): it is the lock screen's scene, so it fades in over the
desktop, moves, holds an opaque still at the hand-off, follows the lock screen's colors and Night Market
settings (deck and bouncer.toml), and keeps one settled frame when less motion is asked for.

Usage: test/nightmarket.py [path/to/hyprbro-zone]"""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from PIL import Image, ImageChops, ImageStat

zone = Path(__file__).resolve().parents[1]
binary = Path(sys.argv[1] if len(sys.argv) > 1 else zone / "build/hyprbro-zone").resolve()
TIMES = (0.05, 8.0, 8.5, 30.0, 40.1)
failed = []


def check(name, good, detail=""):
    print(("PASS " if good else "FAIL ") + "nightmarket: " + name + (f" ({detail})" if detail and not good else ""))
    if not good:
        failed.append(name)


def render(world, name, deck=None, toml=None, env=None, level="full-send",
           times=TIMES, duration=40, fps=10):
    home = world / name / "home"
    config = home / ".config/hyprbro"
    config.mkdir(parents=True)
    runtime = home / "run"
    runtime.mkdir(mode=0o700)
    if toml:
        (config / "bouncer.toml").write_text(toml)
    deck_file = world / name / "deck.json"
    deck_file.write_text(json.dumps(deck or {}))
    out = world / name / "frames"
    run = subprocess.run(
        [binary, "render", "nightmarket", "--out", out, "--size", "640x360", "--duration", str(duration),
         "--fps", str(fps), "--times", ",".join(map(str, times)), "--deck", deck_file, "--level", level],
        env={"HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"),
             "XDG_STATE_HOME": str(home / ".local/state"), "XDG_CACHE_HOME": str(home / ".cache"),
             "XDG_DATA_HOME": str(home / ".local/share"), "XDG_RUNTIME_DIR": str(runtime),
             "PATH": "/usr/bin", **(env or {})},
        capture_output=True, text=True, timeout=240)
    if run.returncode:
        raise SystemExit(f"FAIL nightmarket: render {name}: {run.stdout}{run.stderr}")
    return {t: Image.open(out / f"nightmarket-{t:06.2f}.png").convert("RGB") for t in times}


def distance(a, b):
    """Mean channel difference, 0..255."""
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3


with tempfile.TemporaryDirectory(prefix="zone-nightmarket-") as scratch:
    world = Path(scratch)
    plain = render(world, "plain")
    check("starts on the desktop and fades into the street", distance(plain[0.05], plain[8.0]) > 20,
          f"{distance(plain[0.05], plain[8.0]):.1f}")
    check("the street moves", distance(plain[8.0], plain[8.5]) > 0.05, f"{distance(plain[8.0], plain[8.5]):.3f}")
    still = plain[40.1]
    check("the hand-off still is the street, not black or flat", max(ImageStat.Stat(still).stddev) > 20)

    walk = render(world, "walk", deck={"bouncer": {"nightmarket_walk": True}})
    check("follows the lock screen's camera walk", distance(walk[30.0], plain[30.0]) > 3,
          f"{distance(walk[30.0], plain[30.0]):.2f}")
    # Follow the live camera well past the old 46-second stop. One
    # sample per second is enough to catch a discontinuity at the seam.
    tour = render(world, "tour", deck={"bouncer": {"nightmarket_walk": True}},
                  times=(149, 599, 600, 601), duration=610, fps=1)
    check("the crossing and the opening block differ", distance(tour[149], tour[600]) > 12,
          f"{distance(tour[149], tour[600]):.2f}")
    before, after = distance(tour[599], tour[600]), distance(tour[600], tour[601])
    check("the walk continues through ten minutes without a cut",
          min(before, after) > .4 and max(before, after) < 2.5 * min(before, after),
          f"steps {before:.2f}, {after:.2f}")
    deck_props = render(world, "props", deck={"bouncer": {"nightmarket_props": True}})
    check("follows the lock screen's props (deck)", distance(deck_props[8.0], plain[8.0]) > 0.5,
          f"{distance(deck_props[8.0], plain[8.0]):.2f}")
    file_props = render(world, "props-file", toml="[background]\nnightmarket_props = true\n")
    check("follows the lock screen's props (bouncer.toml)", distance(file_props[8.0], deck_props[8.0]) < 0.01,
          f"{distance(file_props[8.0], deck_props[8.0]):.3f}")
    red = render(world, "colors", deck={"palette": {"rainbow": ["#ff0000", "#aa0000"], "accent": "#ff0000",
                                                    "accent2": "#aa0000"}})
    check("takes the deck's colors", distance(red[8.0], plain[8.0]) > 3, f"{distance(red[8.0], plain[8.0]):.2f}")
    calm = render(world, "calm", deck={"bouncer": {"nightmarket_walk": True}}, env={"HYPRBRO_MOTION": "less"})
    check("less motion keeps one settled frame", distance(calm[8.0], calm[30.0]) == 0
          and max(ImageStat.Stat(calm[8.0]).stddev) > 20, f"{distance(calm[8.0], calm[30.0]):.3f}")
    chill = render(world, "chill", level="chill")
    check("chill renders the same street, smaller inside", distance(chill[8.0], plain[8.0]) < 12,
          f"{distance(chill[8.0], plain[8.0]):.2f}")
    written = [p for p in (world / "plain/home").rglob("*") if p.is_file() and ".cache" not in p.parts]
    check("writes nothing into the home it reads", not written, str(written[:3]))

sys.exit(1 if failed else 0)
