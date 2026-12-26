"""Every Deck's own pointer, drawn once for the show at the size its stages use.

    python3 -IB showoff/film/arrows.py ICONS SIZE DECK...

Fit installs only the look that is riding, at the desktop's size. The show needs all of them, larger, and at hand
before the first frame: each becomes the theme Film-<deck> in ICONS, with the shapes the film's pointer passes over.
"""
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SHAPES = ("default", "pointer", "text")


def draw(icons: Path, size: int, name: str) -> None:
    import mouse
    import render_looks as fit
    deck = mouse.named_deck(name)
    cursor = deck.get("cursor") or {}
    look, theme = cursor.get("look") or "rainbow", "Film-" + name
    dest = icons / theme
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=icons) as work:
        path = Path(work) / "deck.json"
        path.write_text(json.dumps(deck))
        drawn = {}
        for shape in SHAPES:
            job = (shape, [size], cursor.get("animation") or "full", str(path), work, fit.S.DEFAULT_LEAN, False)
            shape, frames = (fit.B._render_shape_job((*job, "sharp", 15, [])) if look == "rainbow"
                             else fit._job((*job, look, 15)))
            drawn[shape] = frames
        shapes = fit.S.make_set("sharp", fit.S.DEFAULT_LEAN, False)
        fit.B.write_hyprcursor(str(dest), theme, drawn, work, theme, shapes)
        fit.B.write_index(str(dest), theme, theme)


if __name__ == "__main__":
    os.nice(5)
    sys.path[:0] = [str(ROOT / "fit/cursors"), str(ROOT / "fluid/lib")]
    from concurrent.futures import ProcessPoolExecutor
    icons, size, names = Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3:]
    with ProcessPoolExecutor(max_workers=max(1, min(3, (os.cpu_count() or 2) // 2))) as pool:
        for job in [pool.submit(draw, icons, size, name) for name in names]:
            job.result()
