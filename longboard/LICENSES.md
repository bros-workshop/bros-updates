# Licenses — longboard

| what | license | notes |
|---|---|---|
| all code in `longboard/` (lib, bin, hooks, tools, tests, schema) | MIT (HyprBro) | |
| `decks/*/wallpaper.jpg` | MIT (HyprBro) | generated from code and seeds with `tools/wallgen.py`; `tools/wallzalgo.py` renders the four Zalgo panels |
| `wallpapers/mikes-shot.jpg` ("Mike's Shot") | [CC0-1.0](https://creativecommons.org/publicdomain/zero/1.0/) | Photo by Mike. Mike dedicated this photograph to the public domain. |
| `wallpapers/collection.json`, set cards and thumbnails made at runtime | MIT (HyprBro) | |
| `customize/previews/windows/*.webp`, `customize/previews/preferences/*.webp` | MIT (HyprBro) | The Windows samples are two staged windows on bundled deck art. The preference tiles show the deck palettes, desktop order and Bouncer’s lock-screen motifs. |
| `decks/*/preview.webp`, `shots/*` | MIT (HyprBro) | rendered by `tools/preview.py` / screenshots of our own nested test sessions |
| glyphs drawn into `root-access/wallpaper.jpg` and the preview cards | — | rendered at build time with Noto Sans / Noto Sans Mono / Noto Sans CJK (SIL OFL 1.1, system packages). Only images made with the fonts are shipped, never the font files; the OFL places no restriction on such output. |

Nothing third-party is vendored. The only photo shipped is Mike's own (above). Formats implemented from public docs: Noctalia palette v2 / TOML config
(docs.noctalia.dev), JSON Schema 2020-12 (subset validator written from the spec).
