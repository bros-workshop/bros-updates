# Bruddy in the show (film only)

Bruddy's moments in `bro show off`, rendered offline at film quality with the real rig. The owner chose these
from the concept boards: **Pass** is the hero clip; **Roulette** shows his heads back to back; **Campfire** is a
quieter beat on the Hellfire desk.

| clip | what | where in the show | file |
|---|---|---|---|
| Pass | Two Bruddies pass a hacky sack across the Prism front, stopped halfway across the desk like a net between Hackerman and Hellfire. The music flips mix each time the sack crosses. A high five misses, then lands on the drop. | 6 added bars between the Hellfire and Hackerman sections; the Prism from Hellfire to Hackerman happens inside the clip, so the Hackerman desk after it arrives by cut | `bruddy-pass.mp4`, full frame |
| Roulette | One Bruddy keeps the sack up through the six-deck roulette. Each wipe repaints his head and the sack where its front passes over them. On Golden Era the sack lands on his ring head and stays (bar 76, beat 3). On the outro's downbeat (bar 77) he tips it into his hand, it pops away, and he gives a small nod to himself. | bars 71-77 of the 82-bar sheet (the roulette and one bar of the outro), over the live desktop | `bruddy-roulette.mov`, overlay with alpha |
| Campfire | He reads on the terminal while it burns away in green hellfire, toasts a marshmallow in it, sits on nothing, and the window comes back under him. | Hellfire bars 23-27 (the burn on bar 25 beat 1, the portal on bar 26 beat 3), over the live desktop and Drip's real burn; he sits on the terminal's bottom edge near its right end | `bruddy-campfire.mov`, overlay with alpha |

## Re-rendering

Everything runs locally with no compositor and no audio. Render one at a time. Each render holds the project's
shared test-bed lock (`~/.cache/hyprbro/qemu/vm.lock`) one 30-frame chunk at a time, with 3 workers under nice.
The chunks are joined without re-encoding at the end. If a render is interrupted, run the same command again with
`--resume`: it keeps every chunk that holds exactly its frame count and renders only the rest. Do this only when
nothing changed in between: the code here, `bruddy/` and the decks.

```
nice -n 10 python3 -I -B pass_clip.py OUT              # bruddy-pass.mp4 (720 frames), sheets; writes pass.json
nice -n 10 python3 -I -B pass_clip.py OUT --quick      # animation test: 960x540, 30 fps, flat decks (~1.5 min)
nice -n 10 python3 -I -B pass_clip.py OUT --frames 0,392,600   # stills
nice -n 10 python3 -I -B roulette_clip.py OUT          # bruddy-roulette.mov + -preview.mp4; writes roulette.json
nice -n 10 python3 -I -B campfire_clip.py OUT [--burn 8 --burn-len 3.6 --portal 14 --portal-len 1.7]
```

Outputs:
- full-frame clips: h264 crf 14 (`-preset medium`), yuv420p, no audio, 1920x1080, 60 fps
- overlays: qtrle (`argb`) in .mov, premultiplied alpha, 1920x1080, 60 fps. Composite them with
  `out = rgb + desktop * (1 - alpha)`, and never un-premultiply them. A few hundred to two thousand glow pixels per
  frame carry color above their alpha: that is additive light (his bloom), correct in premultiplied compositing.
- each clip also writes a 16-frame sheet and every-frame sheets across its key moments

`stage.setup(OUT)` points HOME, XDG and `HYPRBRO_*` at `OUT/.sandbox` before LongBoard is imported. Use `-B` so
no bytecode is written next to the sources. Pass took about 35 minutes on the shared laptop (720 frames), the roulette
about 15 (overlay and preview) and Campfire about 10.

## Timing as data

- `pass.json` is for the score. `section` is the composer's `pass` section: `bars` (6), `flips` (`[beat, mix]`,
  the mix that sounds from that beat), `miss` (`[beat, length]`: the missed high five, from the moment they sail
  past each other to the sack landing on the line) and `drop` (beat 20, the bar line of bar 6). Beats count from
  the clip's first frame. `events` gives every event (a crossing, the stop, the drop, the typed line, the release)
  and which deck's mix should play after it. The music follows the sack:
  its deck is whichever side of the line it is on. It also lists the sack's crossings as measured from its path.
  `pass_clip.py` writes it from its beat map (`EVENTS`); edit that, not the JSON.
- `roulette.json` says where he stands, and for each wipe when its front reaches his head and his feet. It uses
  the same math as `prism_wipe.py`: the front crosses the frame's middle on the bar line, stretch 1.25.
- `campfire.json` holds the burn and portal timing the overlay was rendered with.

## Who is who, in Pass

Identity is the head's shape: one Bruddy is code, the other is fire, the whole clip through. The deck is the
head's colors, and it follows the side of the line he is on, because the Prism front repaints him the way it
repaints everything else. So the fire Bruddy burns green in Hackerman's world, and the code Bruddy glows red in
Hellfire's.

