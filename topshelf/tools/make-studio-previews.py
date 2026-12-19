#!/usr/bin/env python3
"""Build the published Studio examples from Top Shelf's isolated Noctalia capture sheet."""

import importlib.util
import json
from pathlib import Path

OWNER = Path(__file__).resolve().parents[1]
PAGE = OWNER / "plugin/assets/customize/topshelf.json"
EXAMPLES = "assets/customize/examples"
COMMAND = [
    "python3",
    "-I",
    "{root}/topshelf/plugin/bin/shelf-preview.py",
    "{key}",
    "{json}",
    "--output",
    "{output}",
]
spec = importlib.util.spec_from_file_location("shelf_preview", OWNER / "plugin/bin/shelf-preview.py")
preview = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preview)


def poster(key, value, suffix):
    if key in ("meters", "meter_color_overrides", "segments") or (key, suffix) == ("profile", "hud"):
        path = f"{EXAMPLES}/{key}-{suffix}.png"
        preview.render(key, value).save(OWNER / "plugin" / path)
        return {"image": path}
    path = f"{EXAMPLES}/{key}-{suffix}.webp"
    preview.render(key, value).save(OWNER / "plugin" / path, lossless=True, method=5)
    return {"image": path}


def event_loop(value):
    path = f"{EXAMPLES}/event-{value}-motion.webp"
    phases = (0, 0.28, 0.72, 0.94, 1, 0.86, 0.46, 0.12)
    frames = [preview.render("island_events", [value], phase) for phase in phases]
    frames[0].save(
        OWNER / "plugin" / path,
        save_all=True,
        append_images=frames[1:],
        loop=0,
        duration=[250, 75, 75, 70, 1040, 85, 85, 80],
        lossless=True,
        method=5,
    )
    return path


def main():
    doc = json.loads(PAGE.read_text())
    for section in doc["sections"]:
        for option in section["options"]:
            key = option["key"]
            kind = option["type"]
            default = option.get("default")
            fallback = None
            for choice in option.get("choices", []):
                val = choice["value"]
                candidate = [val] if kind in ("multi", "order") else val
                name = str(val).lower() if val is not None else "auto"
                choice["preview"] = poster(key, candidate, name)
                if key == "island_events":
                    choice["preview"]["loop"] = event_loop(val)
                if type(default) is type(val) and val == default:
                    fallback = choice["preview"]
            option["preview"] = dict(fallback or poster(key, default, "default"), argv=COMMAND)
            if option.get("tiles") == {"size": "strip"}:
                del option["tiles"]
    PAGE.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
