# Little Bro sounds

In Toggles or **SUPER+X → Customize → Sounds**, find **Little Bro sounds**. Choose Off, Hushed, Gentle, or Clear. These are shares of Boombox's master volume: 0, 5 dB under it, 2 dB under it, and all of it. No level asks for more than the master. **Little Bro sound groups** holds three optional switches for Moves, Props, and Magic. Each group defaults on. Gentle is the proposed factory level. At the factory 20% master a median take plays near −41 LUFS with peaks near −28 dBFS, about 4 dB under a Glass notification (−36.8 LUFS) and 10 dB over Glass's window sound (−51.4 LUFS). The one release approval switch in `bruddy_foley.py` holds automatic foley at Off until the owner says otherwise.

Say `bro set Little Bro sounds to hushed`, `bro set Little Bro props sounds off`, or `bro play me Little Bro sounds at gentle`. The old names `soft` and `very soft` still work and mean Hushed, in a saved setting too. An explicit audition uses the requested level and master volume. Automatic cues yield to interface sounds and stop for Boombox Off, zero master volume, a locked session, Do Not Disturb, Hold, Bail, Send's Locked In, or a game. Little Bro's motion controller also stops sound when it hides or tears down the actor.

## Events

The controller emits named events from its motion tick. The authored clip format accepts `"foley": [{"t": seconds, "event": "step"}]`. Land fires on the controller's touchdown. A step marker is where the planted foot accepts load. There is no cue on a rendered frame, a clip resample, or a resting pose. For a repeating walk the travel time bounds the events, including when its last half-stride is followed by a settle. Skipped markers over 100 ms old are discarded. The emitter sends only a monotonic timestamp, event name, and optional surface or normalized speed through the existing private Boombox socket.

| Engine event | Asset | Point of contact |
| --- | --- | --- |
| `step` | `step-floor` on floor, `step-ledge` on bar or window | Foot bears weight. Air is silent. |
| `jump_takeoff` | `jump` | Feet push free. |
| `land` | `land-soft` on floor, `land-edge` on bar or window | First touchdown. |
| `perch_sit`, `perch_stand` | `sit`, `stand` | Weight settles or leaves the seat. |
| `ledge_grab` | `ledge-catch` | Hands take load. Waiting for the reach clip to enter the engine. |
| `fold_out`, `fold_in` | Same names with hyphens | Visibility folds away or back. |
| `float_start` | `float` | The lift, at `drift_start`. |
| `float_continue`, `float_hover` | `float-bed`, looping | The bed takes over from the lift at `drift_cruise`, or starts lower under a hover. Either event renews a bed that is already playing. |
| `float_swell`, `float_stop` | The same bed | A bob crest lifts the bed for about a second. The stop lets it go in a third of a second. |
| `roll_start`, `roll_update`, `roll_stop` | `board-roll`, then `board-stop` | Wheels meet the surface, receive speed updates, then stop. Waiting for the riding clip. |

A deliberate fold completes while Little Bro is still visible. Explicit hide, lock, game and teardown cancel current foley immediately, even during a fold. The controller sends stop for those transitions. The watcher independently checks game and quiet state during a cue as a fallback.

The float bed needs no upkeep inside one glide. It fades out by itself four seconds after its last float event, so a missed stop can never leave it running. A hover that outlasts that sends `float_hover` once per loop. The engine sends `float_start` and `float_continue` today. `float_swell`, `float_stop` and `float_hover` are accepted by Boombox and wait for the engine to adopt the names for `drift_swell`, `drift_stop` and the hover loop.

The riding actor should renew the wheel stream while rolling, at least every 350 ms, using its normalized speed. The stream uses a periodic texture with unequal road grains. Speed shifts its reproduction rate, brightness and level continuously. A stop, hide, game, lost lease, interface cue or mute cuts the stream. Boombox uses one stream at a time for Little Bro and interface cues. One-shots normally wait for an idle player and the cue’s cooldown. The climb and float can hand the single player from one authored contact to the next. Repeated sends still drop without stacking. One take is selected without immediate reuse, with ±8% linear gain and small pitch differences baked into the take. The owner's best take is favored for single gestures. Repeated contacts (steps, mantle, wall walk, phone keys) rotate evenly.

The newer designer clips expose body contacts through `authored.markers(name, start, end, height)`. The engine can pass those pairs into `foley.authored_events()`: walking heel plants become `step`, `reach_ledge` maps `toe_off`, `catch_hands` and the first top-side `foot_plant_f` to takeoff, grab and land, `wall_kick` maps `kick_off` and `land_feet`, and `camp_sit` maps `hips_land`. The adapter leaves the designer's timing, including distance-dependent steps, exactly as authored.

