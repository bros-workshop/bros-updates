# fit — licenses

Everything in `fit/` (code and every piece of artwork it generates: the HyprBro-Rainbow cursor shapes,
the icon tiles, glyphs, folders, mimetype pages) is original HyprBro work, **MIT**.

## Nothing third-party is bundled
No third-party files are copied into the repo or into the generated themes, with one exception that stays
on the user's machine: each generated **app tile embeds that app's own icon** (read from the installed
package, e.g. hicolor/breeze). The tile is generated locally by `bro fit icons`, never committed or
redistributed, and carries the app icon under the app's own license (`HyprBro/LICENSE` says so).
The showcase poster `shots/icons-springboard.webp` contains such tiles of installed apps (Firefox, Steam,
Discord, …) as a preview only; trademarks belong to their owners.

## Used at runtime, installed by pacman (listed in component.json), not copied
| what | how Fit uses it | license |
|---|---|---|
| Adwaita icon theme (`adwaita-icon-theme`) | `Inherits=` — symbolic icons for GTK | LGPL-3 / CC-BY-SA-3.0 |
| breeze icons (`breeze-icons`) | `Inherits=` + source of KDE app icons for tiles | LGPL-3 |
| hicolor (`hicolor-icon-theme`) | `Inherits=` + source of app icons | GPL-2 |
| Adwaita cursors | `Inherits=` for any cursor name we do not draw; Bail cursor | CC-BY-SA-3.0 / LGPL-3 |
| adw-gtk3 (`adw-gtk-theme`) | GTK3 base theme (Fit layers CSS on top) | LGPL-2.1 |
| Inter (`inter-font`) | UI font | OFL-1.1 |
| JetBrains Mono (`ttf-jetbrains-mono`) | mono font | OFL-1.1 |
| Symbols Nerd Font Mono (`ttf-nerd-fonts-symbols-mono`) | Nerd glyph fallback | MIT |
| Noto Color Emoji (`noto-fonts-emoji`) | emoji fallback | OFL-1.1 |
| hyprcursor / hyprcursor-util | builds the hyprcursor theme | BSD-3-Clause |
| libXcursor 1.2.3, Wayland 1.26.0 | `pointer-libs/` patches them to read Hyprcursor files; recipes based on Arch Linux | HPND-sell-variant, MIT |
| librsvg (via GObject introspection), pycairo, Pillow, numpy | rendering | LGPL-2.1+ / LGPL-2.1 or MPL-1.1 / HPND / BSD-3 |

## Yolo-Rainbow
The commercial YoloMouse cursor pack was **looked at for the feel only**:
nothing from it is copied. Its frame timing (24 × 66 ms) is quoted in the docs as the cost baseline. The
list of legacy X11 cursor names and hash aliases Fit links to its shapes is interoperability data
(freedesktop cursor spec, Adwaita, the common hash table), cross-checked against Adwaita's cursor names.
