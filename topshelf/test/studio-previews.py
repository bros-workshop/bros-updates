#!/usr/bin/env python3
"""Check that every shipped fallback matches the owner renderer and every editor changes its sample."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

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
    native = []
    for option in entries:
        key, kind, saved = option["key"], option["type"], option.get("default")
        if (option.get("media") or {}).get("source") == "native-runtime":
            # captured from the real shell (no owner renderer can draw them): files only, checked when shipped
            assert "argv" not in option["preview"], key
            paths = [option["preview"]["image"]] + [f for tile in option.get("choices", [])
                                                     for f in (tile["preview"].get("image"), tile["preview"].get("loop")) if f]
            missing = [f for f in paths if not (plugin / f).is_file()]
            native.append(f"{key} ({len(paths) - len(missing)}/{len(paths)} files shipped)")
            continue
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
    print(f"{len(entries) - len(native)} selected/draft pairs, {choices} choice tiles, {loops} distinct motion clips"
          + (f"; native-runtime media: {', '.join(native)}" if native else ""))


if __name__ == "__main__":
    main()