The engine candidate maps `reach_ledge.knee_hook_f` and `reach_ledge.leg_swing_n` to separate mantle rustles, with one landing and one following step at the two foot contacts. The `wall_walk.wall_plant_f` and `wall_walk.wall_plant_n` beats are the wall contacts. `float_drift.drift_start` is the lift, `drift_cruise` starts the bed, each `drift_swell` lifts it and `drift_stop` releases it. A future typing clip can emit `phone_key` once per actual tap. Use the first `fx_hellfire_warm.rub` for the two-stroke hand sound and `fx_sakura_catch.catch_n` for the petal. These contacts are already named in the designer's files. Their additional sound event names will be settled when the engine enables those gestures.

The remaining assets are ready for animation markers. The author chooses the actual contact and the engine owns the event spelling when those gestures enter the controller.

| Asset | Named beat to mark |
| --- | --- |
| `bounce`, `slide`, `mantle` | Compression/rebound, heel takes the edge, loaded knee over lip |
| `board-push`, `board-scrape` | Pushing foot leaves the ground, occasional deliberate board scrape |
| `sack-kick`, `sack-catch`, `sack-drop` | Foot, hand and floor contact |
| `ladder-out`, `ladder-away` | First rung clears, last rung disappears |
| `umbrella-out`, `umbrella-away` | Canopy opens, folded ribs close |
| `pocket-out`, `pocket-away` | Hand clears the pocket, object slips in |
| `phone-out`, `phone-type`, `phone-away` | Hand presents phone, typing starts, phone goes away |
| `board-out`, `board-away` | Deck clears hand or pocket, deck is stowed |
| `wall-walk`, `float` | Light wall plant, lift into float |
| `warm-hands`, `petal-catch` | First hand rub by Hellfire, fingers close on the petal |

## Sound bank

`python3 -B boombox/tools/render_bruddy.py OUTPUT` renders three mono 24 kHz PCM16 takes per cue with NumPy and FFmpeg. The materials are original filtered noise and inharmonic damped modes. The hacky sack, the bounce and the sticky-plop wall walk are built from noise grains alone. Body, cloth and noise layers remain close and dry. There is no recording or third-party media in this bank. Playback uses the checked-in PCM and system PipeWire. Build and audition tools never contact the network. No synthesizer or NumPy runs in the playback path.

The bank sits at −28 to −21 LUFS with a −3 dBTP ceiling, beside Boombox's ordinary cues (−24 to −20 LUFS) and well above its frequent ones (−39 to −34 LUFS), measured with 400 ms padding for short assets. Recipe targets in `render_bruddy.py` keep the scale of the first two passes, and `BANK_LIFT` adds 14 dB to every take, recorded ones included. Quiet-room listening on laptop speakers is the acceptance gate.

`python3 -B boombox/tools/bruddy_audition.py OUTPUT` writes individual takes, any alternate characters, a 120-second storyboard in a quiet room and with an original music bed at each named level, and measurement and hash reports. Every listening file is written at the gain the desktop would use at the factory master and the proposed level, single takes and mixes alike, and the tool refuses to build if a cue in the mix differs from its own take by more than the desktop's take variation. No test or render uses a speaker.

## First listening feedback

The owner’s first listening impression sets the bar: “The longboard roll is the best of the bunch so far. Very good for this project.” The preferred wheel character is still open, and the rest of the set awaits a verdict. Automatic foley starts Off pending approval.

The roll layers a low wheel body with finer, uneven road grain. Faster motion raises playback pitch and opens the filter, bringing the grain forward as the wheel speeds up. A seamless join, uneven contact texture, and changing playback rate keep the repeated period from calling attention to itself.

**Record first if you want to replace any takes.** The slide and board scrape are both short friction cues and land at almost the same mean spectral centroid, about 1.63 kHz. The matched sack characters are close too, at 1.19 and 1.22 kHz, and the cue notes flag that the catch conveys fabric more clearly than the hand taking weight. The umbrella and pocket cues rely on generic fabric textures, and the canopy has one of the bank’s more prominent high-frequency tails. Start with the board scrape and slide, then the sack kick, catch and drop, then umbrella and pocket sounds. The audition README gives recording recipes for each cue.

## Recording replacement takes

The same local recorder used for Schwomp supports `boombox/tools/record.py bruddy board-roll` and other cue stems in the tables. It keeps microphone WAVs under `~/Music/BrOS foley takes/bruddy/raw/` and writes three separate, prepared takes in the parent folder. Enter keeps a take, and **p** plays it only when the operator asks. Rolls are trimmed from steady motion and joined with a short crossfade. Other cues are trimmed to their gesture, filtered, and leveled with the same measurement as the synthesized pack. Copy the approved `CUE-1.wav`, `CUE-2.wav`, and `CUE-3.wav` files over the corresponding files under `boombox/packs/bruddy/`. The original raw takes stay local. Rebuild the audition report before accepting any replacement.


