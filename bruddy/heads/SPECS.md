# Effect heads: specs for the live engine (round 7)

In the live engine, Little Bro's head is the deck's real mouse effect (`fluid/effects/*.c`) emitting from a head-shaped mask instead of the cursor's shape, so the head and the cursor cannot drift apart. **The face is made of the effect.** The face language is rendered each frame into a soft mask, and that mask is an input to the effect's own material; it is never a sticker drawn on top.

`heads/fxheads.py` is the Python reference: an approximation of each look, for review. This file maps each head onto the real effect and lists what the real effects cannot do yet.

## Round 6: the face language for happy, sleepy and asleep

The thin-curve shapes (the happy arc, the closed curve, the sleeping "w") are retired as the default vocabulary.
- **Excited or happy.** The eyes widen a little (×1.12 with `fx_excite`). Dark-eyed heads (Hellfire's hollows, Dry Ice's clearings) carve a catchlight out of each eye, so the effect's own light shows through. The head squashes and bounces, and the effect flares in its own way: fire leaps (more and taller tongues under a soft ceiling, so it no longer blows out white), the ring and corona spin up, code races, the sun lifts and glints. When a smiling eye is used, it is a designed shape: the full eye with a cheek pushing up into it from below.
- **Sleepy.** Lids in stages: `fx_sleep` lowers a straight lid from above (0.1 → 0.9), and the head's material covers the eye (fire settling over the hollows, fog filling the clearings, the sun's visor band closing, the glass dimming).
- **Asleep is a state of the effect, not a face glyph:**
  - Hellfire: the ember bed.
  - Zalgo: a heart-monitor trace. The pixel eyes flatten and join into one cyan, magenta and white line across the face, with a slow beat (P-QRS-T) every 2.6 s; waking reverses it.
  - Hackerman: the terminal goes idle. The right eye is erased, then the left, leaving one blinking cursor that breathes; waking types the eyes back.
  - Vaporwave: the whole sun, face included, sets behind a fixed horizon; only the glow and the horizon remain; waking is sunrise.
  - Golden Era: the glass dims, the ring slows to a breathing glow, and the eyes fade to two dim points.
  - Hyperborea: the fog settles and the clearings fill in.
- **Mouths.** Hackerman has none (the eyes carry everything; at 1.8× the pixel eyes read). No head uses a mouth for happiness. Mouths remain only for speech and a yawn where a clip asks for one.

## Common to every head

**Frame.** The head has a stable center `H` (`rig.solve(...).head`) and radius `r`: 22.7 rig units at chubby 0.2, which is 22.7 logical px at 1x, about 25% bigger than round 3. With its effect, the head is roughly half his height. Clips, IK and props only use `H` and `r`. Each head's mass stays within about 1.05 r; the effect extends well beyond it (flame up to 2.6 r above the center, fog wisps 2–3 r behind, code spill, the plasma corona out to about 1.6 r) and streams with motion.

**Motion input.** `_vel` is the smoothed head velocity in px/s (loops add their travel). It is the effect's "pointer velocity"; feed it at about 4× so a walk leans the effect visibly.

**Emotion channels.** `fx_excite`, `fx_sleep`, `fx_think`, `fx_impact`, `fx_glitch` (Zalgo), plus `fx_text` and `fx_type` (Hackerman). Each is mapped below onto the effect's parameters as per-frame offsets, never written to the user's settings.

**The face mask** (`fxheads.eye_mask`). Every face shape: open, half, closed, happy, wide, squint, flat, dizzy, focus, suave, plus the rare mouth. It is rasterized into an 8-bit mask over the effect's grid, with gaze, lid (blinks), head turn and 70% of head rotation applied. In the engine this is a small A8 texture (about 2.4 r square) redrawn when the face changes, so it costs nothing on frames where it doesn't change. Effects read it as a texture input (`uFace`) together with a blurred copy (`uFaceSoft`, radius about 0.1 r) for rims and glows.

**Backdrop.** A faint dark bloom (0.3 alpha, radius 1.3 r) under every head separates it from busy wallpapers. It is one quad.

## Hellfire: the torch (`fx_fire`; face: hollows, alternative `eyes_style: core`)

