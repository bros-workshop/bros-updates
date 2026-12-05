# Bruddy

Bruddy ("bro" + "buddy") is the BrOS desk pet: a white stick figure with a dark outline. His head is the current deck's motif, and he lives on top of your windows. This directory holds his character, rig and clips. Desktop integration (the layer surface, window awareness, input) is built separately against these files.

## The owner's principles (his words; they outrank everything below)

- "this stays totally on-device and local... a core ethic guiding the design. No telemetry exports or anything of the sort."
- "He should feel both mundane and a little magical all the time. He has powers, but he takes them for granted. He can fly, but he also checks his phone."
- "We should reward treating him nicely, on the whole. He is not the sort of thing to be tortured for the user's amusement."
- Thrown, the graceful way: "sucking his body into his theme head and animating to the new location parabolically before sprouting his legs and arms again. The clumsy effect is just ragdoll physics, and maybe something charming to say."
- When his perch vanishes: "Sometimes it catches him off-guard like an earthquake, and sometimes he's cool and suave about it, catching himself and sticking the landing, or deploying the right tool/vehicle/magic for the job."

## Who he is (for animators)

**Temperament.** He's easygoing and a little dry. Nothing impresses him much except whatever you're making. His magic and his chores carry the same weight: flying to a higher window and checking his phone look equally routine, and the comedy comes from that. Magic never gets a fanfare. It gets at most one sparkle and a shrug.

**How he sits.** His home is the top edge of a window. He sits right on the edge with his thighs along it and his shins hanging over the front of the window. He leans back on straight arms with his hands planted behind him. His feet swing out of phase with each other, about 1.6 s per kick cycle. His head bobs a little with the kicks, and his eyes wander, glance at you, and close happily for a beat. Every 3 to 6 seconds he blinks. He breathes all the time, but subtly: about 1 degree of spine every 3.6 s.

**When he's bored**, he does something small with his own hands: checks his phone, reads on his belly while kicking his heels, juggles a hacky sack. Props simply appear in his hand when he wants them. He never reaches into a pocket or gets a sparkle for it, and he never explains where they came from. When he's done, they pop back out of existence.

**Moving.** He strolls at about 37 px/s at 1x. He leans forward slightly, swings his arms loosely, and his planted feet never slide (they are IK-locked to the ledge). He doesn't hurry unless something makes him.

**Picked up kindly** (a slow drag, a gentle drop), he goes along with it. His eyes go half-lidded or happy, his limbs hang loose, and he might give a small wave once he's set down. **Thrown**, he does the graceful version by default: a beat of "oh, okay" (half-lidded eyes, a little crouch), his body pulls into his head, the head sails a parabola with one lazy spin and closed eyes, his limbs sprout back with a little overshoot, and he dusts off his shoulder like he meant it. **Shaken**, he tolerates a little, the way a game NPC shrugs off a stray hit. Past that he goes ragdoll and says something mild. He never turns hostile and never gets hurt, and he cheers up quickly. Kindness is what gets rewarded: being treated well over time should unlock warmer behavior (he comes to sit near your cursor, offers popcorn, a friend shows up). Being treated roughly earns nothing extra.

**Speech** is rare and has to earn its place: short, lowercase, dry, friendly.

## Round 6

- **Face language.** Happy and sleepy are redesigned. Excitement is wider, brighter eyes with catchlights, a bounce, and the effect flaring; a smiling eye is the full eye with a cheek pushing up. Sleepiness is lids coming down in stages, made of each head's material. Asleep is a state of each effect: Hellfire's ember bed, Zalgo's heart-monitor trace, Hackerman's idle cursor, the sun setting below its horizon, the dimmed glass ring with two faint points, Dry Ice's clearings filling in. No mouth on Hackerman.
- **Business** wears a sleek over-one-ear earpiece that turns with the head (`heads.draw_earpiece`; `shots/earpiece.webp`, `earpiece-turn.mp4`), with the `earpiece_talk` clip.
- **Scarf cloth:** a Verlet strip per tail (`outfit.scarf_sim`), studied on rest, stroll, walk-stop, turn, perch_drop and the throw.
- **Hoodie** dropped from the drip demo (`shots/hoodie-decision.webp`).
- **Hellfire excited** no longer blows out to a white column.
- **Zalgo's rim** follows its approved effect: a thin ring whose cyan and magenta arcs rotate.

## Round 5

