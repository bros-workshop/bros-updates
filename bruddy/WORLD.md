# Little Bro inside the window

Little Bro's usual home is one maximized app with a little desktop showing around it and Top Shelf above. True fullscreen gives him the same interior world and fewer places to step aside. He finds a quiet margin, sits over a solid-looking line, or floats off to the side with something to do. Tiled windows give him more architecture when they are present. The first experience should make sense with one window open. Character Bible

Start with Little Bro off. Turning him on uses **Camp quietly** by default and preserves any mode the person previously chose. Give him a slow read of broad shapes and enough idle poses to feel at home on a blank page. Better perception adds things he can choose to do. It also helps him leave a spot before he becomes a distraction.

## What he sees

Read only the visible interior of the active, eligible window on the output Little Bro occupies. Prioritize true fullscreen, maximized, then a single window filling most of the work area. Keep the window's visible content rectangle distinct from Top Shelf, the outer gap, other windows, and popups. Any regions with uncertain ownership or overlap are unavailable. The compositor already has window geometry, focus, stacking and fullscreen state. Treat a compositor maximization and true fullscreen as distinct modes. [Terrain feed](src/terrain-feed.cpp) · [Fullscreen controller](https://github.com/hyprwm/Hyprland/blob/v0.57.2/src/managers/fullscreen/FullscreenController.cpp)

Use two resolutions. Choose them for the action and its cost.

- **The whole window.** Start at **16 by 9 cells**, regardless of fractional scale. Each cell gets a contrast category, boundaries, and a quiet or active label. A strong line may have one of four positions within a cell. At 1920 by 1080 that locates its height to a 30 px band. A ledge needs a consistent line across neighboring cells and clear space above it. Alternating fine detail becomes a busy block. A 32 by 18 grid quadruples taps, state and comparison work at the same sampling density, from about 9,200 taps and 576 bytes to about 36,900 taps and 2.25 KiB per pass. Increase the whole view only if the additional resolution improves berth and route selection in Lift and the synthetic fixtures.
- **Around him and around the pointer.** A patch covers **128 by 128 logical pixels** with **64 by 64 samples**, one sample per 2 logical pixels. Round patch origins to that lattice. Coalesce overlapping patches and request no more than two. Run at up to **15 Hz** while he or a nearby effect moves and **4 Hz** while he is camped beside an active effect. A 1 px grid would cost four times as much. Keep this pass asleep when he and the effect are settled, and skip it entirely when he has no nearby precise action. Use local edge strength and the actual effect's alpha contour. Sample at most 8 KiB of one-byte classifications across two patches per tick, about 120 KiB/s at the ceiling. Estimated reduce and classify budget is 0.10–0.45 ms GPU and 0.03–0.15 ms CPU per active two-patch tick. Measure the effect pass, copy and frame cost together.

For each whole-window cell use an 8 by 8 set of low-pass luminance taps over its area. Compare band means above and below, and left and right. Quantize and reject weak or contradictory boundaries in the GPU pass. Hold the latest classification and one short-lived comparison map. Scene-wide brightness comes from a majority of broad cells. The fine patch works in the same coordinates with a smaller footprint. Preserve that distinction so increasing the precision of a hand or foot contact does not increase the cost of watching the entire app.

