# Licenses — longboard

| what | license | notes |
|---|---|---|
| all code in `longboard/` (lib, bin, hooks, tools, tests, schema) | MIT (HyprBro) | |
| `decks/*/wallpaper.jpg` | MIT (HyprBro) | generated from code and seeds with `tools/wallgen.py`; `tools/wallzalgo.py` renders the four Zalgo panels, and `tools/abracadabro/` Abracadabro's pictures, its lock picture and the rabbit in `../rain/scenes/rabbit/` |
| `wallpapers/mikes-shot.jpg` ("Mike's Shot") | [CC0-1.0](https://creativecommons.org/publicdomain/zero/1.0/) | Photo by Mike. Mike dedicated this photograph to the public domain. |
| `wallpapers/collection.json`, set cards and thumbnails made at runtime | MIT (HyprBro) | |
| `customize/plates/*` | MIT (HyprBro) | The bar, a BrOS window and notices, drawn by their own code and taken apart by color (`tools/color-plates.py`). |
| `customize/previews/windows/*`, `customize/previews/preferences/*.webp` | MIT (HyprBro) | The Windows samples and loops are screen recordings of staged windows on bundled deck art and the house wallpaper. The preference tiles show the desktop order and Bouncer’s lock-screen motifs. |
| `decks/*/desktop.jpg`, `decks/*/desktop.mp4`, `shots/*` | MIT (HyprBro) | pictures and films of our own nested test sessions |
| glyphs drawn into `hackerman/wallpaper.jpg` | — | rendered at build time with Noto Sans / Noto Sans Mono / Noto Sans CJK (SIL OFL 1.1, system packages). Only images made with the fonts are shipped, never the font files; the OFL places no restriction on such output. |

Nothing third-party is vendored. The only photo shipped is Mike's own (above). Formats implemented from public docs: Noctalia palette v2 / TOML config
(docs.noctalia.dev), JSON Schema 2020-12 (subset validator written from the spec).
