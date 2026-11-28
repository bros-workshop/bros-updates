# Zone — licenses

Zone's own code is MIT (HyprBro). Third-party / borrowed pieces:

| what | where | license | note |
|---|---|---|---|
| Stable-fluids dye + vorticity algorithm (the plasma saver) | `src/zone/plasma.c` | MIT | Pavel Dobryakov's WebGL-Fluid-Simulation, as ported in cursor-fluid (`fluid/reference/LICENSE`); re-implemented here, no code copied verbatim beyond the standard shader formulas |
| `wlr-layer-shell-unstable-v1`, `wlr-screencopy-unstable-v1`, `wlr-output-power-management-unstable-v1` | `proto/` | MIT-style (wlroots protocols) | protocol XML, used to generate client glue |
| `ext-idle-notify-v1`, `viewporter`, `fractional-scale-v1`, `cursor-shape-v1`, `xdg-shell`, `tablet-v2` | `proto/` | MIT (wayland-protocols) | copied from bouncer/proto and /usr/share/wayland-protocols |
| `hyprland-lock-notify-v1` | `proto/` | BSD-3-Clause (hyprland-protocols) | |
| `virtual-keyboard-unstable-v1`, `wlr-virtual-pointer-unstable-v1`, `ext-session-lock-v1` | `test/proto/` | MIT | test tools only, never installed |
| House-style scanlines | `src/common/scanlines.h` | MIT (HyprBro, from `bouncer/shaders/scanlines.glsl`) | copied whole, as that file asks |
| `test/vinput.c` | `test/` | MIT (HyprBro, from `bouncer/test/vinput.c`) | test tool, never installed |

Ring/keyframe math follow `dropin/lib/ringart.py` (HyprBro, MIT). No fonts or images are shipped by Zone.
