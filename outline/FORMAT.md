# The cursor-shape record

Outline's plugin writes one file per Hyprland instance:

    $XDG_RUNTIME_DIR/hyprbro/cursor-shape.<HYPRLAND_INSTANCE_SIGNATURE>

It is written to `<name>.tmp` and renamed, so a reader always sees a whole record. Mode 0600. Removed when the
plugin unloads. Little-endian.

| Offset | Type | Field |
|---|---|---|
| 0 | char[8] | `BROSCUR1` |
| 8 | u32 | serial: goes up with every published change |
| 12 | u32 | flags: bit 0 = a cursor is shown, bit 1 = pixels follow, bit 2 = Outline supports an animated child surface, bit 3 = Outline can pace its cached blur, bit 4 = Outline reads fine offsets |
| 16 | u32 | image width, pixels (0 without pixels) |
| 20 | u32 | image height, pixels |
| 24 | f32 | hotspot x, logical px from the image's left edge |
| 28 | f32 | hotspot y, logical px from the image's top edge |
| 32 | f32 | scale: image pixels per logical px |
| 36 | f32 | logical width |
| 40 | f32 | logical height |
| 44 | u8[w*h*4] | premultiplied RGBA8, row-major from the top-left (only with bit 1) |

Rules:
- **Hidden cursor** (typing, the idle timeout, a game that hides it): bits 0 and 1 clear, cursor geometry zero.
- **Shown, pixels unreadable** (a client cursor that lives only on the GPU): bit 0 set and bit 1 clear, with the hotspot, scale
  and logical size. Readers use a stand-in shape of that size.
- **Images larger than 256 px** on a side are published without pixels.
- **Animated cursors** commit a new image for every frame of their animation. A record is republished only when the
  silhouette (alpha, 16 levels), the geometry or the visibility changes, so the colors are those of the frame
  that last changed the shape.
- **A floppy pointer** (Halfpipe, `cursor.floppy`) changes shape at every frame while it moves. Its record holds the square
  around what is drawn, and is republished 25 times a second at most, and once more when the pointer rests.
- **Animated child surface**: bit 2 is set only if Outline can read the effect's strips on a subsurface and update cached blur for it.
  A daemon falls back to the layer's own surface when this bit is clear or the record is absent.
- **Cached blur pacing**: bit 3 lets the daemon use the effect's ordinary frame rate on the child while sharing its
  `covered_fps` through `blur_fps` in the pass record. A missing entry or zero refreshes after every relevant commit.
- **Fine offsets**: bit 4 is set if the pass reads offsets of 12 bits an axis (`fine` in the pass record; `fx_pass.fine` in
  `fluid/effects/fx.h`). A daemon writes the plain eight-bit offsets when it is clear.

Readers: `fluid/effects/slot.c` (`fx_cursor_poll`), `outline/test/decode.py`.

## Animated buffer damage

The last strip is the frame Hyprland shows. Damage rectangles on the cropped-out strips describe the previous
and current footprints of the front and pass. Distortion and glitch can share a footprint. The front strip's
top-left pixel is always reported with a complete report, including when no extra pixels changed. With damage
only on the frame, Outline keeps the reach fallback. Buffer replacement and resizing can report full damage.

Outline maps the extra rectangles onto the screen, clips distortion and glitch damage to the previous and
current reach, and widens scene damage through existing pass dependencies. The front strip has no reach clip.

`blur_hold 1` in the pass record holds cached blur during pointer motion. Outline
releases accumulated damage after `blur_quiet_ms` milliseconds without movement
(350 when omitted), on monitor exit,
when a cached consumer enters that region, or when the animated surface disappears.
Later animation frames refresh at the rate in `blur_fps`.

`blur_idle_fps` is the effective refresh cap requested for the current idle state. Zero means
to use the normal policy. With `blur_hold 1`, a positive value refreshes the cache on entry
to idle, on wake and on invalidation. With pacing, a positive value further caps `blur_fps`.

Set `OUTLINE_BLUR_TRACE=1` in the compositor environment to log cache requests with their
release reasons and whether the commit or timer issued them. A wake means the effective
held-idle state ended. The render trace distinguishes queued Outline requests from native
Hyprland invalidations. `dirty=1` means the cache was already dirty when Outline requested it.
