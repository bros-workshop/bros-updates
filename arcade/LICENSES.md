# BrOS Arcade - licenses

| what | license | notes |
|---|---|---|
| everything under `src/`, `test/`, `tools/`, `hooks/`, `bin/`, `data/` (icons rendered by the arcade itself), `Makefile`, `lingo.toml`, the docs | MIT (ours) | original work |
| `fonts/chakra-petch/ChakraPetch-{Light,Regular,Medium}.ttf` | SIL Open Font License 1.1 (`fonts/chakra-petch/OFL.txt`, unmodified) | Copyright 2018 The Chakra Petch Project Authors (https://github.com/m4rc1e/Chakra-Petch.git). Same files Bouncer ships (from github.com/google/fonts `ofl/chakrapetch`); loaded as fontconfig application fonts, never installed system-wide |

**All game content is original**: names (Grind, Night Session, Shatter, S.K.A.T.E., Hallpass, Tailgate, Cutback,
Wobbles), the skatepark layouts (`src/night_parks.inc`, built by `tools/park.py`) and the park generator,
brick layouts, drone behaviors, the Send-it, flip-pad and sticker rules, the scoring, and all art (procedural
shaders). The games follow classic *genres* (snake, chase, brick breaker, two-player snake). "S.K.A.T.E." is named after
the skateboarding playground game of the same name (a folk game, not a product). They don't reuse any
existing game's names, characters, levels, look, or sounds.

**Sound**: synthesized at runtime (`src/sfx.c`); no sound files.

Linked from the system at build time (dynamic, not shipped): SDL3 (zlib), libEGL/GLESv2 (glvnd/Mesa, MIT),
pango + cairo (LGPL-2.1 / MPL-1.1), fontconfig (MIT-style), json-c (MIT). Runtime fonts besides Chakra Petch:
Inter (`inter-font`, OFL) and JetBrains Mono (`ttf-jetbrains-mono`, OFL) from Arch.

Techniques written from scratch from common knowledge: signed-distance functions for primitives (the
well-known 2D formulas), a 13-tap downsample / tent upsample bloom, interleaved-gradient-noise dither,
xorshift64* RNG, BFS pathing.
