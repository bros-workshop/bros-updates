#!/usr/bin/env python3
"""Take the bar, the Shelf, a BrOS window and three notices apart by color, for Studio's DeckStage.qml.

    color-plates.py shoot DIR     on a private desktop at 2x, 1280 logical pixels wide, with the real shell and nothing open
    color-plates.py pack DIR      DIR's pictures and freshly drawn notices -> customize/plates (needs numpy)
    color-plates.py builtin       the shell's built-in palettes -> customize/plates/builtin.json
    color-plates.py --check       fails when builtin.json is behind the shell's source

Everything is black except one color, which is white: how bright each pixel is then is that color's share of it. Any
palette is the sum of the shares times its colors, so the page repaints the real thing without running it. Take them again
when the bar, the Shelf or the Apps window looks different. Before `shoot`, freeze what moves in a copy of the plugin (the
clock, the meters), give the glass pills the color "tertiary", which nothing else here uses, and keep the light-text look."""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "longboard/customize/plates"
SHELL = ("secondary", "tertiary", "surface", "on_surface", "surface_container", "on_surface_variant", "outline_variant")
RAINBOW = tuple(f"rainbow{i}" for i in range(7))
OWN = ("accent", "accent2", "good", "warn", "bad") + RAINBOW
WINDOW = ("bg", "surface", "fg", "muted", "accent", "accent2", "warn", "bad")
SIZE = 2
EDGE = 8
# name -> (where it is on the desktop: x, y, width, height), (where it goes on the plate). In logical pixels.
BAR = {"left": ((0, 0, 345, 36), (0, 0)), "tools": ((565, 0, 422, 36), (0, 36)), "right": ((987, 0, 293, 36), (0, 72)),
       "shelf": ((416, 36, 448, 440), (0, 108)), "fill": ((400, 0, 1, 36), (440, 0))}
# The line between these two says whether the computer is online.
APPS = {"top": ((661, 61, 593, 140), (0, 0)), "list": ((661, 250, 593, 352), (0, 140))}


def builtin():
    """The table the shell compiles in, with the colors it works out from it."""
    source = (ROOT / "qoopa/src/theme/builtin_palettes.cpp").read_text()
    found = {}
    for block in source.split(".name = ")[1:]:
        modes = {}
        for mode, body in re.findall(r"\.(dark|light) =\s*FixedPaletteMode\{\s*\.palette =\s*FixedPalette\{(.*?)\}", block, re.S):
            modes[mode] = {re.sub(r"[A-Z]", lambda m: "_" + m[0].lower(), k): v.lower()
                           for k, v in re.findall(r'\.(\w+) = hex\("(#\w+)"\)', body)}
        found[re.match(r'"([^"]+)"', block)[1]] = modes
    return found


def expand(modes):
    keep = [k for k in SHELL if k != "tertiary"] + ["surface_container_high"]
    with tempfile.NamedTemporaryFile("w", suffix=".json") as file:
        json.dump({"version": 2, **modes}, file)
        file.flush()
        said = json.loads(subprocess.run(["noctalia", "theme", "--theme-json", file.name, "--both"],
                                         capture_output=True, text=True, check=True).stdout)
    return {mode: {k: said[mode][k] for k in keep} for mode in ("dark", "light")}


def check():
    ours, theirs = json.loads((OUT / "builtin.json").read_text()), builtin()
    same = list(ours) == list(theirs) and all(theirs[n][m].get(k, v) == v for n in ours for m in ours[n] for k, v in ours[n][m].items())
    sys.exit(0 if same else "builtin.json is behind the shell: run longboard/tools/color-plates.py builtin")


