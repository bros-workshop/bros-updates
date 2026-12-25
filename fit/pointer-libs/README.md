# The house pointer libraries

Fit stores each pointer once, as Hyprcursor files. These two packages teach the libraries other programs use to
read the same files, so no second copy is needed for them.

| package | replaces | used by | what changes |
|---|---|---|---|
| `bros-libxcursor` | `libxcursor` 1.2.3 | X11 apps: GTK, SDL, kitty, Alacritty, Electron | when a theme has no `cursors/` folder, it reads its `.hlc` files |
| `bros-wayland` | `wayland` 1.26.0 | GTK3 apps, Firefox, slurp | the same, and `libwayland-cursor` loads one pointer when a program asks for it |

The second change also saves work. The unchanged `libwayland-cursor` loads a whole theme when a program starts and
again whenever the pointer changes. GTK3 does that for every app, though Hyprland draws the pointer for it. With
Rainbow at size 48 that was 0.18 s and 33 MB for each open app. Now it is nothing.

`hyprcursor-file.c` does the reading. It turns one `.hlc` file into an XCursor file in memory and leaves the rest to
the library: the choice of the nearest size, the pixels, the hotspots and the delays come out as from the files
`xcursorgen` made. It needs only zlib. It reads 8-bit RGBA pictures, which is what Fit draws. A theme with anything
else in it looks to these libraries as if it had no pointers, as it did before. Themes with XCursor files of their
own keep using them.

`libwayland-client`, `-server` and `-egl` are built from the same source without a change. Function names and
library versions are those of the packages they replace.

## Without these packages

Everything works. `cursors/x11.py` keeps ordinary XCursor files of the pointer in use in the theme `HyprBro-X11`, and
every Fit pointer inherits that theme. The unchanged libraries find it there, as do programs with a reader of their
own: Steam's runtime, Flatpaks, Qt's X11 plugin, Wine. They see the new pointer a second or two after a ride.

## Build

Nothing is downloaded. Both archives are among the stored sources (`tools/fork-sources.tsv`).

```bash
fit/pointer-libs/stage-source.sh libxcursor /path/to/libXcursor-1.2.3.tar.xz /absolute/scratch/libxcursor
fit/pointer-libs/stage-source.sh wayland /path/to/wayland-1.26.0.tar.xz /absolute/scratch/wayland
```

Copy each directory into an isolated generic Arch x86-64 builder with `base-devel` and the dependencies from its
`PKGBUILD`, and run `makepkg --cleanbuild` as an unprivileged user. The Wayland recipe runs Wayland's own tests. Both
refuse a build that needs a newer processor than plain x86-64.

After a change to a patch or to the reader, run `pin.sh`. It writes the new checksums into both recipes. Then run
`tools/testguard run fit/tests/test_pointer_reader.py`.

A release that ships these packages declares them as [house packages](../../docs/HOUSE-PACKAGES.md).
