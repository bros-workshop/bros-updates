#!/usr/bin/env python3
"""Draw the menu style and startup menu posters from Drop In's layout model and a fictional entry tree."""
from pathlib import Path
import sys

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "limine"))
import gen_limine as menu
import limfont
import limlayout
import limscene
from dropin_common import DEFAULT_DROPIN, DEFAULT_PALETTE, hex_rgb


def main(output):
    size = (1152, 648)
    deck = {"palette": DEFAULT_PALETTE, "dropin": DEFAULT_DROPIN}
    font = limfont.build()
    output.mkdir(parents=True, exist_ok=True)
    for style in ("neon", "minimal"):
        config = menu.block(deck, size, "boot():/fixture.png", style=style)
        values = dict(line.split(": ", 1) for line in config.splitlines() if ": " in line)
        colors = {
            "default": values["term_foreground"],
            "branding": values["interface_branding_colour"],
            "help": values["interface_help_colour"],
            "help_bright": values["interface_help_colour_bright"],
            "ansi6": values["term_palette"].split(";")[6],
        }
        colors = {key: tuple(round(c * 255) for c in hex_rgb(v)) for key, v in colors.items()}
        if style == "neon":
            canvas, grid, _, _ = menu.neon_scene(*size, deck, font)
        else:
            grid = limlayout.Grid(*size, margin=int(values["term_margin"]))
            canvas = limscene.dither(menu.wallpaper(*size, deck["palette"]))

        def draw(wait):
            texts, _ = limlayout.layout(grid, limlayout.example_tree(), selected=1, timeout_running=wait != "wait",
                                        branding=values["interface_branding"], timeout_text=wait)
            return Image.fromarray(limlayout.render(canvas, grid, texts, font, colors))

        draw("5").resize((384, 216), Image.Resampling.LANCZOS).save(output / (style + ".webp"), quality=90, method=6)
        if style == "neon":
            # The lower half, close enough to read the countdown.
            for wait in ("4", "10", "wait"):
                draw(wait).crop((288, 324, 864, 648)).save(output / f"startup-menu-{wait}.png", optimize=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "previews")
