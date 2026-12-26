#!/usr/bin/env python3
"""Draw the menu style and startup menu posters: the dial, and the text menu with a fictional entry tree."""
from pathlib import Path
import sys

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "limine"))
import gen_limine as menu
import limdial
import limfont
import limlayout
import limscene
from dropin_common import DEFAULT_DROPIN, DEFAULT_PALETTE, hex_rgb


def main(output):
    size = (1152, 648)
    deck = {"palette": DEFAULT_PALETTE, "dropin": DEFAULT_DROPIN}
    output.mkdir(parents=True, exist_ok=True)

    def dial(scale=1, wait=0):
        return limdial.titled(limdial.dial(*(scale * side for side in size), deck["palette"], wait), "")

    # MenuStage.qml shows the two styles until the real menu is drawn, so they are as sharp as that one.
    dial().save(output / "neon.png", optimize=True)
    # The middle of it, close enough to read the countdown.
    for name, wait in (("4", 4), ("10", 10), ("wait", 0)):
        dial(2, wait).crop((576, 294, 1728, 942)).convert("RGB").save(
            output / f"startup-menu-{name}.jpg", quality=92, subsampling=0, optimize=True, progressive=True)

    values = dict(line.split(": ", 1) for line in menu.block(deck, size, "", style="minimal").splitlines() if ": " in line)
    colors = {
        "default": values["term_foreground"],
        "branding": values["interface_branding_colour"],
        "help": values["interface_help_colour"],
        "help_bright": values["interface_help_colour_bright"],
        "ansi6": values["term_palette"].split(";")[6],
    }
    grid = limlayout.Grid(*size, margin=int(values["term_margin"]))
    canvas = limscene.dither(menu.wallpaper(*size, deck["palette"]))
    texts, _ = limlayout.layout(grid, limlayout.example_tree(), selected=1, timeout_running=True,
                                branding=values["interface_branding"], timeout_text="5")
    Image.fromarray(limlayout.render(canvas, grid, texts, limfont.build(),
                                     {key: tuple(round(c * 255) for c in hex_rgb(v)) for key, v in colors.items()})).save(
        output / "minimal.png", optimize=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "previews")
