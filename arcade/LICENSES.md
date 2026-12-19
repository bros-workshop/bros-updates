# BrOS Arcade - licenses

| what | license | notes |
|---|---|---|
| everything under `src/`, `cartridges/`, `test/`, `tools/`, `hooks/`, `bin/`, `data/` (icons rendered by the arcade itself), `Makefile`, `lingo.toml`, the docs | MIT (ours) | original work |
| `fonts/chakra-petch/ChakraPetch-{Light,Regular,Medium}.ttf` | SIL Open Font License 1.1 (`fonts/chakra-petch/OFL.txt`, unmodified) | Copyright 2018 The Chakra Petch Project Authors (https://github.com/m4rc1e/Chakra-Petch.git). Same files Bouncer ships (from github.com/google/fonts `ofl/chakrapetch`); loaded as fontconfig application fonts, never installed system-wide |

**The five built-in games use original content.** This includes names (Grind, Night Session, Shatter, S.K.A.T.E., Hallpass, Tailgate, Cutback,
Wobbles), the skatepark layouts (`src/night_parks.inc`, built by `tools/park.py`) and the park generator,
brick layouts, drone behaviors, the Send-it, flip-pad and sticker rules, the scoring, and all art (procedural
shaders). The games follow classic *genres* (snake, chase, brick breaker, two-player snake). "S.K.A.T.E." is named after
the skateboarding playground game of the same name (a folk game, not a product). They don't reuse any
existing game's names, characters, levels, look, or sounds.

The five built-in games synthesize sound at runtime in `src/sfx.c`.

Linked from the system at build time (dynamic, not shipped): SDL3 (zlib), libEGL/GLESv2 (glvnd/Mesa, MIT),
pango + cairo (LGPL-2.1 / MPL-1.1), fontconfig (MIT-style), json-c (MIT). Runtime fonts besides Chakra Petch:
Inter (`inter-font`, OFL) and JetBrains Mono (`ttf-jetbrains-mono`, OFL) from Arch.

Techniques written from scratch from common knowledge: signed-distance functions for primitives (the
well-known 2D formulas), a 13-tap downsample / tent upsample bloom, interleaved-gradient-noise dither,
xorshift64* RNG, BFS pathing.

## Cartridges

Arcade statically links the GB and GBA cores from [mGBA 0.10.5](https://mgba.io/)
by Jeffrey Pfau and contributors under the Mozilla Public License 2.0. The source
tree includes the exact C files, headers, local edits and refresh instructions in
`arcade/vendor/mgba/`. The installer puts the full license in
`licenses/mGBA-MPL-2.0.txt`. The built-in startup code is mGBA’s own.

The cores include **blip_buf 1.1.0**, copyright 2003–2009 Shay Green, under the
GNU Lesser General Public License 2.1 or later. See `licenses/blip_buf-LGPL-2.1.txt`.
The sources are `src/third-party/blip_buf/blip_buf.c` and
`include/mgba/core/blip_buf.h` under `arcade/vendor/mgba/`. Austin Appleby
placed MurmurHash3 in `src/util/hash.c` in the public domain. Arcade also uses
system GLib (LGPL-2.1-or-later) and libarchive (BSD).

This software comes without warranty. Recipients may modify and relink the library
and reverse engineer the application to debug those modifications. Distribute
the corresponding Arcade and library sources and build scripts alongside the
executable. To relink, edit the library files in the BrOS source tree and run
`make -C arcade -j2` from the project root. It builds `arcade/build/hyprbro-arcade`
and its companion worker without downloading anything.

The generated Game Boy and Beacon Run tests are original MIT-licensed programs.
Additional developer checks can use Joonas Javanainen’s Mooneye GB programs,
copyright 2014–2017, under the MIT license in `cinema/gb/mooneye-gb/LICENSE`
in the upstream archive. Arcade installs no game images, firmware or patches.

### Optional author downloads

These games come directly from their creators when selected. The BrOS installer
includes the catalog and Arcade’s own shelf illustrations. The following notices
describe the upstream projects and their credits.

* [Skyland](https://github.com/evanbowman/skyland-beta) by Evan Bowman, MPL-2.0.
* [Dustline](https://github.com/abhuva/dustline) by abhuva, CC BY-SA 4.0.
* [Kakuro GB](https://github.com/ifilot/kakuro-gb) by ifilot, GPL-3.0.
* [Blind Jump](https://github.com/evanbowman/blind-jump-portable) by Evan Bowman.
  The author identifies the GBA build as GPL. Artwork and characters belong to
  Evan Bowman. See the project’s separate music credits.
* [Gematrix](https://github.com/Issung/Gematrix) by Issung, GPL-3.0. Butano by
  GValiente, effects made with Bfxr, font by 2Pblog1. Menu music `pms_are1.it`
  by Powerack. Game music by Drozerix, Kokesz, Maris and JAM.
* [Waternet](https://github.com/joyrider3774/waternet) by joyrider3774, MIT.
  Art credits include Baure, Endara and Jaumo. Music by the author using Online Sequencer.