def shoot(folder):
    """One picture per color. The desktop's own deck.json, Noctalia palette and topshelf.toml are written over."""
    home = Path.home()
    config, state = home / ".config/noctalia", home / ".local/state/hyprbro/deck.json"
    deck = json.loads(state.read_text())
    marks = {name: f"#1234{i:02x}" for i, name in enumerate(OWN)}
    deck["title"] = " "
    deck["palette"].update({k: marks[k] for k in OWN[:5]}, rainbow=[marks[k] for k in RAINBOW])
    marked = folder / "deck.json"
    marked.write_text(json.dumps(deck))
    layer = subprocess.run([sys.executable, ROOT / "topshelf/tools/gen-noctalia.py", "--deck", marked, "--base", config, "--send", "full-send",
                            "--state-dir", state.parent, "--prism-status", "1", "--prism-controls"], capture_output=True, text=True, check=True).stdout

    def say(*words):
        subprocess.run(["noctalia", "msg", *words], stdout=subprocess.DEVNULL, check=False)

    def grab(name):
        subprocess.run(["grim", folder / f"{name}.png"], check=True)

    def bar(name, white=()):
        text = layer
        for key, mark in marks.items():
            text = text.replace(mark, "#ffffff" if key in white else "#000000")
        roles = SHELL + ("primary", "on_primary", "on_secondary", "on_tertiary", "error", "on_error", "shadow", "hover", "on_hover")
        (config / "palettes").mkdir(exist_ok=True)
        # A new name each time: the shell keeps a palette it has read.
        (config / f"palettes/plate-{name}.json").write_text(json.dumps(
            {"version": 2, "dark": {k: "#ffffff" if k in white else "#000000" for k in roles}}))
        (config / "topshelf.toml").write_text(text)
        say("color-scheme-set", "custom", f"plate-{name}")
        say("config-reload")
        time.sleep(1.1)
        say("panel-close")
        time.sleep(.5)
        say("panel-open", "hyprbro/topshelf:shelf")
        time.sleep(1.3)
        grab(f"bar-{name}")

    for color in ("black", "white"):
        subprocess.run(["magick", "-size", "1280x720", f"xc:{color}", folder / f"{color}.png"], check=True)
    say("wallpaper-set", str(folder / "black.png"))
    time.sleep(3)
    for name in SHELL + OWN:
        bar(name, (name,))
    say("wallpaper-set", str(folder / "white.png"))
    time.sleep(3)
    bar("wall")
    say("panel-close")
    say("wallpaper-set", str(folder / "black.png"))

    # The Apps window follows its Deck file. It stands on the right, as in a split.
    file = folder / "apps.json"

    def apps(white=""):
        file.write_text(json.dumps({"palette": {k: "#ffffff" if k == white else "#000000" for k in WINDOW}}))

    apps()
    beside = subprocess.Popen(["kitty"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.5)
    window = subprocess.Popen([ROOT / "bin/bro", "apps"], env={**os.environ, "HYPRBRO_DECK": str(file)})
    time.sleep(5)
    for name in WINDOW:
        apps(name)
        time.sleep(.8)
        grab(f"apps-{name}")
    beside.kill()
    window.kill()


def pack(folder):
    import numpy as np
    from PIL import Image
    sys.path.insert(0, str(ROOT / "core/lib/notices"))
    import render
    from model import Card

    def read(name):
        return np.asarray(Image.open(folder / f"{name}.png").convert("RGB")).astype(np.float32) / 255

    def taken(kind, names, extra=()):
        shots = {n: read(f"{kind}-{n}") for n in (*names, *extra)}
        # The darkest of them all is what has a color of its own. A single black picture could be a moment late.
        dark = np.minimum.reduce([shots[n] for n in names])
        return dark, {n: (shot - dark).mean(2) for n, shot in shots.items()}

    def cut(shares, parts, width, height):
        out = {}
        for name, share in shares.items():
            out[name] = np.zeros((height * SIZE, width * SIZE), np.float32)
            for (x, y, w, h), (left, top) in parts.values():
                x, y, w, h, left, top = (n * SIZE for n in (x, y, w, h, left, top))
                out[name][top:top + h, left:left + w] = share[y:y + h, x:x + w]
                # What follows it on the plate would darken its end when the page draws it smaller.
                for side, edge in ((slice(left + w, left + w + EDGE), left + w - 1), (slice(max(0, left - EDGE), left), left)):
                    beside = out[name][top:top + h, side]
                    beside[:] = out[name][top:top + h, edge:edge + 1]
        return out

    def own(dark):
        return {f"own_{c}": dark[..., i] for i, c in enumerate("rgb")}

    def save(scene, shares, parts):
        names = list(shares)
        height, width = shares[names[0]].shape
        plates = [names[i:i + 3] for i in range(0, len(names), 3)]
        for i, plate in enumerate(plates):
            pixels = np.zeros((height, width, 3), np.uint8)
            for channel, name in enumerate(plate):
                pixels[..., channel] = np.round(np.clip(shares[name], 0, 1) * 255)
            Image.fromarray(pixels).save(OUT / f"{scene}-{i}.png", optimize=True)
        return {"width": width // SIZE, "height": height // SIZE, "plates": plates, "parts": parts}

    def places(parts):
        return {name: [*to, *at[2:]] for name, (at, to) in parts.items()}

    OUT.mkdir(exist_ok=True)
    dark, shares = taken("bar", SHELL + OWN, ("wall",))
    shares["glass"] = shares.pop("tertiary")
    scenes = {"bar": save("bar", cut(own(dark) | {"wall": shares.pop("wall")} | shares, BAR, 448, 548), places(BAR))}

    # The desktop shows through a window. Here it stands alone.
    dark, shares = taken("apps", WINDOW)
    shares = cut({n: shares[n] for n in WINDOW if n not in ("warn", "bad")}, APPS, 593, 492)
    solid = np.median(sum(shares.values()))
    scenes["apps"] = save("apps", {n: s / solid for n, s in shares.items()}, places(APPS))

    cards = (Card("good", "Big Bro", "Your backup is finished.", "Every file was checked.", "2,418 files"),
             Card("warn", "BrOS", "Your disk is almost full.", "Empty the trash or move some files to your Backpack.", "6 GB left"),
             Card("bad", "BrOS", "Some new settings didn’t work.", "Your last good settings are back.", "window.rounding"))
    named = ("surface", "fg", "muted", "good", "warn", "bad")

    def notices(white=""):
        paint = {k: "#ffffff" if k == white else "#000000" for k in named}
        paint["rainbow"] = ["#ffffff" if k == white else "#000000" for k in RAINBOW]
        drawn = [np.asarray(render.image(card, paint)[0]).astype(np.float32) / 255 for card in cards]
        steps = [card.shape[0] - 28 for card in drawn]
        out, y = np.zeros((sum(steps) + 28, drawn[0].shape[1], 4), np.float32), 0
        for card, step in zip(drawn, steps):
            card[..., :3] *= card[..., 3:]
            at = out[y:y + card.shape[0]]
            at[:] = card + at * (1 - card[..., 3:])
            y += step
        return out

    dark = notices()
    shares = own(dark) | {"wall": 1 - dark[..., 3]} | {n: (notices(n) - dark)[..., :3].mean(2) for n in (*named, *RAINBOW)}
    height, width = dark.shape[:2]
    scenes["notices"] = save("notices", shares, {"cards": [0, 0, width // SIZE, height // SIZE]})
    (OUT / "plates.json").write_text(json.dumps(scenes, indent=1) + "\n")


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["shoot" | "pack" as word, folder]:
            {"shoot": shoot, "pack": pack}[word](Path(folder).resolve())
        case ["builtin"]:
            (OUT / "builtin.json").write_text(json.dumps({n: expand(m) for n, m in builtin().items()}, ensure_ascii=False, indent=1) + "\n")
        case ["--check"]:
            check()
        case _:
            sys.exit(__doc__)
