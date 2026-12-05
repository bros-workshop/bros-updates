# BrOS logo kit

The BrOS marks, made by the same code as the boot screens (`dropin/lib/brandart.py`, `ringart.py`), so the
logo on a web page, an icon or a terminal is the ring you see when the machine boots.

| mark | what it is | use it for |
|---|---|---|
| **wordmark** `Br◯S` | Inter Display Bold letters; the O is the house ring (conic-rainbow neon tube, white-hot center line) | headers, About boxes, README banners, splash credits |
| **badge** | the ring at keyframe proportions (radius 0.36 of the side) with "BrOS" inside, soft bloom | app/OS icon at 64 px and up, avatars, the boot keyframe itself |
| **ring** (bare mark) | the ring alone, thicker tube so it still reads as a ring at 16 px | favicons, tray/panel icons, small UI, fastfetch logos where text won't fit |

`house/` is the committed set in the house palette (`dropin_common.DEFAULT_PALETTE`):

- `BrOS-wordmark.svg`, `BrOS-badge.svg`, `BrOS-ring.svg`: color, glow as an SVG blur filter, glyphs as
  outlines (no font needed to view them).
- `BrOS-*-mono.svg`: one color (`currentColor`), for symbolic icons and light backgrounds.
- `BrOS-wordmark-capN.png`: cap height N px (16 to 128); the image adds about 0.35 N of glow room on each side.
- `BrOS-badge-N.png`: N×N for N = 64 to 1024. `BrOS-ring-N.png`: N×N for N = 16 to 256.
- `BrOS-badge.ansi`: 22×11 terminal art (24-bit color half blocks with "BrOS" as real bold text on the
  middle row). For fastfetch: `"logo": {"type": "file-raw", "source": ".../BrOS-badge.ansi"}`, or `cat` it.
- `palette.json`: the colors it was made with.

The color marks are neon: they are drawn for dark backgrounds (the deck's `bg`). On light backgrounds use
the mono SVGs.

## In the deck's colors

```sh
bro dropin brand [OUTDIR]                     # current deck → ~/.cache/hyprbro/dropin/brand by default
dropin/brand/gen_brand.py OUTDIR --deck DECK.json
dropin/brand/gen_brand.py OUTDIR --house      # what house/ is made with
```

Needs python-numpy, python-pillow, python-cairo, python-gobject with Pango and the Inter font (any bold sans
works; the outlines then follow that font). Takes about 15 s, mostly the 1024 px badge.

## Rules of the mark

- The O is always the ring: never a letter O next to a ring, never a ring with a letter inside it in the
  wordmark.
- The rainbow starts at 12 o'clock and runs clockwise (the deck's `palette.rainbow` order), like every ring
  in HyprBro.
- Spelling: **BrOS** (capital B, small r, capital O S). It also reads as "bros": the boot-chain copy
  speaks to them ("peace out, BrOS."). The desktop layer is **HyprBro**. Lowercase `bros` only where an
  identifier must be lowercase (icon names, package names).
- Keep clear space of at least the cap height around the wordmark; don't stretch, outline or recolor the
  letters (they are the deck's `fg`).

License: MIT, original artwork (see `dropin/LICENSES.md`). The letter shapes are Inter Display Bold's
outlines set as artwork (SIL OFL 1.1 permits this; no font file is distributed).