| Platform | Where the reduction happens |
| --- | --- |
| Hyprland 0.57.2 | Extend the version-matched Little Bro compositor plugin. Mark a source dirty on the applied `CWLSurfaceResource::m_events.commit`, plus visibility, focus, and policy changes. Use a normal output render context at `RENDER_LAST_MOMENT` and the eligible window resource's committed `m_current.texture`, following Show Off's handling of 2D and external textures. Run one shader into a 16 by 10 target, with nine rows for the broad grid and the last row for both margins. Apply the committed buffer transform, viewport crop, scale and visible window bounds before sampling. Prefer the opaque root texture for the first slice. Mark affected subsurface or popup regions unknown where the plugin cannot resolve their ownership, and decline a source when the mapping or safety state is uncertain. Never use the output framebuffer or a screencopy client. [Pinned renderer](https://github.com/hyprwm/Hyprland/blob/v0.57.2/src/render/Renderer.cpp) · [Pinned surface state](https://github.com/hyprwm/Hyprland/blob/v0.57.2/src/protocols/core/Compositor.hpp) · [Existing plugin texture access](../showoff/plugin/main.cpp) |
| Halfpipe | Build the same plugin source against Halfpipe's own headers and compositor identity. Its source changes preserve the surface, renderer-stage, and text-input interfaces used here. A native renderer pass after visibility, capture policy and buffer selection is a later optimization if Lift warrants it. It could use clipped surface presentations and a first-party opt-out directly. Fork and ABI baseline |

Read back only the compact categorical target through a small fenced buffer ring. Consume a result when its fence is ready. Let the render loop keep running when it is late. Count changed cells and test for a consistent vertical shift of several horizontal boundaries to distinguish likely scrolling from a cut. Use a short settling interval after a large scene change. A damaged frame counts as possible activity before the next grid is ready. Pointer proximity and an available caret rectangle are immediate avoidance inputs. Live typing avoidance comes from caret position and recent visual activity, without intercepting keys. With no caret signal, treat changing high-detail blocks and focused regions as busy.

## Privacy and cost

Apply eligibility **before binding or sampling a texture** and check it again when a result returns. Exclude capture-denied windows and popups, including Hyprland's `noScreenShare` rule, application capture opt-outs the compositor knows about, protected buffers, secure shell layers, lock, and private output content. Featureless means there is no sample. Ignore a blocked interior and offer his outer berth or a clear terrain-free idle. An ambiguous buffer or privacy state fails closed. A change of window, permission, session lock or output visibility invalidates pending work from that generation and clears the grid and previous comparison.

For the selected surface, use an enabled text-input object's committed content purpose, privacy hints and caret rectangle. Password, PIN, hidden-text or sensitive-data hints make the entire toplevel featureless for that focus session. Only use the rectangle from a client whose surface ownership is confirmed. On stock, register for the v3 new-object and state signals from startup and correlate the active object with the relay's focused surface and client. If an active text-input object predates the plugin, is ambiguous, or only offers v1 state whose content flags the plugin cannot inspect, decline until it is safe. Halfpipe can put a purpose, privacy and caret accessor on the input relay for both v1 and v3. Keep all surrounding text and composition strings outside Little Bro. Some apps and XWayland paths omit meaningful hints, so provide a per-app exclusion through the compositor's privacy rules. A coarse sample cannot identify a password field by sight. [Pinned v3 state](https://github.com/hyprwm/Hyprland/blob/v0.57.2/src/protocols/TextInputV3.hpp) · [Pinned input relay](https://github.com/hyprwm/Hyprland/blob/v0.57.2/src/managers/input/InputMethodRelay.cpp) · [Hyprland privacy rule](https://github.com/hyprwm/hyprland-wiki/blob/main/content/configuring/core/rules/window-rules.md)

The maps, patches, comparison and privacy state stay in compositor memory. Keep them out of the geometry feed, Studio IPC, logs, crash reports, captures and files. The desktop actor receives only ephemeral placement and motion cues, such as a permitted perch, an avoidance route or a short look-down beat. Store settings only. Retire outstanding GPU buffers on protection changes and keep sampled state out of diagnostic dumps. Local use enables finer behavior where it is worth the render cost.

**Screen awareness** controls a separate layer of local context. It defaults to On when Little Bro is enabled and sends the app ID, window title and a broad content kind to his speech lane for the visible window he is in. The sampled mode asks the compositor for these fields after its privacy gate. It derives broad kind from the compositor's declared content type and a known workspace app ID. It does not infer a topic from a screenshot or title. The switch immediately withdraws that context and leaves placement based on shapes. No title, screen content or input is persisted, logged or exported. [Local window context contract](MOTION-EVENTS.md#window-context-for-speech)

In Studio, **Through Little Bro's eyes** plays the same classifier over a synthetic page. Show the broad blocks as he sees them, with a sharper patch around a passing cursor flame. Give it one line of character copy. **“He sees the big shapes first, a bit like a dog. Up close, he can see where the fire ends.”** A later live view uses an on-display overlay drawn inside the compositor and excluded from screenshot, cast and mirror output. It disappears when the preview closes, focus changes or capture begins. Studio receives only an availability status. Qualify the synthetic view on both builds first.

The rates below are ceilings on dirty source frames. Settled app content generates zero repeat samples. A breath reuses 36 poses over 3.8 to 4.15 seconds on his own surface. Prepare one pose ahead and keep the current resting spot cached across gestures. With breathing and idle motion paused, a retained resting pose needs zero Little Bro damage. The broad grid uses 9,216 source taps. Each outer margin adds 32 bands of 8 by 5 taps. The same pass reads back 64 extra bytes of contrast, for a total of **11,776 taps and 640 bytes per sample** or **7.5 KiB/s at 12 Hz**. These are design estimates. Budget **0.05–0.30 ms GPU** and **0.02–0.10 ms CPU** per analyzed frame for the reduction and classification. At 12 Hz that is roughly 0.6–3.6 GPU milliseconds per second before composition. No watts estimate is reliable until Lift measures it. Inside modes can prevent direct scanout while Little Bro is on screen, a cost that can dominate the shader. Explicit game preferences still apply. Step aside yields completely. Stay visible preserves today's quiet geometry-only berth during games. Lock, Bail, savers and display sleep take priority.

## Making camp

Score safe spots using the full actor bounds, including the current head, effect, and prop. Give quiet lower corners, flat margins and empty sidebars the first look. Then consider a persistent horizontal line with room above and a safe landing envelope. Prefer a spot near a boundary to the middle of a large flat area someone might be reading. Exclude high-detail blocks, moving video, menus, controlled regions, and the pointer or caret within one actor height plus clearance for its approach. Keep a small uncertainty margin between probable content and every motion path. A flat patch alone does not establish that the person is reading elsewhere.

Stay put until the spot becomes unsafe or Little Bro chooses a clearly better reachable place. Require about a second of stability before taking a new ledge. Let sustained damage invalidate a camp, and let a pointer, caret, menu or drag approach win immediately. A small weight shift followed by a short step, slide or quiet fold is enough. Pause exploration during active editing or rapid pointer motion. Wait several seconds before returning to a recently vacated region. Treat scrolling and page loads as changes in support, with one reaction per settled event and no pursuit of a disappearing line.

When the app interior fills with activity, try the gap around a maximized window and the nearest clear Top Shelf perch that can actually fit his full bounds. A thin border can be an anchor with his body in an adjoining safe margin. It cannot hold his whole sprite by itself. In true fullscreen, use a quiet corner for a terrain-free idle, or fold out until there is a safe patch. Immediate removal for lock, protection or an impending interaction takes precedence over travel. Stay click-through. Prefer yielding and holding still over crossing a reading area.

## Acting inside a window

| Situation | Action and acting note |
| --- | --- |
| A quiet horizontal line with a free lane | Walk a few steps with planted feet and a level head. Stop, check the next foothold and decide to sit. On a broad clear image border, sit on top facing the viewer, legs dangling into a clear strip. |
| Two stable ledges | Use the approved compress, hop, land and settle, with the face looking where the torso is going. Use a small deliberate fold for a trip with no physical route when the destination is clearly safe. |
| A quiet vertical boundary | Slide down it like a banister, one heel ahead, with a small head tilt afterward. Peek around it using the detected boundary as a clip edge for his own outline. A look and a pause are enough. Both require room on the visible side. |
| A ledge scrolls | Let a confidently tracked ledge carry him a little while he stays out of the active region. If it disappears, hold one dry look down, drop to a reachable quiet support, or fold to a safe margin. A fast repeated scroll earns one stay-out-of-the-way response. |
| Most of the page changes at once | Wait for it to settle. He can briefly look up from what he was doing and resettle. A dark-to-bright change may earn one shading hand and a squint. He lowers the hand and relaxes as it darkens, with no flash. |
| The caret or pointer comes into his berth | A side glance, then tuck his legs in and get clear. Reserve the path to the control. He can look back after the person has moved on. |
| A place is kept for an app that isn't back yet | He passes over most of them, or only looks up. Now and then he goes: he leans in from the neighbor's edge, hangs his head over from the window above, or sits down on the edge with his legs in it. When the app comes he is behind the neighbor within a blink, then peeks out and nods at whoever it is. In front of the bar he lifts his feet and lets it slide in under him. When nobody comes he looks at the person, shrugs, and leaves before the place closes. |

| He has his longboard with him | Under his arm on the way, under him when he stops: sideways on the deck, feet on the line, rolling an inch forward and back. |
| A long line, and he is already on the deck | He stays seated and scoots along it with his feet, a push and a glide at a time. |
| A break in a line too wide to step over | He lays the board across, presses on it with one foot, walks over and takes it up behind him. |
| His window is dragged | He is up on the board and surfing it, low when it speeds up and leaning back when it slows. When it lies still he steps off. Half the time he only holds on. |
| A page scrolls while he sits on the board | The board rolls a little under him, and he grabs its edge. |
| A wall to climb, and room beside it | He leans the board on it and turns to go. It slips. He catches it and takes it up behind his back. |

### What he can reach

| Place or way | Where it comes from |
| --- | --- |
| Top edges of windows, the bar, the floor | The compositor's window and output rectangles |
| Straight lines inside an app | `rail`: a line with a clear body's width above it and clear room past both ends. `bar` is the same for a strong line or one low in the app, such as the edge above a message box. He leaves that one alone while somebody types. |
| Blank areas and margins | `room`, and `column` for tall narrow ones |
| Along a line | On foot, on the board, crawling, bouncing, balancing, carrying the board or scooting |
| Breaks in a line | A hop, a ride with a jump, or the board as a bridge |
| Down to a lower line | A hop, a fall, or the umbrella for a long one |
| Up and down a wall | Climbing the side of a box, sliding down it |
| A line or a column that moves | Riding along with the scroll, floating up a column |
| The next window | A walk, a jump, a climb, or a flight as a flame |
| The next desktop | Round the corner of the cube on his board or on foot |
| A place kept for an app | From the neighbor's edge, from above, or sitting in it |
| Anywhere without a way he can go on foot | Behind the app, or folded into his head |

Kept places are in `src/holes.py`. He makes up his mind once for each place, goes to three out of five, and not twice within ten minutes. A visit needs seven seconds of room, his 3D figure, external power, Idle moments on and Getting around on foot. It never starts over a hobby, a menu, a bubble, a game or with calm motion.

Nothing requires knowing a button's label, a photo's subject or what someone is typing. He may look curious. He does not point at something meaningful or pretend to have read it. The Bible's ordinary magic, private jokes, and sincere little routines give the gestures their character. Reduced motion keeps rests and clear eye glances, shortens transfers, and suppresses decorative trails and elaborate reactions.

### Idle anywhere

- **Ponder the drop.** Float a few pixels over a safe patch with knees loose, look down once as if checking his footing, and carry on.
- **Take a seat.** A small deck-colored plank appears under him. He settles, dangles one foot, and reads a thin book. The plank leaves with him. Treat the prop and his feet as one support.
- **Stretch.** Straighten one leg and shake out the other once, then resume the same rest pose. It looks like getting comfortable after sitting awhile.
- **Doze.** Lower the eyes, settle the head and go still. The floor or chair is optional. No repeated sleep effect or wake flourish.
- **Look up.** Let the eyes follow a passing pointer once from a quiet distance, pause, then return to his own thing. Give the head materials room to carry the acting.

Use one beat at a time, with ordinary rests between them. The awake scene can hold static for long stretches. Preserve clear differences in silhouette at 64, 72 and 80 px. Author the same contact and head channels on Golden Era and Gamer Girl first, then verify larger effect heads fit the same avoidance rules. Send the table and idle list to the pose designer with the stage dimensions and example contact points.

### Pointer and window effects

Pair a first-party effect cue with a fine patch. Cursor Fluid can identify the current effect, its output, anchor, intensity and moment in the animation. The compositor can reduce the effect layer's committed alpha in the patch, separate from the app underneath. That gives Little Bro the visible contour and prevents him from finding fire in an orange page. Drip already emits a window burn cue. Extend it with bounded front and intensity hints from the actual render pass when that interaction is built. Keep the cue and contour ephemeral and on-device. If the effect falls outside the patch or its texture has expired, stick to the current quiet act until a boundary is available. Cursor Fluid · [Drip close handoff](../drip/plugin/close_manager.cpp)

| Effect | First behavior |
| --- | --- |
| Hellfire | Warm both hands just outside the visible flame. On a flare, step back once and watch it settle. |
| Dry Ice | Test the drifting rim with one toe, tuck that foot up and settle just beyond the cold edge. |
| Zalgo | Follow one displacement with his eyes, hold a beat, then step around the broken edge. |
| Sakura | Catch a single petal at the edge of its path, look at it and let it go. |
| Window burn | Look once at the advancing Drip front, collect his prop and leave by the clear side. |

These poses follow camp sit, relocation walk and a terrain-free idle in the authoring queue. The first slice proves window placement and the synthetic layered view. Add Hellfire first for direct effect coupling, then the others on the same interface.

## Motion events, particles and window response

The shared event stream comes first. One timed marker in an authored clip can drive a soft sound, give the speech policy a chance to react, and kick up dust. The same stream carries physical contacts, prop and board actions, deliberate magic and reactions to Cursor Fluid or Drip. The costume and animation still own the timing. Any speech uses its talk-level policy and its own placement check. The event itself carries no line of speech. [Clip and local subscription contract](MOTION-EVENTS.md)

### Particles

Use two or three muted dust motes on a solid landing, then a short outward puff on a skid. A magical transfer leaves a small sparkle at each end. A Sakura stir scatters a few petals only when he is already alongside the visible effect. Pick colors from the deck's effect palette at the time of the burst. Use the same compositor-local Little Bro surface or a tightly cropped, click-through companion, with damage covering only the previous and current puffs. Reuse a fixed pool and discard new particles if it is full. Clear the pool on game entry even if Stay visible is selected, and when Little Bro hides, the output sleeps, or a route is interrupted.

| Studio choice | One-line trade-off | Initial bound per output |
| --- | --- | --- |
| None | Clear landings and magic with zero particle draws. | Zero |
| Quiet (default) | A small puff on contact and a few sparks for magic, with brief redraws. | Up to 3 per burst, 12 live, 260 ms per particle |
| Lively | Fuller puffs and more petals, with more redraws while they settle. | Up to 8 per burst, 24 live, 450 ms per particle |

The renderer can update bursts at the actor's 24 Hz with no particle-driven work when the pool is empty. The lifetime caps mean at most 7 or 11 redraws for a single burst. A 12×12-pixel mote at scale 1 gives a rough upper bound of 1,728 or 3,456 sprite pixels per active frame at pool capacity, before blending, damage padding and compositor overhead. This is a sizing estimate. Lift measures composition time and damage area. Studio previews show the same landing, skid and sparkle at all three settings.

### Window response

The jelly drag is Hyprland's own window effect in stock 0.57.2 and Halfpipe. Longboard controls it through `decoration.wobble`. `CWindowEffectsController::onPositionUpdate()` gives `CWobbleTransformer::record()` the old and new boxes, and optionally the mouse grab point. Its spring mesh damages and transforms the window while active, and gates full-screen windows and windows with the no-wobble rule. The plugin interface has no supported impulse entry point. [Longboard settings](../longboard/lib/longboard/hypr.py) · Halfpipe baseline

Prototype a separate, versioned in-process impulse entry point in Halfpipe, reviewed with the Halfpipe lane. Resolve the live window from the opaque terrain counter and validate that the contact is still on its rim. Use a short spring with local falloff for a landing, a single deflection for a sit, and a decaying ripple for a magical transfer at a window edge. Keep the spring on decoration and border pixels by default. A bouncier rim can move farther outward, while the client texture and its input geometry stay stationary. Keep one impulse per window and output, attenuate to zero within 48 logical pixels along the rim from contact, and clip damage to the swept decoration strip. The visual change never resizes, moves, grabs or configures the app. Actual window drags take precedence.

Skip fullscreen, protected and no-wobble windows, reduced motion, games, and active drag. Skip the focused window during active text input. If reliable text-input state is unavailable, restrict impulses to unfocused windows. Cancel the impulse if the pointer or visible caret approaches the affected edge, the surface changes eligibility, or the output sleeps. Evaluate the guard each active frame, including after a queued event. A quiet interior air berth has no window-edge contact to disturb.

| Studio choice | One-line trade-off | Initial impulse cap |
| --- | --- | --- |
| Off | Windows stay steady when Little Bro touches them, with zero extra rim draws. | Zero |
| Subtle (default where supported) | A small give along the edge, with a few extra rim redraws. | 1.5 logical px, 180 ms |
| Bouncy | A more visible spring and a longer settling ripple, with more rim redraws. | 3 logical px, 300 ms |

At 60 Hz those durations mean at most 11 and 18 active refreshes for a single impulse. Idle work is zero. If a prototype uses the existing offscreen window transformer, the activation can require a full-size intermediate buffer and affect direct scanout. Lift measures active damage, GPU time and p95 frame time relative to the same motion with window response Off. Promote only the rim-only path after confirming that the bounds actually hold. Stock uses the same events, with particles and sound according to their own settings. Studio marks the window-response capability as unavailable there. The event stream and particles work on stock without a Halfpipe dependency.

### Magic to author

| Move | Trigger and action |
| --- | --- |
| Head bounce | A short drop has a clear landing and room for one rebound. He tucks into his head, bounces once, unfolds and stands where he meant to land. |
| Long ladder | Two stable ledges line up above a clear gap beyond a normal jump. He pulls an implausibly long ladder from behind his back, climbs a few rungs and puts it away. |
| Umbrella for code rain | Cursor Fluid reports Hackerman code rain and its visible patch reaches the camp. He opens an umbrella, watches one droplet, and stows it when the patch clears. |
| Board recovery | A safe short drop has a long, clear runout. He produces a board under his feet, rolls briefly and puts it away at rest. A route across busy content or a blind edge rules it out. |

Keep each move optional, infrequent and quiet. Use a reachable route and a clear destination, then return to a settled pose. The designer authors the joint and prop keyframes with event markers. Review each move and its effect at desktop size before enabling it.

## Life inside windows and wandering

**Life inside windows** lives on the existing Little Bro card in Studio and Customize. The person chooses how much of the effect they want. These are the proposed defaults and dirty-frame rate ceilings.

| Choice | Camped / traveling | One-line Studio trade-off | Spoken sentence |
| --- | --- | --- | --- |
| Edges only | 0 / 0 Hz | Uses the bar and window edges with the least work. | `bro set Little Bro to edges only` |
| Camp quietly | 0.5 / 2 Hz | Finds a clear corner and resettles when it gets busy, with occasional checks. | `bro set Little Bro to camp quietly` |
| Wander a little | 1 / 6 Hz | Takes short trips along clear shapes and checks them more often. | `bro set Little Bro to wander a little` |
| Lives in the window | 2 / 12 Hz | Explores ledges and reacts to changes in the app, with the most frequent checks. | `bro let Little Bro live in the window` |

Put the mode next to the switch and show **“Little Bro finds a quiet spot inside your window and reacts to what is around him.”** Camp quietly is one default value. Existing explicit choices win, with no extra step after enabling. Accept everyday spoken alternatives, with one example per setting in help. Each tile runs the same short synthetic window with a clear margin that later becomes busy, a usable ledge and a pointer approaching. Show the difference between edging, quietly relocating, a short trip, and reacting to the changing page through action. State the fullscreen scanout trade-off beside the control. Publish measured battery or frame-cost numbers only after qualification. Keep this setting independent of Reduced motion, Games and Idle moments. A performance preset must never secretly choose a lower level for the person.

## When the desktop turns

Kickflip says where its cube is on every frame it draws, and nothing in between. [turn.hpp](../kickflip/plugin/turn.hpp) is that event and the math both sides share. His module turns it into a few words for the worker: `begin`, `side`, `peek`, `lean`, `in`, `round`, `go`, `back`, `away`, `over`. It leaves his layer off the faces, draws his newest picture once, in front of the cube, with his shoes on the face, and tips him by the cube's own angle. [world-ride.hpp](src/world-ride.hpp) is the motion without a compositor. [world-rider.hpp](src/world-rider.hpp) does the drawing. [turn.py](src/turn.py) decides what he does about it.

| What happens | What he does |
| --- | --- |
| Three fingers drag | Eyes to the coming corner, then both shoes down. He leans against the turn in proportion to the angle and stops when the fingers stop. |
| A slow drag, or one held partway | Once the next page shows at the edge he shuffles to the corner, puts a mitten on it and looks round: eyes, head, shoulders. He reads down that page and up again, then waits with one eye past the corner. |
| Still slow, and his own page is nearly gone | He steps round the corner and stands on the next page. When the cube stops he goes to his spot there on foot. |
| A peek that speeds up | The lean again, with his mitten still on the corner, so he stays in sight however far round it goes. When the fingers lift he kickflips off it. |
| The drag is taken back | The lean runs backward. The lifted heel goes down and the corner gets one short look. From a peek his head comes in first and he shuffles back to where he stood. From the next page he steps home. |
| A flick to the next desktop | One kickflip over the corner. The wheels touch on the first settled frame. |
| Another within 90 seconds, or the corner has already passed him | One step across. |
| A keyboard switch | A startled hop, one arm out until he trusts the floor. |
| Reduced motion | One step across, no lean. |
| Several desktops at once, no clear spot there, or he is busy | He goes round the corner with the page he is on and comes back the ordinary way. |

Slow means under half a page a second over the last 0.3 seconds. Over 0.9 for 0.12 seconds ends the peek, and a hand has to go back 4% of a page before he counts it as taken back, so a shaky hold changes nothing. From more than six steps away, or without the time to get there, he leans and looks from where he is. What is past the corner lies on the next face in that face's own perspective. After the look he draws himself in until only the page's margin is covered. Reduced motion does not peek.

The switch never waits for him. His landing is a spot the awareness map has already called clear on the page that is arriving. If the map is late, he does not land there. With Kickflip off he changes desktops as he always has.

## What carries over and what ships first

Reuse the rig and deck heads, reviewed facing pending owner acceptance, the jump and landing, perched idle, and existing window open, close, move and Drip reactions. Keep sticky support, reachability, immediate replanning from current motion, and animated handoffs. A visual ledge is a short-lived support with a window-local anchor and confidence. It follows a tracked line until that line vanishes. Extend the terrain model with these supports, a quiet floating camp, and a whole-route clearance check. Geometry remains the source of output boundaries, gap and bar positions, occlusion and app lifecycle. Dense tiling gives climbing a reason to exist and can wait for the separately authored joint poses. Motion design · [Placement controller](src/desktop.py)

The part to get right first is the compositor privacy boundary and coordinate transform. Build the first slice around one maximized or fullscreen stub app, a protected-source veto, a calm corner camp, and a polite move when it becomes busy. Include the synthetic Studio inspector so the person can see why he moved. Follow with a single ledge type and the idle poses, then scrolling and page changes, then the higher interactivity setting and richer routes. Keep live Roulette paused while the interior architecture is decided.

The first build samples opaque, unrotated root textures with a known rectangle. Cropped, rotated, overlapping, popup and visible-subsurface sources use exterior berths. Each sampling pass has one outstanding fenced readback per patch. The broad classifier keeps faint strokes out of camps, and the finer pass can read a real alpha contour in the offscreen fixture. The Studio flame is a synthetic scene. Connecting the live Cursor Fluid and Drip cues to the sampler and authoring their reactions follow this slice.

### First workspace outing

A maximized chat workspace can have several homes. A seat needs a clear body footprint above a long straight edge and a separate clear area for both shins below. A broad blank area in the sidebar is a room until the list grows into it. The composer lip and message bubbles are possible routes. A key press interrupts a crossing or clears the composer for five seconds. The contact follows a scrolling divider while it is still visible. Little Bro can take a short run, step on his board, or occasionally crawl or bounce. A blocked crossing goes behind the app.

Wandering lives beside Getting around in Studio. A little, the default, offers a visit every three to six minutes of calm. A lot shortens the interval to 42–90 seconds. Battery triples both intervals. Off disables voluntary visits. The timer borrows a visible breath tick and makes no requests during sleep, a game, reduced motion or power saving. Use `bro let Little Bro wander a little`, `bro let Little Bro wander a lot` or `bro turn off Little Bro wandering`.

The root sampler adds 12,288 bytes to the existing fenced readback. Its 64 columns cover up to 192 bands of eight logical rows. Each byte is empty, busy, or a local edge offset. Four samples per column per row preserve the horizontal sampling budget of the earlier 32-column pass. The finer grid leaves room for a full seat in a narrow margin at fractional display scales. Only placement and withdrawal cues reach the worker. No camera, screenshot or OCR is involved.

Local damage under the actor or along a trip withdraws the seat immediately. Some clients repaint the entire window even for a blinking caret. For those commits the compositor compares the bands and coarse cells under the drawing. It can take another sample after 67 ms and withdraws the seat if the comparison misses its 115 ms deadline. A stale result cannot restore an abandoned seat. The sampler checks its fence without blocking, and a still page needs no polling.

When no full camp fits, Little Bro leans in from the quieter screen edge. At 72 px tall his drawing reaches at most 48 logical pixels into the app. The compositor checks contrast across that strip, skips the header, composer and active caret line, and rules out the seam in a split. The worker receives a grip and coarse gaze direction. Approaching the grip makes him duck and wait before taking another one. He holds still between cues. The surface has an empty input region.

If neither margin is safe, he can peek from the bottom wallpaper gap when it has at least six logical pixels of clear space. A fullscreen video that declares its content type gets no camp or peek. Edges uses geometry alone and keeps standing corners above the bottom quarter of the app.

In T3 Code, Little Bro first looks for a continuous clear column between the timeline and the conversation. He checks the lower bands beside the composer too. Each panel can move independently. A column must fit his whole tile with room for rounding. Six resting heights share that clearance, so he can float between them without crossing text. The pointer, caret and shell can veto a trip. With Wandering set to A little, he can finish furnishing a quiet spot and enjoy it before leaving. A new control can revoke the spot even when the window rectangle stays the same.

The worker acts on a terrain withdrawal immediately, including during a trip, a nap or an idle moment. A speech reservation covers every page and its tail. A change under the bubble alone can dismiss the line while he keeps his seat. The next camp needs a fresh measurement.

In a T3 workspace the fallback seat must lie at an outer margin. A blank line in the middle of a conversation never qualifies. If a closing panel reveals space for his full body, he waits for those cells to settle before considering a lean. A cursor blinking elsewhere does not extend that wait.

The plugin-free visit sees only the app rectangle, shell and pointer for placement. It cannot distinguish open and closed panels inside that rectangle. It uses a click-through surface on the wallpaper beside the focused T3 Code window, behind other apps. If there is no room, he stays out of view. Losing focus, lock, output sleep and games still clear the visit. Screen awareness continues to control the speech lease.

Only the owner starts a live visit. The visit is a foreground process, with Ctrl+C as its immediate stop. The sampler gets a separate private soak before it is considered for the live compositor. See the acceptance receipt for the specific build and owner command once it passes nested and visual review.

For the release after 12.2, land the shared motion vocabulary and local subscriber first. Integrate existing Foley through the bridge and give speech and effects the same fixture packets. Once it is stable, prototype particles and review their Studio control, qualify the Halfpipe rim impulse, then build the new magic clips from the designer's keyframes. Keep Little Bro disabled by default. These additions sit outside the 12.2 gates.

## Verification

Use isolated nested compositors on the stock build and Halfpipe, with stub apps, explicit private sockets, separate XDG paths and the shared test lock. Render synthetic toolbars, an image without faces, blocks of fake text, empty margins, a scrolling article, a moving video rectangle and bright and dark pages. Add password and PIN fixtures that announce purpose, an unannounced-input fixture that exercises the documented limit, `no_screen_share`, an opt-out, a masked buffer, a covered app and a popup. Assert zero sampler invocations and immediate invalidation on protected sources, including while a readback is in flight. Stand up desktop corner, maximized with Top Shelf and gap, true fullscreen, XWayland, two scaled outputs with a negative origin, and both game choices. Test the inspector against private capture and mirror paths. Inspect only synthetic buffers and verify there is no serialized or logged grid. Avoid using the owner's desktop or screen for any test.

Replay real placement policy with ongoing damage, pointer and caret movement after landing. Verify a scrolling ledge holds its contact while valid, disappears once, and sends him by a reachable route to clear space. Check reduced motion and rate ceilings. Use Lift paired runs for stationary, scroll, moving video and travel at each setting. Measure dormant damage, GPU timer queries, compositor p95 frame time, and watts relative to the same scene with Edges only. Qualify the direct-scanout impact separately on physical hardware through a designated test session.

The workspace fixture in `test/workspace-nested.sh` and `test/workspace-nested.py` uses a private headless output and an opaque Wayland client. The geometry run asserts an empty plugin list for Little Bro. The sampler run uses a per-compositor build and a separate protected fixture. The sampler checks the initial footprint, continued scrolling and composer activity, relocation, a sustained idle and context withdrawal. The geometry test checks that narrow wallpaper gaps stay clear through panel changes. The geometry test sends the same interrupt used by the owner to stop a foreground visit.

Review **camp and relocation**, **ledge travel**, **window reactions**, **terrain-free idles**, and **Studio previews and inspector** as separate visual items. Provide native-size moving sequences on synthetic light and dark pages and two deck heads, with labeled timings and enlarged diagnostic strips as needed. Use Opus at medium reasoning for motion and require 0.85 per item within three rounds. Record scores individually. A held score goes back to the integrator with the sequence and the remaining issue.

Add an offline event trace for the same sequences. Test marker ordering, one emission per crossing, a late frame, a moving destination, a blocked subscriber, cancellation and both game settings. For particles, assert caps and zero redraws after expiry. For the window response use nested stub fixtures with a rim click target, active typing, protected content, fullscreen and a drag already in progress. Inspect the actual damage rectangles and verify the target stays in place. Give particles, the window response, their Studio previews and each magic move separate Opus motion reviews on the same 0.85 gate.

## Shared desktop fixture (December 16)

Run `bash bruddy/test/desktop-scene.sh SWAY_ARCHIVES OUTPUT [DRIVER.py]` inside the shared nested test wrapper with a fresh writable output directory. The archive argument is the directory of verified offline Sway packages used by `topshelf/test/sway-bed.sh`. The launcher uses that bed's isolated software compositor, with a 1280 × 720 output at scale 1. The desktop test client substitutes an awake display for the Hyprland-only lock and power feed. It cannot qualify lock, power or scanout behavior. The installed surface is unchanged.

Without a driver the test saves three stills. In a driver, import `Desktop` from `bruddy/test/desktop_scene.py` and use it as a context manager. Call `scene.open("Browser")`, then `scene.open("Chat")`, then `scene.open("Files")`. Each returns the arranged rectangles by title. Use `scene.windows()` after layout changes. The first two windows are tiled XDG clients. The third is a floating file explorer. The 36 px Top Shelf and all app content are synthetic. The house wallpaper, Golden Era gap and border dimensions, window arrangements and Wayland presentation are real. The fixture never uses host window data or a live display.

## Edge contacts for the animation lane (December 16)

The controller owns the route, timing, mirroring and clipping. The joint clip owns the pose. Use the existing 96-unit body coordinates, positive y up, positive x toward the exposed side for side poses. The origin is the foot anchor of the drawing tile. The edge is a straight line in that tile. The controller moves the tile so the line stays on the real object. Pass a normalized reveal fraction as `options["reveal"]` from 0 (withdrawn) to 1 (held). Pass gaze as `options["look"]`, an (x, y) pair in body axes from −1 to 1. A held frame must be drawable without a timer.

| Clip | Contact at full reveal |
| --- | --- |
| `peek_over` | Top lip at y = 60. Eyes just above it, both mittens touching it. |
| `peek_around` | Vertical edge at x = 0. Face leans toward positive x, one mitten on the edge at y = 43. Mirror for the left side. |
| `peek_under` | Underside at y = 88. A mitten reaches up and the face looks out below. |
| `duck` | Withdraw from the current edge. Keep the last grip until release. The controller reverses the reveal. |
| `edge_hands` | Both mittens catch the top lip at y = 48, x = ±18. Legs hang behind the object. |
| `edge_pull_up` | Rise from that grip to planted feet. The lip moves from y = 48 to 0 in the tile as reveal goes from 0 to 1. |
| `edge_climb_down` | Reverse the pull from planted feet to a two-hand catch. |
| `edge_drop` | Release the catch, then drop along the side. The controller supplies the fall and landing points. |
| `edge_look` | Feet or seat stay on the support at y = 0. Look over it, then ease back. |

Use the existing walk, jump, landing and balance poses for travel. The controller clips the complete drawing, including the head effect and props, against the object and any nearer menu.

### Bottom ledges

On an eligible dirty frame a single 64 × 64 reduction checks the bottom 192 logical pixels. It adds 4,096 texture samples and a 4 KiB asynchronous readback at most once per camp interval (2, 1 or 0.5 seconds). The vertical pitch is 3 logical pixels and the horizontal pitch is the surface width divided by 64. The detector requires matching opposite edges, a clear area above the right end and a clear approach from the right. It skips widths over 2,048 logical pixels. It does no sampling on an unchanged page. The one-second stability check uses the previous result.

The compositor discards the patch after classification. A private placement cue gives the worker one permitted grip and its occluder. Keyboard activity, a nearby caret or pointer, or damage to the support cancels it. The keyboard callback ignores the key and its value. The area stays clear for at least five seconds after an interruption.
