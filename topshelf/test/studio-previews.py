#!/usr/bin/env python3
"""Check that every shipped fallback matches the owner renderer and every editor changes its sample."""

import argparse
import importlib.util
import json
from pathlib import Path

from PIL import Image, ImageChops, ImageSequence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plugin", type=Path, default=Path(__file__).resolve().parents[1] / "plugin")
    args = parser.parse_args()
    plugin = args.plugin.resolve()
    spec = importlib.util.spec_from_file_location("shelf_preview", plugin / "bin/shelf-preview.py")
    preview = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(preview)
    catalog = json.loads((plugin / "assets/customize/topshelf.json").read_text())
    entries = [o for section in catalog["sections"] for o in section["options"]]
    assert len(entries) == len({o["key"] for o in entries})
    choices = loops = 0
    for option in entries:
        key, kind, saved = option["key"], option["type"], option.get("default")
        command = option["preview"]["argv"]
        assert "{json}" in command and "{key}" in command and "{output}" in command, key
        current = preview.render(key, saved)
        with Image.open(plugin / option["preview"]["image"]) as still:
            assert still.size == (768, 432) and still.convert("RGB").tobytes() == current.tobytes(), key
        tiles = option.get("choices", [])
        for tile in tiles:
            value = tile["value"]
            candidate = [value] if kind in ("multi", "order") else value
            with Image.open(plugin / tile["preview"]["image"]) as image:
                assert image.convert("RGB").tobytes() == preview.render(key, candidate).tobytes(), (
                    key,
                    value,
                )
            choices += 1
            if "loop" in tile["preview"]:
                with Image.open(plugin / tile["preview"]["loop"]) as clip:
                    frames = [frame.convert("RGB").tobytes() for frame in ImageSequence.Iterator(clip)]
                assert len(set(frames)) >= 5 and preview.render(key, candidate).tobytes() in frames, (
                    key,
                    value,
                )
                loops += 1
        if kind in ("slider", "number"):
            draft = option["max"] if saved != option["max"] else option["min"]
        elif kind == "toggle":
            draft = not saved
        elif kind == "map":
            draft = {"cpu": "accent", "ram": "heat"}
        elif kind == "order":
            draft = list(reversed(saved))
        elif kind == "multi":
            draft = [tile["value"] for tile in tiles[:2]]
        else:
            draft = next(tile["value"] for tile in tiles if tile["value"] != saved)
        # Require visual content below the title to change when the value changes.
        body = (0, 76, 768, 410)
        diff = ImageChops.difference(current.crop(body), preview.render(key, draft).crop(body))
        assert diff.getbbox(), f"Unchanged preview body: {key} = {draft!r}"
    assert (
        preview.render("island_events", None).tobytes() != preview.render("island_events", []).tobytes()
    )
    assert (
        preview.render("island_events", ["timer", "media"]).tobytes()
        != preview.render("island_events", ["deck", "media"]).tobytes()
    )
    print(f"{len(entries)} selected/draft pairs, {choices} choice tiles, {loops} distinct motion clips")


if __name__ == "__main__":
    main()
