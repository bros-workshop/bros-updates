# Show Off — licenses

- All code in `showoff/` (Python, QML, shell): **MIT**, HyprBro's own. `ui/Chamfer.qml` follows the geometry of
  Welcome's Chamfer (same repo, MIT).
- `shots/*.webp`: captures of the show itself (HyprBro's own work, MIT).
- Show Off ships no assets of its own. At runtime it reads, from the repo or release:
  - deck wallpapers and deck JSON from `longboard/decks/` (HyprBro's own, see longboard/LICENSES.md);
  - stills `welcome/assets/{fx,saver,lock}-*.jpg` and `welcome/assets/scanlines.png` (HyprBro's own, MIT, see
    welcome/LICENSES.md);
  - fonts **Chakra Petch** and **Michroma** from `bouncer/fonts/` (OFL-1.1, see bouncer/LICENSES.md); **Inter** and
    **JetBrains Mono** from the system (OFL-1.1).
- It runs these installed HyprBro builds unchanged: `hypr-drip.so`, `hypr-kickflip.so`, `hyprbro-zone`, `bouncer`.
- Runtime: Hyprland (BSD-3-Clause), Quickshell (LGPL-3.0), Qt 6 (LGPL-3.0), all system packages; nothing is linked.