### The round-4 tear, and why it happened
The owner saw a horizontal tear line at t = 3.77–4.00 s in `head-studies.mp4` (the "moving" segment). Round 4 drew the moving fire as the resting fire field, skewed: every row above the crown was shifted sideways by `lean × height`. The tongues were a hard-edged mask (`Ys > 0.2` and `1 − yy²`), and the tops of the shifted rows were cut off by the field's box. Where the skew carried a tongue past a row boundary, neighboring rows sampled the field at different lateral offsets, and the tongue's edge stepped from one row to the next. That is a horizontal seam, and it grew with the lean. Measured with `tools/firemotion.py`'s seam score (worst row-to-row change against its neighbors, outside the face rows): the old head scores 3.23 at 4.03 s; the new head scores at most 1.43 across start, steady move, stop, reverse, a head turn in place and rest (median 1.22).

### The fix: the head is rebuilt in motion, not bent
Following the cursor torch's own history (it went from a rigid body that wobbled, to streaks, to separate gas parcels plus a fill body: hellfire.c section 5, "moving shears it back by age and height, a stop lets the old gas burn out where it is while new gas rises straight up. No hinge, no spring"):
- **Hot core.** A stable, upright core of radius r (it leans at most about 0.05 r). The face lives on it and stays readable. Its turbulence only rises.
- **Tongues are parcels.** Each is born at the core's rim at a moment `tb` and placed in the world from the head's recent path (`rig.Animator` keeps 1.4 s of head positions; `fxheads.Motion` reads them). Each rises on buoyancy (about H / 0.55 s) and keeps only 20% of the head's velocity at birth, so on the move tongues stream off the trailing side, longer with speed. Births are biased about 30° toward the leading side. Each parcel's turbulence travels with it.
- **Turning.** When he reverses or turns his head, the old tongues keep going the way they were going and burn out, while new ones grow on the new trailing side. Nothing is resampled sideways, so nothing can tear.
- **Embers** shed by the tongues are left in the world the same way.

The real effect already works this way (gas parcels plus fill). For the head it needs: parcels born on a disc of radius r around `H`, the fill body replaced by the static hot core, and `lag` mapped to the 20% carry.

