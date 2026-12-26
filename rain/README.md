# Rain Check

Hackerman can write its phosphor glyphs down the desktop. Near streams run faster and end in bright heads. Smaller, softer streams drift behind them. A few characters in each tail turn over while the head moves on. The green blends the resolved accent and first rainbow color, the head from foreground, and the background from the deck.

`bro rain auto` follows the deck and Send. `bro rain still` keeps the original wallpaper. `bro rain status` reports that preference. With automatic rain selected, the floor, tunnel, custom pictures, potato rigs, Chill, Locked-in and Bail all show the static wallpaper. Each output follows its own active workspace.

Moonshine's moth breathes now and then, lends its light to a window that opens, flares when the window gives it back, and
leans towards the pointer. On its other two pictures the ones still corked stir in their sleep, and light runs over the moon.
It redraws pieces of the Deck's own picture and draws nothing in between ([LIVING.md](LIVING.md), `scenes/moonshine.hpp`).

Gamer Girl uses the same output lifecycle for cherry blossoms. A transparent layer
lets petals drift, turn, and fall over the two garden pictures. `bro rain blossoms`
adds them to any wallpaper, and `bro rain still` switches off the animation across
decks. Both choices are in Studio and Customize under Wallpapers → Live wallpaper.
Reduced motion holds the picture still. Petals draw at up to 16 fps and damage
only their old and new bounds. The moving layer takes more work than a still.

A Deck can also have a living wallpaper: its own picture, which answers windows and the
pointer. [LIVING.md](LIVING.md) explains how to add one.

Totality has one. A breeze passes through the crown and rests again, the crown leans toward
the pointer, and a pulse of light runs outward when a window closes. Leave the pointer on
the black sun for a while and something looks back. `scenes/totality.hpp` bends the Deck's
own picture, so between breezes there is nothing to draw.

Abracadabro has a rabbit in its hat. His eyes follow the pointer, an ear stands up when a window closes, and the next two
pictures have tricks of their own. With the Deck's Sparkles on the mouse, the rim of the hat glints as they pass and the
wand answers. `scenes/rabbit.hpp` draws him from small cut-outs, only where something moves.

## Holidays

`rain/holidays.py` holds the calendar and every reason to wait. `rain/due` answers "is it time?" for systemd in a few
milliseconds, at sign-in and when the timer rings, so nothing stays open to wait for a date.

**Christmas.** From six in the evening on December 24 until midnight a day later, snow falls behind the windows. It comes in
flurries of a few minutes with longer rests. It settles along the top edges of tiled windows, in the gap above them, up to
nine pixels deep: half of that after twenty minutes, nearly all after an hour and a half, also while the computer sleeps. A
window that closes or moves drops its snow. One on another workspace keeps it. On Hellfire the snow melts on the way down
and goes up as steam. It takes the place of the Deck's own moving picture for that day. Behind windows that fill the screen
nothing falls, and the program sleeps between two looks at the drifts. `snow.hpp` draws it, and `watch.py` tells it where
the windows are.

The pictures notice. On a lake each flake meets its reflection and leaves a ring, a neon floor lights up under it, the
ribbon of light in Golden Era lends it a color, the signal in Zalgo knocks it sideways, and the torii and the lantern in
Gamer Girl get white caps over the evening. Totality's black sun swallows it, each flake a bead of light on the rim, and
under its leaves the flakes are crescents, like every spot of light during an eclipse. `skies.json` says where each picture has such a place, under `snow`, and
`winks()` in `holidays.py` explains the words. A picture without an entry gets plain snow.

**New Year's Eve.** From six in the evening, far-off fireworks go off behind the windows: one every few minutes at first,
about one a minute in the last hour, and none for the two minutes before midnight. Each volley is a program of its own
that ends with its last spark. On our own pictures they rise from behind the hills and shine again in the water
(`skies.json`). At 23:59:50 one spark starts to climb, and at midnight it breaks into the new year. On an empty desktop the
year stands beside what the picture is about, never over it (`year` in `skies.json`). The show lasts about a minute, over the
windows. Clicks go through it. Colors come from the Deck, and every evening and every show is different.

- Snow fades away for the same reasons and comes back afterwards, with what had settled.
- Never over a full-screen window on any screen, a microphone, a camera or a shared screen in use, the lock screen, the
  screensaver, the power menu, an update, a game or Locked-in, or a battery at 15% or less. A far-off one is skipped. The
  show waits up to an hour, then it's left out for the year. If one of these begins during the show, the show ends. A
  picture or a recording of the show itself doesn't end it.
- The show plays once for each new year. `holidays-shown.json` is written before it starts.
- Reduced motion, Bail and potato rigs have none of it. Chill has all of it.
- `bro holidays off` or Studio → Holiday effects. The page shows the real program and plays it on your screens.

`fireworks.hpp` draws them on the processor. Light collects in tiles of 32 pixels and fades by itself. Only lit tiles hold
memory, get drawn and count as damage. The show halves its frame rate on a computer that can't keep up.
`test/holidays.py` has the calendar and the reasons. `--fireworks-test` and `--snow-test` compare every partial frame with a
whole one.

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

For the optional gallery, create the output directory in your checkout and run the screenshot generator. It uses FFmpeg, ImageMagick and the Hackerman wallpaper.

```sh
cd rain
mkdir -p shots
test/sandbox test/shots
```

The optional `test/sandbox test/nested` also writes to `shots/`. It needs a compatible Hyprland and Aquamarine 0.16, an accessible `/dev/dri/renderD128` render node, the built Lift helper and Bouncer test binary, Noctalia, grim, ImageMagick and D-Bus with the Python bindings. The fixture creates a headless output, starts its own compositor and session bus, and supplies a simulated laptop lid. Pass `--measure` to compare static and animated phases with Lift's meters.

See [the component licenses](LICENSES.md) for the protocol and glyph artwork notices.
