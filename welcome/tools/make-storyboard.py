#!/usr/bin/env python3
"""Storyboard boards for welcome/shots/ from the captures of test/nested.sh (the real UI in a hidden nested Hyprland).

    python3 -I welcome/tools/make-storyboard.py [CAPTURE_DIR]   (default ~/.cache/hyprbro/tmp/welcome/nested)

Writes: storyboard.webp (every chapter in order, captioned), lilbro-vs-plain.webp (the guide on and off),
apps-and-moves.webp, and a few full-size chapter stills (10-…)."""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SRC = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / ".cache/hyprbro/tmp/welcome/nested"
OUT = Path(__file__).resolve().parent.parent / "shots"
BG = (8, 9, 13)
RAINBOW = [(255, 69, 69), (255, 146, 43), (255, 223, 68), (69, 218, 114), (56, 217, 222), (81, 133, 255), (182, 105, 255)]


def font(size, bold=False):
    for f in ("/usr/share/fonts/inter/Inter.ttc", "/usr/share/fonts/TTF/Inter-Regular.ttf"):
        try:
            return ImageFont.truetype(f, size, index=(6 if bold else 0) if f.endswith(".ttc") else 0)
        except OSError:
            continue
    return ImageFont.load_default()


def hud(size):
    f = Path(__file__).resolve().parents[2] / "bouncer/fonts/chakra-petch/ChakraPetch-Medium.ttf"
    try:
        return ImageFont.truetype(str(f), size)
    except OSError:
        return font(size)


def rule(d, x, y, w):
    n = len(RAINBOW)
    for i in range(w):
        t = i / max(1, w - 1) * (n - 1)
        a, b = RAINBOW[int(t)], RAINBOW[min(n - 1, int(t) + 1)]
        f = t - int(t)
        d.point((x + i, y), tuple(int(a[k] + (b[k] - a[k]) * f) for k in range(3)))
        d.point((x + i, y + 1), tuple(int(a[k] + (b[k] - a[k]) * f) for k in range(3)))


def board(items, cols, tw, title, name, sub=""):
    th = tw * 9 // 16
    cap = 34
    pad = 22
    rows = (len(items) + cols - 1) // cols
    W = pad + cols * (tw + pad)
    H = 96 + rows * (th + cap + pad) + pad
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    d.text((pad, 22), title, font=font(30, True), fill=(240, 242, 248))
    if sub:
        d.text((pad, 60), sub, font=font(15), fill=(139, 147, 167))
    rule(d, pad, 88, W - 2 * pad)
    for i, (f, label) in enumerate(items):
        x = pad + (i % cols) * (tw + pad)
        y = 104 + (i // cols) * (th + cap + pad)
        try:
            src = Image.open(SRC / f"{f}.png").convert("RGB").resize((tw, th), Image.LANCZOS)
        except OSError:
            continue
        im.paste(src, (x, y))
        d.rectangle((x - 1, y - 1, x + tw, y + th), outline=RAINBOW[i % len(RAINBOW)])
        d.text((x, y + th + 8), label, font=hud(15), fill=(232, 236, 244))
    OUT.mkdir(parents=True, exist_ok=True)
    im.save(OUT / f"{name}.webp", quality=82, method=6)
    print(f"{OUT / name}.webp {im.size} {(OUT / f'{name}.webp').stat().st_size // 1024} KB")


def still(f, name, w=1600):
    try:
        im = Image.open(SRC / f"{f}.png").convert("RGB")
    except OSError:
        return
    im = im.resize((w, w * im.height // im.width), Image.LANCZOS)
    im.save(OUT / f"{name}.webp", quality=84, method=6)
    print(f"{OUT / name}.webp {(OUT / f'{name}.webp').stat().st_size // 1024} KB")


CHAPTERS = [("hello", "00 · hello — the star on Ride it like Mike"), ("apps-steam-warming", "01 · apps first — Steam warming up"),
            ("deck-hellfire", "02 · deck — riding Hellfire, live"), ("wallpaper", "03 · wallpaper — one · infinite · variations"),
            ("glass-0.9", "04 · glass — active 90 %, live"), ("borders-4", "05 · borders — 4 px, live"),
            ("motion", "06 · motion — how bouncy"), ("effects", "07 · open and close effects"),
            ("cube", "08 · the cube — swipe three fingers"), ("cursor", "09 · cursor — big cursor energy"),
            ("icons", "10 · icons and folder glass"), ("bar-hud", "11 · the bar — HUD layout, live"),
            ("lock", "12 · lock screen — the scene first"), ("saver", "13 · screensaver and idle"), ("plasma", "14 · plasma"),
            ("power", "15 · power levels + Lift"), ("moves-2", "16 · the moves — game tutorial"),
            ("done", "17 · you're set — summary, Steam sign-in, arcade")]

if __name__ == "__main__":
    board(CHAPTERS, 3, 600, "BrOS Welcome — the first run, every chapter",
          "storyboard", "captured from the real UI in a hidden nested Hyprland (test/nested.sh): the desktop behind the card is the live preview")
    board([("hello", "guide: lil bro (default)"), ("hello-plain", "guide: just the facts"),
           ("deck-lilbro", "lil bro: the ring with a visor + the bro line"), ("deck-plain", "just the facts: plain headline, no mascot")],
          2, 800, "The guide, on and off (one switch)", "lilbro-vs-plain", "lil bro lives only in Welcome's card; `bro welcome --guide plain` or \"just the facts\" on the hello screen")
    board([("hello", "hello: \"don't show this again\" starts checked; the star on Ride it like Mike"),
           ("apps-steam-warming", "apps first: Steam installs first and updates itself in the background"),
           ("apps-steam-ready", "sign in to Steam now: Steam's own window takes username + password"),
           ("apps-steam-signed-in", "signed in (Welcome only reads yes/no from Steam's own file)"),
           ("done", "the end: sign in to Steam, the arcade, the box again"), ("pause", "Esc: the pause card has the box too")],
          2, 800, "Round 2: apps first, Steam's own sign-in, don't show this again", "round2-apps-steam-autostart",
          "captured from the real UI in a hidden nested Hyprland; the app installer is the installer's app-queue interface (a stand-in in the test)")
    board([("moves-talk", "move 7 — talk to your computer"), ("moves-panic", "move 10 — the panic key, taught for real")],
          2, 800, "Learn the moves", "apps-and-moves")
    for f, n in (("hello", "10-hello"), ("deck-hellfire", "11-deck-live"), ("glass-0.9", "12-glass-samples"),
                 ("lock", "13-lock-scenes"), ("power", "14-power-hexes"), ("apps-steam-warming", "15-apps"), ("done", "16-done-summary"),
                 ("apps-steam-ready", "17-apps-steam-sign-in"), ("pause", "18-pause-card")):
        still(f, n)