## Second listening pass

The first review rated 1 cue Love it, 23 Good, 8 Not there and 3 Wrong. The quiet mix was barely audible through a laptop. The level over music was close to the intended character. The revised default candidate raises Clear to 75% of the Boombox master (15% linear at the factory 20% master). A two-pole 350 Hz high-pass playback proxy checks whether the mix and wheel depend on sub-bass. It cannot calibrate the owner's laptop.

The soft contacts now use padded impacts and irregular cloth strokes. Each step, mantle movement and phone tap is a single hit. Named clip markers carry the timing. Footfalls and repeated gestures vary more in attack and fabric weight between takes. The longboard combines soft-rubber body and wood-deck grain, with extra midrange grain for small speakers. The sack blends sewn linen and beans with linen forward. Preferred takes keep their take number and seed. Where a cue needed new material, the preferred take remains the anchor for audition and is favored in rotation without immediate repetition. Float take 3 leads and take 1 continues.

Real linen and bean movement is the best recording candidate if the sack still reads synthetic. Use a lightly filled sewn-linen sack on a felt-covered desk. Record three separate socked toe taps at 15 cm (about 0.14 s each), palm catches at 12 cm (0.16 s), and short drops onto felt at 15 cm (0.16 s). Keep a little room tone on either side. Run `boombox/tools/record.py bruddy sack-kick sack-catch sack-drop`, and replace the numbered takes only after audition.

## Third listening pass

The second review rated 3 cues Love it, 14 Good and 3 Not there, and again heard nothing in the quiet mix. The cause was the review itself: the page played single takes straight from the bank while the mixes applied the product gain of 0.15, so each cue was 16.1 dB quieter in the mix than on its own page (26 dB in the first pass). The owner judged every cue at a level the desktop never played. The spectrum was not at fault: 84% of the quiet mix lies above 300 Hz.

The level he auditioned is now the product's. The bank is 14 dB hotter, Clear plays it at the master, and Soft and Very soft step down 6 dB each. The single takes, clips and mixes of an audition are all written at that one gain. The music bed carries 27% of its energy above 300 Hz, up from 3%, so it exists on a laptop. At Clear the storyboard is 17 LU under the bed, and the median cue is 5 dB under it above 300 Hz.

The hacky sack kick and drop are a soft thud, one fold of coarse linen and a few bean knocks, with no ringing mode. The kick is the first cue to record if it still misses. The bounce is a padded squash and a soft rising spring back, with 7% of its energy below 300 Hz where the old one had 24%. The float is a 0.3 s lift and a looping bed that follows the designer's beats for the whole glide. The floor step, mantle, ledge step and petal keep the owner's best take as their base, with a rounder onset and an upper-mid shelf. The ledge step is also half again as long, three semitones lower and less tonal. A sticky-plop wall walk is rendered beside the loved one as a choice and stays out of the bank until chosen.

## Fourth listening pass

The third review asked for a quieter and rounder Little Bro, not a different one. The levels are now three named steps under the master: **Hushed** at −5 dB (share 0.562), **Gentle** at −2 dB (0.794, the proposal) and **Clear** at 0 dB. The owner heard Soft as too soft and guessed that about 2 dB under Clear would be right. In the music mix he picked the 12 dB lower take and could not tell the three apart. Each step is measured from the foley stem of the music mix, with the bed subtracted, and the audition tool refuses to build unless Gentle minus Hushed is 3 dB and Clear minus Gentle is 2 dB, within 0.3.

The floor step is the most frequent cue and was "a little too sharp to be this volume". Every take now needs at least 12 ms to reach a quarter of its peak (the three ramps differ, 13.5 to 21 ms), it keeps about half the energy above 1 kHz it had, its crest factor is 8.2 dB or less and its recipe sits 1.5 dB lower. The body stays at 300 Hz and up where a laptop plays it. The three takes still rotate evenly, with a 20-step spread measured in the audition notes. The petal is almost nothing: about 9 dB quieter, 150 ms, a very slow start, no tone left in it, a high-shelf cut so it reads as fingertip and fabric rather than hiss. The float and its bed are 1.5 dB softer and otherwise the same takes. The wall walk is the sticky plop he picked. The wall walk he loved first is still rendered, as `wall-walk-previous-N.wav` beside the audition and out of the bank.

`APPROVED` stays False. The review page for this pass asks only about the floor step, the petal and the three levels, and carries every other answer, including the float and wall walk, which changed exactly as he asked: his pick of the sticky plop is recorded on the wall walk, and his old loved verdict stays with `wall-walk-previous`. The review tool asserts that the page applies no gain of its own, so choosing a level only selects a file.
