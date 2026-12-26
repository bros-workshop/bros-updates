"""Print two notice cards for Studio's System Notices page, drawn by the code that draws them on the desktop."""

import base64
import io
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core/lib"))
from notices import model, render

EVENTS = (model.Event("kickflip", "good", "window-moved"),
          model.Event("hyprland", "error", "preview", "No screen that way, bro.",
                      "Use Super + Ctrl + Shift + Left or Right to move it one desktop."))


def picture(raster):
    out = io.BytesIO()
    raster.save(out, "PNG", compress_level=1)
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


def cards(deck):
    colors = model.palette(deck)
    for event in EVENTS:
        card = model.friendly(event)
        raster, (x, y, width, height) = render.image(card, colors)
        yield {
            "seconds": model.BASE_SECONDS[card.severity], "color": colors[card.severity],
            "width": raster.width // render.DPI, "height": raster.height // render.DPI,
            "image": picture(raster),
            # a Problem's edge brightens once as it arrives (Session.frame in core/lib/notices/main.py)
            "lit": picture(render.image(card, colors, .9)[0]) if card.severity == "bad" else "",
        }


def main():
    try:
        deck = json.loads(Path(os.environ.get("HYPRBRO_DECK") or model.state_dir() / "deck.json").read_text())
    except (OSError, ValueError):
        deck = {}
    print(json.dumps({"gap": render.GAP, "cards": list(cards(deck))}))


if __name__ == "__main__":
    main()
