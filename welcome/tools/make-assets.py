#!/usr/bin/env python3
"""Welcome's preview stills, cut from the components' own approved renders (never re-drawn by Welcome).

    python3 -I welcome/tools/make-assets.py [--icons-showcase PNG]   -> welcome/assets/*.jpg (16:9, 480 px wide; JPEG because Qt reads WebP only with qt6-imageformats)

Sources (all committed in the repo; `*/shots/` are not in releases, so the cut stills live in welcome/assets/):
welcome/assets/anim (Burn and its fire colors), drip/shots (other open/close effects), zone/shots (savers), bouncer/shots (lock scenes),
fit/shots (folders), Fit's own icon builder showcase (glass vs candy; pass --icons-showcase, rendered offline by
`fit/icons/build.py --showcase` with a deck whose fit.icon_style is candy — the showcase draws both styles).
Live previews (the real desktop, Bouncer's own thumbnails in your deck colors) always win at runtime; these are
the fallbacks for rigs or sandboxes where a live preview isn't possible."""
import argparse
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageFilter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
OUT = HERE.parent / "assets"
W, H = 480, 270
BG = (11, 13, 18)
BURN_STILLS = ("fx-burn", "fire-inferno", "fire-spirit", "fire-hellfire", "fire-palette")


def fit169(im: Image.Image, pad: bool = False) -> Image.Image:
    im = im.convert("RGB")
    if pad:
        canvas = Image.new("RGB", (W, H), BG)
        s = min(W / im.width, H / im.height) * 0.92
        sm = im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.LANCZOS)
        canvas.paste(sm, ((W - sm.width) // 2, (H - sm.height) // 2))
        return canvas
    r = W / H
    if im.width / im.height > r:
        nw = int(im.height * r)
        x = (im.width - nw) // 2
        im = im.crop((x, 0, x + nw, im.height))
    else:
        nh = int(im.width / r)
        y = (im.height - nh) // 2
        im = im.crop((0, y, im.width, y + nh))
    return im.resize((W, H), Image.LANCZOS)


def save(im: Image.Image, name: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / f"{name}.jpg"
    im.save(p, quality=86, optimize=True, progressive=True)
    print(f"{p.relative_to(ROOT)}  {p.stat().st_size // 1024} KB")


def fit_ratio(im: Image.Image, w: int, h: int, pad: bool = True) -> Image.Image:
    """Any aspect into w x h: padded on the house background (type specimens), else cropped."""
    im = im.convert("RGB")
    canvas = Image.new("RGB", (w, h), BG)
    s = min(w / im.width, h / im.height) * (0.94 if pad else 1)
    sm = im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.LANCZOS)
    canvas.paste(sm, ((w - sm.width) // 2, (h - sm.height) // 2))
    return canvas


def lock_extras() -> None:
    """Round 3: the lock screen chapter's other choices, cut from Bouncer's own committed renders."""
    b = ROOT / "bouncer" / "shots"
    s28 = Image.open(b / "28-presets-neon-goldenera-terminal-minimal.webp")
    hw, hh = s28.width // 2, s28.height // 2
    for i, name in enumerate(("neon", "golden-era", "terminal", "minimal")):
        x, y = (i % 2) * hw, (i // 2) * hh
        save(fit169(s28.crop((x, y, x + hw, y + hh))), f"lock-vibe-{name}")
    # CRT strength: the same corner of the band edge, magnified, so the scanlines and fringes read at tile size
    s32 = Image.open(b / "32-crt-subtle-medium-full.webp")
    cw = s32.width // 3
    top = int(s32.height * 0.535)
    for i, name in enumerate(("subtle", "medium", "full")):
        reg = s32.crop((i * cw + 2, top, (i + 1) * cw - 2, s32.height - 2))
        save(fit169(reg), f"lock-crt-{name}")
    s20 = Image.open(b / "20-crt-off-subtle-full.webp")
    c0 = s20.crop((0, 0, s20.width // 3, s20.height))
    save(fit169(c0.crop((int(c0.width * 0.05), int(c0.height * 0.08), int(c0.width * 0.40), int(c0.height * 0.42)))), "lock-crt-off")
    s24 = Image.open(b / "24-clocks-neon-classic-glitch.webp")
    rh = s24.height // 3
    for i, name in enumerate(("neon", "classic", "glitch")):
        save(fit169(s24.crop((0, i * rh, s24.width, (i + 1) * rh)), pad=True), f"lock-clock-{name}")
    s27 = Image.open(b / "27-fonts-chakra-orbitron-michroma-sharetech.webp")
    fw, fh = s27.width // 2, s27.height // 2
    for i, name in enumerate(("chakra-petch", "orbitron", "michroma", "share-tech-mono")):
        x, y = (i % 2) * fw, (i // 2) * fh
        im = fit_ratio(s27.crop((x, y, x + fw, y + fh)), 480, 150)
        OUT.mkdir(parents=True, exist_ok=True)
        pth = OUT / f"lock-font-{name}.jpg"
        im.save(pth, quality=86, optimize=True, progressive=True)
        print(f"{pth.relative_to(ROOT)}  {pth.stat().st_size // 1024} KB")
    s17 = Image.open(b / "17-ambient-shadows-bokeh-lavalamp.webp")
    cw, rh = s17.width // 3, s17.height // 3
    for i, name in enumerate(("shadows", "bokeh", "lavalamp")):
        save(fit169(s17.crop((cw, i * rh, 2 * cw, (i + 1) * rh))), f"lock-ambient-{name}")


def strip_frame(path: Path, n: int, i: int, top_frac: float = 0.86) -> Image.Image:
    im = Image.open(path)
    fw = im.width / n
    return im.crop((int(i * fw) + 3, 3, int((i + 1) * fw) - 3, int(im.height * top_frac)))


def shipped_stills(lock_only: bool) -> None:
    """Rebuild fallbacks in a release checkout using just the shipped component artwork."""
    OUT.mkdir(parents=True, exist_ok=True)
    lock = ROOT / "bouncer" / "customize" / "previews"
    groups = [
        ("vibe", "preset", ("neon", "golden-era", "terminal", "minimal")),
        ("clock", "clock_style", ("neon", "classic", "glitch")),
        ("font", "fonts", ("chakra-petch", "orbitron", "michroma", "share-tech-mono")),
        ("crt", "crt", ("off", "subtle", "medium", "full")),
        ("ambient", "ambient", ("shadows", "bokeh", "lavalamp")),
    ]
    for label, owner_key, values in groups:
        for value in values:
            shutil.copyfile(lock / f"{owner_key}-{value}.jpg", OUT / f"lock-{label}-{value}.jpg")
    if lock_only:
        return
    for value in ("monolith", "plasma", "rainglass", "oilslick", "prism", "wallpaper"):
        shutil.copyfile(lock / f"background-{value}.jpg", OUT / f"lock-{value}.jpg")
    for name in ("fx-stardust", "fx-liquid", "fx-portal", "fx-scatter", *BURN_STILLS):
        shutil.copyfile(OUT / "anim" / f"{name}.jpg", OUT / f"{name}.jpg")
    for name in ("folders-aero", "folders-smoked", "icons-glass", "icons-candy"):
        with Image.open(ROOT / "fit" / "customize" / "previews" / f"{name}.webp") as image:
            save(fit169(image), name)
    shutil.copyfile(ROOT / "zone/customize/previews/saver-nightmarket.jpg", OUT / "saver-nightmarket.jpg")
    for saver in ("starfield", "plasma", "burnout"):
        with Image.open(ROOT / "zone" / "customize" / "previews" / f"saver-{saver}.webp") as image:
            image.seek(image.n_frames // 2)
            save(fit169(image), f"saver-{saver}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--icons-showcase", help="Fit's icon showcase PNG (glass + candy sections)")
    ap.add_argument("--only", choices=["lock-extras"], help="cut just one group (leaves the other stills as committed)")
    ap.add_argument("--shipped", action="store_true", help="use the artwork distributed with the owner pages")
    a = ap.parse_args()
    if a.shipped or not (ROOT / "bouncer" / "shots" / "28-presets-neon-goldenera-terminal-minimal.webp").is_file():
        shipped_stills(a.only == "lock-extras")
        return 0
    if a.only == "lock-extras":
        lock_extras()
        return 0
    d = ROOT / "drip" / "shots"
    for name, f, i in (("fx-stardust", "stardust-dark.webp", 3), ("fx-liquid", "liquid.webp", 3), ("fx-portal", "portal.webp", 2),
                       ("fx-scatter", "scatter.webp", 2)):
        save(fit169(strip_frame(d / f, 6, i)), name)
    for name in BURN_STILLS:
        shutil.copyfile(OUT / "anim" / f"{name}.jpg", OUT / f"{name}.jpg")
    z = ROOT / "zone" / "shots"
    for name in ("starfield", "plasma", "burnout"):
        im = Image.open(z / f"{name}-strip.webp")
        n = max(1, round(im.width / (im.height * 0.8 * 16 / 9)))
        save(fit169(strip_frame(z / f"{name}-strip.webp", n, max(0, n // 2 - 1), 0.80)), f"saver-{name}")
    shutil.copyfile(ROOT / "zone/customize/previews/saver-nightmarket.jpg", OUT / "saver-nightmarket.jpg")
    b = ROOT / "bouncer" / "shots"
    s15 = Image.open(b / "15-scenes-monolith-plasma-rainglass.webp")
    cw, ch = s15.width // 3, s15.height // 3
    for row, col, name in ((0, 1, "monolith"), (1, 2, "plasma"), (2, 1, "rainglass")):
        save(fit169(s15.crop((col * cw, row * ch, (col + 1) * cw, (row + 1) * ch))), f"lock-{name}")
    s16 = Image.open(b / "16-scenes-oilslick-prism.webp")
    cw, ch = s16.width // 3, s16.height // 2
    for row, col, name in ((0, 1, "oilslick"), (1, 1, "prism")):
        save(fit169(s16.crop((col * cw, row * ch, (col + 1) * cw, (row + 1) * ch))), f"lock-{name}")
    wp = Image.open(ROOT / "longboard" / "decks" / "golden-era" / "wallpaper.jpg")
    save(fit169(wp.resize((960, 540)).filter(ImageFilter.GaussianBlur(10))), "lock-wallpaper")
    fo = Image.open(ROOT / "fit" / "shots" / "folders-v5.webp")
    save(fit169(fo.crop((20, 995, 345, 1140)), pad=True), "folders-aero")
    save(fit169(fo.crop((370, 995, 695, 1140)), pad=True), "folders-smoked")
    lock_extras()
    if a.icons_showcase:
        sc = Image.open(a.icons_showcase)
        save(fit169(sc.crop((24, 64, 624, 334)), pad=True), "icons-glass")
        save(fit169(sc.crop((24, 654, 624, 924)), pad=True), "icons-candy")
    return 0


if __name__ == "__main__":
    sys.exit(main())