- **Hellfire in motion is rebuilt, not bent.** Round 4's tear came from skewing the resting fire field row by row. The head is now a stable hot core (face upright) plus tongue parcels born at its rim and placed in the world from the head's recent path (`rig.Animator` keeps it; `fxheads.Motion` reads it). They are carried with inertia: on a reversal the old tongues keep going and burn out while new ones grow on the new trailing side. The fog and the plasma corona use the same world-placed parcels instead of a skew. `tools/firemotion.py` renders the study (start, steady move, stop, reverse, head turn) and scores seams.
- **Hellfire asleep** is a bed of embers shaped as his head (cracks pulsing, ash, ember-glow eyes breathing, a curl of smoke). Waking, the embers catch and the flame climbs back.
- **Pixel eyes are 1.8× bigger** on Hackerman and Zalgo (before and after: `shots/pixel-eyes.webp`).
- **Business wears a call-center headset** (`heads.draw_headset`; `shots/headset.webp`); its speech bubble comes from the mic.
- **Drip demo:** hoodie (hood down), scarf, headset (`shots/drip.webp`, and `stroll` clips wearing each); `render_clip.py --outfit`.
- **Zalgo's prism glass** follows its effect's phase 2: stronger cyan and magenta split, rotating at rest, no hotspot dot.
- **Vaporwave:** white-hot eyes in the visor gap awake, notches in the cap when sleepy.
- **Hyperborea:** stronger aurora and clearer sleepy eyes.

## Round 4: the face is made of the effect

The owner on round 3: Hackerman "gets the eyes for Bruddy completely correct. The eyes emanate from the theme."

- **Face from the material.** Every head reads one shared face mask (`fxheads.eye_mask`, built from the round-2 face language) as an input to its own material:
  - Hellfire: the flame parts around dark hollows that licks cross; asleep, two ember glows in the coal.
  - Dry Ice: clearings in the fog with aurora-lit rims.
  - Hackerman: lit glyph pixels.
  - Golden Era: neon light in smoked glass.
  - ADHD sun: the sun showing through a visor band when awake, dark shapes on the cap when sleepy.
  - Zalgo: block eyes that split into color planes and drop frames.

  Every eye shape exists in every material: `shots/faces.webp`.
- **Bigger heads.** The head radius is about 25% larger (22.7 at chubby 0.2); with its effect the head is roughly half his height. The effects reach further (flame, fog wisps, code spill, plasma corona) and stream with motion.
- **Large studies.** `shots/head-studies.mp4` and `.webp` show each head at r = 64 px running calm → excited → moving → sleepy → asleep. `shots/head-studies-sheet.webp` has the stills; `shots/family.webp` puts the real cursor effects beside the heads.
- **Golden Era** is now a piece of the interface: smoked glass (the backdrop, blurred and tinted) in the neon ring, Plasma around it.
- **Zalgo** has a glitch head (prism glass, alternative macroblocks), built from the Zalgo effect's sketches.
- **Outfits** were a feasibility study only (`rig/outfit.py`, `shots/outfits.webp`). The recommendation, in `heads/SPECS.md`, is not now.
- **Chubby** defaults to 0.2.

## Round 3: the owner's rulings

