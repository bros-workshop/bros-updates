# Rain Check

Root Access can write its phosphor glyphs down the desktop. Near streams run faster and end in bright heads. Smaller, softer streams drift behind them. A few characters in each tail turn over while the head moves on. The green blends the resolved accent and first rainbow color, the head from foreground, and the background from the deck.

`bro rain auto` follows the deck and Send. `bro rain still` keeps the original wallpaper. `bro rain status` reports that preference. With automatic rain selected, the floor, tunnel, custom pictures, potato rigs, Chill, Locked-in and Bail all show the static wallpaper. Each output follows its own active workspace.

Gamer Girl uses the same output lifecycle for cherry blossoms. A transparent layer
lets petals drift, turn, and fall over the two garden pictures. `bro rain blossoms`
adds them to any wallpaper, and `bro rain still` switches off the animation across
decks. Both choices are in Studio and Customize under Wallpapers → Live wallpaper.
Reduced motion holds the picture still. Petals draw at up to 16 fps and damage
only their old and new bounds. The moving layer takes more work than a still.

## Rendering

Noctalia retains its wallpaper surface. A click-through bottom-layer surface fades in over it in four steps. The layer rule puts the rain behind other bottom-layer effects. Kickflip's native walls run below it. A separate client allows Bail and DPMS to remove the surface without a compositor rebuild and gives us explicit per-cell damage and per-output pacing. Extending Noctalia's image picker would couple animation to its shell and wallpaper lifecycle. Drawing in Kickflip would make the normal desktop animation depend on the cube plugin and ABI.

The native client uses an atlas baked from Noto Sans CJK at install time. It rasterizes changed tiles into two reusable shared-memory buffers. The three depth masks include ink and bloom, and a three-line scan pattern modulates the light. Per-buffer cell histories repair stale tiles. The controller alternates the left and right halves to keep each update local. A separate history computes damage against the last presented frame, merging adjacent changed cells in the same column. The compositor can upload only those regions. Viewporter scales the buffer from 75% of physical resolution, including fractional monitor scales.

Full-send advances at up to ten steps a second, paced by a monotonic clock independently of vblank. Independent travel periods, starting phases and gaps keep streams apart. There is no renderer GPU context.

The controller blocks on Hyprland's event socket, inotify and UPower lid events. It considers the union of visible window bounds, pausing even under glass at 85% coverage. A covered output has no worker. For lock or DPMS-off the worker frees its scene and both buffers, destroys its Wayland surface, and blocks on the Wayland socket without a timeout. Output-power and Hyprland lock-notify are required; the still remains available if a protocol is missing.

## Build and test

From the repository root, install the build dependencies listed in `rain/component.json`. The build uses the packaged Noto Sans CJK Medium font, Fluid and Zone protocol XML from this tree, and the installed Hyprland lock-notify protocol. Run the policy, offscreen renderer and install-hook tests with a disposable home:

```sh
make -C rain test
```

To view the production renderer without starting a desktop, generate a 20-frame sequence in a new directory. Frame 019 matches the procedural Rain preview in LongBoard.

```sh
frames=$(mktemp -d)
rain/build/rain --selftest rain/build/atlas.bin "$frames" 20
```

For the optional gallery, create the output directory in your checkout and run the screenshot generator. It uses FFmpeg, ImageMagick and the Root Access wallpaper.

```sh
cd rain
mkdir -p shots
test/sandbox test/shots
```

The optional `test/sandbox test/nested` also writes to `shots/`. It needs a compatible Hyprland and Aquamarine 0.16, an accessible `/dev/dri/renderD128` render node, the built Lift helper and Bouncer test binary, Noctalia, grim, ImageMagick and D-Bus with the Python bindings. The fixture creates a headless output, starts its own compositor and session bus, and supplies a simulated laptop lid. Pass `--measure` to compare static and animated phases with Lift's meters.

See [the component licenses](LICENSES.md) for the protocol and glyph artwork notices.
