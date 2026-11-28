"""Exercise the lock CLI, opt-in boundary and real offscreen slider timeline."""
import json
import os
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
    env["HYPRBRO_MOTION"] = "less"
    render("still", "hud")
    render("reference", "hud", "--slide_effect", "none")
    def hud(folder):
        return Image.open(home / folder / "hud.png").convert("RGB")
    assert not ImageChops.difference(hud("still"), hud("reference")).getbbox()
    print("PASS slider default, deck and personal gates, CLI set/get/unset, clipped 30 Hz pass, eight clear frames, settlement, idle, reduced motion")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        main(Path(tmp))