- **`chubby` is a slider** from 0 (the stick figure) to 1 (the boards' figure), defaulting to **0.1**, "the tasteful house default". Round 2's lessons carry over in thin form: mitten hands, round feet, soft shading, a torso that squashes and stretches. `skeleton.json` holds `chubby` and `author_chubby`; `rig.set_body(c)` selects a value. Every clip is authored once, on the author body (0.6), and `rig.adapt()` maps it onto any body:
  - x positions and planted feet scale with leg length, so planted feet stay planted. The engine scales `travel` by `rig.body_k()[0]`.
  - Heights above the current surface (`ground_y`) scale; ground contact is exact.
  - Hand targets scale with arm length. `ik_hand_*_tx` follows torso width, which is what hands-behind-back needs.
  - Proof: `shots/bodies.webp`, plus `perch_drop` and `inspect` rendered at 0.1 and 1.0 from the same data.
- **Heads are the deck's effect.** There is no ball, except Business (the one solid head the owner named) and Zalgo's hood. The head is a small living instance of the deck's mouse effect with the face drawn on top. `heads/fxheads.py` approximates each effect in numpy and pycairo.
  - The decks: Hellfire, Dry Ice (Hyperborea), Hackerman (Hackerman), and Golden Era's neon ring with Plasma around it (the pick of around, inside and both).
  - Vaporwave and Zalgo are placeholders while their own effects are designed.
  - `heads/SPECS.md` maps each head onto the real effect's emitter and parameters, and lists what the real effects cannot do yet.
- **Face on an effect head.** The face has three modes: `rim` (dark eyes with a light rim), `core` (light eyes, with the effect forming a darker or denser patch at the face) and `vignette`. The pick per head is in `heads.json`: rim for fire and fog, core for code and the neon ring. Comparison: `shots/faces.webp`.
- **Shoe, restaged.** He sits up straight and looks down with his eyes, so his hands and the knot stay below the head and visible.

## Round 2: canon

`BIBLE.md` is canon, and so are the boards in `reference/boards/` (b43 is the exemplar; b46 is the core energy). Where this README and the bible disagree, the bible wins.

**Look.** He has a soft body, set at 0.6 on the line from the round-1 stick figure (0.0) to the boards' chubby figure (1.0). The capsule torso squashes and stretches, the limbs are thick and tapered, the hands are mittens and the feet are rounded. Shading is white with a lavender shade and a dark outline. The face is a dark ball with large, tall white eyes set close together. The deck's effect wraps the head like hair or a hood and is about as big again as the face. `shots/bodies.webp` compares 0.0, 0.6 and 1.0 in three poses at 96 and 64 px. At 1.0, the arms merge into the torso at 64 px.

**Acting.** Every clip is authored as beats: anticipation, action, reaction, recovery. The reaction usually gets the most time.

## Rig additions (round 2)

- **Bodies.** `skeleton.json` holds two variants ("stick" and "chubby") plus `default_variant` (a name, or a number from 0 to 1 that interpolates every length and width). `rig.body_params(t)` and `rig.set_body(t)` select one.
- **Joint limits.** Knees are limited to [-160, 6] and elbows to [-6, 165], applied when `turn > 0.45` (when he faces us, image-plane "backwards" bends are just foreshortening). IK flips the knee side rather than hyperextend. Checked: 0 hyperextended frames across all clips.
- **New channels:**
  - `torso_sq`: squash and stretch of the torso.
  - `facing`: ±1, mirrored about the pelvis, so a turn-around doesn't teleport him. It flips where `turn` is about 0.
  - `fx_excite`, `fx_sleep`, `fx_think`, `fx_impact`, `fx_glitch`: emotion drivers for the head effect.
  - `fx_text` and `fx_type`: the terminal head types text across his face.
  - `env_ledge_x` and `env_ledge_y`: the perch the engine drives. In clips, these are preview stand-ins.
- **Beats.** `beats: [{name, t0, t1, hold}]`. `Clip.stretched({"reaction": 1.5})` lengthens a hold without re-authoring the clip. A clumsy or suave branch can switch at a beat boundary.
- **Marks.** Timed punctuation overlays (`rig/overlay.py`): note, ticks, dots, question, bang, stars, dizzy, sweat, zzz, heart, puff, motion, swish. They are anchored to the head, the feet, a hand or a point, and positioned in head radii.
- **Speech.** `speech: [{t, len, text, alternatives}]` draws a small pixel-bordered RPG bubble with text typed on. The font is an original 5×7 pixel font in `rig/pixfont.py`.
- **Head velocity.** The animator keeps a smoothed head velocity, and every effect streams behind him along it (flame sweep, aurora ribbons, code hood, orbit lag, trail embers).

## Head emotion and caching

Each head draws in three parts:
- `back`: the effect behind the ball.
- `live`: the ball and eyes, plus the terminal's typed text. This part is always drawn live, because it does the acting.
- `front`: the effect in front of the ball.

`heads.HeadCache` pre-renders `back` and `front` for one cycle (24 frames over 2.4 s) in each emotion bucket: calm, excited, sleepy, asleep, thinking. Between buckets the engine crossfades two cached frames (two blits). Impact squash and streaming are a scale and skew of the cached layer at blit time. The Zalgo hiccup is a slice-offset blit. At 1x this costs 6.5 MB per deck and builds in under 60 ms (`tools/bench.py`).

## Clips (round 2)

| Clip | Board | What |
|---|---|---|
| `perch_drop` | b43 | Humming on a chat bubble; the bubble scrolls away; he hangs in the air, "...", a flat look; drops; lands in a heap with `> <`; a sigh; sits up, takes stock, shrugs and smiles; stands and dusts off. |
| `inspect` | b46 | A window opens; a small start; he walks over, clasps his hands behind his back, leans in, tilts his head, "?", then a slow nod. |
| `shoe` | b10 | The nonexistent shoe: sits down with his knee up, ties a careful bow, pulls it tight, pats the knot twice, admires it, stands, tests the foot, stamps, nods. |
| `sit_idle` | b01, b03 | On the edge leaning back on his hands, looking up; a savoring blink; a glance down (loop). |
| `sit_phone` | b04 | Variation: the phone is simply there; he scrolls, gives one tiny chuckle, and puts it away. |
| `walk`, `stroll`, `turn` | b46 | Easy walk; the hands-behind-back stroll when he is in no hurry; stop, glance back, turn around. |
| `throw` | b57 | Graceful: tucks into his head, a comet arc, limbs sprout, a flourish, dusts off his shoulder. |
| `throw_clumsy` | b58 | Clumsy: a keyed tumble (stand-in for the engine's ragdoll), a heap, a pause, "...Rude." (alternative: "So, there's that."), dusts off, turns and walks back. |

Ideas for the activity set: **Hackerman + hacky sack** (the owner's "hacky" sack pun, b22). Hackerman's code hood could type `> kickflip.` on a good one.

## Layout

```
rig/skeleton.json   proportions (rig units = px at 96 tall), stroke widths, colors
rig/poses.json      named partial poses ("stand", "sit_edge", "heap", "floor_sit")
rig/overlay.py      punctuation marks and the RPG speech bubble
rig/pixfont.py      the 5x7 pixel font
rig/outfit.py       outfit feasibility: the hoodie as garment pieces on the bones
rig/rig.py          channels, clip sampling, easing, blending, two-bone IK, secondary springs (no drawing)
rig/draw.py         reference renderer (pycairo): body strokes, layering, props, flourishes
rig/props.py        phone, book, popcorn, hacky sack, longboard, campfire, tent, umbrella
heads/heads.json    deck -> head style (fallback by deck motif)
heads/heads.py      dispatcher, face language, the solid heads (Business), round-2 heads kept as alternatives, HeadCache
heads/fxheads.py    the effect heads; the face mask each material reads (round 4)
heads/SPECS.md      per-head specs for running the real effects as heads
clips/*.json        keyframed clips (plain data)
tools/              render_clip.py (--deck, --chubby, --outfit), sheet.py, bodies.py, faces.py, pixeyes.py, firemotion.py, earpiece.py, drip.py, hoodie_decision.py, outfits.py, heads_alive.py, peek.py, bench.py
shots/              review output
reference/          the owner's mood boards (direction only; never traced or embedded)
```

## Rig conventions

- **Space.** One unit is 1 logical px at the default size (96 px from the feet to the top of the head effect). y points up, and +x is the way he faces. Facing is a mirror applied at draw time. The clip's anchor (a ledge top or the floor) is y = 0.
- **Angles** are in degrees. A limb at 0 hangs straight down, and positive values swing it forward. Upper arms are relative to the spine; upper legs are relative to the body. Elbows and knees are relative to their upper segment, so a natural knee bend is negative and a natural elbow bend is positive. For the spine, 0 is straight up and positive leans forward.
- **Channels** (see `DEFAULTS` in rig.py):
  - root: `root_x/y/rot`
  - torso: `spine`, `bend` (bow), `neck`, `head`
  - limbs: `arm_n/f`, `elbow_n/f`, `leg_n/f`, `knee_n/f`, `foot_n/f`
  - foreshortening: per-segment length multipliers (`thigh_n` ...)
  - view: `turn` (0 = facing you, 1 = profile)
  - magic: `sprout` (0 = limbs pulled into the head, values above 1 briefly stretch them), `squash`, `head_spin`
  - face: `eyes`, `lid`, `gaze_x/y`, `mouth`
  - IK: `ik_hand_*_x/y/w/bend` and `ik_foot_*_x/y/w`

  `n` is the near side and `f` the far side.
- **IK.** Analytic two-bone IK. Hand targets are relative to the pelvis, so they travel with him. Foot targets are in anchor space, so a planted foot stays put while the body moves. The weight blends between FK and IK.
- **Clips.** A clip is a list of keys `{t, pose?, set, ease}`. Each channel becomes its own track.
  - Interpolation: `"spline"` (Catmull-Rom, wrapping for loops) or `"ease"`, where each segment uses the ease of the key it starts from: linear, in, out, in3, out3, inout, back, elastic, hold.
  - `"channel_interp"` overrides interpolation per channel. Discrete channels (eyes, mouth) step.
  - `"travel"` is the root motion per loop, handed to the engine.
  - `"props"` attach drawings to `hand_n`, `hand_f` or `ground`, with keyed params (`_pop`, `_scroll`).
  - `"events"` fire flourishes (`sparkle`, `ring`).
- **Animator.** Crossfades between clips and adds automatic blinks and breath. It runs critically-underdamped springs on the torso, neck, head and arms for secondary motion: overshoot, plus a head that lags behind sudden moves. `secondary` scales this from 0 (off) to 1. The animator steps at a fixed tick (60 Hz) and renders at any rate. Loops get one cycle of preroll so the springs settle and the seam matches.
- **Head animation rates** snap to whole cycles of the loop length, so loops seam cleanly.

## Tools

```
python3 -I tools/render_clip.py CLIP [--deck golden-era] [--scale 2] [--secondary 1.0]
python3 -I tools/sheet.py            # shots/character-sheet.png
python3 -I tools/heads_alive.py      # shots/heads-alive.webp
python3 -I tools/bench.py            # draw cost
```

These need only python3, pycairo, Pillow, numpy and ffmpeg (libwebp and libx264). Everything runs locally with no network access. Set `BRUDDY_SCRATCH` to choose where temporary encode frames go.
