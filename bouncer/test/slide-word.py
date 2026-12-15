"""Exercise the lock CLI, opt-in boundary and real offscreen slider timeline."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import json
from itertools import pairwise
from pathlib import Path
import re
import subprocess
import tempfile

from PIL import Image, ImageChops

COMP = Path(__file__).resolve().parents[1]
ROOT = COMP.parent


def main(home):
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8",
           "EGL_PLATFORM": "surfaceless", "LP_NUM_THREADS": "2", "HYPRBRO_NO_LIVE": "1"}
    for key in ("CONFIG", "DATA", "CACHE", "STATE", "RUNTIME"):
        path = home / key.lower()
        path.mkdir(mode=0o700)
        env["XDG_RUNTIME_DIR" if key == "RUNTIME" else f"XDG_{key}_HOME"] = str(path)

    deck = home / "deck.json"
    env["HYPRBRO_DECK"] = str(deck)

    def run(*args):
        return subprocess.check_output(args, env=env, text=True).strip()

    cli = COMP / "bin/bro-lock"
    get = lambda: run(cli, "get", "slide_effect")
    assert get() == "none"
    data = {"name": "test", "bouncer": {"slide_effect": "ZALGO"}}
    deck.write_text(json.dumps(data))
    assert get() == "none"
    for flag in ("glitch", ["glitch"]):
        data["opt_in"] = flag
        deck.write_text(json.dumps(data))
        assert get() == "zalgo"
    del data["opt_in"]
    deck.write_text(json.dumps(data))
    del env["HYPRBRO_DECK"]  # LongBoard has no active ride in this sandbox
    run(cli, "set", "slide_effect", "zalgo")
    env["HYPRBRO_DECK"] = str(deck)
    assert get() == "zalgo"
    del env["HYPRBRO_DECK"]
    run(cli, "unset", "slide_effect")
    assert get() == "none"
    env["HYPRBRO_DECK"] = str(deck)
    data = json.loads((ROOT / "longboard/decks/zalgo/deck.json").read_text())
    data["bouncer"]["slide_effect"] = "zalgo"
    deck.write_text(json.dumps(data))

    def render(folder, mode, *args):
        return run(COMP / "build/bouncer", "render-test", "--size", "720x405", "--scale", "1.25",
                   "--out", home / folder, "--only", mode, "--crt", "off", *args)

    assert "idle: PASS" in render("state", "word-state")
    out = render("frames", "slide-word", "--background", "bokeh")
    m = re.search(r"word slot (\d+)x(\d+)\+(\d+)\+(\d+)", out)
    w, h, x, y = map(int, m.groups())
    assert w and h and "idle HUD draws in 10 s: 0" in out
    slot = (x, y, x + w, y + h)

    def frame(i):
        with Image.open(home / "frames" / f"word-{i:03}.png") as im:
            return im.convert("RGB")

    clear, settled = frame(30), frame(64)
    assert ImageChops.difference(clear.crop(slot), settled.crop(slot)).getbbox()
    for i in range(81):
        current = frame(i)
        diff = ImageChops.difference(current, clear)
        box = diff.getbbox()
        if box:
            assert x <= box[0] and y <= box[1] and box[2] <= x + w and box[3] <= y + h, (i, box, slot)
        assert (box is None) == (29 <= i <= 36), i
        if i >= 64:
            assert not ImageChops.difference(current, settled).getbbox()

    def hud(folder):
        with Image.open(home / folder / "hud.png") as im:
            return im.convert("RGB")

    # Start with a normal personal setting and the Night Market scene. Locate the
    # four words from the disabled label's actual ink so a bad split cannot pass
    # by reporting a matching (but incorrect) effect rectangle.
    del env["HYPRBRO_DECK"]
    night_deck = home / "vaporwave.json"

    def select_night_deck():
        # LongBoard hands Bouncer a resolved snapshot when a deck is active.
        night_deck.write_text(run(ROOT / "bin/bro", "deck", "show", "vaporwave"))
        env["HYPRBRO_DECK"] = str(night_deck)

    run(cli, "set", "slide_text", "third eye to unlock")
    run(cli, "set", "slide_effect", "zalgo")
    select_night_deck()
    assert get() == "zalgo" and run(cli, "get", "slide_text") == "third eye to unlock"
    night = ("--background", "nightmarket")
    render("night", "slide-word", *night)
    del env["HYPRBRO_DECK"]
    run(cli, "set", "slide_effect", "none")
    select_night_deck()
    assert get() == "none"
    render("disabled", "hud", *night)
    render("blank", "hud", *night, "--slide_text", "\u200b")
    disabled = hud("disabled")
    ink = ImageChops.difference(disabled, hud("blank"))
    left, top, _, bottom = ink.getbbox()
    columns = [x for x, visible in enumerate(ink.getprojection()[0]) if visible]
    gaps = sorted(pairwise(columns), key=lambda pair: pair[1] - pair[0], reverse=True)
    (third_last, eye_first), (eye_last, suffix_first), _ = sorted(gaps[:3])
    for i in (0, 30, 64):
        with Image.open(home / "night" / f"word-{i:03}.png") as im:
            diff = ImageChops.difference(im.convert("RGB"), disabled)
        if i == 30:
            # The split and unsplit shaders can round antialiased prefix pixels differently.
            prefix_box = (left, top, suffix_first, bottom)
            prefix_diff = diff.crop(prefix_box)
            assert max(high for _, high in prefix_diff.getextrema()) <= 1, "custom text changed during the clear beat"
            diff.paste((0, 0, 0), prefix_box)
            assert not diff.getbbox(), "pixels outside the custom prefix changed during the clear beat"
        else:
            assert diff.crop((left, top, third_last + 1, bottom)).getbbox(), "third stayed still"
            assert diff.crop((eye_first, top, eye_last + 1, bottom)).getbbox(), "eye stayed still"
            assert not diff.crop((suffix_first, 0, disabled.width, disabled.height)).getbbox(), "suffix moved"

    assert "idle: PASS" in render("unicode", "word-state", "--slide_effect", "zalgo",
                                  "--slide_text", "œil ouvert  TO  UNLOCK", "--label_case", "as-written")
    del env["HYPRBRO_DECK"]
    run(cli, "unset", "slide_text")
    run(cli, "unset", "slide_effect")
    env["HYPRBRO_DECK"] = str(deck)
    env["HYPRBRO_MOTION"] = "less"
    render("still", "hud")
    render("reference", "hud", "--slide_effect", "none")
    assert not ImageChops.difference(hud("still"), hud("reference")).getbbox()
    print("PASS slider default, deck and personal gates, CLI set/get/unset, Night Market custom prefix, steady suffix, clipped 30 Hz pass, eight clear frames, settlement, idle, reduced motion")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        main(Path(tmp))