A first motion test swapped the heads outright as they crossed (the deck's own head on each side). Nobody could
tell who was who: after the missed high five, the left Bruddy wore code and the right one fire, exactly as before
the leap, so it read as if nothing had happened. The owner's suggestion, green fire and red code, keeps the
story's continuity and still shows the world repainting them. The roulette is where the heads change outright,
back to back.

## What is the rig's and what is film fakery

**The rig's** (imported from `bruddy/` as a library; nothing there is edited, copied or written):
- poses through `rig.solve`: body adaptation, joint limits, two-bone IK. The clips' helpers plant feet and put
  hands at screen points through that IK.
- `rig.Clip` and `rig.run`: the key poses play through the rig's own animator, including springs, breath,
  head velocity and the head's world-space history the fire streams from.
- `draw.draw_bruddy`: the body, the face, every head effect and its emotion channels (excite, impact, glitch,
  sleep).
- marks (ticks, dots, swish, note, puff), the book prop, and seated poses sampled from the `sit_idle` clip.

**Film-only**, in this directory:
- **The stage** (`stage.py`): the deck's wallpaper with depth of field, glass windows in the deck's look, light
  from his head on the glass, rim light, light wrap, bloom, vignette, grain, contact shadows.
- **The Prism front's hold mode** (`stage.prism_hold`): `showoff/film/prism_wipe.py`'s composite, re-implemented
  with every envelope as a parameter. The front can stop halfway and stand as a net for four bars, then move on.
  While it holds there is no seed star and no exit fan. The line shimmers along its length, its nuclei twinkle,
  and it brightens on every beat and on each crossing. The real wipe would need the same (below).
- **The sack**: arcs between contacts read off the Bruddies' bones, timed so each crossing lands exactly on its
  beat; a material for every deck; spin, squash, trail.
- **The rest of Pass**: the high-five burst, the crossing flashes, and the typed `> nice._`, drawn by the film so
  it is never mirrored.
- **The overlays' layers**: Bruddy, the sack, the marshmallow and stick, shadows, head light and bloom on
  transparency.
- **The previews**: plain stand-in desks for the overlays, with a stand-in burn and portal for Campfire. Drip's
  real burn replaces these in the show.
- **Two in-process workarounds**, applied only within this process:
  - Fire and fog heads are drawn at a capped head radius (46 px) and scaled up. Their noise costs seconds per
    frame at film scale, and their picture doesn't depend on resolution.
  - Two film palettes are registered in the rig's palette cache: Hackerman's greens stretched to the five
    stops the fire head needs, and Hellfire's palette with a warm second accent for red code.

## A hold mode in the real wipe (for `prism_wipe.py` and the mixer plugin)

To stand still as a net, the wipe needs:
- the front position as an input, not only a function of its clock;
- the seed and the fan gated off while it holds;
- the ripple envelope allowed to decay while the front stands;
- a floor on the scanline envelope, so the line keeps a subtle texture;
- a slow shimmer along the line, and optionally a pulse input to drive from the beat;
- release: resume `front_at` from `front_time_for(q_hold)`.

One more thing: in float32 math, the nuclei term's `np.exp(db / (5 * k))` overflows where `db` is large. The real
wipe escapes this only because `front_at` returns a NumPy float64, which promotes the math. Clamping the exponent
(`np.minimum(db, 0)`) makes it safe either way.

## What it depends on in `bruddy/`

- `rig/rig.py`: `Clip`, `run`, `solve`, `adapt`, `body_k`, `foot_y`, `set_body`, `full_pose`, `expand`,
  `POSES`, `body`, `author_body`
- `rig/draw.py`: `draw_bruddy`, `Frame`, `pil_to_surface`, `surface_to_pil`
- `rig/poses.json`: `stand`, `hands_behind`, `sit_edge` (through `sit_idle`)
- `clips/sit_idle.json`
- `heads/heads.py`: `HEADS`, `palette`, `style_for`, `draw`, `_pal_cache`
- `heads/fxheads.py`: the effect heads

## Requests for `bruddy/` (nothing there was changed)

- Typed face text (`fx_text`) is mirrored when he faces left. The film overlays it instead.
- `overlay.draw_mark` raises cairo "invalid matrix" when a mark is drawn at exactly its start time. The film
  starts marks 1 ms late.
- The fire head indexes five rainbow stops, so it fails on decks with fewer (Hackerman has three). The film
  registers a five-stop palette.
- The umbrella and hacky sack props are sized for the round-1 head.
- `heads.palette()` reads `longboard/decks/<id>/deck.json` by path, so a renamed deck would break it.
- The fire and fog heads cost seconds per frame at large radii. A resolution cap like the film's, inside the rig,
  would help any big rendering of him.
