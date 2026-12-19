# Show Off — licenses

- All code in `showoff/` (Python, QML, shell): **MIT**, HyprBro's own. `ui/Chamfer.qml` follows the geometry of
  Welcome's Chamfer (same repo, MIT).
- `shots/*.webp`: captures of the show itself (HyprBro's own work, MIT).
- `tools/proto/wlr-virtual-pointer-unstable-v1.xml`: the wlroots virtual pointer protocol, Copyright © 2019 Josef
  Gajdusek, **MIT** (the license text is in the file's header), copied unchanged from `bouncer/test/proto/`.
  `tools/stagehand.c` (HyprBro's own, MIT) builds its client code from it with `wayland-scanner` and links the system's
  wayland-client (MIT).
- `tools/proto/{xdg-shell,viewporter,linux-dmabuf-v1,presentation-time}.xml`: from **wayland-protocols** 1.50, **MIT**
  (each file's header holds its notice and authors), copied unchanged from the system package.
- `tools/proto/wlr-screencopy-unstable-v1.xml`: the wlroots screencopy protocol, Copyright © 2018 Simon Ser and
  © 2019 Andri Yngvason, **MIT** (in the file's header), copied unchanged from `bouncer/proto/` (wlr-protocols, as in
  Hyprland 0.57.2's source tree).
  `tools/presenter.c` and `tools/stage_guard.h` (HyprBro's own, MIT) build their client code from these five with
  `wayland-scanner` and link the system's wayland-client (MIT), libgbm (Mesa, MIT) and libdrm (MIT).
- [The media manifest](assets.manifest) lists the four files that ship in `media/`. Older update readers
  receive the same files in a compatibility archive.
  - `score-86.opus` and `spectrum-86.json` contain the original score and its matching light-bar data.
    See [the score generator](film/score.py) for the composition and instruments.
  - `boot.mp4` shows the eight-second silent startup sequence. Its terminal uses simulated boot messages.
  - `brand/BrOS-wordmark-cap128.png` matches the Drop In wordmark. See [Drop In’s notices](../dropin/LICENSES.md)
    for the Inter Display Bold artwork credit.
- Show Off also uses these resources at runtime.
  - deck wallpapers and deck JSON from `longboard/decks/` (HyprBro's own, see longboard/LICENSES.md);
  - stills `welcome/assets/{fx,saver,lock}-*.jpg` and `welcome/assets/scanlines.png` (HyprBro's own, MIT, see
    welcome/LICENSES.md);
  - fonts **Chakra Petch** and **Michroma** from `bouncer/fonts/` (OFL-1.1, see bouncer/LICENSES.md); **Inter** and
    **JetBrains Mono** from the system (OFL-1.1).
- It runs these installed HyprBro builds unchanged: `hypr-drip.so`, `hypr-kickflip.so`, `hyprbro-zone`, `bouncer`.
- Runtime: Hyprland (BSD-3-Clause), Quickshell (LGPL-3.0), Qt 6 (LGPL-3.0), all system packages; nothing is linked.
- Score regeneration only: **scipy** (BSD-3-Clause), installed by hand in a virtual environment and used by
  `film/score*.py` to regenerate the film's score. It is never used at run time (the show plays the rendered Opus file)
  and never by the tests.
