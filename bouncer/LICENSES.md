# Bouncer — licenses

| what | license | notes |
|---|---|---|
| everything under `src/`, `shaders/`, `hooks/`, `bin/`, `hypr/`, `systemd/`, `pam/`, `tools/`, `test/*.sh`, `test/*.c`, `test/nested.lua` | MIT (ours) | |
| `shaders/scanlines.glsl` | MIT (ours) | meant to be copied by other components |
| `shaders/prism_digits.png` | generated raster | Prism's distance field was rendered from the bundled OFL Chakra Petch Medium font by `tools/prism-digits.py`. |
| `proto/ext-session-lock-v1.xml`, `viewporter.xml`, `fractional-scale-v1.xml`, `cursor-shape-v1.xml`, `tablet-v2.xml`, `xdg-shell.xml` | MIT | wayland-protocols (copied from /usr/share/wayland-protocols) |
| `proto/wlr-screencopy-unstable-v1.xml`, `wlr-output-power-management-unstable-v1.xml` | MIT | wlr-protocols (copied from Hyprland 0.57.2's source tree) |
| `proto/wlr-layer-shell-unstable-v1.xml` | HPND-style permissive | wlr-protocols (same source) |
| `proto/hyprland-lock-notify-v1.xml` | BSD-3-Clause | hyprland-protocols |
| `test/proto/virtual-keyboard-unstable-v1.xml`, `wlr-virtual-pointer-unstable-v1.xml` | MIT | test tools only |

No third-party code is vendored. Linked at build time from the system (dynamic, not shipped): wayland-client
and wayland-egl (MIT), libEGL/GLES (glvnd/Mesa, MIT), xkbcommon (MIT), pango + cairo (LGPL-2.1 / MPL-1.1),
libsystemd sd-bus (LGPL-2.1+), PAM (BSD-3 or GPL), json-c (MIT), libpng (libpng license), libturbojpeg
(BSD-3 / IJG), libwebp (BSD-3). Runtime font: the system's Noto Sans (OFL) unless the deck names another.

The current render fixtures use Drip's procedural background and simulated windows, LongBoard's
procedural Golden Era wallpaper and a generated album cover. See `drip/LICENSES.md` and
`longboard/LICENSES.md` for the source artwork. Older private captures used a locally supplied
wallpaper whose source has not been verified.

## Fonts shipped in `fonts/` (SIL Open Font License 1.1; each directory carries its OFL.txt, unmodified files)

| family | files | copyright |
|---|---|---|
| Chakra Petch | `chakra-petch/ChakraPetch-{Light,Regular,Medium}.ttf` | Copyright 2018 The Chakra Petch Project Authors (https://github.com/m4rc1e/Chakra-Petch.git) |
| Orbitron | `orbitron/Orbitron-wght.ttf` (variable; renamed from `Orbitron[wght].ttf`) | Copyright 2018 The Orbitron Project Authors (https://github.com/theleagueof/orbitron), Reserved Font Name "Orbitron" |
| Michroma | `michroma/Michroma-Regular.ttf` | Copyright 2011 The Michroma Project Authors (https://github.com/googlefonts/Michroma-font) |
| Share Tech Mono | `share-tech-mono/ShareTechMono-Regular.ttf` | Copyright (c) 2012, Carrois Type Design, Ralph du Carrois, Reserved Font Name "Share" |

Source: github.com/google/fonts (`ofl/chakrapetch`, `ofl/orbitron`, `ofl/michroma`, `ofl/sharetechmono`),
fetched 2026-11-25. The fonts are loaded by the binary as fontconfig application fonts; they are not installed
into the user's font directory. Inter (the UI font) comes from Arch's `inter-font` (OFL), not bundled.

## Round 2 code

The background scenes (`shaders/scene_*.glsl`), their prelude, the CRT post stack, the HUD shaders, the TOML
reader (`src/toml.c`) and the emblem drawings are original work, MIT like the rest. Techniques that are common
knowledge (value noise, fbm, a PCG-style integer hash after Jarzynski & Olano 2020, Narkowicz's ACES fit,
thin-film interference, metaballs, semi-Lagrangian advection) are written from scratch.

## Round 3

The 224 fallback JPEGs in `customize/previews/` show Bouncer's own scene and interface renders, with the
bundled Golden Era deck artwork for wallpaper poses. The test renderer supplies the clock, battery and media
state. Installations that generate previews for a rider's current deck store those thumbnails locally in
`~/.local/share/hyprbro/customize/`.

The ten Other Monitors loops show Bouncer's offscreen renderer and simulated status.
The CRT and Glass loops use the same renderer with LongBoard's Golden Era wallpaper as the
desktop plate. All twelve loops are silent.

The vendored Wayland protocol XMLs
(`proto/tablet-v2.xml`, `test/proto/virtual-keyboard-unstable-v1.xml`, MIT) had one word each in their
description text changed to American spelling (HOUSE-STYLE 13); the protocol itself (names, opcodes,
arguments) is unchanged.
