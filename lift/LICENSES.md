# lift — licenses

Lift's own code (Python, shell, `overlay/lift-helper.c`): MIT, HyprBro.

Third-party files (Wayland protocol descriptions, copied unmodified into `proto/`; the C glue is generated
from them at build time by `wayland-scanner`):

| file | from | license |
|---|---|---|
| `proto/xdg-shell.xml` | wayland-protocols 1.50 (stable) | MIT (Expat), copyright notices in the file |
| `proto/viewporter.xml` | wayland-protocols 1.50 (stable) | MIT (Expat) |
| `proto/ext-idle-notify-v1.xml` | wayland-protocols 1.50 (staging) | MIT (Expat) |
| `proto/idle-inhibit-unstable-v1.xml` | wayland-protocols (unstable) | MIT (Expat), notice in the file |
| `proto/wlr-layer-shell-unstable-v1.xml` | wlr-protocols (via the bouncer component's copy) | HPND-style permissive (Drew DeVault), notice in the file |
| `proto/wlr-virtual-pointer-unstable-v1.xml` | wlr-protocols (as shipped in Hyprland 0.57.2's `protocols/`) | MIT (Josef Gajdusek), notice in the file |

Runtime libraries linked by `lift-helper`: libwayland-client (MIT), libxkbcommon (MIT) and cairo
(LGPL-2.1 / MPL-1.1), dynamically linked and unmodified.