### Asleep: a bed of embers shaped as his head
Not the awake fire turned down. Charcoal lumps fill the head disc with a crack network (vocabulary from the torch's scorch crust: cracks glowing, an ember rim, ash):
- Slow orange pulses travel through the cracks (a wave around and up the bed, about 4.5 s per cycle).
- There is banked heat under the crust and a little ash on top.
- The eyes are two soft ember glows that dim and brighten with his breath.
- Every 5 s a thin curl of smoke rises for about 3 s.

**Waking:** `fx_sleep` from 1 to 0 crossfades over a long overlap (wake = smoothstep(0.97 → 0.5)). The bed stays while the fire's parcels grow from 20% of full size back to full, so the embers catch and the flame climbs back. On the engine side: the crust shader on the disc, plus a rate ramp on the torch.

| Emotion | Parameters |
|---|---|
| `fx_excite` | parcel rate +16, size ×(1 + 0.3 e), embers +6, hollow rims +0.35 e |
| `fx_sleep` < 0.95 | fire size ×(1 − 0.35 s), smoldering; at 0.5–0.97 the ember bed fades in under it |
| `fx_sleep` ≥ 0.97 | the ember bed only (no pilot flame; the bed replaces it) |
| `fx_impact` | core flattened 1.25 : 0.85 for 0.2 s |

**The real effect cannot yet:**
1. Emit parcels from a mask (cursor shape only).
2. Take a face texture (`uFace`) into its heat.
3. Draw a crust or ember-bed body on a disc.
4. Run at a 45–90 px head (`torch_size` minimum 20; the noise scale is tuned for 104).
5. Take an external velocity and path.

## Hyperborea: Dry Ice in its aurora colors (`fx_fog`; face: clearings)

- **Real effect:** `dryice.c`, color `aurora` (the deck pairing in commit aa011c8e).
- **Motion (round 5).** The wake is no longer a tail skewed along the velocity. Fog puffs are born around the head and left in the world (they radiate a little, sink, and fade over about 1.6 s), so moving lays a trail of fog behind him and a reversal leaves the old trail where it was. This is how the real sim behaves anyway, since its pour source is the moving pointer.
- **Round 5 tuning.** Stronger aurora tint through the body (strength 0.62 + 0.25·excite) and clearer eyes when sleepy (the fog settles over them less).
- **Emitter.** A disc source of radius 0.9 r at `H` with constant spill (0.6), so a still head holds its shape, plus confinement: extra decay outside 1.15 r except along the wake.
- **Settings for a head:** `weight` 0.35, `linger` 1.5 s, `reach` 0.25, `density` 0.85, `curl` 0.45.
- **Face in the fog.** The eyes are clearings. Density is removed under the softened mask (`D *= 1 − 0.92·uFace`), the clearing's edges are eroded by the fog's own detail noise, and horizontal strands drift across. Fog piles up at the rim of each hollow and catches the aurora light (`+uFaceSoft` rim, tinted by the aurora bands). Inside, the hollow is the deep, shadowed fog (violet-teal, about 0.55 alpha), so it reads on bright and dark wallpaper alike. The mask drifts slightly (about 0.03 r) and re-forms; half-lidded is fog settling over the eyes (clearing ×(1 − 0.25·sleep)).

| Emotion | Parameters |
|---|---|
| `fx_excite` | `glow` +0.3 e, `drift` +0.4 e, `curl` +0.2 e, clearing rims brighter |
| `fx_sleep` | `density` ×(1 − 0.35 s), `weight` +0.3 s, `glow` −0.3 s, the clearings fill in |
| `fx_think` | `drift` ×(1 − 0.6 t) and a slow rotation of the curl field |
| `fx_impact` | one burst of `amount` 1.0 for 0.15 s (the head puffs out) |

**The real effect cannot yet:**
1. Hold a shape: it pours and banks on the floor. It needs confinement and a no-floor mode.
2. Run at this scale: 8 px sim cells make a 45 px head about 6 cells across. It needs a small local grid (64×64 over the head box).
3. Take a density-removal mask.

## Hackerman: Hackerman (`fx_code`; face: lit glyph pixels) — the reference

- **Real effect:** `hackerman.c`.
- **Emitter.** Columns crossing the head disc carry streams whose heads start at the disc top and die at the bottom, clipped to the disc with a soft edge, denser in the inner columns. `drizzle` 1 keeps a still head full. Smoke (smoked glass) at 0.6 forms the silhouette. Moving, streams spill out of the back; at rest, a short drizzle falls under the head. The glyphs are the effect's own (half-width katakana and digits, Noto Sans CJK, as `tools/bake-glyphs.py` bakes them).
- **Eye size (round 5).** The face mask is drawn at 1.8× (spacing grows with it, so the two eyes stay two) and sampled on cells about 1.15× the glyph pixel. Before and after, at 1.0, 1.5 and 2.0, in `shots/pixel-eyes.webp`. At 2.0 every shape reads at 64 px; at 1.5 "dizzy" and "wide" lose detail. 1.8 is the default.
- **Face in the code.** The owner's model ("the eyes emanate from the theme"). The face mask is sampled on the code's pixel grid; lit cells are glyph pixels in the head color (`fg`) over a slightly darker patch of glass. About 6% of them flicker to the body green on the glyph-change clock (a glyph changing), and a stream's bright head passing through brightens them. Every face shape is drawn this way, and `fx_text` types words across the face instead.

| Emotion | Parameters |
|---|---|
| `fx_excite` | `speed` ×(1 + 1.4 e), `length` +3 e, `glow` +0.3 e |
| `fx_sleep` | `speed` ×(1 − 0.6 s), `brightness` ×(1 − 0.55 s), fewer streams |
| `fx_think` + `fx_text` | types the words across the face with a blinking cursor |

**The real effect cannot yet:**
1. Draw glyphs at about 6 px: the minimum `size` is 10, and the atlas is baked at 26.
2. Clip to a disc.
3. Light cells from a face mask.
4. Type chosen text: bro mode picks random words.

## Round 7: the heads match the mouse effect

The owner, 2026-12-19: "The Little Bro heads match the mouse effect, yeah." Golden Era's pointer is Plasma and Gamer Girl's is Sakura, so those two Decks now wear `fx_plasma` and `fx_sakura`. The glass ring and the cat headset remain as alternatives.

### Golden Era: Plasma (`fx_plasma`; face: obstacles in the flow)

- **Real effect:** cursor-fluid's Plasma, classic look, the Deck's rainbow palette.
- **Body.** A ball of dye with a cauliflower edge (two scales of noise, a fairly crisp front). Density peaks at the center, where per-channel saturation (`_burn`, cursor-fluid's classic tone) turns it yellow and then white-gold. The marbled curl folds are thin bright and dark veins, finest at the thin edge. They swirl with a rigid turn plus a bounded twist, so they never wind up.
- **Color.** The hue walks the palette about once every 14 s. The edge carries the colors before it (older dye), as in the pointer.
- **Face.** The eyes are obstacles. Dye is removed under the mask, piles up on the rim (`uFaceSoft`) and burns bright there. Inside is the dark of the flow with a trace of the hue. A catchlight is carved out of each eye.
- **Motion.** Puffs are shed off the ball and left in the world, each carrying the color it had when it left. They cool toward dusk violet as they age. The rate goes up with speed and excitement.
- **Asleep:** the dye cools to indigo, the swirl slows, and one warm ember breathes at the center.

| Emotion | Parameters |
|---|---|
| `fx_excite` | dye gain +0.8, a 2 Hz pulse, faster swirl, more puffs, brighter eye rims |
| `fx_think` | swirl ×5 |
| `fx_sleep` | gain ×(1 − 0.55 s), cooling to indigo from 0.55, a breathing ember |
| `fx_impact` | ball 1.28 : 0.78 for 0.2 s |

**In the 3D figure:** style 9 in `bro.frag` (`src/figure/heads/plasma.glsl`). A procedural noise field held as a ball, with no simulation, the eyes as obstacles and a puff trail from the head's path. At rest everything loops with one breath, so the hue stays in one stretch of the palette. The ring is style 2, picked as `ring`.

### Gamer Girl: Sakura (`fx_sakura`; face: petal light in rose glass)

- **Real effect:** `sakura.c`. Every petal, on the head or falling, is drawn by `fxheads.petal`, which follows the effect's fragment shader (taper, tip notch, rose-to-pale ramp, vein, light edge, soft dark shade, `flip` for its turn in the air).
- **The blossom.** Five broad petals give the sakura silhouette. Five smaller, deeper petals sit in their gaps behind them as the double blossom's second layer. All of them turn a little in the breeze, and the blossom sways about ±5°. Moving, the petals lean back.
- **Face.** Dark rose-tinted glass (what is behind him, blurred, under a plum tint: Gamer Girl's acrylic) with a thin rose rim. The eyes are petal light, pale at the top and blushing pink at the bottom, with a soft hot-pink bloom.
- **Peel and regrow.** Every 2.2 s one of the ten petals peels off and falls, and a new one unfurls in its slot over about 0.8 s.
- **Falling petals.** These follow `sakura.c`: coast with drag, sway, flip and fall. They are slower than the pointer's (1.5 to 2.4 head radii per second) and carry 16% of the head's velocity, so a walk leaves a trail of petals in the world. About 0.7 a second fall at rest, more on the move. Some fall behind him and some in front.
- **Asleep:** each petal pivots on its base and folds inward like a pinwheel closing, and the blossom shuts over his face. The broad petals fold first and the small ones land on top. It breathes, and a petal drifts down now and then. Waking, it blooms.

| Emotion | Parameters |
|---|---|
| `fx_excite` | petals flare open (+0.07 r, ×1.08), faster flutter, a flurry (+4 petals a second), brighter bloom |
| `fx_think` | the blossom turns (one petal step every 5 s) |
| `fx_sleep` | petals droop from 0.1, the blossom folds from 0.55 and is shut at 0.95 |
| `fx_impact` | blossom 1.25 : 0.8 for 0.2 s |

**In the 3D figure:** style 10 in `bro.frag` (`src/figure/heads/sakura.glsl`). The petals are placed around a slightly smaller glass and fold over it on their own pivots. Falling petals pass behind him on the move, so none crosses his face. The cat headset is style 7, picked as `cats`. Arcade Survivors keeps its ring and cats worlds for these Decks (`arcade/src/store.c`) until it draws the new heads.

## Abracadabro: the silk (`fx_silk`; face: the black glass the silk is gathered around)

The owner, 2026-12-25: "Yes to silk head for Abracadabro, and of course he'll need his hat and wand."

- **The silk** is the one in the Deck's wallpaper, gathered around his black glass the way it is around the mouth of the hat. Every fold is persimmon on one side and midnight on the other, with a thin run of light along its top and a lit hem. Two layers lean opposite ways, 13 folds in front and 11 deeper ones behind.
- **Awake** it turns slowly: every wave closes after four seconds, so the drawings at rest are kept. It reaches farthest up and behind him, and streams out that way on the move.
- **White stars**, the pointer's, sparkle around it and fall behind him when he walks.
- **Face.** Plain white eyes in clear black glass, with a rim that runs from persimmon to blue.
- **Asleep:** the front layer closes over the glass from its edge to the middle with the midnight side out, and breathes. Waking, it opens again.
- **It is never cut.** Near the floor, or where his picture ends, the cloth draws itself in and stays round. The board under his arm, the wand and the hat are all in front of it.
- **The hat and wand** come with the Deck (`"bruddy": {"hat": true}` in `deck.json`), whichever head he wears. They go again with the Deck, and nothing he wears is written over. Once somebody puts the hat on him or takes it off, that goes for every Deck.

| Emotion | Parameters |
|---|---|
| `fx_excite`, `fx_impact` | the silk flares (+0.09 r) and light runs out along the folds |
| `fx_sleep` | the folds dim, close over the glass from 0.5 and have shut at 0.96 |

**In the 3D figure:** style 11 in `bro.frag` (`src/figure/heads/silk.glsl`). One pass over the folds for each layer, and what lies over the glass is kept until his face is drawn. It costs less than the Sakura head, standing, walking and asleep. Arcade Survivors keeps the world it has for this Deck.

### Moonshine: Fairy dust (`fx_fairydust`; face: lit eyes in a bottle)

The owner picked this from a sketch on December 25 (`docs/sketches/moonshine/little-bro-head.png`).

- **Real effect:** `fairydust.c`. Seven gold specks at a time come off the wings, fall and go out.
- **The ball** is smoked glass, 0.88 r like Sakura's, with a little of the light still in it. The light lies level while he leans.
- **The wings** are the moth's, held behind him: two upper ones with an eye each, two lower ones, all folded light. They beat about once every 2 s, lean back when he moves, and turn a little with his gaze.
- **The eyes** are lit, pale at the top and gold at the bottom. Closed, they stay two lines, and their glow pulls in so it never joins them.
- **Room.** The wings fold in on whichever side is short of it: the edge of his window, the top of it, the floor.
- **Asleep,** the wings lie down behind him the way a resting moth's do. The light in the ball dims and breathes.

| Emotion | Parameters |
|---|---|
| `fx_excite` | wings open wider and brighter |
| `fx_sleep` | wings fold from 0.5 and lie flat at 0.96, light dimmed to about 0.4, no dust |

**In the 3D figure:** style 12 in `bro.frag` (`src/figure/heads/moonshine.glsl`). It loops with his breath, so his drawings can be kept while he stands still.

## Golden Era: the glass ring (`glass_ring`; face: neon light in the glass)

The owner: "Maybe if Golden Era's dark spot were tinted glass blur instead of full dark? Matching the OS a little bit there."

- **Glass.** Inside the neon ring is BrOS smoked glass: what is behind the head, blurred (about 0.16 r), mixed 60/40 with the deck's surface tint and lifted a little, with the house scanline hint (every third row −10%) and a diagonal sheen. In the engine this is the compositor's own blur pass, the same one windows use, sampled under a disc.
- **Ring.** A rainbow neon tube with a white-hot core line that turns (faster when thinking). It squashes on impact.
- **Plasma.** Plasma's rainbow dye billows in a corona around the ring (about 1.3 r, up to 1.6 r). In motion (round 5), puffs shed off the ring are left in the world and stream behind him; the corona itself is no longer skewed.
- **Face in the glass.** The eyes are neon light: a white-hot core in the face shape with a rainbow bloom (`uFaceSoft`, hue by position), so every shape is a small bent neon tube glowing in the glass. They dim when sleepy and brighten when excited.
- **Real effect.** cursor-fluid's Plasma, with dye injected on a circle at 1.2 r (tangential velocity plus head velocity). The glass, ring and eyes are Little Bro's own quads.
- **Plasma cannot yet:** emit on a ring, or hold a steady corona instead of smearing. The fallback that keeps the look is Plasma's display shader on a procedural noise field (no sim), as the reference does.

| Emotion | Parameters |
|---|---|
| `fx_excite` | dye rate up, 2 Hz pulse, ring tube thicker, eyes brighter |
| `fx_think` | ring and corona spin ×3 |
| `fx_sleep` | dye ×(1 − 0.5 s), ring and eyes dim |
| `fx_impact` | ring and emitter 1.28 : 0.78 for 0.2 s |

## Vaporwave: the ADHD sun (`adhd_sun`; face: in the bands)

Follows the ADHD effect's direction (`fluid/shots/sunset-cruise-sketches`, phases 3–4).
- **Awake:** a band at eye height widens into a dark visor gap and the eyes are two white-hot pieces in it (phase 4).
- **Sleepy or asleep:** the sun sinks to half behind a horizon line, and the eyes are notches cut into the visible cap. The notches stay in the top of the sun however far it sets (the phase-4 answer to the face nearly vanishing in round 4). The cap stays bright (it dims only 15%).
- **Moving:** the slices smear into a short soft wake.
- **Real effect:** ADHD emitting from the head disc, with the visor and notches as a gap mask driven by `uFace`.

## Zalgo: the glitch is the head (`zalgo_prism`, alternative `zalgo_blocks`)

Built from the Zalgo effect's direction (`fluid/shots/zalgo-sketches`, phase 2: base prism shimmer plus heat, drag, bursts, particles; no hotspot dot).
- **Prism glass.** Smoked glass of what is behind him, split into the deck's own cyan and magenta planes. The split is stronger than round 4 (0.045 r at rest, up to about 0.15 r with energy) and **rotates at rest** (the planes orbit about 0.9 rad/s), jumping to a new angle in bursts. The rim fringes along the same vector.
- **Eyes.** White pixel blocks (the face mask quantized, at 1.8× size) split into cyan and magenta planes along the same vector. In a burst (`fx_glitch`), a band slips sideways, the eyes drop a frame (a stale copy lags), macroblocks knock loose, and it re-forms. Moving leaves ghost copies.
- **Never frightening.** No hotspot dot (the effect dropped it).
- **The b21 hood** survives as a garment (see Drip below), not as the head.

## Business in the Front: the solid head with an earpiece (`mullet`)

The owner's named exception keeps its drawn face. Round 6 replaces the call-center headset with a sleek over-one-ear bluetooth piece (`heads.draw_earpiece`):
- **The piece.** No headband. It sits on his right ear, pushed back toward the mullet: a slim pale-silver capsule with a brushed highlight, a thin hook over the ear, and a tiny green status light. A short tapered boom angles down toward the mouth, stops about a third of the way, and never covers the mouth or eyes.
- **It turns with the head.** It is placed on a sphere: its position comes from the head's yaw (`facing × turn × 90°`) and roll, so it slides across, foreshortens, and goes behind the head on the far side. When he faces left it is hidden; at the far rim it peeks past the head's edge.
- **The talk beat.** `earpiece_talk` is the acting beat: two fingers to the earpiece with a small head tilt into it, then one line. The bubble's tail comes from the mic.

## Drip (round 6)

- **Scarf (the best piece) has cloth.** `rig/outfit.py` `scarf_sim`: a Verlet strip of 9 particles per tail, pinned at the back of the wrap, with:
  - gravity, and air drag relative to moving air (in-place loops hand their travel to the engine, so the air streams past him);
  - a little flutter that grows with airspeed;
  - stretch constraints, plus skip-one bending constraints so it is cloth, not string;
  - collision with his head (circle) and torso (capsule);
  - 240 Hz substeps, 4 constraint iterations, and a 90-step settle on a reset.

  The wrap follows the neck and shoulders. Arms are not colliders yet. Written for Little Bro from published methods (see `LICENSES.md`); about 70 lines.
- **Earpiece.** Business's own, available to any head (`outfit={"kind": "headset"}`).
- **Hoodie: dropped here, back in 3D.** The costumes in `src/figure/costume.glsl` replace this study. In this drawing, at the default chubby 0.2 it dresses a torso about 8 px wide at 96 px, and the effect head hides the hood: `shots/hoodie-decision.webp`. It stays in the code for heavier bodies.
- **Scope view:** one or two signature pieces per deck, tied to its personality; no wardrobe system.

## Cost

| Head | Python reference, one head at 1x (r = 22.7) | Real effect, expected |
|---|---|---|
| Hellfire | about 40–60 ms (numpy: about 60 parcels splatted, plus the core and the mask) | the torch quad, ≈0.2 ms GPU (from hellfire.toml at full size); less at head size |
| Dry Ice | about 30 ms | a 64×64 local sim: 0.1–0.2 ms GPU (estimate) |
| Hackerman | about 4 ms | glyph quads: under 0.05 ms |
| Golden Era | about 20–40 ms (it reads the backdrop and blurs it in numpy) | the compositor's blur sample plus a shader quad: under 0.1 ms; a real Plasma sim, 0.2–0.4 ms |
| Vaporwave | about 5 ms | depends on ADHD; a shader quad is under 0.05 ms |
| Zalgo | about 4 ms | the glitch ops on a small region: under 0.1 ms |
| Business | about 1 ms | about 0 |

The face mask in the engine is an A8 texture redrawn only when the face changes (blinks, expressions, gaze steps), so it adds about nothing per frame.
