# Peace Out — licenses

Peace Out's own code is MIT (HyprBro). It compiles `zone/src/common/` (MIT, same owner) and `zone/proto/`
(protocol XMLs: see zone/LICENSES.md).

| what | where | license | note |
|---|---|---|---|
| Five icon glyphs (power, reboot, logout, moon, padlock) | `assets/glyphs.png` via `tools/glyphs.py` | MIT (HyprBro Fit, `fit/icons/glyphs.py`) | rendered with rsvg-convert into a mask atlas; three more glyphs (chip, window, list) drawn in `tools/glyphs.py`, MIT |
| CRT switch-off timings + glow color + scanlines | `src/ui.c` (send-off shader) | MIT (HyprBro Bouncer, `bouncer/README.md` "House style", `bouncer/shaders/scanlines.glsl`) | re-implemented from the documented parameters; scanlines copied whole |
| polkit action file | `root/dev.hyprbro.peaceout.bootnext.policy` | MIT (HyprBro) | |

Text is rendered with the deck's UI font through Pango (whatever the system has: Inter if Fit installed it, else
the fontconfig fallback). No fonts are shipped.
